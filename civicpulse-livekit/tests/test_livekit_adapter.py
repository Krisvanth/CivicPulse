from pathlib import Path
from typing import Any

from livekit.agents import llm

from civicpulse.config import Settings
from civicpulse.container import build_container
from civicpulse.livekit_adapter import LiveKitOrchestratorAdapter
from civicpulse.schemas.complaint import ComplaintStatus

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


class FakeLLM:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)

    async def complete_json(self, messages: list[dict[str, str]], *, temperature: float = 0.2) -> dict[str, Any]:
        return self.responses.pop(0)


async def test_livekit_adapter_extracts_context_and_completes_flow(tmp_path: Path):
    settings = Settings(
        skills_dir=SKILLS_DIR,
        database_url=f"sqlite:///{tmp_path / 'lk.db'}",
        smtp_enabled=False,
    )
    fake_llm = FakeLLM(
        [
            {
                "intent": "grievance",
                "selected_skill_id": "streetlights/light_failure",
                "language": "en",
                "extracted_fields": {
                    "citizen_name": "Kiran Rao",
                    "contact_number": "9876543210",
                    "location": "Gandhi Nagar Lane 4",
                    "description": "Four streetlights are completely dark at night",
                    "severity": "HIGH",
                    "duration": "5 days",
                },
                "assistant_reply": "Summary ready.",
            },
            {
                "intent": "confirm",
                "selected_skill_id": "streetlights/light_failure",
                "language": "en",
                "extracted_fields": {},
                "assistant_reply": "Submitted.",
            },
        ]
    )
    container = build_container(settings, llm_client=fake_llm)
    adapter = LiveKitOrchestratorAdapter(container.orchestrator)

    ctx = llm.ChatContext()
    ctx.add_message(
        role="user",
        content="Four streetlights are dark in Gandhi Nagar Lane 4 for 5 days. I am Kiran Rao, 9876543210.",
    )
    reply1, res1 = await adapter.process_chat_context(
        session_id="civicpulse-room-123",
        chat_ctx=ctx,
        language="en",
    )
    assert res1 is not None
    assert res1.awaiting_confirmation is True
    assert "Gandhi Nagar Lane 4" in reply1

    ctx.add_message(role="assistant", content=reply1)
    ctx.add_message(role="user", content="Yes, please submit it.")
    reply2, res2 = await adapter.process_chat_context(
        session_id="civicpulse-room-123",
        chat_ctx=ctx,
        language="en",
    )
    assert res2 is not None
    assert res2.status == ComplaintStatus.SUBMITTED
    assert res2.complaint_id is not None
    assert res2.complaint_id in reply2
