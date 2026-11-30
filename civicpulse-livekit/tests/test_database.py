from pathlib import Path

import pytest

from civicpulse.db.database import init_database
from civicpulse.db.repository import (
    ComplaintRepository,
    InvalidStatusTransitionError,
)
from civicpulse.schemas.complaint import ComplaintStatus, PriorityLevel
from civicpulse.skills.loader import SkillLoader

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


def test_sqlite_persistence_idempotency_and_lifecycle(tmp_path: Path):
    loader = SkillLoader(SKILLS_DIR)
    db = init_database(f"sqlite:///{tmp_path / 'test_civicpulse.db'}", skill_loader=loader)
    repo = ComplaintRepository(db)

    departments = repo.list_departments()
    assert len(departments) == 8

    # Create with idempotency key
    c1, created1 = repo.create_complaint(
        session_id="sess-1",
        citizen_name="Rohan Mehta",
        contact_number="+919876543210",
        department="Roads & Infrastructure",
        category="Potholes",
        complaint_data={"location": "Station Road", "description": "Deep pothole", "severity": "HIGH", "duration": "3 days"},
        priority=PriorityLevel.HIGH,
        idempotency_key="idem-sess-1",
    )
    assert created1 is True
    assert c1.status == ComplaintStatus.PENDING_EMAIL.value
    assert len(c1.history) == 1

    # Duplicate submission with same idempotency key must not create a second row
    c2, created2 = repo.create_complaint(
        session_id="sess-1",
        citizen_name="Rohan Mehta",
        contact_number="+919876543210",
        department="Roads & Infrastructure",
        category="Potholes",
        complaint_data={"location": "Station Road", "description": "Deep pothole", "severity": "HIGH", "duration": "3 days"},
        priority=PriorityLevel.HIGH,
        idempotency_key="idem-sess-1",
    )
    assert created2 is False
    assert c2.complaint_id == c1.complaint_id

    # Cannot jump directly from PENDING_EMAIL to RESOLVED
    with pytest.raises(InvalidStatusTransitionError):
        repo.transition_status(
            complaint_id=c1.complaint_id,
            new_status=ComplaintStatus.RESOLVED,
            remarks="invalid jump",
            updated_by="system",
        )

    # Valid lifecycle: PENDING_EMAIL -> SUBMITTED -> IN_PROGRESS -> RESOLVED -> REOPENED
    repo.transition_status(complaint_id=c1.complaint_id, new_status=ComplaintStatus.SUBMITTED, remarks="Email sent", updated_by="email-service")
    repo.transition_status(complaint_id=c1.complaint_id, new_status=ComplaintStatus.IN_PROGRESS, remarks="Crew dispatched", updated_by="admin")
    repo.transition_status(complaint_id=c1.complaint_id, new_status=ComplaintStatus.RESOLVED, remarks="Patched", updated_by="admin")
    reopened = repo.reopen_complaint(complaint_id=c1.complaint_id, remarks="Pothole reopened after rain", updated_by="admin")

    assert reopened.status == ComplaintStatus.REOPENED.value
    assert len(reopened.history) == 5

    summary = repo.get_dashboard_summary()
    assert summary.total_complaints == 1
    assert summary.pending_complaints == 1
    assert summary.by_department["Roads & Infrastructure"] == 1
    assert summary.by_priority["HIGH"] == 1
