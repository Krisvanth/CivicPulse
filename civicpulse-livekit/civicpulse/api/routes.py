from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from civicpulse.api.auth import require_admin_auth
from civicpulse.container import CivicPulseContainer
from civicpulse.db.models import Complaint
from civicpulse.db.repository import (
    ComplaintNotFoundError,
    InvalidStatusTransitionError,
)
from civicpulse.llm.client import AzureOpenAILLMClient, OpenAICompatibleLLMClient
from civicpulse.schemas.complaint import (
    ChatRequest,
    ChatResponse,
    ComplaintHistoryOut,
    ComplaintOut,
    ComplaintStatus,
    ConfirmRequest,
    ConfirmResponse,
    DashboardSummary,
    DepartmentSummary,
    EmailLogOut,
    ReopenRequest,
    StatusUpdateRequest,
)

router = APIRouter(prefix="/api", tags=["CivicPulse Complaints"])


def _get_container(request: Request) -> CivicPulseContainer:
    return request.app.state.container


def _serialize_complaint(complaint: Complaint) -> ComplaintOut:
    return ComplaintOut(
        id=complaint.id,
        complaint_id=complaint.complaint_id,
        session_id=complaint.session_id,
        citizen_name=complaint.citizen_name,
        contact_number=complaint.contact_number,
        department=complaint.department,
        category=complaint.category,
        complaint_data=complaint.complaint_data or {},
        priority=complaint.priority,
        status=complaint.status,
        created_at=complaint.created_at,
        updated_at=complaint.updated_at,
        history=[
            ComplaintHistoryOut(
                id=h.id,
                complaint_id=h.complaint_id,
                previous_status=h.previous_status,
                new_status=h.new_status,
                remarks=h.remarks,
                updated_by=h.updated_by,
                timestamp=h.timestamp,
            )
            for h in (complaint.history or [])
        ],
        email_logs=[
            EmailLogOut(
                id=e.id,
                complaint_id=e.complaint_id,
                recipient=e.recipient,
                subject=e.subject,
                delivery_status=e.delivery_status,
                error_message=e.error_message,
                retry_count=e.retry_count,
                sent_at=e.sent_at,
            )
            for e in (complaint.email_logs or [])
        ],
    )


@router.post("/complaints/chat", response_model=ChatResponse)
async def chat_complaint(
    payload: ChatRequest,
    container: CivicPulseContainer = Depends(_get_container),
) -> ChatResponse:
    cfg = container.settings
    if isinstance(container.llm_client, AzureOpenAILLMClient) and not (
        cfg.azure_openai_api_key or cfg.llm_api_key
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Azure OpenAI API key is not set (configure AZURE_OPENAI_API_KEY in .env).",
        )
    if isinstance(container.llm_client, OpenAICompatibleLLMClient) and not cfg.llm_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM API key is not set (configure LLM_API_KEY in .env).",
        )
    return await container.orchestrator.handle_message(
        session_id=payload.session_id,
        user_message=payload.user_message,
        language=payload.language,
    )


@router.post("/complaints/confirm", response_model=ConfirmResponse)
async def confirm_complaint(
    payload: ConfirmRequest,
    container: CivicPulseContainer = Depends(_get_container),
) -> ConfirmResponse:
    try:
        return await container.orchestrator.confirm_and_submit(
            session_id=payload.session_id,
            confirmed=payload.confirmed,
            idempotency_key=payload.idempotency_key,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/complaints/dashboard/summary",
    response_model=DashboardSummary,
    dependencies=[Depends(require_admin_auth)],
)
async def dashboard_summary(
    container: CivicPulseContainer = Depends(_get_container),
) -> DashboardSummary:
    return container.repository.get_dashboard_summary()


@router.get(
    "/complaints",
    response_model=list[ComplaintOut],
    dependencies=[Depends(require_admin_auth)],
)
async def list_complaints(
    department: str | None = Query(default=None),
    category: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: CivicPulseContainer = Depends(_get_container),
) -> list[ComplaintOut]:
    rows = container.repository.list_complaints(
        department=department,
        category=category,
        priority=priority,
        status=status_filter,
        search=search,
        limit=limit,
        offset=offset,
    )
    return [_serialize_complaint(row) for row in rows]


@router.get("/complaints/{complaint_id}", response_model=ComplaintOut)
async def get_complaint(
    complaint_id: str,
    container: CivicPulseContainer = Depends(_get_container),
) -> ComplaintOut:
    complaint = container.repository.get_complaint(complaint_id)
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Complaint '{complaint_id}' not found.",
        )
    return _serialize_complaint(complaint)


@router.patch(
    "/complaints/{complaint_id}/status",
    response_model=ComplaintOut,
    dependencies=[Depends(require_admin_auth)],
)
async def update_complaint_status(
    complaint_id: str,
    payload: StatusUpdateRequest,
    container: CivicPulseContainer = Depends(_get_container),
) -> ComplaintOut:
    try:
        updated = container.repository.transition_status(
            complaint_id=complaint_id,
            new_status=payload.status,
            remarks=payload.remarks,
            updated_by=payload.updated_by,
            enforce_transitions=True,
        )
    except ComplaintNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _serialize_complaint(updated)


@router.post(
    "/complaints/{complaint_id}/reopen",
    response_model=ComplaintOut,
    dependencies=[Depends(require_admin_auth)],
)
async def reopen_complaint(
    complaint_id: str,
    payload: ReopenRequest,
    container: CivicPulseContainer = Depends(_get_container),
) -> ComplaintOut:
    try:
        reopened = container.repository.reopen_complaint(
            complaint_id=complaint_id,
            remarks=payload.remarks,
            updated_by=payload.updated_by,
        )
    except ComplaintNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _serialize_complaint(reopened)


@router.post(
    "/complaints/{complaint_id}/retry-email",
    response_model=ComplaintOut,
    dependencies=[Depends(require_admin_auth)],
)
async def retry_complaint_email(
    complaint_id: str,
    container: CivicPulseContainer = Depends(_get_container),
) -> ComplaintOut:
    complaint = container.repository.get_complaint(complaint_id)
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Complaint '{complaint_id}' not found.",
        )
    if complaint.status not in {
        ComplaintStatus.PENDING_EMAIL.value,
        ComplaintStatus.EMAIL_FAILED.value,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email retry only applies to PENDING_EMAIL or EMAIL_FAILED complaints (current: {complaint.status}).",
        )
    skill = container.skill_loader.find_by_department_and_category(
        complaint.department, complaint.category
    )
    await container.email_service.dispatch_complaint(complaint, skill)
    refreshed = container.repository.get_complaint(complaint_id)
    assert refreshed is not None
    return _serialize_complaint(refreshed)


@router.get("/departments", response_model=list[DepartmentSummary])
async def list_departments(
    container: CivicPulseContainer = Depends(_get_container),
) -> list[DepartmentSummary]:
    registry = {d.department_name: d for d in container.repository.list_departments()}
    summaries: list[DepartmentSummary] = []
    for dept_key, skills in sorted(container.skill_loader.list_departments().items()):
        if not skills:
            continue
        routing = skills[0].routing
        reg = registry.get(routing.department_name)
        summaries.append(
            DepartmentSummary(
                department_key=dept_key,
                department_name=routing.department_name,
                department_email=reg.department_email if reg else routing.default_email,
                jurisdiction=reg.jurisdiction if reg else routing.jurisdiction,
                active=reg.active if reg else True,
                categories=[
                    {
                        "skill_id": s.skill_id,
                        "category": s.category,
                        "description": s.description,
                    }
                    for s in skills
                ],
            )
        )
    return summaries
