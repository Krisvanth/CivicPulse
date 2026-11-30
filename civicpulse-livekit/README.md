# CivicPulse LiveKit voice prototype

The browser microphone connects to a LiveKit Cloud room, where the
`civicpulse-intake` agent uses
LiveKit Inference to understand speech and reply aloud. It asks for the issue,
its public location, and when it started, then reads the summary back for
confirmation. The agent starts in English and is prompted to follow the
caller's language; accuracy varies by language and must be checked before use.

This is a demo, not a complaint filing service. There is no SQLite storage,
department selection, template loading, complaint ID, email, or status tracking.
Use fictional reports only: audio is processed by cloud services.

## Run locally (Windows PowerShell)

Use Python 3.12 and a [LiveKit Cloud](https://cloud.livekit.io/) project with
LiveKit Inference available. Run these commands from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env.local
```

In the LiveKit Cloud project, get the WebSocket URL and create an API key.
Fill in `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` in `.env.local`.
Do not commit that file. No separate OpenAI key is needed.

```powershell
.\.venv\Scripts\python.exe agent.py dev
```

Wait for the worker to register. In the **same** LiveKit Cloud project's Agents
dashboard, open [Agent Console](https://docs.livekit.io/testing/agent-console/),
select or enter `civicpulse-intake` as the agent name, start a session, and
allow microphone access.

## Browser smoke test

1. Say: "There's no water supply near the fictional Cedar Park."
2. Check that the agent asks when it started without repeating the location
   question. Answer "three days ago."
3. Correct the readback to "two days ago." Check that the agent reads back
   the updated information before asking you to confirm again.
4. Confirm and check that the agent says no report was filed.
5. In a separate session, describe a fictional issue in another language,
   such as Hindi. Check that the agent replies in that language and reads the
   issue and location back accurately.
