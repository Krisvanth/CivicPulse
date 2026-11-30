# CivicPulse LiveKit voice prototype

```text
Browser mic (CivicPulse page or Agent Console) -> LiveKit room -> Krisp noise cancellation
    -> Silero VAD (speech and turn boundaries) + Deepgram Nova-3 STT (transcript)
    -> IntakePlanner (Gemma 4 LLM) -> GrievanceAgent (in-session handoff)
    -> Cartesia Sonic 3 TTS -> LiveKit room -> browser speakers
```

Silero and streaming STT both consume the cleaned audio. VAD decides when the
caller has finished a turn; the planner receives the transcript, not the audio.
The planner greets in English, detects the language from the first report, then
hands off to the intake agent with the conversation history and reply language.
The intake agent asks for missing details and reads the report back for confirmation.

Supported languages: English, Hindi, Kannada, Tamil, Telugu, Marathi, and
Bengali. No language selection is needed.

The integration point for future grievance logic is the `handoff_to_intake`
tool in `agent.py`: replace the demo `GrievanceAgent` there while keeping the
conversation context and language. This does not require changing audio transport.

This is a demo, not a complaint filing service. There is no SQLite storage,
department selection, template loading, complaint ID, email, or status tracking.
Use fictional reports only: audio is processed by cloud services.

## Run locally (Windows PowerShell)

Use Python 3.12, Node.js (for npm), and a [LiveKit Cloud](https://cloud.livekit.io/)
project with LiveKit Inference available. Run these commands from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
Copy-Item .env.example .env.local
```

In the LiveKit Cloud project, get the WebSocket URL and create an API key.
Fill in `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` in `.env.local`.
Do not commit that file. No separate OpenAI key is needed.

```powershell
.\.venv\Scripts\python.exe agent.py dev
```

Wait for the worker to register. In a second terminal in this folder, run:

```powershell
.\.venv\Scripts\python.exe web.py
```

Open [the local CivicPulse page](http://127.0.0.1:8080), select **Start conversation**,
and grant microphone access. If the microphone is unavailable, you can type once
the planner connects. **Mute microphone** stops sending your voice and **End call**
disconnects from LiveKit. Each call gets a new room; the page keeps the transcript
only in memory and clears it when a new call starts. Voice and text are sent to
LiveKit Cloud and its configured inference providers.

The local server issues short-lived, room-scoped tokens and never sends the API
secret to the browser. It listens only on loopback; do not expose it through a
tunnel or proxy. The page has a single conversation mode and does not preconnect
or run a scripted simulation.

For detailed tool events and timings, use the [LiveKit Agent Console](https://docs.livekit.io/testing/agent-console/)
in the same Cloud project and dispatch `civicpulse-browser-intake`.

## Browser smoke test

1. Say: "There's no water supply near the fictional Cedar Park."
2. Check that the transcript appears and the status changes from
   **Intake planner** to **Grievance intake agent**. The agent should ask
   when it started without repeating the location question. Answer "three days ago."
3. Correct the readback to "two days ago." Check that the agent reads back
   the updated information before asking you to confirm again.
4. Confirm and check that the agent thanks you without claiming to have filed the report.
5. In separate sessions, describe a fictional issue in each supported language.
   Check that the transcript, spoken follow-up, and readback use that language.
6. Deny microphone access and repeat with typed input. Check that the page
   reports the missing microphone, sends the typed message, and shows the reply.
7. End the call and confirm the microphone stops and Start becomes available again.
