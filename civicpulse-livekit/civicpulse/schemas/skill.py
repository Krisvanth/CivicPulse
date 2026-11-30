from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class FieldValidationRule(BaseModel):
    field_type: Literal["string", "phone", "enum", "duration"] = "string"
    min_length: int | None = Field(default=None, ge=1)
    max_length: int | None = Field(default=None, ge=1)
    pattern: str | None = None
    allowed_values: list[str] | None = None
    description: str = ""


class PriorityRule(BaseModel):
    level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    conditions: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class RoutingInfo(BaseModel):
    department_key: str = Field(..., min_length=2)
    department_name: str = Field(..., min_length=2)
    default_email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    jurisdiction: str = "Municipal Corporation"
    sla_hours: int = Field(default=48, ge=1)


class EmailFormatting(BaseModel):
    subject_template: str = Field(..., min_length=5)
    required_action: str = Field(..., min_length=5)
    include_fields: list[str] = Field(default_factory=list)


class ComplaintSkill(BaseModel):
    skill_id: str = Field(..., min_length=3)
    department_key: str = Field(..., min_length=2)
    department_name: str = Field(..., min_length=2)
    category: str = Field(..., min_length=2)
    description: str = Field(..., min_length=10)
    keywords: list[str] = Field(default_factory=list)
    required_fields: list[str] = Field(..., min_length=1)
    optional_fields: list[str] = Field(default_factory=list)
    field_validation_rules: dict[str, FieldValidationRule] = Field(default_factory=dict)
    follow_up_instructions: list[str] = Field(default_factory=list)
    priority_rules: list[PriorityRule] = Field(default_factory=list)
    routing: RoutingInfo
    email_formatting: EmailFormatting

    @field_validator("required_fields")
    @classmethod
    def check_required_fields_unique(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        deduped: list[str] = []
        for item in value:
            norm = item.strip()
            if norm and norm not in seen:
                seen.add(norm)
                deduped.append(norm)
        if not deduped:
            raise ValueError("required_fields must contain at least one field")
        return deduped

    def all_fields(self) -> list[str]:
        return list(dict.fromkeys([*self.required_fields, *self.optional_fields]))
