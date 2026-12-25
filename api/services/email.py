"""Transactional email over SMTP, so any email provider works."""
import logging
import smtplib
from email.message import EmailMessage

from core.config import get_settings

logger = logging.getLogger(__name__)


def send_sign_in_email(to: str, link: str) -> None:
    """Send the sign-in link. Raises if email isn't set up or sending fails."""
    settings = get_settings()
    if not (settings.SMTP_HOST and settings.EMAIL_FROM):
        if settings.ENVIRONMENT == "development":
            logger.warning("SMTP is not set up. Sign-in link for local testing: %s", link)
        raise RuntimeError("SMTP is not configured")

    msg = EmailMessage()
    msg["Subject"] = "Your TwitchVision sign-in link"
    msg["From"] = settings.EMAIL_FROM
    msg["To"] = to
    msg.set_content(
        f"Open this link to sign in to TwitchVision:\n\n{link}\n\n"
        "It works once and expires in 15 minutes. "
        "If you didn't ask for it, you can ignore this email."
    )
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        if settings.SMTP_USER:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
        smtp.send_message(msg)
