from pathlib import Path

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, inference

load_dotenv(Path(__file__).with_name(".env.local"))

INTAKE_INSTRUCTIONS = """You are CivicPulse's voice intake assistant for a
civic grievance demo. Use short, clear sentences suitable for speech.
Respond in the caller's language when you can understand it. If you cannot
understand, ask them to repeat or choose another language. Never guess.

Collect a description of one issue, its public location (a street,
neighborhood, or landmark), and when it started. Ask one question at a time
and only ask for missing details. If the date is unknown, accept that.
Do not ask for names, contact details, ID numbers, or home addresses.

Read back the details and ask the caller to confirm or correct them.
If corrected, read back the updated summary before asking again.
After confirmation, thank the caller and state clearly that this was a demo
and no complaint was filed. Do not assign a complaint ID, claim to contact
any department, or promise that the issue will be resolved.
"""

server = AgentServer()


@server.rtc_session(agent_name="civicpulse-intake")
async def civicpulse_intake(ctx: agents.JobContext) -> None:
    session = AgentSession(
        llm=inference.RealtimeModel(model="openai/gpt-realtime-2.1", voice="marin"),
    )
    await session.start(room=ctx.room, agent=Agent(instructions=INTAKE_INSTRUCTIONS))
    await session.generate_reply(
        instructions=(
            "Greet the caller in English, say this is a demo and will not file a "
            "complaint, and invite them to describe a fictional civic issue in "
            "their preferred language."
        ),
    )


if __name__ == "__main__":
    agents.cli.run_app(server)
