from __future__ import annotations

from typing import Any

from civicpulse.logging_config import get_logger
from civicpulse.orchestrator.orchestrator import ComplaintOrchestrator
from civicpulse.schemas.complaint import ChatResponse

logger = get_logger("civicpulse.livekit_adapter")


class LiveKitOrchestratorAdapter:
    """Bridges LiveKit voice sessions with ComplaintOrchestrator without replacing STT/TTS."""

    def __init__(self, orchestrator: ComplaintOrchestrator) -> None:
        self.orchestrator = orchestrator

    @staticmethod
    def extract_latest_user_message(chat_ctx: Any) -> str | None:
        items = getattr(chat_ctx, "items", None) or []
        for item in reversed(items):
            if getattr(item, "role", None) == "user":
                text = getattr(item, "text_content", None)
                if isinstance(text, str) and text.strip():
                    return text.strip()
        return None

    async def process_turn(
        self,
        *,
        session_id: str,
        user_message: str,
        language: str = "en",
    ) -> ChatResponse:
        return await self.orchestrator.handle_message(
            session_id=session_id,
            user_message=user_message,
            language=language,
        )

    async def process_chat_context(
        self,
        *,
        session_id: str,
        chat_ctx: Any,
        language: str = "en",
    ) -> tuple[str, ChatResponse | None]:
        """Extract latest user utterance from LiveKit ChatContext and run orchestrator."""
        user_message = self.extract_latest_user_message(chat_ctx)
        if not user_message:
            fallback = (
                "कृपया अपनी नागरिक समस्या के बारे में बताएं।"
                if language == "hi"
                else "Please describe the civic issue you would like to report."
            )
            return fallback, None

        try:
            response = await self.process_turn(
                session_id=session_id,
                user_message=user_message,
                language=language,
            )
            return response.assistant_response, response
        except Exception as exc:
            logger.exception(
                "Error processing LiveKit turn in ComplaintOrchestrator",
                extra={"structured": {"session_id": session_id, "error": str(exc)}},
            )
            fallback = (
                "क्षमा करें, अभी तकनीकी समस्या आ गई है। कृपया अपनी बात दोबारा कहें।"
                if language == "hi"
                else "Sorry, I ran into a temporary issue processing that. Could you please repeat?"
            )
            return fallback, None
