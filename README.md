# CivicPulse

CivicPulse is a multilingual (English & Hindi) agentic AI citizen grievance management system integrating a LiveKit voice interface with dynamic YAML department skills, SQLite complaint tracking, retry-safe department email dispatch, a FastAPI backend, and an Admin Dashboard.

## Quick Start with Docker

Copy `civicpulse-livekit/.env.example` to `civicpulse-livekit/.env.local`, configure your LiveKit and LLM keys, and start the entire stack with one command from the repository root:

```bash
docker compose up --build
```

Open the CivicPulse Voice & Chat app at `http://localhost:8080`.

See [civicpulse-livekit/README.md](civicpulse-livekit/README.md) for local Python setup, architecture, API reference, and testing instructions.

