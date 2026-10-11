"""The Coach's Agent Card: what another agent reads to learn who this is and how to call it.

A2A callers fetch it from `/.well-known/agent-card.json` before their first message.
"""

from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill

AGENT_NAME = "careercrew-interview-coach"
RPC_PATH = "/a2a"
SKILL_ID = "interview_questions"
JSON = "application/json"


def build_card(public_url: str) -> AgentCard:
    """The card of the Coach reachable at `public_url`."""
    return AgentCard(
        name=AGENT_NAME,
        description=(
            "Prepares interview questions about the job requirements that a candidate's "
            "resume does not show."
        ),
        version="1",
        supported_interfaces=[
            AgentInterface(url=f"{public_url}{RPC_PATH}", protocol_binding="JSONRPC")
        ],
        # One message in, one message out: no streaming, no long-running task.
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=[JSON],
        default_output_modes=[JSON],
        skills=[
            AgentSkill(
                id=SKILL_ID,
                name="Interview questions for gaps",
                description=(
                    "Send a CoachRequest as a JSON data part (run_id, role_title, gaps); the "
                    "answer is an InterviewQuestions data part: one question for each gap."
                ),
                tags=["interview", "career"],
                input_modes=[JSON],
                output_modes=[JSON],
            )
        ],
    )
