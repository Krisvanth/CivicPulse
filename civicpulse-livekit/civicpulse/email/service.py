from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from civicpulse.db.models import Complaint
from civicpulse.db.repository import ComplaintRepository
from civicpulse.email.base import EmailMessage, EmailProvider
from civicpulse.logging_config import get_logger
from civicpulse.schemas.complaint import ComplaintStatus, EmailDeliveryStatus
from civicpulse.schemas.skill import ComplaintSkill

logger = get_logger("civicpulse.email.service")


@dataclass(frozen=True)
class EmailDispatchResult:
    complaint_id: str
    from_email: str
    recipient: str
    subject: str
    body: str
    delivery_status: EmailDeliveryStatus
    retry_count: int
    error_message: str | None = None


class EmailService:
    """Formats, dispatches, retries, and logs department complaint emails."""

    def __init__(
        self,
        *,
        provider: EmailProvider,
        repository: ComplaintRepository,
        from_email: str = "noreply@civicpulse.local",
        max_retries: int = 3,
        retry_delay_seconds: float = 0.25,
    ) -> None:
        self.provider = provider
        self.repository = repository
        self.from_email = from_email
        self.max_retries = max(1, max_retries)
        self.retry_delay_seconds = max(0.0, retry_delay_seconds)

    def resolve_recipient(self, complaint: Complaint, skill: ComplaintSkill | None) -> str:
        if skill is not None and skill.routing.default_email:
            return skill.routing.default_email
        db_email = self.repository.get_department_email(complaint.department)
        if db_email:
            return db_email
        return "grievances@civicpulse.test"

    def render_email(
        self,
        complaint: Complaint,
        skill: ComplaintSkill | None,
        recipient: str,
    ) -> EmailMessage:
        data = complaint.complaint_data or {}
        location = str(data.get("location", "Not specified"))
        description = str(data.get("description", "Not specified"))
        severity = str(data.get("severity", complaint.priority))
        duration = str(data.get("duration", "Not specified"))
        created_iso = (
            complaint.created_at.isoformat()
            if complaint.created_at
            else datetime.now(timezone.utc).isoformat()
        )

        if skill is not None:
            subject = skill.email_formatting.subject_template.format(
                priority=complaint.priority,
                complaint_id=complaint.complaint_id,
                location=location,
                department=complaint.department,
                category=complaint.category,
            )
            required_action = skill.email_formatting.required_action
            sla_hours = skill.routing.sla_hours
            jurisdiction = skill.routing.jurisdiction
            extra_keys = [
                k
                for k in skill.email_formatting.include_fields
                if k not in {"location", "description", "severity", "duration"} and k in data
            ]
        else:
            subject = f"[CivicPulse][{complaint.priority}] {complaint.category} - {complaint.complaint_id}"
            required_action = "Review the reported grievance and initiate departmental action."
            sla_hours = 48
            jurisdiction = "Municipal Corporation"
            extra_keys = []

        lines = [
            "CivicPulse Citizen Grievance Notification",
            "=" * 44,
            f"Complaint ID:           {complaint.complaint_id}",
            f"Registration Timestamp: {created_iso}",
            f"Department:             {complaint.department}",
            f"Jurisdiction:           {jurisdiction}",
            f"Category:               {complaint.category}",
            f"Priority:               {complaint.priority} (Target SLA: {sla_hours} hours)",
            "",
            "Citizen Information",
            "-" * 44,
            f"Name:                   {complaint.citizen_name}",
            f"Email:                  {self.from_email}",
            f"Contact Number:         {complaint.contact_number}",
            "",
            "Complaint Details",
            "-" * 44,
            f"Location:               {location}",
            f"Severity:               {severity}",
            f"Issue Duration:         {duration}",
            f"Description:            {description}",
        ]
        for key in extra_keys:
            label = key.replace("_", " ").title()
            lines.append(f"{label + ':':<24}{data[key]}")

        lines.extend(
            [
                "",
                "Required Action",
                "-" * 44,
                required_action,
                "",
                "Please acknowledge and update status via the CivicPulse Admin Dashboard.",
            ]
        )

        return EmailMessage(
            to=recipient,
            subject=subject,
            body="\n".join(lines),
            from_email=self.from_email,
        )

    async def dispatch_complaint(
        self,
        complaint: Complaint,
        skill: ComplaintSkill | None = None,
    ) -> EmailDispatchResult:
        recipient = self.resolve_recipient(complaint, skill)
        message = self.render_email(complaint, skill, recipient)

        log = self.repository.create_email_log(
            complaint_id=complaint.complaint_id,
            recipient=recipient,
            subject=message.subject,
            delivery_status=EmailDeliveryStatus.PENDING,
            retry_count=0,
        )

        last_error: str | None = None
        attempts = 0
        for attempt in range(1, self.max_retries + 1):
            attempts = attempt
            try:
                await self.provider.send(message)
                sent_at = datetime.now(timezone.utc)
                self.repository.update_email_log(
                    log_id=log.id,
                    delivery_status=EmailDeliveryStatus.SENT,
                    retry_count=attempt - 1,
                    error_message=None,
                    sent_at=sent_at,
                )
                self.repository.transition_status(
                    complaint_id=complaint.complaint_id,
                    new_status=ComplaintStatus.SUBMITTED,
                    remarks=f"Dispatched complaint email to {recipient}.",
                    updated_by="email-service",
                )
                return EmailDispatchResult(
                    complaint_id=complaint.complaint_id,
                    from_email=message.from_email,
                    recipient=recipient,
                    subject=message.subject,
                    body=message.body,
                    delivery_status=EmailDeliveryStatus.SENT,
                    retry_count=attempt - 1,
                )
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Email delivery attempt failed",
                    extra={
                        "structured": {
                            "complaint_id": complaint.complaint_id,
                            "attempt": attempt,
                            "max_retries": self.max_retries,
                            "error": last_error,
                        }
                    },
                )
                if attempt < self.max_retries and self.retry_delay_seconds > 0:
                    await asyncio.sleep(self.retry_delay_seconds * attempt)

        self.repository.update_email_log(
            log_id=log.id,
            delivery_status=EmailDeliveryStatus.FAILED,
            retry_count=attempts,
            error_message=last_error,
            sent_at=None,
        )
        self.repository.transition_status(
            complaint_id=complaint.complaint_id,
            new_status=ComplaintStatus.EMAIL_FAILED,
            remarks=f"Email dispatch failed after {attempts} attempt(s): {last_error}",
            updated_by="email-service",
        )
        return EmailDispatchResult(
            complaint_id=complaint.complaint_id,
            from_email=message.from_email,
            recipient=recipient,
            subject=message.subject,
            body=message.body,
            delivery_status=EmailDeliveryStatus.FAILED,
            retry_count=attempts,
            error_message=last_error,
        )
