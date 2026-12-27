from unittest.mock import AsyncMock, patch

from workers.modal_app import _run_call


def test_each_worker_call_empties_the_connection_pool():
    """A warm container's next call runs on a new event loop, so no connection may carry over."""
    engine = AsyncMock()

    async def work():
        raise RuntimeError("boom")

    with patch("api.db.engine", engine):
        for _ in range(2):
            try:
                _run_call(work())
            except RuntimeError:
                pass

    assert engine.dispose.await_count == 2
