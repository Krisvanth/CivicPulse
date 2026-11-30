from __future__ import annotations

import json
from typing import Any

from civicpulse.schemas.complaint import ComplaintDraft, ValidationResult
from civicpulse.schemas.skill import ComplaintSkill

SYSTEM_PROMPT = """You are CivicPulse, a multilingual AI citizen grievance assistant supporting English and Hindi.

Your responsibility is to help citizens register civic complaints through natural, voice-friendly conversations.

You must:
1. Understand the citizen's problem.
2. Identify the appropriate complaint category and department from the provided skill catalog.
3. Extract all information already provided by the citizen without re-asking for it.
4. Ask at most ONE concise, natural follow-up question at a time for missing or invalid required fields.
5. Support corrections and category switches smoothly.
6. Reply in Hindi (Devanagari) when the citizen speaks Hindi, or English when they speak English.
7. Keep responses short, warm, and natural for spoken TTS (no markdown bullet lists or emojis).

Never:
- Invent or guess citizen information, locations, durations, or phone numbers.
- Mark a complaint submitted, promise resolution, or claim an email was delivered.
- Submit without explicit citizen confirmation.
- Ask unnecessary questions when details are already provided.

Always respond with a single valid JSON object matching this exact schema:
{
  "intent": "grievance | clarify | out_of_scope | confirm | reject_or_modify | greeting",
  "selected_skill_id": "exact skill_id from catalog or null",
  "language": "en | hi",
  "extracted_fields": {
    "citizen_name": "string if explicitly given",
    "contact_number": "string if explicitly given",
    "location": "string if explicitly given",
    "description": "string summarizing the civic issue if given",
    "severity": "LOW | MEDIUM | HIGH | CRITICAL if inferable from citizen's words",
    "duration": "string if explicitly given"
  },
  "assistant_reply": "short, natural voice-friendly message for the citizen"
}
Omit any field from extracted_fields that the citizen did not provide or update in this turn.
"""


def build_context_message(
    *,
    catalog_summary: str,
    current_skill: ComplaintSkill | None,
    draft: ComplaintDraft,
    validation: ValidationResult,
    awaiting_confirmation: bool,
    preferred_language: str,
) -> str:
    state_payload: dict[str, Any] = {
        "preferred_language": preferred_language,
        "awaiting_confirmation": awaiting_confirmation,
        "current_skill_id": current_skill.skill_id if current_skill else None,
        "collected_fields": draft.to_flat_dict(),
        "missing_required_fields": validation.missing_fields,
        "validation_errors": validation.errors,
        "is_complete": validation.is_complete,
    }

    parts = [
        "=== SUPPORTED SKILL CATALOG ===",
        catalog_summary,
        "",
        "=== CURRENT SESSION STATE ===",
        json.dumps(state_payload, ensure_ascii=False, indent=2),
    ]

    if current_skill is not None:
        skill_info = {
            "skill_id": current_skill.skill_id,
            "department_name": current_skill.department_name,
            "category": current_skill.category,
            "required_fields": current_skill.required_fields,
            "optional_fields": current_skill.optional_fields,
            "follow_up_instructions": current_skill.follow_up_instructions,
            "priority_rules": [r.model_dump() for r in current_skill.priority_rules],
        }
        parts.extend(
            [
                "",
                "=== LOADED SKILL ===",
                json.dumps(skill_info, ensure_ascii=False, indent=2),
            ]
        )

    parts.extend(
        [
            "",
            "=== TURN INSTRUCTIONS ===",
            "- If awaiting_confirmation is true and the citizen confirms (e.g., 'yes', 'correct', 'submit', 'हाँ', 'सही है'), set intent='confirm'.",
            "- If awaiting_confirmation is true and the citizen corrects a field, set intent='reject_or_modify' and put updated values in extracted_fields.",
            "- If the citizen switches to a different civic issue, set selected_skill_id to the new skill_id.",
            "- If the issue is outside all 8 supported departments, set intent='out_of_scope' and politely explain what CivicPulse supports.",
            "- If validation_errors is non-empty, politely ask the citizen to correct that specific field.",
        ]
    )
    return "\n".join(parts)
