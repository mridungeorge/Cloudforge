"""Outgoing mail for local accounts (password reset links).

With Supabase configured, Supabase Auth sends its own mail. For the SQLite store:

- CLOUDFORGE_SMTP_HOST (with optional _PORT, _USER, _PASSWORD, and CLOUDFORGE_MAIL_FROM) sends
  through that server with STARTTLS.
- CLOUDFORGE_MAIL=log writes the message to the API log instead. For development only: the log
  then holds a working reset link.
- Otherwise nothing is sent and a warning is logged.
"""

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger(__name__)


def configured() -> bool:
    """Whether a reset link can reach the person, by mail or (in development) the log."""
    return (
        bool(os.environ.get("CLOUDFORGE_SMTP_HOST")) or os.environ.get("CLOUDFORGE_MAIL") == "log"
    )


def send(to: str, subject: str, body: str) -> None:
    host = os.environ.get("CLOUDFORGE_SMTP_HOST")
    if host:
        message = EmailMessage()
        message["From"] = os.environ.get("CLOUDFORGE_MAIL_FROM", "CloudForge <no-reply@localhost>")
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(
            host, int(os.environ.get("CLOUDFORGE_SMTP_PORT", "587")), timeout=20
        ) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if user := os.environ.get("CLOUDFORGE_SMTP_USER"):
                smtp.login(user, os.environ.get("CLOUDFORGE_SMTP_PASSWORD", ""))
            smtp.send_message(message)
    elif os.environ.get("CLOUDFORGE_MAIL") == "log":
        log.warning("mail to %s: %s\n%s", to, subject, body)  # visible under uvicorn
    else:
        log.warning("no mail server is configured, so a %r message was not sent", subject)
