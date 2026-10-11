"""The Tailor: rewords resume lines in the posting's words, and says why for each change.

Two parts. `TailorAgent` is the model: an agent with no tools that is given one line and may
only answer with a new wording and a reason. `ResumeTailor` is the code around it, and it
decides which lines the model sees at all: only lines the Match step found to be evidence for
a requirement and that do not use the requirement's words yet, and from the second round on
only the lines the Critic rejected. The model never names a line and never returns a whole
resume, so it cannot change another line or add one that was not there.
"""

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from agent_framework import SupportsChatGetResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from careercrew_agents.structured import (
    AgentPrompt,
    ModelInfo,
    StructuredAgent,
    delimited,
    strip_tag,
)
from careercrew_contracts import (
    ChangeLog,
    CriticVerdict,
    JobRequirements,
    LineChange,
    MatchReport,
    ResumeLine,
    TailoredResume,
)
from careercrew_ports import ResumeTools
from careercrew_telemetry import Tracer

logger = logging.getLogger(__name__)

# How many lines one draft rewords at most (one model call each): the closest evidence first.
MAX_LINES_PER_DRAFT = 12
MAX_OUTPUT_TOKENS = 512
# A note under the line (a requirement, a refused wording, the Critic's reason) is cut to this.
MAX_NOTE_CHARS = 300
MAX_REASON_CHARS = 300

_LINE_TAG = "resume_line"
_NO_REASON = "No reason given"

TailorPrompt = AgentPrompt


@dataclass(frozen=True)
class Rejection:
    """A rewrite the Critic refused, and why. Both are model output."""

    text: str
    reason: str


@dataclass(frozen=True)
class LineToTailor:
    """One resume line the model may reword, with what it is told about it."""

    line: ResumeLine
    requirements: tuple[str, ...]
    rejection: Rejection | None = None


class TailorOutput(BaseModel):
    """The shape the model must answer in: one line's new wording. Limits keep it short."""

    model_config = ConfigDict(extra="forbid")

    # The order is the order the model writes in: naming the requirement first keeps a small
    # model from copying the line and explaining afterwards.
    # The reason may run longer than a change keeps: a model does not count characters, and
    # `reword` cuts it. A wording over the limit is asked for again.
    reason: str = Field(min_length=1, max_length=1000)
    text: str = Field(min_length=1, max_length=500)


class Tailor(Protocol):
    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        """Reword the lines the report names as evidence. Round 1.

        Raises `ChatModelError` when the model fails and `ResumeToolsError` when the resume
        cannot be read.
        """
        ...

    async def next_draft(
        self,
        requirements: JobRequirements,
        report: MatchReport,
        previous: TailoredResume,
        verdict: CriticVerdict,
    ) -> TailoredResume:
        """Keep the changes the Critic supported and try the others again. The next round.

        A change that is not tried again, or has no verdict, is dropped: the resume's own line
        stands. Raises what `first_draft` raises, and `ValueError` when the draft, its verdict
        and the report are not about the same resume and round.
        """
        ...


class TailorAgent:
    """Asks the model for a new wording of one line. It has no tools."""

    def __init__(
        self,
        client: SupportsChatGetResponse[Any],
        prompt: TailorPrompt,
        model: ModelInfo,
        *,
        reasoning_effort: str | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._agent = StructuredAgent(
            client,
            name="tailor",
            instructions=prompt.system,
            shape=TailorOutput,
            model=model,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            reasoning_effort=reasoning_effort,
            tracer=tracer,
        )
        self._reminder = prompt.reminder

    @property
    def model(self) -> ModelInfo:
        return self._agent.model

    @property
    def tools(self) -> list[Any]:
        """The tools the model may call. Always empty; here so a test can say so."""
        return self._agent.tools

    async def reword(self, run_id: str, item: LineToTailor) -> LineChange | None:
        """The model's new wording of the line, or None when it changed nothing usable."""
        user = as_user_message(item, self._reminder)
        output = await self._agent.ask(user, run_id=run_id)
        text = _one_line(output.text)
        tried = [item.line.text] + ([item.rejection.text] if item.rejection else [])
        if text.casefold() in {_one_line(known).casefold() for known in tried}:
            return None  # the line as it is, or the wording that was already refused
        try:
            return LineChange(
                n=item.line.n,
                text=text,
                reason=_one_line(output.reason)[:MAX_REASON_CHARS] or _NO_REASON,
            )
        except ValidationError:
            return None  # nothing is left of it once it is put on one line


class ResumeTailor:
    """Chooses the lines and asks the agent about each of them in turn."""

    def __init__(self, tools: ResumeTools, agent: TailorAgent) -> None:
        self._tools = tools
        self._agent = agent

    @property
    def model(self) -> ModelInfo:
        return self._agent.model

    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        lines = await self._lines(report, _closest_first(report), {})
        changes = await self._changes(requirements, lines)
        return _draft(requirements.run_id, report.resume_id, 1, changes)

    async def next_draft(
        self,
        requirements: JobRequirements,
        report: MatchReport,
        previous: TailoredResume,
        verdict: CriticVerdict,
    ) -> TailoredResume:
        resumes = {report.resume_id, previous.resume_id, verdict.resume_id}
        if len(resumes) != 1 or verdict.round != previous.round:
            raise ValueError("The draft, its verdict and the match report do not belong together")
        verdicts = {item.n: item for item in verdict.verdicts}
        kept: list[LineChange] = []
        rejected: dict[int, Rejection] = {}
        for change in previous.change_log.changes:
            judged = verdicts.get(change.n)
            if judged is None:
                continue
            if judged.supported:
                kept.append(change)
            else:
                rejected[change.n] = Rejection(text=change.text, reason=judged.reason)
        lines = await self._lines(report, list(rejected), rejected)
        changes = kept + await self._changes(requirements, lines)
        return _draft(requirements.run_id, report.resume_id, previous.round + 1, changes)

    async def _lines(
        self, report: MatchReport, numbers: list[int], rejected: dict[int, Rejection]
    ) -> list[LineToTailor]:
        """The first `MAX_LINES_PER_DRAFT` of the lines `numbers` that are worth rewording,
        in the resume's order."""
        related = _requirements_by_line(report)
        lines: list[LineToTailor] = []
        for n in numbers:
            if len(lines) == MAX_LINES_PER_DRAFT:
                break
            line = await self._tools.get_resume_line(report.resume_id, n)
            if line is None or line.n != n:
                continue
            # A line that already says it in the posting's words has nothing to gain, and a
            # list of skills can only lose from being reworded.
            missing = tuple(name for name in related.get(n, ()) if not _uses(line.text, name))
            if missing:
                lines.append(LineToTailor(line, missing, rejected.get(n)))
        return sorted(lines, key=lambda item: item.line.n)

    async def _changes(
        self, requirements: JobRequirements, lines: list[LineToTailor]
    ) -> list[LineChange]:
        changes = []
        for item in lines:
            change = await self._agent.reword(requirements.run_id, item)
            if change is not None:
                changes.append(change)
        logger.info(
            "Run %s: the Tailor changed %d of %d lines",
            requirements.run_id,
            len(changes),
            len(lines),
        )
        return changes


def as_user_message(item: LineToTailor, reminder: str) -> str:
    """The line with its notes, in a block it cannot close itself.

    Only requirements that the line is evidence for are named. One the resume does not
    support is never shown to the model, so there is nothing to tempt it into claiming it.
    """
    return f"{delimited(_LINE_TAG, _entry(item))}\n\n{reminder}"


def _entry(item: LineToTailor) -> str:
    notes = [f"    requirement: {_note(name)}" for name in item.requirements]
    if item.rejection is not None:
        notes.append(f"    rejected rewrite: {_note(item.rejection.text)}")
        notes.append(f"    why it was rejected: {_note(item.rejection.reason) or 'not said'}")
    return "\n".join([_note(item.line.text, limit=None), *notes])


def _note(text: str, *, limit: int | None = MAX_NOTE_CHARS) -> str:
    """One untrusted text as one line that cannot close the block or eat its neighbours.

    The tag is removed from each text on its own: removed from the whole block, a tag opened
    in one text and closed in a later one would take everything between them with it.
    """
    return _one_line(strip_tag(_LINE_TAG, text))[:limit]


def _one_line(text: str) -> str:
    """Untrusted text on one line, so it cannot start an entry or a note of its own."""
    return " ".join(text.split())


def _uses(line: str, requirement: str) -> bool:
    """Whether the line already contains the requirement, word for word."""
    return _one_line(requirement).casefold() in _one_line(line).casefold()


def _closest_first(report: MatchReport) -> list[int]:
    """The lines that are evidence for a requirement, the one with the best score first."""
    best: dict[int, float] = {}
    for match in report.met:
        for evidence in match.evidence:
            best[evidence.n] = max(evidence.score, best.get(evidence.n, evidence.score))
    return sorted(best, key=lambda n: (-best[n], n))


def _requirements_by_line(report: MatchReport) -> dict[int, list[str]]:
    related: dict[int, list[str]] = {}
    for match in report.met:
        for evidence in match.evidence:
            names = related.setdefault(evidence.n, [])
            if match.requirement.requirement not in names:
                names.append(match.requirement.requirement)
    return related


def _draft(
    run_id: str, resume_id: str, round_number: int, changes: list[LineChange]
) -> TailoredResume:
    ordered = sorted(changes, key=lambda change: change.n)
    return TailoredResume(
        run_id=run_id,
        resume_id=resume_id,
        round=round_number,
        change_log=ChangeLog(changes=ordered),
    )
