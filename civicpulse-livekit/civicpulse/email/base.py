from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    body: str
    from_email: str


class EmailProvider(ABC):
    """Abstract email transport interface (SMTP now, Microsoft Graph later)."""

    @abstractmethod
    async def send(self, message: EmailMessage) -> None:
        """Deliver an email message or raise an exception on failure."""
