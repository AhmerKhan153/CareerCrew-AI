import asyncio
import dataclasses
import logging

import pytest
from agent_framework import (
    Executor,
    InMemoryCheckpointStorage,
    WorkflowCheckpoint,
    WorkflowCheckpointException,
)

from careercrew_agents import (
    MAX_POSTING_CHARS,
    MAX_ROUNDS,
    WORKFLOW_NAME,
    CriticStep,
    Matcher,
    Steps,
    Tailor,
    default_steps,
    record,
    resume_tailoring,
    run_tailoring,
    supported_only,
)
from careercrew_agents.steps import CoachStep
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ChangeLog,
    CoachRequest,
    CriticVerdict,
    Importance,
    InterviewQuestion,
    InterviewQuestions,
    JobRequirement,
    JobRequirements,
    LineChange,
    LineEvidence,
    LineVerdict,
    MatchReport,
    RequirementMatch,
    ResumeProfile,
    RunEvent,
    RunEventType,
    RunRequest,
    RunResult,
    SafetyVerdict,
    TailoredResume,
)
from careercrew_ports import (
    ChatModelError,
    CheckpointStoreError,
    CoachError,
    ResumeToolsError,
    RunEventError,
    SafetyCheckError,
)
from careercrew_telemetry import RUN_ID_ATTRIBUTE, SAFETY_FLAGGED_ATTRIBUTE, Tracer, run_scope
from careercrew_telemetry.testing import in_memory_telemetry

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."
RUN = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
REQUIREMENTS = JobRequirements(
    run_id=RUN.run_id,
    role_title="Cloud AI Engineer",
    requirements=[JobRequirement(requirement="Python", importance=Importance.MUST)],
)
RESULT = RunResult(
    run_id=RUN.run_id,
    resume=TailoredResume(run_id=RUN.run_id, resume_id="resume-1", round=1),
    interview=InterviewQuestions(run_id=RUN.run_id),
).model_dump_json()
# What a run ends with when the fake Critic approves in round 3 at the earliest.
RESULT_ROUND_3 = RESULT.replace('"round":1', '"round":3')
ALL_STEPS = [
    "safety check",
    "step reader",
    "step profile",
    "step match",
    "step tailor",
    "step critic",
]


class FakeModel:
    """Stands in for the Reader agent, the only step that calls a model."""

    def __init__(self, error: ChatModelError | None = None) -> None:
        self.calls = 0
        self._error = error

    async def extract(self, request: RunRequest) -> JobRequirements:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return REQUIREMENTS


class FakeSafety:
    def __init__(
        self, verdict: SafetyVerdict | None = None, error: SafetyCheckError | None = None
    ) -> None:
        self.checked: list[str] = []
        self._verdict = verdict or SafetyVerdict(flagged=False)
        self._error = error

    async def check(self, text: str) -> SafetyVerdict:
        self.checked.append(text)
        if self._error is not None:
            raise self._error
        return self._verdict


class FakeProfiler:
    """Stands in for reading and storing the resume; remembers the files it was asked for."""

    def __init__(self) -> None:
        self.files: list[str] = []

    async def profile(self, resume_file: str) -> str:
        self.files.append(resume_file)
        return "resume-1"


class FakeMatcher:
    """Stands in for searching the resume: every requirement is a gap."""

    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        return MatchReport(
            run_id=requirements.run_id, resume_id=resume_id, gaps=requirements.requirements
        )


class FakeTailor:
    """Stands in for rewording the resume: a draft without changes, one round after the other."""

    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        return TailoredResume(run_id=report.run_id, resume_id=report.resume_id, round=1)

    async def next_draft(
        self,
        requirements: JobRequirements,
        report: MatchReport,
        previous: TailoredResume,
        verdict: CriticVerdict,
    ) -> TailoredResume:
        return previous.model_copy(update={"round": previous.round + 1})


class FakeCritic:
    """Stands in for judging a draft: approves every draft from round `approve_from_round` on."""

    def __init__(self, approve_from_round: int = 1) -> None:
        self._approve_from_round = approve_from_round

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        return CriticVerdict(
            run_id=draft.run_id,
            resume_id=draft.resume_id,
            round=draft.round,
            approved=draft.round >= self._approve_from_round,
        )


class FakeCoach:
    """Stands in for the Interview Coach: no questions."""

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        return InterviewQuestions(run_id=request.run_id)


class WorkerKilled(BaseException):
    """Stands in for the process dying. Not an `Exception`: nothing may catch and handle it."""


class KilledAfter(InMemoryCheckpointStorage):
    """Keeps checkpoints like the real store; the process dies right after the `saves`-th."""

    def __init__(self, saves: int) -> None:
        super().__init__()
        self._saves_left = saves

    async def save(self, checkpoint: WorkflowCheckpoint) -> str:
        checkpoint_id = await super().save(checkpoint)
        self._saves_left -= 1
        if self._saves_left == 0:
            raise WorkerKilled
        return checkpoint_id


# One checkpoint when the run starts, then one after each step: the third is Profile's.
AFTER_PROFILE = 3


class StoreDownError(WorkflowCheckpointException, CheckpointStoreError):
    """What an adapter raises for an outage: both the framework's error and the port's."""


class UnreachableCheckpoints(InMemoryCheckpointStorage):
    async def get_latest(self, *, workflow_name: str) -> WorkflowCheckpoint | None:
        raise StoreDownError("Could not reach Dapr: ConnectError")


class InvalidCheckpoints(InMemoryCheckpointStorage):
    """Its latest checkpoint cannot be read, as after a contract changed shape."""

    async def get_latest(self, *, workflow_name: str) -> WorkflowCheckpoint | None:
        raise WorkflowCheckpointException("A checkpoint saved for run x is not valid")


def _steps(
    model: FakeModel,
    tracer: Tracer | None = None,
    safety: FakeSafety | None = None,
    profiler: FakeProfiler | None = None,
    matcher: Matcher | None = None,
    tailor: Tailor | None = None,
    **replaced: Executor,
) -> Steps:
    steps = default_steps(
        safety or FakeSafety(),
        model,
        profiler or FakeProfiler(),
        matcher or FakeMatcher(),
        tailor or FakeTailor(),
        FakeCritic(),
        FakeCoach(),
        tracer,
    )
    return dataclasses.replace(steps, **replaced)


def test_a_run_visits_every_step_in_order_and_returns_the_result() -> None:
    telemetry, spans = in_memory_telemetry()
    model = FakeModel()

    async def run() -> str:
        with run_scope(RUN.run_id):
            steps = _steps(model, telemetry.tracer("test"))
            return await run_tailoring(RUN, steps, InMemoryCheckpointStorage())

    assert asyncio.run(run()) == RESULT
    finished = spans.get_finished_spans()
    assert [span.name for span in finished] == [
        *ALL_STEPS,
        "step approve",
        "step export",
        "step coach",
    ]
    for span in finished:
        assert span.attributes is not None
        assert span.attributes[RUN_ID_ATTRIBUTE] == RUN.run_id
        assert POSTING not in span.to_json()


def test_a_rejected_draft_goes_back_to_the_tailor() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    steps = _steps(FakeModel(), tracer, critic=CriticStep(FakeCritic(2), tracer))

    asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    assert [span.name for span in spans.get_finished_spans()][4:] == [
        "step tailor",
        "step critic",
        "step tailor",
        "step critic",
        "step approve",
        "step export",
        "step coach",
    ]


def test_the_resume_id_and_the_round_travel_through_the_tailor_critic_loop() -> None:
    # Start, Reader, Profile, Match, then Tailor and Critic twice: the eighth is the Critic's.
    checkpoints = KilledAfter(saves=8)
    steps = _steps(FakeModel(), critic=CriticStep(FakeCritic(3)))

    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, steps, checkpoints))

    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    (message,) = latest.messages["critic"]
    assert message.data == CriticVerdict(
        run_id=RUN.run_id, resume_id="resume-1", round=2, approved=False
    )


def test_the_loop_stops_after_the_last_round_even_without_approval() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    steps = _steps(FakeModel(), tracer, critic=CriticStep(FakeCritic(99), tracer))

    result = asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    names = [span.name for span in spans.get_finished_spans()]
    assert result == RESULT_ROUND_3
    assert names.count("step tailor") == names.count("step critic") == MAX_ROUNDS
    assert names[-3:] == ["step approve", "step export", "step coach"]


def test_an_interrupted_run_resumes_from_its_last_checkpoint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    model = FakeModel()
    checkpoints = KilledAfter(saves=AFTER_PROFILE)

    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model, tracer), checkpoints))
    assert model.calls == 1
    spans.clear()

    with caplog.at_level(logging.INFO, logger="careercrew_agents.workflow"):
        # A restarted Worker: new step objects, the same checkpoint store.
        result = asyncio.run(run_tailoring(RUN, _steps(model, tracer), checkpoints))

    assert result == RESULT
    assert model.calls == 1
    assert [span.name for span in spans.get_finished_spans()] == [
        "step match",
        "step tailor",
        "step critic",
        "step approve",
        "step export",
        "step coach",
    ]
    assert f"Run {RUN.run_id}: resuming from the checkpoint after profile" in caplog.text


def test_a_run_whose_steps_all_finished_returns_the_saved_result() -> None:
    model = FakeModel()
    checkpoints = InMemoryCheckpointStorage()
    asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))

    again = asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))

    assert again == RESULT
    assert model.calls == 1


def test_a_model_failure_is_passed_on_and_can_be_tried_again() -> None:
    checkpoints = InMemoryCheckpointStorage()
    failing = FakeModel(error=ChatModelError("Could not reach the model: APITimeoutError"))

    with pytest.raises(ChatModelError, match="APITimeoutError"):
        asyncio.run(run_tailoring(RUN, _steps(failing), checkpoints))

    working = FakeModel()
    assert asyncio.run(run_tailoring(RUN, _steps(working), checkpoints)) == RESULT
    assert working.calls == 1


def test_an_unreachable_checkpoint_store_is_passed_on_before_any_step_runs() -> None:
    model = FakeModel()

    with pytest.raises(CheckpointStoreError, match="ConnectError"):
        asyncio.run(run_tailoring(RUN, _steps(model), UnreachableCheckpoints()))

    assert model.calls == 0


def test_a_checkpoint_that_cannot_be_read_starts_the_run_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel()

    with caplog.at_level(logging.WARNING, logger="careercrew_agents.workflow"):
        result = asyncio.run(run_tailoring(RUN, _steps(model), InvalidCheckpoints()))

    assert result == RESULT
    assert model.calls == 1
    assert "starting again" in caplog.text


def test_a_run_killed_before_the_reader_finished_resumes_at_the_first_step(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel()
    checkpoints = KilledAfter(saves=1)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))
    assert model.calls == 0

    with caplog.at_level(logging.INFO, logger="careercrew_agents.workflow"):
        assert asyncio.run(run_tailoring(RUN, _steps(model), checkpoints)) == RESULT

    assert model.calls == 1
    assert "resuming from the checkpoint at the first step" in caplog.text


def test_a_run_killed_inside_the_tailor_critic_loop_resumes_in_the_same_round() -> None:
    telemetry, spans = in_memory_telemetry()
    tracer = telemetry.tracer("test")
    model = FakeModel()

    def steps() -> Steps:
        return _steps(model, tracer, critic=CriticStep(FakeCritic(3), tracer))

    # Start, Reader, Profile, Match, Tailor (round 1), Critic (rejects), Tailor (round 2).
    checkpoints = KilledAfter(saves=7)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, steps(), checkpoints))
    spans.clear()

    assert asyncio.run(run_tailoring(RUN, steps(), checkpoints)) == RESULT_ROUND_3

    assert model.calls == 1
    assert [span.name for span in spans.get_finished_spans()] == [
        "step critic",
        "step tailor",
        "step critic",
        "step approve",
        "step export",
        "step coach",
    ]


def test_a_step_that_finds_its_state_missing_fails_instead_of_inventing_a_result() -> None:
    checkpoints = KilledAfter(saves=AFTER_PROFILE)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(FakeModel()), checkpoints))
    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    del latest.state["requirements"]
    asyncio.run(checkpoints.save(latest))

    with pytest.raises(RuntimeError, match="requirements"):
        asyncio.run(run_tailoring(RUN, _steps(FakeModel()), checkpoints))


def test_a_checkpoint_from_a_different_workflow_shape_is_not_resumed() -> None:
    model = FakeModel()
    checkpoints = KilledAfter(saves=AFTER_PROFILE)
    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(model), checkpoints))
    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    latest.graph_signature_hash = "an-older-version-of-the-workflow"
    asyncio.run(checkpoints.save(latest))

    assert asyncio.run(run_tailoring(RUN, _steps(model), checkpoints)) == RESULT
    assert model.calls == 2


def test_the_posting_is_checked_before_the_reader_sees_it() -> None:
    order: list[str] = []

    class Safety(FakeSafety):
        async def check(self, text: str) -> SafetyVerdict:
            order.append("safety")
            return await super().check(text)

    class Model(FakeModel):
        async def extract(self, request: RunRequest) -> JobRequirements:
            order.append("reader")
            return await super().extract(request)

    safety = Safety()
    asyncio.run(run_tailoring(RUN, _steps(Model(), safety=safety), InMemoryCheckpointStorage()))

    assert order == ["safety", "reader"]
    assert safety.checked == [POSTING]


def test_a_flagged_posting_is_still_read_and_the_flag_is_recorded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry, spans = in_memory_telemetry()
    model = FakeModel()
    safety = FakeSafety(SafetyVerdict(flagged=True, category="S1"))
    checkpoints = InMemoryCheckpointStorage()

    with caplog.at_level(logging.WARNING, logger="careercrew_agents.steps"):
        steps = _steps(model, telemetry.tracer("test"), safety)
        result = asyncio.run(run_tailoring(RUN, steps, checkpoints))

    assert result == RESULT
    assert model.calls == 1
    check = next(span for span in spans.get_finished_spans() if span.name == "safety check")
    assert check.attributes is not None
    assert check.attributes[SAFETY_FLAGGED_ATTRIBUTE] is True
    assert f"Run {RUN.run_id}: the safety check flagged the posting (S1)" in caplog.text
    assert POSTING not in caplog.text
    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    assert latest.state["safety"] == SafetyVerdict(flagged=True, category="S1")


def test_a_clean_posting_is_recorded_as_not_flagged() -> None:
    telemetry, spans = in_memory_telemetry()

    steps = _steps(FakeModel(), telemetry.tracer("test"))
    asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    check = next(span for span in spans.get_finished_spans() if span.name == "safety check")
    assert check.attributes is not None
    assert check.attributes[SAFETY_FLAGGED_ATTRIBUTE] is False


def test_a_posting_that_cannot_be_checked_is_not_read() -> None:
    model = FakeModel()
    safety = FakeSafety(error=SafetyCheckError("Could not reach the safety model: TimeoutError"))

    with pytest.raises(SafetyCheckError):
        asyncio.run(run_tailoring(RUN, _steps(model, safety=safety), InMemoryCheckpointStorage()))

    assert model.calls == 0


def test_only_the_checked_part_of_a_long_posting_is_what_the_reader_gets() -> None:
    safety = FakeSafety()
    long_run = RunRequest(resume_file="resumes/me.pdf", job_posting="x" * 30_000)

    asyncio.run(
        run_tailoring(long_run, _steps(FakeModel(), safety=safety), InMemoryCheckpointStorage())
    )

    assert safety.checked == ["x" * MAX_POSTING_CHARS]


def test_the_profile_step_profiles_the_runs_resume_file_once() -> None:
    profiler = FakeProfiler()

    result = asyncio.run(
        run_tailoring(RUN, _steps(FakeModel(), profiler=profiler), InMemoryCheckpointStorage())
    )

    assert result == RESULT
    assert profiler.files == [RUN.resume_file]


class RecordingMatcher:
    """Remembers what it was asked and answers with one met requirement."""

    def __init__(self) -> None:
        self.asked: list[tuple[JobRequirements, str]] = []

    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        self.asked.append((requirements, resume_id))
        [first, *rest] = requirements.requirements
        met = RequirementMatch(requirement=first, evidence=[LineEvidence(n=6, score=0.7)])
        return MatchReport(run_id=requirements.run_id, resume_id=resume_id, met=[met], gaps=rest)


# One checkpoint when the run starts, then one after each step: the fourth is Match's.
AFTER_MATCH = 4


def test_the_match_step_matches_the_readers_requirements_against_the_profiled_resume() -> None:
    matcher = RecordingMatcher()

    result = asyncio.run(
        run_tailoring(RUN, _steps(FakeModel(), matcher=matcher), InMemoryCheckpointStorage())
    )

    assert result == RESULT
    assert matcher.asked == [(REQUIREMENTS, "resume-1")]


def test_the_match_step_sends_on_evidence_as_line_numbers_only() -> None:
    checkpoints = KilledAfter(saves=AFTER_MATCH)

    with pytest.raises(WorkerKilled):
        asyncio.run(
            run_tailoring(RUN, _steps(FakeModel(), matcher=RecordingMatcher()), checkpoints)
        )

    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    (message,) = latest.messages["match"]
    report = message.data
    assert isinstance(report, MatchReport)
    assert report.met[0].evidence == [LineEvidence(n=6, score=0.7)]
    assert set(LineEvidence.model_fields) == {"n", "score"}


def test_a_resume_that_cannot_be_searched_stops_the_run() -> None:
    class Unreachable:
        async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
            raise ResumeToolsError("Could not reach the resume tools: ConnectError")

    with pytest.raises(ResumeToolsError, match="ConnectError"):
        asyncio.run(
            run_tailoring(
                RUN, _steps(FakeModel(), matcher=Unreachable()), InMemoryCheckpointStorage()
            )
        )


GOOD = LineChange(n=2, text="Managed PostgreSQL database migrations", reason="Its words")
BAD = LineChange(n=4, text="Led a team of 20 engineers", reason="Its words")
BETTER = LineChange(n=4, text="Coached four junior engineers", reason="Second try")


class ScriptedTailor:
    """Drafts GOOD and BAD first; from then on what `retry` says for line 4. Records its calls."""

    def __init__(self, retry: LineChange | None = BETTER) -> None:
        self._retry = retry
        self.first: list[tuple[JobRequirements, MatchReport]] = []
        self.next: list[tuple[MatchReport, TailoredResume, CriticVerdict]] = []

    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        self.first.append((requirements, report))
        return self._draft(report, 1, [GOOD, BAD])

    async def next_draft(
        self,
        requirements: JobRequirements,
        report: MatchReport,
        previous: TailoredResume,
        verdict: CriticVerdict,
    ) -> TailoredResume:
        self.next.append((report, previous, verdict))
        changes = [GOOD] + ([self._retry] if self._retry else [])
        return self._draft(report, previous.round + 1, changes)

    @staticmethod
    def _draft(report: MatchReport, round_: int, changes: list[LineChange]) -> TailoredResume:
        return TailoredResume(
            run_id=report.run_id,
            resume_id=report.resume_id,
            round=round_,
            change_log=ChangeLog(changes=changes),
        )


class StrictCritic:
    """Supports every change except the wording of `BAD`."""

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        verdicts = [
            LineVerdict(
                n=change.n, supported=change != BAD, reason="" if change != BAD else "No 20"
            )
            for change in draft.change_log.changes
        ]
        return CriticVerdict(
            run_id=draft.run_id,
            resume_id=draft.resume_id,
            round=draft.round,
            approved=all(item.supported for item in verdicts),
            verdicts=verdicts,
        )


def _decided(checkpoints: InMemoryCheckpointStorage, steps: Steps, *rejected: int) -> RunResult:
    """Answer the question a run stopped at, accepting everything but `rejected`."""
    decision = ApprovalDecision(run_id=RUN.run_id, rejected_lines=list(rejected))
    result = asyncio.run(resume_tailoring(decision, steps, checkpoints))
    assert isinstance(result, str)
    return RunResult.model_validate_json(result)


def _tailored(tailor: ScriptedTailor) -> TailoredResume:
    """Run to the owner's question, accept every change, and return the tailored resume."""
    checkpoints = InMemoryCheckpointStorage()

    def steps() -> Steps:
        return _steps(FakeModel(), tailor=tailor, critic=CriticStep(StrictCritic()))

    asked = asyncio.run(run_tailoring(RUN, steps(), checkpoints))
    assert isinstance(asked, ApprovalRequest)
    return _decided(checkpoints, steps()).resume


def _judged(*supported: bool, round_: int = 1, resume_id: str = "resume-1") -> CriticVerdict:
    verdicts = [LineVerdict(n=n, supported=ok) for n, ok in zip((2, 4), supported, strict=False)]
    return CriticVerdict(
        run_id=RUN.run_id,
        resume_id=resume_id,
        round=round_,
        approved=all(supported),
        verdicts=verdicts,
    )


DRAFT = TailoredResume(
    run_id=RUN.run_id, resume_id="resume-1", round=1, change_log=ChangeLog(changes=[GOOD, BAD])
)


def test_only_changes_with_a_supporting_verdict_reach_the_result() -> None:
    assert supported_only(DRAFT, _judged(True, True)).change_log.changes == [GOOD, BAD]
    assert supported_only(DRAFT, _judged(True, False)).change_log.changes == [GOOD]
    # No verdict is no support, whatever `approved` says.
    assert supported_only(DRAFT, _judged()).change_log.changes == []
    assert supported_only(DRAFT, _judged(True)).change_log.changes == [GOOD]


@pytest.mark.parametrize(
    "verdict", [_judged(True, True, round_=2), _judged(True, True, resume_id="x")]
)
def test_a_verdict_about_another_draft_supports_nothing(verdict: CriticVerdict) -> None:
    with pytest.raises(ValueError, match="not about this draft"):
        supported_only(DRAFT, verdict)


def test_a_rejected_change_goes_back_to_the_tailor_with_the_verdict_and_the_draft() -> None:
    tailor = ScriptedTailor()

    result = _tailored(tailor)

    [(requirements, report)] = tailor.first
    assert requirements == REQUIREMENTS
    assert report.resume_id == "resume-1"
    [(again, previous, verdict)] = tailor.next
    assert again == report
    assert previous.change_log.changes == [GOOD, BAD]
    assert [(item.n, item.supported, item.reason) for item in verdict.verdicts] == [
        (2, True, ""),
        (4, False, "No 20"),
    ]
    assert (result.round, result.change_log.changes) == (2, [GOOD, BETTER])


def test_a_change_still_refused_after_the_last_round_is_left_out_of_the_result() -> None:
    tailor = ScriptedTailor(retry=BAD)

    result = _tailored(tailor)

    assert len(tailor.next) == MAX_ROUNDS - 1
    assert (result.round, result.change_log.changes) == (MAX_ROUNDS, [GOOD])
    assert (result.run_id, result.resume_id) == (RUN.run_id, "resume-1")


def test_a_run_killed_between_the_rounds_still_has_its_draft_and_match_report() -> None:
    """The second round needs what the first left in the workflow state."""
    tailor = ScriptedTailor()
    # Start, Reader, Profile, Match, Tailor, Critic: killed after the first verdict.
    checkpoints = KilledAfter(saves=6)
    steps = _steps(FakeModel(), tailor=tailor, critic=CriticStep(StrictCritic()))

    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, steps, checkpoints))
    restarted = ScriptedTailor()
    result = asyncio.run(
        run_tailoring(
            RUN,
            _steps(FakeModel(), tailor=restarted, critic=CriticStep(StrictCritic())),
            checkpoints,
        )
    )

    assert restarted.first == []
    [(report, previous, _)] = restarted.next
    assert (report.resume_id, previous.change_log.changes) == ("resume-1", [GOOD, BAD])
    # The second round's draft has supported changes, so the run now waits for its owner.
    assert isinstance(result, ApprovalRequest)
    assert [(change.n, change.text) for change in result.changes] == [
        (GOOD.n, GOOD.text),
        (BETTER.n, BETTER.text),
    ]


def test_the_profile_step_sends_on_the_resume_id_and_no_resume_text() -> None:
    checkpoints = KilledAfter(saves=AFTER_PROFILE)

    with pytest.raises(WorkerKilled):
        asyncio.run(run_tailoring(RUN, _steps(FakeModel()), checkpoints))

    latest = asyncio.run(checkpoints.get_latest(workflow_name=WORKFLOW_NAME))
    assert latest is not None
    (message,) = latest.messages["profile"]
    assert message.data == ResumeProfile(
        run_id=RUN.run_id, resume_file=RUN.resume_file, resume_id="resume-1"
    )


class RecordingCoach:
    """Remembers what it was asked and answers with one question, or fails with `error`."""

    def __init__(self, error: Exception | None = None) -> None:
        self.asked: list[CoachRequest] = []
        self._error = error

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        self.asked.append(request)
        if self._error is not None:
            raise self._error
        question = InterviewQuestion(gap="Python", question="How have you used Python?")
        return InterviewQuestions(run_id=request.run_id, questions=[question])


def _with_coach(coach: RecordingCoach, tracer: Tracer | None = None) -> RunResult:
    steps = _steps(FakeModel(), tracer, coach=CoachStep(coach, tracer))
    result = asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))
    return RunResult.model_validate_json(result)


def test_the_coach_is_asked_about_the_gaps_and_its_questions_end_up_in_the_result() -> None:
    coach = RecordingCoach()

    result = _with_coach(coach)

    # The fake matcher calls every requirement a gap.
    assert coach.asked == [
        CoachRequest(
            run_id=RUN.run_id, role_title="Cloud AI Engineer", gaps=REQUIREMENTS.requirements
        )
    ]
    assert result.interview is not None
    assert [question.gap for question in result.interview.questions] == ["Python"]
    assert result.resume == TailoredResume(run_id=RUN.run_id, resume_id="resume-1", round=1)


def test_a_coach_that_cannot_be_asked_does_not_cost_the_run_its_tailored_resume(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry, spans = in_memory_telemetry()
    coach = RecordingCoach(CoachError("Could not ask the Coach: ConnectError"))

    with caplog.at_level(logging.WARNING, logger="careercrew_agents.steps"):
        result = _with_coach(coach, telemetry.tracer("test"))

    assert result.interview is None
    assert result.resume.resume_id == "resume-1"
    assert "no interview questions: Could not ask the Coach: ConnectError" in caplog.text
    [step] = [span for span in spans.get_finished_spans() if span.name == "step coach"]
    assert step.attributes is not None
    assert step.attributes["careercrew.coach.answered"] is False


def test_the_coach_step_says_on_its_span_that_the_coach_answered() -> None:
    telemetry, spans = in_memory_telemetry()

    _with_coach(RecordingCoach(), telemetry.tracer("test"))

    [step] = [span for span in spans.get_finished_spans() if span.name == "step coach"]
    assert step.attributes is not None
    assert step.attributes["careercrew.coach.answered"] is True


class MemoryEvents:
    """An event log in a list; with `broken`, every append fails."""

    def __init__(self, *, broken: bool = False) -> None:
        self.events: list[RunEvent] = []
        self._broken = broken

    async def append(self, event: RunEvent) -> None:
        if self._broken:
            raise RunEventError("Could not reach Dapr to save an event")
        self.events.append(event)

    async def read(self, run_id: str) -> list[RunEvent]:
        return [event for event in self.events if event.run_id == run_id]


def _recorded(
    events: MemoryEvents, critic: FakeCritic | None = None, tracer: Tracer | None = None
) -> str:
    steps = default_steps(
        FakeSafety(),
        FakeModel(),
        FakeProfiler(),
        FakeMatcher(),
        FakeTailor(),
        critic or FakeCritic(),
        FakeCoach(),
        tracer,
        events,
    )
    return asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))


def test_every_step_records_that_it_started_and_finished_in_order() -> None:
    events = MemoryEvents()

    _recorded(events)

    assert [(event.type.value, event.step, event.detail) for event in events.events] == [
        ("step_started", "reader", ""),
        ("step_finished", "reader", ""),
        ("step_started", "profile", ""),
        ("step_finished", "profile", ""),
        ("step_started", "match", ""),
        ("step_finished", "match", ""),
        ("step_started", "tailor", "round 1"),
        ("step_finished", "tailor", "round 1"),
        ("step_started", "critic", "round 1"),
        ("step_finished", "critic", "round 1"),
        ("step_started", "approve", "asking"),
        ("step_finished", "approve", "asking"),
        ("step_started", "export", ""),
        ("step_finished", "export", ""),
        ("step_started", "coach", ""),
        ("step_finished", "coach", ""),
    ]
    assert {event.run_id for event in events.events} == {RUN.run_id}


def test_a_second_round_shows_up_as_events_with_its_round() -> None:
    events = MemoryEvents()

    _recorded(events, FakeCritic(approve_from_round=2))

    rounds = [(e.step, e.detail) for e in events.events if e.type is RunEventType.STEP_STARTED]
    assert rounds[3:7] == [
        ("tailor", "round 1"),
        ("critic", "round 1"),
        ("tailor", "round 2"),
        ("critic", "round 2"),
    ]


def test_an_event_names_the_trace_of_its_step_and_carries_no_text_from_the_posting() -> None:
    telemetry, spans = in_memory_telemetry()
    events = MemoryEvents()

    _recorded(events, tracer=telemetry.tracer("test"))

    by_step = {
        span.name: format(span.context.trace_id, "032x") for span in spans.get_finished_spans()
    }
    for event in events.events:
        assert event.trace_id == by_step[f"step {event.step}"]
        assert POSTING not in event.model_dump_json()


def test_a_failing_step_leaves_a_started_event_and_no_finished_one() -> None:
    events = MemoryEvents()
    steps = default_steps(
        FakeSafety(),
        FakeModel(error=ChatModelError("Could not reach the model: APITimeoutError")),
        FakeProfiler(),
        FakeMatcher(),
        FakeTailor(),
        FakeCritic(),
        FakeCoach(),
        None,
        events,
    )

    with pytest.raises(ChatModelError):
        asyncio.run(run_tailoring(RUN, steps, InMemoryCheckpointStorage()))

    assert [(event.type.value, event.step) for event in events.events] == [
        ("step_started", "reader")
    ]


def test_an_event_log_that_cannot_be_written_does_not_fail_the_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="careercrew_agents.events"):
        result = _recorded(MemoryEvents(broken=True))

    assert result == RESULT
    assert "an event was not recorded: Could not reach Dapr" in caplog.text


def test_an_event_there_is_no_room_for_is_dropped_and_not_logged_with_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    events = MemoryEvents()

    with caplog.at_level(logging.WARNING, logger="careercrew_agents.events"):
        asyncio.run(
            record(events, RUN.run_id, RunEventType.RUN_ERROR, detail="SECRET " + "x" * 200)
        )

    assert events.events == []
    assert "not a valid RunEvent" in caplog.text
    assert "SECRET" not in caplog.text
