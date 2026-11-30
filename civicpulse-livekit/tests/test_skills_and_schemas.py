from pathlib import Path

import pytest

from civicpulse.schemas.complaint import (
    ComplaintDraft,
    SeverityLevel,
    is_valid_phone,
    validate_complaint_against_skill,
)
from civicpulse.skills.loader import SkillLoader

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


def test_all_8_departments_and_23_skills_load_cleanly():
    loader = SkillLoader(SKILLS_DIR)
    assert loader.load_errors == []
    assert len(loader.list_skills()) == 23
    departments = loader.list_departments()
    assert len(departments) == 8
    assert set(departments.keys()) == {
        "roads_infrastructure",
        "water_drainage",
        "sanitation",
        "streetlights",
        "public_health",
        "transportation",
        "education",
        "electricity",
    }


def test_skill_loader_handles_malformed_and_missing_files_gracefully(tmp_path: Path):
    missing_loader = SkillLoader(tmp_path / "does-not-exist")
    assert missing_loader.list_skills() == []
    assert len(missing_loader.load_errors) == 1

    bad_dir = tmp_path / "bad_skills"
    bad_dir.mkdir()
    (bad_dir / "broken.yaml").write_text(":::not valid yaml::: [", encoding="utf-8")
    (bad_dir / "incomplete.yaml").write_text("skill_id: bad/test\n", encoding="utf-8")

    loader = SkillLoader(bad_dir)
    assert loader.list_skills() == []
    assert len(loader.load_errors) == 2


def test_skill_loader_email_overrides():
    loader = SkillLoader(SKILLS_DIR, email_overrides={"roads_infrastructure": "ops-roads@city.gov"})
    skill = loader.get_skill("roads_infrastructure/pothole")
    assert skill is not None
    assert skill.routing.default_email == "ops-roads@city.gov"


def test_deterministic_complaint_validation():
    loader = SkillLoader(SKILLS_DIR)
    skill = loader.get_skill("roads_infrastructure/pothole")
    assert skill is not None

    # Incomplete draft with placeholder phone
    draft = ComplaintDraft(
        department=skill.department_name,
        category=skill.category,
        citizen_name="Asha Verma",
        contact_number="1234567890",
        location="MG Road near Metro Gate 2",
        description="Huge pothole causing traffic jam",
        severity=SeverityLevel.HIGH,
    )
    res = validate_complaint_against_skill(draft, skill)
    assert not res.is_complete
    assert "duration" in res.missing_fields
    assert "contact_number" in res.missing_fields

    # Malformed phone number triggers a validation error
    draft.contact_number = "555-123"
    res_bad_phone = validate_complaint_against_skill(draft, skill)
    assert not res_bad_phone.is_valid
    assert "contact_number" in res_bad_phone.errors

    # Valid complete draft
    draft.contact_number = "+91 9876543210"
    draft.duration = "3 days"
    res2 = validate_complaint_against_skill(draft, skill)
    assert res2.is_valid
    assert res2.is_complete
    assert res2.missing_fields == []
    assert res2.errors == {}


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("9876543210", True),
        ("+91 9876543210", True),
        ("+91-9123456789", True),
        ("+14155552671", True),
        ("12345", False),
        ("1234567890", False),
        ("0000000000", False),
        ("not-a-phone", False),
    ],
)
def test_phone_validation(phone: str, expected: bool):
    assert is_valid_phone(phone) is expected
