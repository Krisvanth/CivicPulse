from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from civicpulse.schemas.skill import ComplaintSkill

PHONE_REGEX = re.compile(r"^(?:\+91[\s-]?)?[6-9]\d{9}$|^\+[1-9]\d{7,14}$")
PLACEHOLDER_VALUES = {
    "unknown",
    "n/a",
    "na",
    "none",
    "null",
    "tbd",
    "not provided",
    "unspecified",
    "placeholder",
    "xxx",
    "0000000000",
    "1234567890",
}


class ComplaintStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    PENDING_EMAIL = "PENDING_EMAIL"
    EMAIL_FAILED = "EMAIL_FAILED"
    SUBMITTED = "SUBMITTED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"


class SeverityLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class PriorityLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class EmailDeliveryStatus(str, Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


ALLOWED_STATUS_TRANSITIONS: dict[ComplaintStatus, set[ComplaintStatus]] = {
    ComplaintStatus.DRAFT: {ComplaintStatus.PENDING_CONFIRMATION},
    ComplaintStatus.PENDING_CONFIRMATION: {
        ComplaintStatus.PENDING_EMAIL,
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.EMAIL_FAILED,
        ComplaintStatus.DRAFT,
    },
    ComplaintStatus.PENDING_EMAIL: {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.EMAIL_FAILED,
    },
    ComplaintStatus.EMAIL_FAILED: {
        ComplaintStatus.PENDING_EMAIL,
        ComplaintStatus.SUBMITTED,
    },
    ComplaintStatus.SUBMITTED: {
        ComplaintStatus.ACKNOWLEDGED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
    },
    ComplaintStatus.ACKNOWLEDGED: {
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
    },
    ComplaintStatus.IN_PROGRESS: {
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
    },
    ComplaintStatus.RESOLVED: {
        ComplaintStatus.CLOSED,
        ComplaintStatus.REOPENED,
    },
    ComplaintStatus.CLOSED: {
        ComplaintStatus.REOPENED,
    },
    ComplaintStatus.REOPENED: {
        ComplaintStatus.ACKNOWLEDGED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
    },
}


def normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[\s()-]+", "", raw.strip())
    return cleaned


def is_valid_phone(raw: str) -> bool:
    cleaned = normalize_phone(raw)
    if cleaned in {"0000000000", "1234567890", "+911234567890"}:
        return False
    return bool(PHONE_REGEX.match(cleaned))


def is_placeholder_value(value: Any) -> bool:
    if value is None:
        return True
    text = str(value).strip().lower()
    return not text or text in PLACEHOLDER_VALUES


class ComplaintDraft(BaseModel):
    model_config = ConfigDict(extra="allow")

    department_key: str | None = None
    department: str | None = None
    category: str | None = None
    skill_id: str | None = None
    citizen_name: str | None = None
    contact_number: str | None = None
    location: str | None = None
    description: str | None = None
    severity: SeverityLevel | None = None
    duration: str | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)

    @field_validator("severity", mode="before")
    @classmethod
    def normalize_severity(cls, value: Any) -> Any:
        if value is None or value == "":
            return None
        if isinstance(value, SeverityLevel):
            return value
        text = str(value).strip().upper()
        mapping = {
            "MINOR": "LOW",
            "LOW": "LOW",
            "MODERATE": "MEDIUM",
            "MEDIUM": "MEDIUM",
            "MAJOR": "HIGH",
            "HIGH": "HIGH",
            "SEVERE": "HIGH",
            "URGENT": "CRITICAL",
            "EMERGENCY": "CRITICAL",
            "CRITICAL": "CRITICAL",
        }
        return mapping.get(text, text)

    def get_field(self, field_name: str) -> Any:
        if field_name in type(self).model_fields and field_name != "extra_fields":
            val = getattr(self, field_name)
            if isinstance(val, Enum):
                return val.value
            return val
        return self.extra_fields.get(field_name)

    def set_field(self, field_name: str, value: Any) -> None:
        if value is None:
            return
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return
        if field_name == "severity":
            self.severity = SeverityLevel(self.normalize_severity(value))
        elif field_name in type(self).model_fields and field_name != "extra_fields":
            setattr(self, field_name, value)
        else:
            self.extra_fields[field_name] = value

    def to_flat_dict(self) -> dict[str, Any]:
        data = {
            "department_key": self.department_key,
            "department": self.department,
            "category": self.category,
            "skill_id": self.skill_id,
            "citizen_name": self.citizen_name,
            "contact_number": self.contact_number,
            "location": self.location,
            "description": self.description,
            "severity": self.severity.value if self.severity else None,
            "duration": self.duration,
        }
        data.update(self.extra_fields)
        return {k: v for k, v in data.items() if v is not None}


class ValidationResult(BaseModel):
    is_valid: bool
    is_complete: bool
    missing_fields: list[str] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)


def validate_complaint_against_skill(
    draft: ComplaintDraft,
    skill: ComplaintSkill | None,
) -> ValidationResult:
    """Deterministically validate complaint state against the loaded skill."""
    errors: dict[str, str] = {}
    missing_fields: list[str] = []

    if skill is None:
        return ValidationResult(
            is_valid=False,
            is_complete=False,
            missing_fields=["department", "category"],
            errors={"skill": "No complaint skill loaded yet."},
        )

    # Verify category & department match the loaded skill
    if draft.category and draft.category.strip().lower() != skill.category.strip().lower():
        errors["category"] = f"Category '{draft.category}' does not match loaded skill '{skill.category}'."
    if draft.department and draft.department.strip().lower() != skill.department_name.strip().lower():
        errors["department"] = (
            f"Department '{draft.department}' does not match loaded skill '{skill.department_name}'."
        )
    if not skill.routing.default_email:
        errors["routing"] = "Department routing email is not configured."

    # Check all required fields
    for field_name in skill.required_fields:
        value = draft.get_field(field_name)
        if is_placeholder_value(value):
            missing_fields.append(field_name)
            continue

        rule = skill.field_validation_rules.get(field_name)
        text = str(value).strip()

        if field_name == "contact_number" or (rule and rule.field_type == "phone"):
            if not is_valid_phone(text):
                errors[field_name] = (
                    "Contact number must be a valid 10-digit Indian mobile number (with optional +91) or E.164 number."
                )
        elif field_name == "severity":
            if text.upper() not in {s.value for s in SeverityLevel}:
                errors[field_name] = "Severity must be one of LOW, MEDIUM, HIGH, or CRITICAL."
        elif rule:
            if rule.min_length is not None and len(text) < rule.min_length:
                errors[field_name] = f"{field_name} must be at least {rule.min_length} characters."
            if rule.max_length is not None and len(text) > rule.max_length:
                errors[field_name] = f"{field_name} must be at most {rule.max_length} characters."
            if rule.pattern and not re.match(rule.pattern, text):
                errors[field_name] = f"{field_name} has an invalid format."
            if rule.allowed_values and text.upper() not in {v.upper() for v in rule.allowed_values}:
                errors[field_name] = f"{field_name} must be one of: {', '.join(rule.allowed_values)}."

    # Also validate populated optional fields that have rules
    for field_name in skill.optional_fields:
        value = draft.get_field(field_name)
        if value is None or str(value).strip() == "":
            continue
        if field_name == "contact_number" and not is_valid_phone(str(value)):
            errors[field_name] = (
                "Contact number must be a valid 10-digit Indian mobile number (with optional +91) or E.164 number."
            )

    is_complete = len(missing_fields) == 0 and len(errors) == 0
    is_valid = len(errors) == 0
    return ValidationResult(
        is_valid=is_valid,
        is_complete=is_complete,
        missing_fields=missing_fields,
        errors=errors,
    )


# --- API Request / Response Schemas ---


class EmailPreview(BaseModel):
    complaint_id: str
    from_email: str
    to: str
    subject: str
    body: str
    delivery_status: EmailDeliveryStatus


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    user_message: str = Field(..., min_length=1, max_length=4000)
    language: str = Field(default="en", pattern=r"^(en|hi)$")


class ChatResponse(BaseModel):
    session_id: str
    assistant_response: str
    stage: str
    status: ComplaintStatus
    department: str | None = None
    category: str | None = None
    skill_id: str | None = None
    complaint_data: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    validation_errors: dict[str, str] = Field(default_factory=dict)
    is_complete: bool = False
    awaiting_confirmation: bool = False
    complaint_id: str | None = None
    email_preview: EmailPreview | None = None


class ConfirmRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    confirmed: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)


class ConfirmResponse(BaseModel):
    complaint_id: str
    status: ComplaintStatus
    department: str
    category: str
    priority: PriorityLevel
    email_delivery_status: EmailDeliveryStatus
    message: str
    email_preview: EmailPreview | None = None


class StatusUpdateRequest(BaseModel):
    status: ComplaintStatus
    remarks: str = Field(default="", max_length=1000)
    updated_by: str = Field(default="admin", min_length=1, max_length=128)


class ReopenRequest(BaseModel):
    remarks: str = Field(..., min_length=3, max_length=1000)
    updated_by: str = Field(default="admin", min_length=1, max_length=128)


class ComplaintHistoryOut(BaseModel):
    id: int
    complaint_id: str
    previous_status: str | None
    new_status: str
    remarks: str | None
    updated_by: str
    timestamp: datetime


class EmailLogOut(BaseModel):
    id: int
    complaint_id: str
    recipient: str
    subject: str
    delivery_status: str
    error_message: str | None
    retry_count: int
    sent_at: datetime | None


class ComplaintOut(BaseModel):
    id: int
    complaint_id: str
    session_id: str
    citizen_name: str
    contact_number: str
    department: str
    category: str
    complaint_data: dict[str, Any]
    priority: str
    status: str
    created_at: datetime
    updated_at: datetime
    history: list[ComplaintHistoryOut] = Field(default_factory=list)
    email_logs: list[EmailLogOut] = Field(default_factory=list)


class DepartmentSummary(BaseModel):
    department_key: str
    department_name: str
    department_email: str
    jurisdiction: str
    active: bool
    categories: list[dict[str, str]]


class DashboardSummary(BaseModel):
    total_complaints: int
    pending_complaints: int
    in_progress_complaints: int
    resolved_complaints: int
    by_department: dict[str, int]
    by_priority: dict[str, int]
    by_status: dict[str, int]
