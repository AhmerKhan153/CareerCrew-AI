"""The steps of the tailoring workflow, as Agent Framework executors.

P2-01 is the skeleton: the Reader makes the placeholder model call from Phase 1 and every other
step returns a fixed value. Later stories replace one step at a time; the step IDs must stay
the same, because a checkpoint names the step each waiting message is for.
"""

import logging
import re
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Never

from agent_framework import Executor, WorkflowContext, handler

from careercrew_contracts import (
    CriticVerdict,
    Importance,
    JobRequirement,
    JobRequirements,
    MatchReport,
    ResumeProfile,
    RunRequest,
    TailorDraft,
)
from careercrew_ports import ChatModel
from careercrew_telemetry import Span, Telemetry, Tracer

logger = logging.getLogger(__name__)

MAX_POSTING_CHARS = 20_000
MAX_ROUNDS = 3

# Keys in the workflow's shared state. Their values are saved in every checkpoint.
RESUME_FILE_KEY = "resume_file"
SUMMARY_KEY = "summary"
RESULT_KEY = "result"

_POSTING_TAG = re.compile(r"<[\s/]*job_posting\s*>", re.IGNORECASE)
_NOT_EXTRACTED = "Not extracted yet: the Reader agent arrives with P2-02."


@dataclass(frozen=True)
class SummaryPrompt:
    """The two prompt texts around the posting: the task before it, a reminder after it."""

    system: str
    reminder: str


class _Step(Executor):
    """A workflow step with a fixed ID and one span per call."""

    STEP_ID = ""

    def __init__(self, tracer: Tracer | None = None) -> None:
        super().__init__(id=self.STEP_ID)
        self._tracer = tracer or Telemetry.disabled().tracer(__name__)

    def _span(self) -> AbstractContextManager[Span]:
        return self._tracer.start_as_current_span(f"step {self.id}")


class ReaderStep(_Step):
    """Step 1. For now: the placeholder summary of the posting, kept as the run's result."""

    STEP_ID = "reader"

    def __init__(
        self, model: ChatModel, prompt: SummaryPrompt, tracer: Tracer | None = None
    ) -> None:
        super().__init__(tracer)
        self._model = model
        self._prompt = prompt

    @handler
    async def read(self, request: RunRequest, ctx: WorkflowContext[JobRequirements]) -> None:
        with self._span():
            if len(request.job_posting) > MAX_POSTING_CHARS:
                logger.info(
                    "Run %s: posting cut to %d characters for the model",
                    request.run_id,
                    MAX_POSTING_CHARS,
                )
            summary = await self._model.complete(
                system=self._prompt.system,
                user=_as_user_message(request.job_posting, self._prompt.reminder),
            )
            ctx.set_state(SUMMARY_KEY, summary)
            ctx.set_state(RESUME_FILE_KEY, request.resume_file)
            placeholder = JobRequirement(requirement=_NOT_EXTRACTED, importance=Importance.MUST)
            await ctx.send_message(
                JobRequirements(
                    run_id=request.run_id, role_title=_NOT_EXTRACTED, requirements=[placeholder]
                )
            )


class ProfileStep(_Step):
    """Step 2 (stub): an empty profile of the resume file."""

    STEP_ID = "profile"

    @handler
    async def profile(
        self, requirements: JobRequirements, ctx: WorkflowContext[ResumeProfile]
    ) -> None:
        with self._span():
            resume_file = _text_state(ctx.get_state(RESUME_FILE_KEY), RESUME_FILE_KEY)
            await ctx.send_message(
                ResumeProfile(run_id=requirements.run_id, resume_file=resume_file)
            )


class MatchStep(_Step):
    """Step 3 (stub): a report with no matches and no gaps."""

    STEP_ID = "match"

    @handler
    async def match(self, profile: ResumeProfile, ctx: WorkflowContext[MatchReport]) -> None:
        with self._span():
            await ctx.send_message(MatchReport(run_id=profile.run_id))


class TailorStep(_Step):
    """Step 4 (stub): an empty draft, and another one for each rejection."""

    STEP_ID = "tailor"

    @handler
    async def first_draft(self, report: MatchReport, ctx: WorkflowContext[TailorDraft]) -> None:
        with self._span():
            await ctx.send_message(TailorDraft(run_id=report.run_id, round=1))

    @handler
    async def next_draft(self, verdict: CriticVerdict, ctx: WorkflowContext[TailorDraft]) -> None:
        with self._span():
            await ctx.send_message(TailorDraft(run_id=verdict.run_id, round=verdict.round + 1))


class CriticStep(_Step):
    """Step 5 (stub): approves every draft from round `approve_from_round` on."""

    STEP_ID = "critic"

    def __init__(self, approve_from_round: int = 1, tracer: Tracer | None = None) -> None:
        super().__init__(tracer)
        self._approve_from_round = approve_from_round

    @handler
    async def review(self, draft: TailorDraft, ctx: WorkflowContext[CriticVerdict]) -> None:
        with self._span():
            approved = draft.round >= self._approve_from_round
            await ctx.send_message(
                CriticVerdict(run_id=draft.run_id, round=draft.round, approved=approved)
            )


class ApproveStep(_Step):
    """Step 6 (stub): accepts the verdict without asking anyone and ends the run.

    The result is also kept in the workflow state, so the last checkpoint holds it: a run that
    stopped after this step, but before its result was saved, can still be finished.
    """

    STEP_ID = "approve"

    @handler
    async def approve(self, verdict: CriticVerdict, ctx: WorkflowContext[Never, str]) -> None:
        with self._span():
            result = _text_state(ctx.get_state(SUMMARY_KEY), SUMMARY_KEY)
            ctx.set_state(RESULT_KEY, result)
            await ctx.yield_output(result)


def needs_another_round(verdict: CriticVerdict) -> bool:
    """Whether the Tailor gets the draft back: it was rejected and rounds are left."""
    return not verdict.approved and verdict.round < MAX_ROUNDS


@dataclass(frozen=True)
class Steps:
    """The six steps of one workflow. Build a new set for every run."""

    reader: Executor
    profile: Executor
    match: Executor
    tailor: Executor
    critic: Executor
    approve: Executor


def default_steps(model: ChatModel, prompt: SummaryPrompt, tracer: Tracer | None = None) -> Steps:
    return Steps(
        reader=ReaderStep(model, prompt, tracer),
        profile=ProfileStep(tracer),
        match=MatchStep(tracer),
        tailor=TailorStep(tracer),
        critic=CriticStep(tracer=tracer),
        approve=ApproveStep(tracer),
    )


def _text_state(value: object, key: str) -> str:
    """A value an earlier step left in the workflow state; a missing one is a bug, not `"None"`."""
    if not isinstance(value, str):
        raise RuntimeError(f"The workflow state has no text under {key!r}")
    return value


def _as_user_message(job_posting: str, reminder: str) -> str:
    """Wrap the untrusted posting in tags it cannot close itself, so it stays data.

    The reminder comes last: a small model tends to obey whatever it read most recently.
    """
    posting = job_posting[:MAX_POSTING_CHARS]
    # Removing a tag can join the text around it into a new one, so repeat until none is left.
    while _POSTING_TAG.search(posting):
        posting = _POSTING_TAG.sub("", posting)
    return f"<job_posting>\n{posting}\n</job_posting>\n\n{reminder}"
