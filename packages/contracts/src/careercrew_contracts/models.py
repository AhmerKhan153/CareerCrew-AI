"""First contracts. Every message between services or workflow steps is defined here.

Changing a model's shape means bumping its ``schema_version`` and updating every user
(AGENTS.md §3).
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Contract(BaseModel):
    """Base for all contracts: immutable, and unknown fields are rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RunRequest(_Contract):
    """What the API publishes to the `jobs` topic to start a tailoring run."""

    schema_version: Literal["1"] = "1"
    run_id: str = Field(default_factory=lambda: uuid4().hex)
    resume_file: str = Field(min_length=1, description="Path or key of the uploaded resume file.")
    job_posting: str = Field(min_length=20, description="Raw, untrusted job posting text.")


class RunAccepted(_Contract):
    """What the API returns from `POST /runs`: the run is queued, not finished."""

    schema_version: Literal["1"] = "1"
    run_id: str
    status: RunStatus


class RunState(_Contract):
    """What the Worker saves in the `statestore` and `GET /runs/{run_id}` returns."""

    schema_version: Literal["1"] = "1"
    run_id: str
    status: RunStatus
    result: str | None = Field(default=None, description="Model output; untrusted text.")
    error: str | None = Field(default=None, description="Short reason when the run failed.")


class SafetyVerdict(_Contract):
    """What a safety check says about one untrusted text. A flag is a warning, not a refusal."""

    schema_version: Literal["1"] = "1"
    flagged: bool
    category: str | None = Field(
        default=None, max_length=40, description="The check's own label, e.g. `S1`; never input."
    )


class Importance(StrEnum):
    MUST = "must"
    NICE = "nice"


class JobRequirement(_Contract):
    requirement: str = Field(min_length=2)
    importance: Importance


class JobRequirements(_Contract):
    """What the Reader agent returns. The Reader has no tools and may only return this shape."""

    schema_version: Literal["1"] = "1"
    run_id: str
    role_title: str
    requirements: list[JobRequirement] = Field(min_length=1)


class ResumeLine(_Contract):
    """One line of a resume, as the Profile step stores it."""

    n: int = Field(ge=0, description="Position in the resume, from 0.")
    section: str = Field(default="", description="The heading the line is under, if any.")
    text: str = Field(min_length=1, description="The line itself; untrusted text.")


class ResumeLineMatch(_Contract):
    """A stored line that a search found, with how close it is to what was asked."""

    line: ResumeLine
    score: float = Field(description="Similarity to the query; higher is closer.")


class ResumeProfile(_Contract):
    """What the Profile step returns: where the resume's lines are, not the lines themselves.

    Later steps look lines up in the resume store by `resume_id`, so no resume text travels
    between steps or into checkpoints.
    """

    schema_version: Literal["2"] = "2"
    run_id: str
    resume_file: str = Field(min_length=1)
    resume_id: str = Field(min_length=1, description="The resume's key in the resume store.")


class LineEvidence(_Contract):
    """A pointer to a resume line that supports a requirement: its position, never its text."""

    n: int = Field(ge=0, description="The line's position in the resume, from 0.")
    score: float = Field(description="Similarity to the requirement; higher is closer.")


class RequirementMatch(_Contract):
    """A requirement with the resume lines closest in meaning to it, closest first.

    Close in meaning is not proof: a line on the same subject can say something else.
    """

    requirement: JobRequirement
    evidence: list[LineEvidence] = Field(min_length=1)


class MatchReport(_Contract):
    """What the Match step returns: every requirement is either met, with evidence, or a gap.

    "Met" means some line is close enough in meaning; the evidence is there to be checked.
    It points at lines of the resume `resume_id`; whoever needs their words asks the resume
    tools, so no resume text travels between steps or into checkpoints.
    """

    schema_version: Literal["2"] = "2"
    run_id: str
    resume_id: str = Field(min_length=1, description="The resume the evidence points into.")
    met: list[RequirementMatch] = Field(default_factory=list)
    gaps: list[JobRequirement] = Field(
        default_factory=list, description="Requirements with no line close enough."
    )


class LineChange(_Contract):
    """One resume line as the Tailor rewrote it, and why. Model output: untrusted text."""

    n: int = Field(ge=0, description="The position of the line that is replaced, from 0.")
    text: str = Field(
        min_length=1,
        max_length=500,
        pattern=r"^[^\r\n]+$",
        description="The line's new wording; one line.",
    )
    reason: str = Field(min_length=1, max_length=300, description="Why the line was changed.")


class ChangeLog(_Contract):
    """Every change of one draft. A line that is not listed stays as the resume has it."""

    changes: list[LineChange] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _one_change_per_line(self) -> "ChangeLog":
        _require_distinct_lines([change.n for change in self.changes])
        return self


class TailoredResume(_Contract):
    """What the Tailor step returns each round: the stored resume plus its change log.

    Only rewritten lines travel, as new text. The resume's own lines stay in the resume store
    under `resume_id` (ADR-0009, ADR-0011).
    """

    schema_version: Literal["1"] = "1"
    run_id: str
    resume_id: str = Field(min_length=1, description="The resume the changes apply to.")
    round: int = Field(ge=1, description="1 for the first draft; +1 after each rejection.")
    change_log: ChangeLog = Field(default_factory=ChangeLog)


class LineVerdict(_Contract):
    """What the Critic says about one changed line."""

    n: int = Field(ge=0, description="The position of the changed line.")
    supported: bool = Field(description="Whether the original line supports the new wording.")
    reason: str = Field(default="", max_length=300, description="Model output; untrusted text.")
    original: str = Field(
        default="",
        max_length=500,
        description="The resume's own line, as the Critic read it; empty when there is none.",
    )


class CriticVerdict(_Contract):
    """What the Critic step returns for one draft: a verdict for each changed line.

    `approved` is the step's own conclusion, never the model's: no verdict is unsupported.
    Each verdict carries the original line it compared with, so that a person can be shown
    both wordings and the file can be written without reading the resume again (ADR-0014).
    """

    schema_version: Literal["3"] = "3"
    run_id: str
    resume_id: str = Field(min_length=1, description="The resume the draft applies to.")
    round: int = Field(ge=1, description="The round of the draft that was judged.")
    approved: bool
    verdicts: list[LineVerdict] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _one_verdict_per_line(self) -> "CriticVerdict":
        _require_distinct_lines([verdict.n for verdict in self.verdicts])
        return self


class ProposedChange(_Contract):
    """One reworded line that the Critic supported, next to the line it would replace."""

    n: int = Field(ge=0, description="The position of the line, from 0.")
    original: str = Field(max_length=500, description="The resume's own line; untrusted text.")
    text: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")
    reason: str = Field(min_length=1, max_length=300)


class ApprovalRequest(_Contract):
    """What a run asks its owner while it waits: which of these changes may go into the file?"""

    schema_version: Literal["1"] = "1"
    run_id: str
    resume_id: str = Field(min_length=1)
    changes: list[ProposedChange] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def _one_change_per_line(self) -> "ApprovalRequest":
        _require_distinct_lines([change.n for change in self.changes])
        return self


class ApprovalDecision(_Contract):
    """The owner's answer: the lines whose change is rejected. Every other change is accepted."""

    schema_version: Literal["1"] = "1"
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    rejected_lines: list[int] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _each_line_once(self) -> "ApprovalDecision":
        if any(n < 0 for n in self.rejected_lines):
            raise ValueError("A line number is below 0")
        _require_distinct_lines(self.rejected_lines)
        return self


class ApprovedResume(_Contract):
    """What the Approve step sends on: the changes the owner accepted, with their originals."""

    schema_version: Literal["1"] = "1"
    run_id: str
    resume_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    changes: list[ProposedChange] = Field(default_factory=list, max_length=40)


class ExportedResume(_Contract):
    """What the Export step sends on: the accepted changes and the file they were written to."""

    schema_version: Literal["1"] = "1"
    run_id: str
    resume: TailoredResume
    docx_file: str | None = Field(
        default=None, description="The file's name in the file store; None when nothing changed."
    )
    lines_not_in_file: list[int] = Field(
        default_factory=list, description="Accepted lines that could not be found in the file."
    )


class CoachRequest(_Contract):
    """What the Worker sends the Interview Coach: the requirements the resume does not support."""

    schema_version: Literal["1"] = "1"
    run_id: str
    role_title: str = Field(max_length=200, description="Model output; untrusted text.")
    gaps: list[JobRequirement] = Field(default_factory=list, max_length=40)


class InterviewQuestion(_Contract):
    """One question the Coach would ask about a gap. Model output: untrusted text."""

    gap: str = Field(min_length=1, description="The requirement the question is about.")
    question: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")
    listen_for: str = Field(
        default="",
        max_length=500,
        pattern=r"^[^\r\n]*$",
        description="What a good answer would cover; one line.",
    )


class InterviewQuestions(_Contract):
    """What the Interview Coach answers: questions for the gaps of one run."""

    schema_version: Literal["1"] = "1"
    run_id: str
    questions: list[InterviewQuestion] = Field(default_factory=list, max_length=40)


class RunResult(_Contract):
    """What a finished run leaves in `RunState.result`, as JSON."""

    schema_version: Literal["2"] = "2"
    run_id: str
    resume: TailoredResume
    docx_file: str | None = Field(
        default=None, description="The tailored file's name in the file store, if one was made."
    )
    lines_not_in_file: list[int] = Field(default_factory=list)
    interview: InterviewQuestions | None = Field(
        default=None, description="None when the Coach could not be asked."
    )


class RunEventType(StrEnum):
    RUN_STARTED = "run_started"
    STEP_STARTED = "step_started"
    STEP_FINISHED = "step_finished"
    RUN_FINISHED = "run_finished"
    RUN_ERROR = "run_error"
    APPROVAL_REQUESTED = "approval_requested"


class RunEvent(_Contract):
    """One thing that happened in a run, for whoever watches it live.

    Written by code only: names, a round, a time and a trace ID. Never text from a posting,
    a resume or a model.
    """

    schema_version: Literal["1"] = "1"
    run_id: str
    type: RunEventType
    step: str | None = Field(
        default=None, max_length=40, description="The step's ID; None for run events."
    )
    detail: str = Field(default="", max_length=120, description='Fixed wording, e.g. "round 2".')
    at: datetime = Field(description="When it happened, in UTC.")
    trace_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{32}$", description="The trace that shows this event."
    )


def _require_distinct_lines(numbers: list[int]) -> None:
    """Two entries for one line would leave open which of them counts."""
    if len(set(numbers)) != len(numbers):
        raise ValueError("A line is listed more than once")
