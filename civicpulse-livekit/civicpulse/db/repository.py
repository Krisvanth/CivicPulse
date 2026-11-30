from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from civicpulse.db.database import Database
from civicpulse.db.models import (
    Complaint,
    ComplaintHistory,
    DepartmentRegistry,
    EmailLog,
    utcnow,
)
from civicpulse.schemas.complaint import (
    ALLOWED_STATUS_TRANSITIONS,
    ComplaintStatus,
    DashboardSummary,
    EmailDeliveryStatus,
    PriorityLevel,
)


class InvalidStatusTransitionError(ValueError):
    """Raised when an invalid complaint lifecycle transition is requested."""


class ComplaintNotFoundError(LookupError):
    """Raised when a complaint_id does not exist."""


def generate_complaint_id() -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = uuid4().hex[:6].upper()
    return f"CP-{date_part}-{suffix}"


class ComplaintRepository:
    """Transactional data-access layer for CivicPulse complaints."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def create_complaint(
        self,
        *,
        session_id: str,
        citizen_name: str,
        contact_number: str,
        department: str,
        category: str,
        complaint_data: dict[str, Any],
        priority: PriorityLevel,
        idempotency_key: str | None = None,
        initial_status: ComplaintStatus = ComplaintStatus.PENDING_EMAIL,
        created_by: str = "citizen",
    ) -> tuple[Complaint, bool]:
        """Persist a new complaint transactionally. Returns (complaint, created)."""
        with self.db.session_scope() as session:
            if idempotency_key:
                existing = session.execute(
                    select(Complaint)
                    .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                    .where(Complaint.idempotency_key == idempotency_key)
                ).scalar_one_or_none()
                if existing is not None:
                    return existing, False

            complaint = Complaint(
                complaint_id=generate_complaint_id(),
                idempotency_key=idempotency_key,
                session_id=session_id,
                citizen_name=citizen_name,
                contact_number=contact_number,
                department=department,
                category=category,
                complaint_data=dict(complaint_data),
                priority=priority.value,
                status=initial_status.value,
            )
            session.add(complaint)
            session.flush()

            session.add(
                ComplaintHistory(
                    complaint_id=complaint.complaint_id,
                    previous_status=ComplaintStatus.PENDING_CONFIRMATION.value,
                    new_status=initial_status.value,
                    remarks="Complaint confirmed by citizen and queued for department dispatch.",
                    updated_by=created_by,
                )
            )
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                if idempotency_key:
                    existing = session.execute(
                        select(Complaint)
                        .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                        .where(Complaint.idempotency_key == idempotency_key)
                    ).scalar_one_or_none()
                    if existing is not None:
                        return existing, False
                raise

            # Reload relationships before returning
            loaded = session.execute(
                select(Complaint)
                .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                .where(Complaint.complaint_id == complaint.complaint_id)
            ).scalar_one()
            return loaded, True

    def get_complaint(self, complaint_id: str) -> Complaint | None:
        with self.db.session_scope() as session:
            return session.execute(
                select(Complaint)
                .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                .where(Complaint.complaint_id == complaint_id)
            ).scalar_one_or_none()

    def list_complaints(
        self,
        *,
        department: str | None = None,
        category: str | None = None,
        priority: str | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Complaint]:
        with self.db.session_scope() as session:
            stmt = (
                select(Complaint)
                .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                .order_by(desc(Complaint.created_at), desc(Complaint.id))
            )
            if department:
                stmt = stmt.where(Complaint.department == department)
            if category:
                stmt = stmt.where(Complaint.category == category)
            if priority:
                stmt = stmt.where(Complaint.priority == priority.upper())
            if status:
                stmt = stmt.where(Complaint.status == status.upper())
            if search:
                pattern = f"%{search.strip()}%"
                stmt = stmt.where(
                    Complaint.complaint_id.ilike(pattern)
                    | Complaint.citizen_name.ilike(pattern)
                    | Complaint.department.ilike(pattern)
                    | Complaint.category.ilike(pattern)
                )
            stmt = stmt.limit(limit).offset(offset)
            return list(session.execute(stmt).scalars().all())

    def transition_status(
        self,
        *,
        complaint_id: str,
        new_status: ComplaintStatus,
        remarks: str = "",
        updated_by: str = "system",
        enforce_transitions: bool = True,
    ) -> Complaint:
        with self.db.session_scope() as session:
            complaint = session.execute(
                select(Complaint)
                .options(selectinload(Complaint.history), selectinload(Complaint.email_logs))
                .where(Complaint.complaint_id == complaint_id)
            ).scalar_one_or_none()
            if complaint is None:
                raise ComplaintNotFoundError(f"Complaint '{complaint_id}' not found.")

            current_status = ComplaintStatus(complaint.status)
            if current_status == new_status:
                return complaint

            if enforce_transitions:
                allowed = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())
                if new_status not in allowed:
                    raise InvalidStatusTransitionError(
                        f"Cannot transition complaint '{complaint_id}' from {current_status.value} to {new_status.value}."
                    )

            complaint.status = new_status.value
            complaint.updated_at = utcnow()
            complaint.history.append(
                ComplaintHistory(
                    complaint_id=complaint.complaint_id,
                    previous_status=current_status.value,
                    new_status=new_status.value,
                    remarks=remarks or None,
                    updated_by=updated_by,
                )
            )
            session.flush()
            return complaint

    def reopen_complaint(
        self,
        *,
        complaint_id: str,
        remarks: str,
        updated_by: str = "admin",
    ) -> Complaint:
        return self.transition_status(
            complaint_id=complaint_id,
            new_status=ComplaintStatus.REOPENED,
            remarks=remarks,
            updated_by=updated_by,
            enforce_transitions=True,
        )

    def create_email_log(
        self,
        *,
        complaint_id: str,
        recipient: str,
        subject: str,
        delivery_status: EmailDeliveryStatus = EmailDeliveryStatus.PENDING,
        error_message: str | None = None,
        retry_count: int = 0,
        sent_at: datetime | None = None,
    ) -> EmailLog:
        with self.db.session_scope() as session:
            log = EmailLog(
                complaint_id=complaint_id,
                recipient=recipient,
                subject=subject,
                delivery_status=delivery_status.value,
                error_message=error_message,
                retry_count=retry_count,
                sent_at=sent_at,
            )
            session.add(log)
            session.flush()
            return log

    def update_email_log(
        self,
        *,
        log_id: int,
        delivery_status: EmailDeliveryStatus,
        retry_count: int,
        error_message: str | None = None,
        sent_at: datetime | None = None,
    ) -> EmailLog:
        with self.db.session_scope() as session:
            log = session.get(EmailLog, log_id)
            if log is None:
                raise LookupError(f"EmailLog {log_id} not found.")
            log.delivery_status = delivery_status.value
            log.retry_count = retry_count
            log.error_message = error_message
            log.sent_at = sent_at
            session.flush()
            return log

    def get_department_email(self, department_name: str) -> str | None:
        with self.db.session_scope() as session:
            row = session.execute(
                select(DepartmentRegistry).where(
                    DepartmentRegistry.department_name == department_name,
                    DepartmentRegistry.active.is_(True),
                )
            ).scalar_one_or_none()
            return row.department_email if row else None

    def list_departments(self) -> list[DepartmentRegistry]:
        with self.db.session_scope() as session:
            return list(
                session.execute(
                    select(DepartmentRegistry).order_by(DepartmentRegistry.department_name)
                ).scalars().all()
            )

    def get_dashboard_summary(self) -> DashboardSummary:
        with self.db.session_scope() as session:
            rows = list(session.execute(select(Complaint)).scalars().all())

        by_department: dict[str, int] = {}
        by_priority: dict[str, int] = {}
        by_status: dict[str, int] = {}

        pending_statuses = {
            ComplaintStatus.DRAFT.value,
            ComplaintStatus.PENDING_CONFIRMATION.value,
            ComplaintStatus.PENDING_EMAIL.value,
            ComplaintStatus.EMAIL_FAILED.value,
            ComplaintStatus.SUBMITTED.value,
            ComplaintStatus.ACKNOWLEDGED.value,
            ComplaintStatus.REOPENED.value,
        }
        in_progress_statuses = {ComplaintStatus.IN_PROGRESS.value}
        resolved_statuses = {ComplaintStatus.RESOLVED.value, ComplaintStatus.CLOSED.value}

        pending = 0
        in_progress = 0
        resolved = 0

        for row in rows:
            by_department[row.department] = by_department.get(row.department, 0) + 1
            by_priority[row.priority] = by_priority.get(row.priority, 0) + 1
            by_status[row.status] = by_status.get(row.status, 0) + 1
            if row.status in pending_statuses:
                pending += 1
            elif row.status in in_progress_statuses:
                in_progress += 1
            elif row.status in resolved_statuses:
                resolved += 1

        return DashboardSummary(
            total_complaints=len(rows),
            pending_complaints=pending,
            in_progress_complaints=in_progress,
            resolved_complaints=resolved,
            by_department=by_department,
            by_priority=by_priority,
            by_status=by_status,
        )
