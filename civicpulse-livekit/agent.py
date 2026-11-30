from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    TurnHandlingOptions,
    function_tool,
    get_job_context,
    inference,
    llm,
    room_io,
)
from livekit.plugins import noise_cancellation, silero

load_dotenv(Path(__file__).with_name(".env.local"))

PLANNER_INSTRUCTIONS = """You are CivicPulse's intake planner.
CivicPulse supports English and Hindi. Ask for a civic grievance if
the caller hasn't described one. If the language is unclear, ask the caller
whether they prefer English or Hindi. As soon as they describe a grievance
in a supported language, call handoff_to_intake with their language instead
of answering or asking for complaint details. Prefer the caller's explicit
language choice if stated. Never ask for personal information or claim to
file a complaint.
"""

INTAKE_INSTRUCTIONS = """You are CivicPulse's voice intake assistant.
Use short, clear sentences suitable for speech.
Use details the caller already shared. If you cannot understand something,
ask them to repeat it. Never guess.

Collect a description of one issue, its public location (a street,
neighborhood, or landmark), and when it started. Ask one question at a time
and only ask for missing details. If the date is unknown, accept that.
Do not ask for names, contact details, ID numbers, or home addresses.

Read back the details and ask the caller to confirm or correct them.
If corrected, read back the updated summary before asking again.
After confirmation, simply thank the caller for confirming.
Do not claim to have filed a complaint or contacted a department.
Do not assign a complaint ID or promise resolution.
"""

Language = Literal["en", "hi"]


def voice_for(language: Language) -> inference.TTS:
    return inference.TTS(
        model="cartesia/sonic-3",
        voice="9626c31c-bec5-4cca-baa8-f8ba9e84c8bc",
        language=language,
    )


class GrievanceAgent(Agent):
    def __init__(self, *, chat_ctx: llm.ChatContext, language: Language) -> None:
        reply_language = "Hindi in Devanagari" if language == "hi" else "English"
        super().__init__(
            instructions=f"{INTAKE_INSTRUCTIONS}\nReply in {reply_language}.",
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


class IntakePlanner(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=PLANNER_INSTRUCTIONS)

    @function_tool()
    async def handoff_to_intake(self, language: Language) -> Agent:
        """Hand off the grievance to the intake agent. Use en for English or hi for Hindi."""
        return GrievanceAgent(
            chat_ctx=self.chat_ctx.copy(exclude_instructions=True),
            language=language,
        )


server = AgentServer()


@server.rtc_session(agent_name="civicpulse-intake")
async def civicpulse_intake(ctx: agents.JobContext) -> None:
    session = AgentSession(
        vad=silero.VAD.load(),
        stt=inference.STT(model="deepgram/nova-3", language="multi"),
        llm=inference.LLM(model="google/gemma-4-31b-it"),
        tts=voice_for("en"),
        turn_handling=TurnHandlingOptions(turn_detection="vad"),
    )
    await session.start(
        room=ctx.room,
        agent=IntakePlanner(),
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=noise_cancellation.NC(),
            ),
        ),
    )
    if ctx.room.isconnected():
        await ctx.room.local_participant.set_attributes({"civicpulse.stage": "planner"})
    await session.say(
        "Welcome to CivicPulse. "
        "Please describe a civic issue in English or Hindi."
    )


if __name__ == "__main__":
    agents.cli.run_app(server)
