"""Optional SMTP delivery of the weekly report."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import Settings

log = logging.getLogger(__name__)


def send_report(settings: Settings, subject: str, html: str, text: str) -> None:
    host = settings.require_env("SMTP_HOST")
    port = int(settings.env("SMTP_PORT") or 587)
    sender = settings.require_env("REPORT_FROM")
    recipients = [r.strip() for r in settings.require_env("REPORT_TO").split(",") if r.strip()]

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")

    context = ssl.create_default_context()
    if port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, context=context, timeout=60)
    else:
        server = smtplib.SMTP(host, port, timeout=60)
        server.starttls(context=context)
    with server:
        user, password = settings.env("SMTP_USERNAME"), settings.env("SMTP_PASSWORD")
        if user and password:
            server.login(user, password)
        server.send_message(msg)
    log.info("Report emailed to %s", ", ".join(recipients))
