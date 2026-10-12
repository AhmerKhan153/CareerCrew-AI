"""The steps of the tailoring workflow, as Agent Framework executors.

Reader: a safety check on the posting, then the tool-less Reader agent. Profile stores the
resume as searchable lines. Match finds the lines that support each requirement. Tailor rewords
those lines and Critic judges each rewording, for at most `MAX_ROUNDS` rounds. Approve still
asks the run's owner which changes to keep and waits; Export writes them into a copy of the
resume file. Coach asks another agent service for interview questions about the gaps.
The step IDs must stay the same, because a checkpoint names the step each waiting message is
for.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Never

from agent_framework import Executor, WorkflowContext, handler, response_handler

from careercrew_agents.critic import Critic
from careercrew_agents.events import record
from careercrew_agents.export import Exporter, NoExport
from careercrew_agents.match import Matcher
from careercrew_agents.profile import Profiler
from careercrew_agents.reader import MAX_POSTING_CHARS, Reader
from careercrew_agents.tailor import Tailor
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovedResume,
    ChangeLog,
    CoachRequest,
    CriticVerdict,
    ExportedResume,
    InterviewQuestions,
    JobRequirements,
    MatchReport,
    ProposedChange,
    ResumeProfile,
    RunEventType,
    RunRequest,
    RunResult,
    SafetyVerdict,
    TailoredResume,
)
from careercrew_ports import Coach, CoachError, RunEventLog, SafetyCheck
from careercrew_telemetry import (
    COACH_ANSWERED_ATTRIBUTE,
    SAFETY_FLAGGED_ATTRIBUTE,
    Span,
    Telemetry,
    Tracer,
)

logger = logging.getLogger(__name__)

MAX_ROUNDS = 3

# Keys in the workflow's shared state. Their values are saved in every checkpoint.
RESUME_FILE_KEY = "resume_file"
SAFETY_KEY = "safety"
REQUIREMENTS_KEY = "requirements"
REPORT_KEY = "match_report"
DRAFT_KEY = "draft"
RESULT_KEY = "result"


class _Step(Executor):
    """A workflow step with a fixed ID, one span per call and an event when it starts and ends."""

    STEP_ID = ""

    def __init__(self, tracer: Tracer | None = None) -> None:
        super().__init__(id=self.STEP_ID)
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)
        # Set by `default_steps`; without it the step records no events.
        self.events: RunEventLog | None = None

    @asynccontextmanager
    async def _step(self, run_id: str, detail: str = "") -> AsyncIterator[Span]:
        """Run the step's work inside its span, between a started and a finished event.

        A step that raises leaves no finished event: the run's error event says how it ended.
        """
        with self._tracer.start_as_current_span(f"step {self.id}") as span:
            await record(
                self.events, run_id, RunEventType.STEP_STARTED, step=self.id, detail=detail
            )
            yield span
            await record(
                self.events, run_id, RunEventType.STEP_FINISHED, step=self.id, detail=detail
            )


class ReaderStep(_Step):
    """Step 1: check the untrusted posting, then let the Reader agent list what it asks for.

    A flagged posting is still read. The flag is a warning for people; what keeps the run safe
    is that the Reader has no tools and can only return `JobRequirements`. A check that cannot
    be made stops the step: an unchecked posting is not read.
    """

    STEP_ID = "reader"

    def __init__(self, safety: SafetyCheck, reader: Reader, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._safety = safety
        self._reader = reader

    @handler
    async def read(self, request: RunRequest, ctx: WorkflowContext[JobRequirements]) -> None:
        async with self._step(request.run_id):
            ctx.set_state(SAFETY_KEY, await self._check(request))
            requirements = await self._reader.extract(request)
            # Match and Tailor read the requirements from the state.
            ctx.set_state(REQUIREMENTS_KEY, requirements.model_dump_json())
            ctx.set_state(RESUME_FILE_KEY, request.resume_file)
            await ctx.send_message(requirements)

    async def _check(self, request: RunRequest) -> SafetyVerdict:
        with self._tracer.start_as_current_span("safety check") as span:
            verdict = await self._safety.check(request.job_posting[:MAX_POSTING_CHARS])
            span.set_attribute(SAFETY_FLAGGED_ATTRIBUTE, verdict.flagged)
        if verdict.flagged:
            logger.warning(
                "Run %s: the safety check flagged the posting (%s); it is read by an agent "
                "without tools",
                request.run_id,
                verdict.category or "no category",
            )
        return verdict


class ProfileStep(_Step):
    """Step 2: make sure the resume is stored as searchable lines, and say where.

    Only the resume's ID goes on to the next step: the lines stay in the resume store.
    """

    STEP_ID = "profile"

    def __init__(self, profiler: Profiler, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._profiler = profiler

    @handler
    async def profile(
        self, requirements: JobRequirements, ctx: WorkflowContext[ResumeProfile]
    ) -> None:
        async with self._step(requirements.run_id):
            resume_file = _text_state(ctx.get_state(RESUME_FILE_KEY), RESUME_FILE_KEY)
            resume_id = await self._profiler.profile(resume_file)
            await ctx.send_message(
                ResumeProfile(
                    run_id=requirements.run_id, resume_file=resume_file, resume_id=resume_id
                )
            )


class MatchStep(_Step):
    """Step 3: say which of the posting's requirements the stored resume supports.

    The requirements come from the workflow state, where the Reader step left them; the
    resume is the one the Profile step stored. The report points at lines by number only.
    """

    STEP_ID = "match"

    def __init__(self, matcher: Matcher, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._matcher = matcher

    @handler
    async def match(self, profile: ResumeProfile, ctx: WorkflowContext[MatchReport]) -> None:
        async with self._step(profile.run_id):
            report = await self._matcher.match(_requirements(ctx), profile.resume_id)
            await ctx.send_message(report)


class TailorStep(_Step):
    """Step 4: reword resume lines for the posting; after a rejection, try the refused ones again.

    The match report and the latest draft are kept in the workflow state, because a later
    round starts from the Critic's verdict and needs both.
    """

    STEP_ID = "tailor"

    def __init__(self, tailor: Tailor, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._tailor = tailor

    @handler
    async def first_draft(self, report: MatchReport, ctx: WorkflowContext[TailoredResume]) -> None:
        async with self._step(report.run_id, "round 1"):
            ctx.set_state(REPORT_KEY, report.model_dump_json())
            draft = await self._tailor.first_draft(_requirements(ctx), report)
            await self._send(draft, ctx)

    @handler
    async def next_draft(
        self, verdict: CriticVerdict, ctx: WorkflowContext[TailoredResume]
    ) -> None:
        async with self._step(verdict.run_id, f"round {verdict.round + 1}"):
            report = MatchReport.model_validate_json(
                _text_state(ctx.get_state(REPORT_KEY), REPORT_KEY)
            )
            draft = await self._tailor.next_draft(_requirements(ctx), report, _draft(ctx), verdict)
            await self._send(draft, ctx)

    async def _send(self, draft: TailoredResume, ctx: WorkflowContext[TailoredResume]) -> None:
        ctx.set_state(DRAFT_KEY, draft.model_dump_json())
        await ctx.send_message(draft)


class CriticStep(_Step):
    """Step 5: judge every changed line of the draft against the resume's own line."""

    STEP_ID = "critic"

    def __init__(self, critic: Critic, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._critic = critic

    @handler
    async def review(self, draft: TailoredResume, ctx: WorkflowContext[CriticVerdict]) -> None:
        async with self._step(draft.run_id, f"round {draft.round}"):
            await ctx.send_message(await self._critic.review(draft))


class ApproveStep(_Step):
    """Step 6: ask the run's owner which of the supported changes may go into the file, and wait.

    The workflow pauses here: the request is saved in the checkpoint, and the run goes on when
    a decision arrives, however much later and in whichever Worker. A change that is still
    refused by the Critic when the rounds are used up, or that got no verdict, is not offered.
    With nothing to offer there is nothing to ask, and the run goes on at once.
    """

    STEP_ID = "approve"

    @handler
    async def approve(self, verdict: CriticVerdict, ctx: WorkflowContext[ApprovedResume]) -> None:
        async with self._step(verdict.run_id, "asking"):
            draft = supported_only(_draft(ctx), verdict)
            originals = {item.n: item.original for item in verdict.verdicts}
            changes = [
                ProposedChange(
                    n=change.n,
                    original=originals.get(change.n, ""),
                    text=change.text,
                    reason=change.reason,
                )
                for change in draft.change_log.changes
            ]
            if not changes:
                await ctx.send_message(_approved(draft, []))
                return
            request = ApprovalRequest(
                run_id=draft.run_id, resume_id=draft.resume_id, changes=changes
            )
            await ctx.request_info(request, ApprovalDecision)

    @response_handler
    async def decided(
        self,
        asked: ApprovalRequest,
        decision: ApprovalDecision,
        ctx: WorkflowContext[ApprovedResume],
    ) -> None:
        async with self._step(asked.run_id, "decided"):
            if decision.run_id != asked.run_id:
                raise ValueError("The decision is about another run")
            rejected = set(decision.rejected_lines)
            kept = [change for change in asked.changes if change.n not in rejected]
            await ctx.send_message(_approved(_draft(ctx), kept))


class ExportStep(_Step):
    """Step 7: write the accepted changes into a copy of the resume file."""

    STEP_ID = "export"

    def __init__(self, exporter: Exporter, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._exporter = exporter

    @handler
    async def export(self, approved: ApprovedResume, ctx: WorkflowContext[ExportedResume]) -> None:
        async with self._step(approved.run_id):
            resume_file = _text_state(ctx.get_state(RESUME_FILE_KEY), RESUME_FILE_KEY)
            await ctx.send_message(await self._exporter.export(approved, resume_file))


class CoachStep(_Step):
    """Step 8: ask the Interview Coach about the gaps, and end the run with everything.

    The tailored resume is what the run is for, so a Coach that cannot be asked does not fail
    it: the result then carries no interview. The result is also kept in the workflow state,
    so the last checkpoint holds it: a run that stopped after this step, but before its result
    was saved, can still be finished.
    """

    STEP_ID = "coach"

    def __init__(self, coach: Coach, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._coach = coach

    @handler
    async def coach(self, exported: ExportedResume, ctx: WorkflowContext[Never, str]) -> None:
        async with self._step(exported.run_id) as span:
            interview = await self._interview(ctx)
            span.set_attribute(COACH_ANSWERED_ATTRIBUTE, interview is not None)
            result = RunResult(
                run_id=exported.run_id,
                resume=exported.resume,
                docx_file=exported.docx_file,
                lines_not_in_file=exported.lines_not_in_file,
                interview=interview,
            ).model_dump_json()
            ctx.set_state(RESULT_KEY, result)
            await ctx.yield_output(result)

    async def _interview(self, ctx: WorkflowContext[Never, str]) -> InterviewQuestions | None:
        requirements = _requirements(ctx)
        report = MatchReport.model_validate_json(_text_state(ctx.get_state(REPORT_KEY), REPORT_KEY))
        request = CoachRequest(
            run_id=requirements.run_id, role_title=requirements.role_title[:200], gaps=report.gaps
        )
        try:
            return await self._coach.questions(request)
        except CoachError as exc:
            logger.warning("Run %s: no interview questions: %s", requirements.run_id, exc)
            return None


def supported_only(draft: TailoredResume, verdict: CriticVerdict) -> TailoredResume:
    """The draft without the changes its verdict does not support.

    Raises `ValueError` when the verdict is about another draft: a wording nobody judged must
    not reach the result.
    """
    if (verdict.resume_id, verdict.round) != (draft.resume_id, draft.round):
        raise ValueError("The verdict is not about this draft")
    supported = {item.n for item in verdict.verdicts if item.supported}
    kept = [change for change in draft.change_log.changes if change.n in supported]
    if len(kept) < len(draft.change_log.changes):
        logger.info(
            "Run %s: %d of %d changes left out: the Critic did not support them",
            draft.run_id,
            len(draft.change_log.changes) - len(kept),
            len(draft.change_log.changes),
        )
    return draft.model_copy(update={"change_log": ChangeLog(changes=kept)})


def _approved(draft: TailoredResume, changes: list[ProposedChange]) -> ApprovedResume:
    return ApprovedResume(
        run_id=draft.run_id, resume_id=draft.resume_id, round=draft.round, changes=changes
    )


def _requirements(ctx: WorkflowContext[Any, Any]) -> JobRequirements:
    return JobRequirements.model_validate_json(
        _text_state(ctx.get_state(REQUIREMENTS_KEY), REQUIREMENTS_KEY)
    )


def _draft(ctx: WorkflowContext[Any, Any]) -> TailoredResume:
    return TailoredResume.model_validate_json(_text_state(ctx.get_state(DRAFT_KEY), DRAFT_KEY))


def needs_another_round(verdict: CriticVerdict) -> bool:
    """Whether the Tailor gets the draft back: it was rejected and rounds are left."""
    return not verdict.approved and verdict.round < MAX_ROUNDS


@dataclass(frozen=True)
class Steps:
    """The eight steps of one workflow. Build a new set for every run."""

    reader: Executor
    profile: Executor
    match: Executor
    tailor: Executor
    critic: Executor
    approve: Executor
    export: Executor
    coach: Executor


def default_steps(
    safety: SafetyCheck,
    reader: Reader,
    profiler: Profiler,
    matcher: Matcher,
    tailor: Tailor,
    critic: Critic,
    coach: Coach,
    tracer: Tracer | None = None,
    events: RunEventLog | None = None,
    exporter: Exporter | None = None,
) -> Steps:
    """The eight real steps. With `events`, each records when it starts and finishes; without
    an `exporter` no file is written."""
    built: list[_Step] = [
        ReaderStep(safety, reader, tracer),
        ProfileStep(profiler, tracer),
        MatchStep(matcher, tracer),
        TailorStep(tailor, tracer),
        CriticStep(critic, tracer),
        ApproveStep(tracer),
        ExportStep(exporter or NoExport(), tracer),
        CoachStep(coach, tracer),
    ]
    for step in built:
        step.events = events
    return Steps(*built)


def _text_state(value: object, key: str) -> str:
    """A value an earlier step left in the workflow state; a missing one is a bug, not `"None"`."""
    if not isinstance(value, str):
        raise RuntimeError(f"The workflow state has no text under {key!r}")
    return value
