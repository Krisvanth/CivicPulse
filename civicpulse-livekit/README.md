# CivicPulse LiveKit voice prototype

```text
Browser mic (Agent Console) -> LiveKit Cloud room -> Krisp noise cancellation
    -> Silero VAD (speech and turn boundaries) + Deepgram Nova-3 STT (transcript)
    -> IntakePlanner (Gemma 4 LLM) -> GrievanceAgent (in-session handoff)
    -> Cartesia Sonic 3 TTS -> LiveKit room -> browser speakers
```

Silero and streaming STT both consume the cleaned audio. VAD decides when the
caller has finished a turn; the planner receives the transcript, not the audio.
The planner greets in English, then hands off to the intake agent with the
existing conversation history and the chosen language (English or Hindi). The
intake agent asks for missing details and reads the report back for confirmation.

The integration point for future grievance logic is the `handoff_to_intake`
tool in `agent.py`: replace the demo `GrievanceAgent` there while keeping the
conversation context and language. This does not require changing audio transport.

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
2. In the Console, check for a transcript and the `handoff_to_intake` tool
   call. The intake agent should ask when it started without repeating the
   location question. Answer "three days ago."
3. Correct the readback to "two days ago." Check that the agent reads back
   the updated information before asking you to confirm again.
4. Confirm and check that the agent says no report was filed.
5. In a separate session, describe a fictional issue in Hindi. Check that
   the handoff chooses `hi` and the spoken reply reads the issue back accurately.
6. With light background noise, check that silence doesn't trigger a reply
   and that a spoken report still yields a usable transcript.
