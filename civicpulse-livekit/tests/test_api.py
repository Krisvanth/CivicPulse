from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from civicpulse.api.app import create_fastapi_app
from civicpulse.config import Settings
from civicpulse.container import build_container

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


class ScriptedAPILLM:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)

    async def complete_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        return self.responses.pop(0)


def test_full_api_lifecycle_and_admin_auth(tmp_path: Path):
    settings = Settings(
        skills_dir=SKILLS_DIR,
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        admin_api_key="super-secret-admin-key",
        user_email="citizen.user@example.com",
        smtp_enabled=False,
    )
    llm = ScriptedAPILLM(
        [
            {
                "intent": "grievance",
                "selected_skill_id": "sanitation/garbage_collection",
                "language": "en",
                "extracted_fields": {
                    "citizen_name": "Deepak Verma",
                    "contact_number": "+919876543210",
                    "location": "Sector 14 Market Lane",
                    "description": "Large garbage pile uncollected near market entrance",
                    "severity": "HIGH",
                    "duration": "4 days",
                },
                "assistant_reply": "Summary ready.",
            }
        ]
    )
    container = build_container(settings, llm_client=llm)
    app = create_fastapi_app(container=container)
    client = TestClient(app)

    # Health & Admin page
    assert client.get("/health").json() == {"status": "ok"}
    admin_resp = client.get("/admin")
    assert admin_resp.status_code == 200
    assert "Grievance Operations Dashboard" in admin_resp.text

    # Departments
    depts = client.get("/api/departments").json()
    assert len(depts) == 8
    assert sum(len(d["categories"]) for d in depts) == 23

    # Chat turn collects all fields -> awaits confirmation
    chat_resp = client.post(
        "/api/complaints/chat",
        json={
            "session_id": "api-sess-1",
            "user_message": "Garbage pile in Sector 14 Market Lane for 4 days. I am Deepak Verma, +919876543210.",
        },
    )
    assert chat_resp.status_code == 200
    chat_body = chat_resp.json()
    assert chat_body["is_complete"] is True
    assert chat_body["awaiting_confirmation"] is True
    assert chat_body["status"] == "PENDING_CONFIRMATION"

    # Confirm complaint with idempotency key
    confirm_resp = client.post(
        "/api/complaints/confirm",
        json={
            "session_id": "api-sess-1",
            "confirmed": True,
            "idempotency_key": "idem-api-1",
        },
    )
    assert confirm_resp.status_code == 200
    confirm_body = confirm_resp.json()
    complaint_id = confirm_body["complaint_id"]
    assert confirm_body["status"] == "SUBMITTED"
    assert confirm_body["email_delivery_status"] == "SENT"
    assert confirm_body["email_preview"]["from_email"] == "citizen.user@example.com"
    assert confirm_body["email_preview"]["to"] == "sanitation@civicpulse.test"
    assert complaint_id in confirm_body["email_preview"]["subject"]
    assert "Sector 14 Market Lane" in confirm_body["email_preview"]["body"]

    # Retrieve single complaint
    get_resp = client.get(f"/api/complaints/{complaint_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["department"] == "Sanitation & Waste Management"
    assert len(get_resp.json()["email_logs"]) == 1

    # Admin endpoints reject unauthenticated requests
    assert client.get("/api/complaints").status_code == 401
    assert client.get("/api/complaints/dashboard/summary").status_code == 401
    assert (
        client.patch(
            f"/api/complaints/{complaint_id}/status",
            json={"status": "IN_PROGRESS", "remarks": "Dispatched"},
        ).status_code
        == 401
    )

    headers = {"X-Admin-API-Key": "super-secret-admin-key"}

    # Admin list with filter
    listed = client.get(
        "/api/complaints",
        params={"department": "Sanitation & Waste Management", "status": "SUBMITTED"},
        headers=headers,
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    # Admin status updates: SUBMITTED -> IN_PROGRESS -> RESOLVED -> REOPENED
    s1 = client.patch(
        f"/api/complaints/{complaint_id}/status",
        json={"status": "IN_PROGRESS", "remarks": "Sanitation truck assigned"},
        headers=headers,
    )
    assert s1.status_code == 200
    assert s1.json()["status"] == "IN_PROGRESS"

    s2 = client.patch(
        f"/api/complaints/{complaint_id}/status",
        json={"status": "RESOLVED", "remarks": "Area cleared and disinfected"},
        headers=headers,
    )
    assert s2.status_code == 200
    assert s2.json()["status"] == "RESOLVED"

    reopen = client.post(
        f"/api/complaints/{complaint_id}/reopen",
        json={"remarks": "Waste piled up again next morning"},
        headers=headers,
    )
    assert reopen.status_code == 200
    assert reopen.json()["status"] == "REOPENED"
    assert len(reopen.json()["history"]) == 5

    # Dashboard summary
    summary = client.get("/api/complaints/dashboard/summary", headers=headers)
    assert summary.status_code == 200
    body = summary.json()
    assert body["total_complaints"] == 1
    assert body["pending_complaints"] == 1
    assert body["by_department"]["Sanitation & Waste Management"] == 1
