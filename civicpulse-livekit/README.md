# CivicPulse — Agentic Voice & Grievance Management System

```text
Browser mic (CivicPulse page or Agent Console) -> LiveKit room -> Krisp noise cancellation
    -> Silero VAD (speech and turn boundaries) + Deepgram Nova-3 STT (transcript)
    -> IntakePlanner -> GrievanceAgent (LiveKitOrchestratorAdapter)
    -> ComplaintOrchestrator (OpenAI-compatible LLM + dynamic YAML SkillLoader)
    -> Deterministic Pydantic validation -> Citizen confirmation
    -> SQLite (civicpulse.db) + Department EmailService (SMTP / retry-safe)
    -> Cartesia Sonic 3 TTS -> LiveKit room -> browser speakers
```

## Architecture

Supported languages (auto-detected): English, Hindi, Kannada, Tamil, Telugu, Marathi, and Bengali.

- **Existing LiveKit voice transport (preserved)**: `agent.py` keeps Krisp noise cancellation, Silero VAD, Deepgram Nova-3 multilingual STT, and Cartesia Sonic 3 TTS (agent name `civicpulse-browser-intake`). `GrievanceAgent.llm_node` delegates turns through `civicpulse/livekit_adapter.py` to `ComplaintOrchestrator`.
- **Dynamic YAML Skills (`skills/`)**: 23 complaint skills across 8 departments (Roads & Infrastructure, Water Supply & Drainage, Sanitation & Waste Management, Streetlight Management, Public Health, Transportation, Education, Electricity & Utilities), loaded and validated by `civicpulse/skills/loader.py`.
- **Agentic Orchestrator (`civicpulse/orchestrator/`)**: Uses an OpenAI-compatible async LLM client (`civicpulse/llm/client.py`) for intent detection, dynamic skill loading (including mid-conversation category switches), conversational extraction, and follow-up questions. Application code deterministically handles Pydantic validation, priority scoring, confirmation gating, persistence, and email dispatch.
- **SQLite Persistence (`civicpulse/db/`)**: SQLAlchemy 2.0 ORM backed by `civicpulse.db` with `complaints`, `complaint_history`, `department_registry`, and `email_logs`, transactional status transitions, and idempotency keys.
- **Email Service (`civicpulse/email/`)**: Abstract `EmailProvider` (SMTP implemented now, Microsoft Graph pluggable later) with retries, department-specific templates, and `EMAIL_FAILED` preservation.
- **FastAPI Backend & Admin Dashboard (`api.py`, `civicpulse/api/`, `admin/`)**: REST API (`/api/complaints/*`, `/api/departments`, Swagger UI at `/docs`) and a responsive Admin Dashboard at `/admin` protected by `ADMIN_API_KEY`.

## Setup

Use Python 3.12+, Node.js (for `npm ci`), and a [LiveKit Cloud](https://cloud.livekit.io/) project.

### Linux / macOS
```bash
cd civicpulse-livekit
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci
cp .env.example .env.local
```

### Windows PowerShell
```powershell
cd civicpulse-livekit
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
Copy-Item .env.example .env.local
```

Edit `.env.local` (never commit it) and set:
- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
- **LLM (choose one)**:
  - **Azure OpenAI**: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_DEPLOYMENT` (auto-detected when `AZURE_OPENAI_ENDPOINT` is set)
  - **OpenAI-compatible**: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`
- `ADMIN_API_KEY` (for admin endpoints and `/admin` dashboard)
- Optional SMTP variables (`SMTP_ENABLED=true`, `SMTP_HOST`, `SMTP_PORT`, etc.; when `SMTP_ENABLED=false`, prototype emails are recorded locally in memory and logged)

## Running Locally

1. **LiveKit voice worker**:
   ```bash
   .venv/bin/python agent.py dev
   ```
2. **Voice client UI** (`http://127.0.0.1:8080`):
   ```bash
   .venv/bin/python web.py
   ```
3. **FastAPI Backend & Admin Dashboard** (`http://127.0.0.1:8000/admin`, OpenAPI docs at `http://127.0.0.1:8000/docs`):
   ```bash
   .venv/bin/python api.py
   ```

## REST API Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/complaints/chat` | Public | Multi-turn grievance chat with session isolation |
| `POST` | `/api/complaints/confirm` | Public | Confirm and submit a validated complaint (idempotent) |
| `GET` | `/api/complaints/{complaint_id}` | Public | Retrieve complaint details, history, and email logs |
| `GET` | `/api/departments` | Public | List all 8 departments and 23 skill categories |
| `GET` | `/api/complaints` | `X-Admin-API-Key` | Filter/search complaints by department, category, priority, status |
| `GET` | `/api/complaints/dashboard/summary` | `X-Admin-API-Key` | Aggregate KPIs and department/priority distributions |
| `PATCH` | `/api/complaints/{complaint_id}/status` | `X-Admin-API-Key` | Transition complaint status with audit history |
| `POST` | `/api/complaints/{complaint_id}/reopen` | `X-Admin-API-Key` | Reopen a `RESOLVED` or `CLOSED` complaint with remarks |
| `POST` | `/api/complaints/{complaint_id}/retry-email` | `X-Admin-API-Key` | Retry email dispatch for `EMAIL_FAILED` / `PENDING_EMAIL` |

## Running Tests

```bash
cd civicpulse-livekit
.venv/bin/pytest -v
```
