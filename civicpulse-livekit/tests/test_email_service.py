from pathlib import Path

from civicpulse.db.database import init_database
from civicpulse.db.repository import ComplaintRepository
from civicpulse.email.base import EmailMessage, EmailProvider
from civicpulse.email.service import EmailService
from civicpulse.email.smtp import LocalMockEmailProvider
from civicpulse.schemas.complaint import (
    ComplaintStatus,
    EmailDeliveryStatus,
    PriorityLevel,
)
from civicpulse.skills.loader import SkillLoader

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


class FlakyEmailProvider(EmailProvider):
    def __init__(self, fail_times: int) -> None:
        self.fail_times = fail_times
        self.calls = 0
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError(f"SMTP temporarily down (attempt {self.calls})")
        self.sent.append(message)


async def test_email_dispatch_success_and_content(tmp_path: Path):
    loader = SkillLoader(SKILLS_DIR)
    db = init_database(f"sqlite:///{tmp_path / 'email_ok.db'}", skill_loader=loader)
    repo = ComplaintRepository(db)
    provider = LocalMockEmailProvider()
    service = EmailService(provider=provider, repository=repo, retry_delay_seconds=0)

    skill = loader.get_skill("water_drainage/water_leakage")
    assert skill is not None

    complaint, _ = repo.create_complaint(
        session_id="s-email-1",
        citizen_name="Meera Nair",
        contact_number="+919876543210",
        department=skill.department_name,
        category=skill.category,
        complaint_data={
            "location": "Nehru Nagar 3rd Cross",
            "description": "Main pipeline leaking heavily since morning",
            "severity": "HIGH",
            "duration": "6 hours",
        },
        priority=PriorityLevel.HIGH,
    )

    result = await service.dispatch_complaint(complaint, skill)
    assert result.delivery_status == EmailDeliveryStatus.SENT
    assert len(provider.sent_messages) == 1
    sent = provider.sent_messages[0]
    assert sent.to == "water@civicpulse.test"
    assert complaint.complaint_id in sent.subject
    assert "Nehru Nagar 3rd Cross" in sent.body
    assert "Meera Nair" in sent.body

    updated = repo.get_complaint(complaint.complaint_id)
    assert updated is not None
    assert updated.status == ComplaintStatus.SUBMITTED.value
    assert len(updated.email_logs) == 1
    assert updated.email_logs[0].delivery_status == EmailDeliveryStatus.SENT.value


async def test_email_dispatch_retries_and_preserves_record_on_failure(tmp_path: Path):
    loader = SkillLoader(SKILLS_DIR)
    db = init_database(f"sqlite:///{tmp_path / 'email_fail.db'}", skill_loader=loader)
    repo = ComplaintRepository(db)
    skill = loader.get_skill("electricity/exposed_wires")
    assert skill is not None

    complaint, _ = repo.create_complaint(
        session_id="s-email-2",
        citizen_name="Arjun Singh",
        contact_number="9876543211",
        department=skill.department_name,
        category=skill.category,
        complaint_data={
            "location": "Market Square",
            "description": "Live wire hanging near bus stop",
            "severity": "CRITICAL",
            "duration": "2 hours",
        },
        priority=PriorityLevel.CRITICAL,
    )

    # Fails all 3 attempts -> complaint stays persisted with EMAIL_FAILED
    failing_provider = FlakyEmailProvider(fail_times=5)
    service = EmailService(
        provider=failing_provider,
        repository=repo,
        max_retries=3,
        retry_delay_seconds=0,
    )
    result = await service.dispatch_complaint(complaint, skill)
    assert result.delivery_status == EmailDeliveryStatus.FAILED
    assert result.retry_count == 3
    assert failing_provider.calls == 3

    saved = repo.get_complaint(complaint.complaint_id)
    assert saved is not None
    assert saved.status == ComplaintStatus.EMAIL_FAILED.value
    assert saved.email_logs[0].delivery_status == EmailDeliveryStatus.FAILED.value

    # Safe retry succeeds on 2nd attempt
    recovering_provider = FlakyEmailProvider(fail_times=1)
    retry_service = EmailService(
        provider=recovering_provider,
        repository=repo,
        max_retries=3,
        retry_delay_seconds=0,
    )
    retry_result = await retry_service.dispatch_complaint(saved, skill)
    assert retry_result.delivery_status == EmailDeliveryStatus.SENT
    assert retry_result.retry_count == 1
    refreshed = repo.get_complaint(complaint.complaint_id)
    assert refreshed is not None
    assert refreshed.status == ComplaintStatus.SUBMITTED.value
