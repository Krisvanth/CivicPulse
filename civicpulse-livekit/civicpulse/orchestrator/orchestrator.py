from __future__ import annotations

from typing import Any

from civicpulse.db.repository import ComplaintRepository
from civicpulse.email.service import EmailService
from civicpulse.llm.client import LLMClient
from civicpulse.logging_config import get_logger
from civicpulse.orchestrator.prompts import SYSTEM_PROMPT, build_context_message
from civicpulse.orchestrator.session import InMemorySessionStore, SessionState
from civicpulse.schemas.complaint import (
    ChatResponse,
    ComplaintDraft,
    ComplaintStatus,
    ConfirmResponse,
    EmailDeliveryStatus,
    EmailPreview,
    PriorityLevel,
    SeverityLevel,
    is_placeholder_value,
    normalize_phone,
    validate_complaint_against_skill,
)
from civicpulse.schemas.skill import ComplaintSkill
from civicpulse.skills.loader import SkillLoader

logger = get_logger("civicpulse.orchestrator")

PRIORITY_ORDER = {
    PriorityLevel.LOW: 1,
    PriorityLevel.MEDIUM: 2,
    PriorityLevel.HIGH: 3,
    PriorityLevel.CRITICAL: 4,
}


def compute_priority(draft: ComplaintDraft, skill: ComplaintSkill) -> PriorityLevel:
    """Deterministically compute complaint priority from skill rules + severity."""
    base = PriorityLevel(draft.severity.value) if draft.severity else PriorityLevel.MEDIUM
    text = f"{draft.description or ''} {draft.location or ''} {draft.duration or ''}".lower()

    best = base
    for rule in skill.priority_rules:
        rule_level = PriorityLevel(rule.level)
        if any(kw.lower() in text for kw in rule.keywords):
            if PRIORITY_ORDER[rule_level] > PRIORITY_ORDER[best]:
                best = rule_level
    return best


def build_confirmation_summary(
    draft: ComplaintDraft,
    skill: ComplaintSkill,
    priority: PriorityLevel,
    language: str,
) -> str:
    if language == "hi":
        return (
            f"कृपया अपनी शिकायत का विवरण जांच लें। "
            f"विभाग: {skill.department_name}, श्रेणी: {skill.category}। "
            f"नाम: {draft.citizen_name}, संपर्क नंबर: {draft.contact_number}। "
            f"स्थान: {draft.location}। "
            f"विवरण: {draft.description}। "
            f"गंभीरता: {draft.severity.value if draft.severity else priority.value}, अवधि: {draft.duration}। "
            f"क्या यह जानकारी सही है और क्या मैं यह शिकायत दर्ज कर दूँ?"
        )
    return (
        f"Please confirm your complaint details. "
        f"Department: {skill.department_name}, Category: {skill.category}. "
        f"Citizen: {draft.citizen_name}, Contact: {draft.contact_number}. "
        f"Location: {draft.location}. "
        f"Issue: {draft.description}. "
        f"Severity: {draft.severity.value if draft.severity else priority.value}, Duration: {draft.duration}. "
        f"Are these details correct so I can register and send your complaint?"
    )


class ComplaintOrchestrator:
    """Central agentic orchestrator for CivicPulse multi-turn grievance intake."""

    def __init__(
        self,
        *,
        skill_loader: SkillLoader,
        llm_client: LLMClient,
        repository: ComplaintRepository,
        email_service: EmailService,
        session_store: InMemorySessionStore | None = None,
    ) -> None:
        self.skill_loader = skill_loader
        self.llm_client = llm_client
        self.repository = repository
        self.email_service = email_service
        self.session_store = session_store or InMemorySessionStore()

    async def handle_message(
        self,
        *,
        session_id: str,
        user_message: str,
        language: str = "en",
    ) -> ChatResponse:
        lock = self.session_store.get_lock(session_id)
        async with lock:
            state = self.session_store.get_or_create(session_id, language=language)
            if state.submitted_complaint_id is not None:
                # Start a fresh complaint draft if citizen continues after a completed submission
                state.reset_for_new_complaint()

            if language in {"en", "hi"}:
                state.language = language

            state.messages.append({"role": "user", "content": user_message.strip()})
            current_skill = self.skill_loader.get_skill(state.skill_id) if state.skill_id else None
            pre_validation = validate_complaint_against_skill(state.draft, current_skill)

            context_msg = build_context_message(
                catalog_summary=self.skill_loader.catalog_summary(),
                current_skill=current_skill,
                draft=state.draft,
                validation=pre_validation,
                awaiting_confirmation=state.awaiting_confirmation,
                preferred_language=state.language,
            )

            llm_messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "system", "content": context_msg},
                *state.messages[-16:],
            ]

            llm_output = await self.llm_client.complete_json(llm_messages)
            intent = str(llm_output.get("intent") or "grievance").strip().lower()
            detected_lang = str(llm_output.get("language") or state.language).strip().lower()
            if detected_lang in {"en", "hi"}:
                state.language = detected_lang

            # Dynamic skill loading (including category switch)
            selected_skill_id = llm_output.get("selected_skill_id")
            if isinstance(selected_skill_id, str) and selected_skill_id.strip():
                candidate = self.skill_loader.get_skill(selected_skill_id.strip())
                if candidate is not None and candidate.skill_id != state.skill_id:
                    logger.info(
                        "Loaded complaint skill",
                        extra={
                            "structured": {
                                "session_id": session_id,
                                "previous_skill": state.skill_id,
                                "new_skill": candidate.skill_id,
                            }
                        },
                    )
                    state.skill_id = candidate.skill_id
                    state.draft.skill_id = candidate.skill_id
                    state.draft.department_key = candidate.department_key
                    state.draft.department = candidate.department_name
                    state.draft.category = candidate.category
                    state.awaiting_confirmation = False
                    current_skill = candidate

            # Fallback keyword detection only if LLM left skill_id empty on a grievance turn
            if current_skill is None and intent == "grievance":
                matched = self.skill_loader.match_by_keywords(user_message)
                if matched is not None:
                    state.skill_id = matched.skill_id
                    state.draft.skill_id = matched.skill_id
                    state.draft.department_key = matched.department_key
                    state.draft.department = matched.department_name
                    state.draft.category = matched.category
                    current_skill = matched

            # Merge extracted fields (ignoring placeholder/empty values)
            extracted = llm_output.get("extracted_fields")
            if isinstance(extracted, dict):
                self._apply_extracted_fields(state.draft, extracted)

            # Deterministic Pydantic validation
            validation = validate_complaint_against_skill(state.draft, current_skill)

            # Handle confirmation flow
            if state.awaiting_confirmation and intent == "confirm" and validation.is_complete:
                confirm_res = await self._submit_locked(state, idempotency_key=state.idempotency_key)
                if state.language == "hi":
                    reply = (
                        f"धन्यवाद। आपकी शिकायत दर्ज कर ली गई है। "
                        f"शिकायत संख्या {confirm_res.complaint_id} है। "
                        f"स्थिति: {confirm_res.status.value}।"
                    )
                else:
                    reply = (
                        f"Thank you. Your complaint has been registered with ID {confirm_res.complaint_id}. "
                        f"{confirm_res.message}"
                    )
                state.messages.append({"role": "assistant", "content": reply})
                return ChatResponse(
                    session_id=session_id,
                    assistant_response=reply,
                    stage="submitted",
                    status=confirm_res.status,
                    department=confirm_res.department,
                    category=confirm_res.category,
                    skill_id=state.skill_id,
                    complaint_data=state.draft.to_flat_dict(),
                    missing_fields=[],
                    validation_errors={},
                    is_complete=True,
                    awaiting_confirmation=False,
                    complaint_id=confirm_res.complaint_id,
                    email_preview=confirm_res.email_preview,
                )

            # Out-of-scope handling
            if intent == "out_of_scope" and current_skill is None:
                reply = str(llm_output.get("assistant_reply") or "").strip() or (
                    "I can currently help with civic complaints across Roads & Infrastructure, "
                    "Water Supply & Drainage, Sanitation, Streetlights, Public Health, "
                    "Transportation, Education, and Electricity & Utilities. "
                    "Please let me know if you have an issue in one of these areas."
                )
                state.messages.append({"role": "assistant", "content": reply})
                return self._build_chat_response(state, reply, validation, stage="out_of_scope")

            # Complete -> move to confirmation & read back summary
            if validation.is_complete and current_skill is not None:
                priority = compute_priority(state.draft, current_skill)
                state.status = ComplaintStatus.PENDING_CONFIRMATION
                state.awaiting_confirmation = True
                reply = build_confirmation_summary(state.draft, current_skill, priority, state.language)
                state.messages.append({"role": "assistant", "content": reply})
                return self._build_chat_response(state, reply, validation, stage="confirmation")

            # Incomplete or validation errors -> continue conversational collection
            state.status = ComplaintStatus.DRAFT
            state.awaiting_confirmation = False
            reply = str(llm_output.get("assistant_reply") or "").strip()
            if not reply:
                reply = self._fallback_followup(validation, state.language)
            state.messages.append({"role": "assistant", "content": reply})
            stage = "intake" if current_skill is not None else "planner"
            return self._build_chat_response(state, reply, validation, stage=stage)

    async def confirm_and_submit(
        self,
        *,
        session_id: str,
        confirmed: bool = True,
        idempotency_key: str | None = None,
    ) -> ConfirmResponse:
        lock = self.session_store.get_lock(session_id)
        async with lock:
            state = self.session_store.get(session_id)
            if state is None:
                raise LookupError(f"No active complaint session found for '{session_id}'.")
            if not confirmed:
                state.awaiting_confirmation = False
                state.status = ComplaintStatus.DRAFT
                raise ValueError("Complaint submission requires explicit citizen confirmation.")
            return await self._submit_locked(
                state,
                idempotency_key=idempotency_key or state.idempotency_key,
            )

    async def _submit_locked(
        self,
        state: SessionState,
        *,
        idempotency_key: str,
    ) -> ConfirmResponse:
        skill = self.skill_loader.get_skill(state.skill_id) if state.skill_id else None
        validation = validate_complaint_against_skill(state.draft, skill)
        if not validation.is_complete or skill is None:
            details = ", ".join(validation.missing_fields) or "; ".join(validation.errors.values())
            raise ValueError(f"Complaint is incomplete or invalid: {details}")

        priority = compute_priority(state.draft, skill)
        contact = normalize_phone(str(state.draft.contact_number))
        complaint_data = state.draft.to_flat_dict()

        complaint, created = self.repository.create_complaint(
            session_id=state.session_id,
            citizen_name=str(state.draft.citizen_name),
            contact_number=contact,
            department=skill.department_name,
            category=skill.category,
            complaint_data=complaint_data,
            priority=priority,
            idempotency_key=idempotency_key,
            initial_status=ComplaintStatus.PENDING_EMAIL,
        )

        if created or complaint.status in {
            ComplaintStatus.PENDING_EMAIL.value,
            ComplaintStatus.EMAIL_FAILED.value,
        }:
            dispatch = await self.email_service.dispatch_complaint(complaint, skill)
            delivery_status = dispatch.delivery_status
            email_preview = EmailPreview(
                complaint_id=complaint.complaint_id,
                from_email=dispatch.from_email,
                to=dispatch.recipient,
                subject=dispatch.subject,
                body=dispatch.body,
                delivery_status=dispatch.delivery_status,
            )
        else:
            last_log = complaint.email_logs[-1] if complaint.email_logs else None
            delivery_status = (
                EmailDeliveryStatus(last_log.delivery_status)
                if last_log
                else EmailDeliveryStatus.PENDING
            )
            recipient = self.email_service.resolve_recipient(complaint, skill)
            rendered = self.email_service.render_email(complaint, skill, recipient)
            email_preview = EmailPreview(
                complaint_id=complaint.complaint_id,
                from_email=rendered.from_email,
                to=rendered.to,
                subject=rendered.subject,
                body=rendered.body,
                delivery_status=delivery_status,
            )

        refreshed = self.repository.get_complaint(complaint.complaint_id) or complaint
        final_status = ComplaintStatus(refreshed.status)
        state.status = final_status
        state.awaiting_confirmation = False
        state.submitted_complaint_id = refreshed.complaint_id

        if delivery_status == EmailDeliveryStatus.SENT:
            msg = (
                f"It has been forwarded to the {skill.department_name} department "
                f"({email_preview.to}) with {priority.value} priority. "
                f"I have displayed the sent email template on your screen."
            )
        else:
            msg = (
                "Your complaint has been saved securely, but email delivery to the department "
                "is pending retry."
            )

        return ConfirmResponse(
            complaint_id=refreshed.complaint_id,
            status=final_status,
            department=refreshed.department,
            category=refreshed.category,
            priority=PriorityLevel(refreshed.priority),
            email_delivery_status=delivery_status,
            message=msg,
            email_preview=email_preview,
        )

    @staticmethod
    def _apply_extracted_fields(draft: ComplaintDraft, extracted: dict[str, Any]) -> None:
        for key, value in extracted.items():
            if key in {"department", "department_key", "category", "skill_id"}:
                continue
            if value is None or is_placeholder_value(value):
                continue
            try:
                if key == "severity":
                    norm = ComplaintDraft.normalize_severity(value)
                    if norm in {s.value for s in SeverityLevel}:
                        draft.severity = SeverityLevel(norm)
                else:
                    draft.set_field(key, value)
            except ValueError:
                continue

    @staticmethod
    def _fallback_followup(validation: Any, language: str) -> str:
        if validation.errors:
            first_error = next(iter(validation.errors.values()))
            return first_error
        if validation.missing_fields:
            field_label = validation.missing_fields[0].replace("_", " ")
            if language == "hi":
                return f"कृपया {field_label} की जानकारी साझा करें।"
            return f"Could you please share the {field_label}?"
        return "Could you please share a few more details about the civic issue?"

    @staticmethod
    def _build_chat_response(
        state: SessionState,
        reply: str,
        validation: Any,
        *,
        stage: str,
    ) -> ChatResponse:
        return ChatResponse(
            session_id=state.session_id,
            assistant_response=reply,
            stage=stage,
            status=state.status,
            department=state.draft.department,
            category=state.draft.category,
            skill_id=state.skill_id,
            complaint_data=state.draft.to_flat_dict(),
            missing_fields=validation.missing_fields,
            validation_errors=validation.errors,
            is_complete=validation.is_complete,
            awaiting_confirmation=state.awaiting_confirmation,
            complaint_id=state.submitted_complaint_id,
        )
