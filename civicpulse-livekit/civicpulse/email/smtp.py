from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage as MIMEEMailMessage

from civicpulse.email.base import EmailMessage, EmailProvider
from civicpulse.logging_config import get_logger

logger = get_logger("civicpulse.email.smtp")


class SMTPEmailProvider(EmailProvider):
    """SMTP email provider executed off the asyncio event loop."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
        use_tls: bool = False,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.timeout_seconds = timeout_seconds

    def _send_sync(self, message: EmailMessage) -> None:
        mime = MIMEEMailMessage()
        mime["From"] = message.from_email
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.body)

        with smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds) as client:
            if self.use_tls:
                client.starttls()
            if self.username and self.password:
                client.login(self.username, self.password)
            client.send_message(mime)

    async def send(self, message: EmailMessage) -> None:
        await asyncio.to_thread(self._send_sync, message)
        logger.info(
            "Sent complaint email via SMTP",
            extra={"structured": {"to": message.to, "subject": message.subject}},
        )


class LocalMockEmailProvider(EmailProvider):
    """In-memory prototype email provider when SMTP_ENABLED=false."""

    def __init__(self) -> None:
        self.sent_messages: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent_messages.append(message)
        logger.info(
            "Prototype email recorded (SMTP disabled)",
            extra={"structured": {"to": message.to, "subject": message.subject}},
        )
