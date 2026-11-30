import json
import os
from pathlib import Path

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    ModelSettings,
    TurnHandlingOptions,
    function_tool,
    get_job_context,
    inference,
    llm,
    room_io,
)
from livekit.plugins import noise_cancellation, silero

from civicpulse.container import CivicPulseContainer, build_container
from civicpulse.livekit_adapter import LiveKitOrchestratorAdapter
from languages import LANGUAGES, Language

load_dotenv(Path(__file__).with_name(".env.local"))

PLANNER_INSTRUCTIONS = f"""You are CivicPulse's intake planner.
Supported languages: {", ".join(LANGUAGES.values())}.
Ask for a civic grievance if the caller hasn't described one. Infer the
language from the report, not from a greeting or a place name. If the language
is unclear, ask the caller to repeat or describe the issue in more detail.
As soon as they describe a grievance in a supported language, call
handoff_to_intake with that language instead of asking for complaint details.
Never ask for personal information or claim to file a complaint.
"""

_container: CivicPulseContainer | None = None


def get_container() -> CivicPulseContainer:
    global _container
    if _container is None:
        _container = build_container()
    return _container

def voice_for(language: Language) -> inference.TTS:
    return inference.TTS(
        model="cartesia/sonic-3",
        voice="9626c31c-bec5-4cca-baa8-f8ba9e84c8bc",
        language=language,
    )


class GrievanceAgent(Agent):
    """Orchestrator-backed grievance intake agent using LiveKit's existing STT/TTS."""

    def __init__(
        self,
        *,
        chat_ctx: llm.ChatContext,
        language: Language,
        session_id: str,
        adapter: LiveKitOrchestratorAdapter | None = None,
    ) -> None:
        self._language: Language = language
        self._session_id = session_id
        self._adapter = adapter or LiveKitOrchestratorAdapter(get_container().orchestrator)
        super().__init__(
            instructions="CivicPulse agentic complaint intake.",
            chat_ctx=chat_ctx,
            tts=voice_for(language),
        )

    async def on_enter(self) -> None:
        ctx = get_job_context(required=False)
        if ctx and ctx.room.isconnected():
            await ctx.room.local_participant.set_attributes({"civicpulse.stage": "intake"})
        await self.session.generate_reply(
            instructions="Continue the intake from the caller's report without a new greeting."
        )

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> str:
        reply_text, response = await self._adapter.process_chat_context(
            session_id=self._session_id,
            chat_ctx=chat_ctx,
            language=self._language,
        )
        ctx = get_job_context(required=False)
        if ctx and ctx.room.isconnected() and response is not None:
            attrs = {"civicpulse.stage": response.stage or "intake"}
            if response.department:
                attrs["civicpulse.department"] = response.department
            if response.complaint_id:
                attrs["civicpulse.complaint_id"] = response.complaint_id
            await ctx.room.local_participant.set_attributes(attrs)
            if response.email_preview is not None:
                await ctx.room.local_participant.send_text(
                    json.dumps(response.email_preview.model_dump(mode="json")),
                    topic="civicpulse.email",
                )
        return reply_text


class IntakePlanner(Agent):
    def __init__(self, *, session_id: str) -> None:
        self._session_id = session_id
        super().__init__(instructions=PLANNER_INSTRUCTIONS)

    @function_tool()
    async def handoff_to_intake(self, language: Language) -> Agent:
        """Hand off the grievance to the intake agent using the caller's language code."""
        return GrievanceAgent(
            chat_ctx=self.chat_ctx.copy(exclude_instructions=True),
            language=language,
            session_id=self._session_id,
        )


server = AgentServer()


@server.rtc_session(agent_name="civicpulse-browser-intake")
async def civicpulse_intake(ctx: agents.JobContext) -> None:
    session_id = ctx.room.name or ctx.job.id
    session = AgentSession(
        vad=silero.VAD.load(),
        stt=inference.STT(model="deepgram/nova-3", language="multi"),
        llm=inference.LLM(model="google/gemma-4-31b-it"),
        tts=voice_for("en"),
        turn_handling=TurnHandlingOptions(turn_detection="vad"),
    )
    await session.start(
        room=ctx.room,
        agent=IntakePlanner(session_id=session_id),
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=noise_cancellation.NC(),
            ),
        ),
    )
    if ctx.room.isconnected():
        await ctx.room.local_participant.set_attributes({"civicpulse.stage": "planner"})


if __name__ == "__main__":
    if not (
        os.environ.get("LIVEKIT_URL")
        and os.environ.get("LIVEKIT_API_KEY")
        and os.environ.get("LIVEKIT_API_SECRET")
    ):
        print(
            "CivicPulse voice worker: LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET "
            "are not set. Skipping LiveKit worker startup (set keys in .env to enable voice)."
        )
        raise SystemExit(0)
    agents.cli.run_app(server)
