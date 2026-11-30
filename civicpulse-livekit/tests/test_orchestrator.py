from pathlib import Path
from typing import Any

from civicpulse.db.database import init_database
from civicpulse.db.repository import ComplaintRepository
from civicpulse.email.service import EmailService
from civicpulse.email.smtp import LocalMockEmailProvider
from civicpulse.orchestrator.orchestrator import ComplaintOrchestrator
from civicpulse.schemas.complaint import ComplaintStatus
from civicpulse.skills.loader import SkillLoader

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


class ScriptedLLMClient:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls: list[list[dict[str, str]]] = []

    async def complete_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        self.calls.append(messages)
        if not self.responses:
            raise AssertionError("ScriptedLLMClient ran out of scripted responses")
        return self.responses.pop(0)


def _make_orchestrator(tmp_path: Path, scripted_responses: list[dict[str, Any]]):
    loader = SkillLoader(SKILLS_DIR)
    db = init_database(f"sqlite:///{tmp_path / 'orch.db'}", skill_loader=loader)
    repo = ComplaintRepository(db)
    provider = LocalMockEmailProvider()
    email_service = EmailService(provider=provider, repository=repo, retry_delay_seconds=0)
    llm = ScriptedLLMClient(scripted_responses)
    orch = ComplaintOrchestrator(
        skill_loader=loader,
        llm_client=llm,
        repository=repo,
        email_service=email_service,
    )
    return orch, repo, provider


async def test_multi_turn_collection_correction_and_confirmation(tmp_path: Path):
    scripted = [
        # Turn 1: initial pothole report with location and description
        {
            "intent": "grievance",
            "selected_skill_id": "roads_infrastructure/pothole",
            "language": "en",
            "extracted_fields": {
                "location": "Cedar Park Main Road",
                "description": "Deep pothole near Cedar Park causing bike accidents",
                "severity": "HIGH",
            },
            "assistant_reply": "How long has this pothole been there?",
        },
        # Turn 2: duration + name + contact -> complete -> confirmation summary
        {
            "intent": "grievance",
            "selected_skill_id": "roads_infrastructure/pothole",
            "language": "en",
            "extracted_fields": {
                "duration": "3 days",
                "citizen_name": "Priya Sharma",
                "contact_number": "+91 9876543210",
            },
            "assistant_reply": "Got it.",
        },
        # Turn 3: citizen corrects duration from 3 days to 2 days -> re-reads summary
        {
            "intent": "reject_or_modify",
            "selected_skill_id": "roads_infrastructure/pothole",
            "language": "en",
            "extracted_fields": {
                "duration": "2 days",
            },
            "assistant_reply": "Updated duration to 2 days.",
        },
        # Turn 4: citizen confirms -> persisted and emailed
        {
            "intent": "confirm",
            "selected_skill_id": "roads_infrastructure/pothole",
            "language": "en",
            "extracted_fields": {},
            "assistant_reply": "Confirmed.",
        },
    ]

    orch, repo, provider = _make_orchestrator(tmp_path, scripted)

    r1 = await orch.handle_message(
        session_id="sess-a",
        user_message="There is a deep pothole near Cedar Park Main Road causing bike accidents.",
    )
    assert r1.skill_id == "roads_infrastructure/pothole"
    assert r1.department == "Roads & Infrastructure"
    assert not r1.is_complete
    assert set(r1.missing_fields) == {"citizen_name", "contact_number", "duration"}

    r2 = await orch.handle_message(
        session_id="sess-a",
        user_message="It started 3 days ago. My name is Priya Sharma and phone is +91 9876543210.",
    )
    assert r2.is_complete
    assert r2.awaiting_confirmation
    assert r2.status == ComplaintStatus.PENDING_CONFIRMATION
    assert "3 days" in r2.assistant_response
    assert len(provider.sent_messages) == 0  # Must NOT submit before confirmation

    r3 = await orch.handle_message(
        session_id="sess-a",
        user_message="Actually it started 2 days ago, not 3.",
    )
    assert r3.awaiting_confirmation
    assert "2 days" in r3.assistant_response
    assert len(provider.sent_messages) == 0

    r4 = await orch.handle_message(
        session_id="sess-a",
        user_message="Yes, that is correct. Please submit it.",
    )
    assert r4.status == ComplaintStatus.SUBMITTED
    assert r4.complaint_id is not None
    assert r4.complaint_id in r4.assistant_response
    assert r4.email_preview is not None
    assert r4.email_preview.to == "roads@civicpulse.test"
    assert r4.complaint_id in r4.email_preview.subject
    assert "Cedar Park Main Road" in r4.email_preview.body
    assert len(provider.sent_messages) == 1

    saved = repo.get_complaint(r4.complaint_id)
    assert saved is not None
    assert saved.citizen_name == "Priya Sharma"
    assert saved.complaint_data["duration"] == "2 days"


async def test_category_switch_and_session_isolation(tmp_path: Path):
    scripted = [
        # Session 1 Turn 1: starts as pothole
        {
            "intent": "grievance",
            "selected_skill_id": "roads_infrastructure/pothole",
            "language": "en",
            "extracted_fields": {
                "location": "Link Road",
                "description": "Water on the road",
            },
            "assistant_reply": "Can you share more details?",
        },
        # Session 2 Turn 1: completely separate session for streetlights
        {
            "intent": "grievance",
            "selected_skill_id": "streetlights/light_failure",
            "language": "en",
            "extracted_fields": {
                "location": "Park Avenue",
                "description": "Three streetlights are completely off",
            },
            "assistant_reply": "How long have the streetlights been off?",
        },
        # Session 1 Turn 2: switches to drainage_blockage
        {
            "intent": "grievance",
            "selected_skill_id": "water_drainage/drainage_blockage",
            "language": "en",
            "extracted_fields": {
                "description": "Blocked sewer drain overflowing onto Link Road",
            },
            "assistant_reply": "Understood, I have switched this to Drainage blockage. How long has it been blocked?",
        },
    ]

    orch, _, _ = _make_orchestrator(tmp_path, scripted)

    s1_t1 = await orch.handle_message(session_id="s1", user_message="Water on Link Road")
    assert s1_t1.skill_id == "roads_infrastructure/pothole"

    s2_t1 = await orch.handle_message(session_id="s2", user_message="Streetlights off on Park Avenue")
    assert s2_t1.skill_id == "streetlights/light_failure"
    assert s2_t1.complaint_data["location"] == "Park Avenue"

    s1_t2 = await orch.handle_message(session_id="s1", user_message="Actually it's a blocked sewer drain overflowing.")
    assert s1_t2.skill_id == "water_drainage/drainage_blockage"
    assert s1_t2.department == "Water Supply & Drainage"
    assert s1_t2.complaint_data["location"] == "Link Road"  # Preserved from s1, no leak from s2!


async def test_out_of_scope_request(tmp_path: Path):
    scripted = [
        {
            "intent": "out_of_scope",
            "selected_skill_id": None,
            "language": "en",
            "extracted_fields": {},
            "assistant_reply": "Sorry, I cannot help with passport applications. I can help with civic issues like roads, water, sanitation, streetlights, health, transport, education, or electricity.",
        }
    ]
    orch, _, _ = _make_orchestrator(tmp_path, scripted)
    res = await orch.handle_message(session_id="s-oos", user_message="Can you renew my passport?")
    assert res.stage == "out_of_scope"
    assert res.skill_id is None
    assert "civic" in res.assistant_response.lower()
