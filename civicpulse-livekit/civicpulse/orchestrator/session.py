from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from uuid import uuid4

from civicpulse.schemas.complaint import ComplaintDraft, ComplaintStatus


@dataclass
class SessionState:
    session_id: str
    language: str = "en"
    skill_id: str | None = None
    draft: ComplaintDraft = field(default_factory=ComplaintDraft)
    status: ComplaintStatus = ComplaintStatus.DRAFT
    messages: list[dict[str, str]] = field(default_factory=list)
    awaiting_confirmation: bool = False
    submitted_complaint_id: str | None = None
    idempotency_key: str = field(default_factory=lambda: uuid4().hex)

    def reset_for_new_complaint(self) -> None:
        self.skill_id = None
        self.draft = ComplaintDraft()
        self.status = ComplaintStatus.DRAFT
        self.awaiting_confirmation = False
        self.submitted_complaint_id = None
        self.idempotency_key = uuid4().hex


class InMemorySessionStore:
    """Session-isolated state store with per-session asyncio locks."""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def get_lock(self, session_id: str) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    def get_or_create(self, session_id: str, language: str = "en") -> SessionState:
        state = self._sessions.get(session_id)
        if state is None:
            state = SessionState(session_id=session_id, language=language)
            self._sessions[session_id] = state
        return state

    def get(self, session_id: str) -> SessionState | None:
        return self._sessions.get(session_id)

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
        self._locks.pop(session_id, None)
