"""Signing in requires opening a link sent to that inbox."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from api.models_db import User
from core.config import Settings, get_settings
from tests.test_api_credits import sign_in, test_client  # noqa: F401


@pytest.fixture
def inbox(monkeypatch):
    links = []
    monkeypatch.setattr("api.routers.auth.send_sign_in_email", lambda _to, link: links.append(link))
    return links


async def _request(client, email="a@example.com"):
    return await client.post("/v1/auth/login", json={"email": email})


async def _open(client, link):
    token = link.split("#token=")[1]
    return await client.post("/v1/auth/login/verify", json={"token": token})


@pytest.mark.asyncio
async def test_asking_for_a_link_gives_no_access(test_client, inbox):  # noqa: F811
    client, session_factory = test_client
    resp = await _request(client)
    assert resp.status_code == 202
    assert resp.json() == {"sent": True}
    async with session_factory() as db:
        assert await db.scalar(select(func.count(User.id))) == 0


@pytest.mark.asyncio
async def test_link_works_once(test_client, inbox):  # noqa: F811
    client, _ = test_client
    await _request(client)
    assert (await _open(client, inbox[0])).json()["credit_balance"] == 10
    assert (await _open(client, inbox[0])).status_code == 400
    assert (await _open(client, "x#token=made-up")).status_code == 400


@pytest.mark.asyncio
async def test_link_expires(test_client, inbox, monkeypatch):  # noqa: F811
    client, _ = test_client
    monkeypatch.setattr("api.routers.auth.SIGN_IN_LINK_TTL", timedelta(seconds=-1))
    await _request(client)
    assert (await _open(client, inbox[0])).status_code == 400


@pytest.mark.asyncio
async def test_link_requests_are_limited_per_inbox(test_client, inbox):  # noqa: F811
    client, _ = test_client
    codes = [(await _request(client, e)).status_code for e in ["a@example.com"] * 5]
    assert codes == [202] * 5
    assert (await _request(client, "A@example.com")).status_code == 429
    assert (await _request(client, "b@example.com")).status_code == 202


@pytest.mark.asyncio
async def test_sign_in_is_refused_when_email_is_not_set_up(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client
    monkeypatch.setattr(get_settings(), "SMTP_HOST", None)
    resp = await _request(client)
    assert resp.status_code == 503
    assert "token" not in resp.text


@pytest.mark.asyncio
async def test_admin_comes_only_from_the_environment(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client
    assert Settings.model_fields["ADMIN_EMAILS"].default == ""
    monkeypatch.setattr(get_settings(), "ADMIN_EMAILS", "boss@example.com")
    assert (await sign_in(client, monkeypatch, "boss@example.com")).json()["tier"] == "pro"
    assert (await sign_in(client, monkeypatch, "other@example.com")).json()["tier"] == "free"
