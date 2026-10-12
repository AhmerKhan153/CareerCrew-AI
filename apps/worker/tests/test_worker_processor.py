import asyncio
import logging

import pytest

from careercrew_contracts import (
    CoachRequest,
    CriticVerdict,
    Importance,
    InterviewQuestions,
    JobRequirement,
    JobRequirements,
    MatchReport,
    RunEvent,
    RunEventType,
    RunRequest,
    RunResult,
    RunState,
    RunStatus,
    SafetyVerdict,
    TailoredResume,
)
from careercrew_ports import (
    ChatModelError,
    DocumentReadError,
    EmbeddingError,
    FileStoreError,
    ResumeStoreError,
    ResumeToolsError,
    RunStateError,
    SafetyCheckError,
)
from careercrew_worker.processor import process_run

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


class FakeReader:
    """Returns canned requirements (or raises) and records what it was asked."""

    def __init__(self, error: ChatModelError | None = None) -> None:
        self.calls: list[RunRequest] = []
        self._error = error

    async def extract(self, request: RunRequest) -> JobRequirements:
        self.calls.append(request)
        if self._error is not None:
            raise self._error
        return REQUIREMENTS


class FakeSafety:
    def __init__(self, flagged: bool = False, error: SafetyCheckError | None = None) -> None:
        self.checked: list[str] = []
        self._flagged = flagged
        self._error = error

    async def check(self, text: str) -> SafetyVerdict:
        self.checked.append(text)
        if self._error is not None:
            raise self._error
        return SafetyVerdict(flagged=self._flagged, category="S1" if self._flagged else None)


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


class FakeStore:
    """Keeps states in memory and remembers every save in order."""

    def __init__(self, existing: RunState | None = None) -> None:
        self.saved: list[RunState] = []
        self._states = {existing.run_id: existing} if existing else {}

    async def save(self, state: RunState) -> None:
        self.saved.append(state)
        self._states[state.run_id] = state

    async def get(self, run_id: str) -> RunState | None:
        return self._states.get(run_id)


class FailsOnSave:
    """Works until the save numbered `failing_save` (1-based), which raises."""

    def __init__(self, failing_save: int) -> None:
        self.saved: list[RunState] = []
        self._failing_save = failing_save

    async def save(self, state: RunState) -> None:
        if len(self.saved) + 1 == self._failing_save:
            raise RunStateError("sidecar unreachable")
        self.saved.append(state)

    async def get(self, run_id: str) -> RunState | None:
        return None


class BrokenStore:
    async def save(self, state: RunState) -> None:
        raise RunStateError("sidecar unreachable")

    async def get(self, run_id: str) -> RunState | None:
        raise RunStateError("sidecar unreachable")


def test_saves_running_then_succeeded_with_the_tailored_resume_as_the_result() -> None:
    reader, safety, store = FakeReader(), FakeSafety(), FakeStore()

    asyncio.run(
        process_run(
            RUN,
            safety,
            reader,
            FakeProfiler(),
            FakeMatcher(),
            FakeTailor(),
            FakeCritic(),
            FakeCoach(),
            store,
        )
    )

    assert store.saved == [
        RunState(run_id=RUN.run_id, status=RunStatus.RUNNING),
        RunState(run_id=RUN.run_id, status=RunStatus.SUCCEEDED, result=RESULT),
    ]
    assert store.saved[-1].result is not None
    tailored = RunResult.model_validate_json(store.saved[-1].result).resume
    assert (tailored.run_id, tailored.resume_id) == (RUN.run_id, "resume-1")
    assert safety.checked == [POSTING]
    assert reader.calls == [RUN]


def test_a_flagged_posting_still_succeeds_with_valid_requirements(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reader, store = FakeReader(), FakeStore()

    with caplog.at_level(logging.WARNING):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(flagged=True),
                reader,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                store,
            )
        )

    assert store.saved[-1].status is RunStatus.SUCCEEDED
    assert len(reader.calls) == 1
    assert "the safety check flagged the posting (S1)" in caplog.text
    assert POSTING not in caplog.text


def test_a_failed_safety_check_fails_the_run_before_any_model_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reader, store = FakeReader(), FakeStore()
    safety = FakeSafety(error=SafetyCheckError("Could not reach the safety model: APITimeoutError"))

    with caplog.at_level(logging.WARNING, logger="careercrew_worker.processor"):
        asyncio.run(
            process_run(
                RUN,
                safety,
                reader,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                store,
            )
        )

    assert store.saved[-1] == RunState(
        run_id=RUN.run_id,
        status=RunStatus.FAILED,
        error="Could not reach the safety model: APITimeoutError",
    )
    assert reader.calls == []
    assert RUN.run_id in caplog.text


def test_model_failure_saves_failed_without_leaking_the_posting(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reader = FakeReader(error=ChatModelError("Could not reach the model: APITimeoutError"))
    store = FakeStore()

    with caplog.at_level(logging.WARNING, logger="careercrew_worker.processor"):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                reader,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                store,
            )
        )

    assert store.saved[-1] == RunState(
        run_id=RUN.run_id,
        status=RunStatus.FAILED,
        error="Could not reach the model: APITimeoutError",
    )
    assert RUN.run_id in caplog.text
    assert POSTING not in caplog.text


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.FAILED])
def test_a_finished_run_is_skipped_when_delivered_again(status: RunStatus) -> None:
    reader, safety = FakeReader(), FakeSafety()
    store = FakeStore(existing=RunState(run_id=RUN.run_id, status=status))

    asyncio.run(
        process_run(
            RUN,
            safety,
            reader,
            FakeProfiler(),
            FakeMatcher(),
            FakeTailor(),
            FakeCritic(),
            FakeCoach(),
            store,
        )
    )

    assert reader.calls == []
    assert safety.checked == []
    assert store.saved == []


@pytest.mark.parametrize("status", [RunStatus.QUEUED, RunStatus.RUNNING])
def test_an_unfinished_run_is_processed_when_delivered(status: RunStatus) -> None:
    reader = FakeReader()
    store = FakeStore(existing=RunState(run_id=RUN.run_id, status=status))

    asyncio.run(
        process_run(
            RUN,
            FakeSafety(),
            reader,
            FakeProfiler(),
            FakeMatcher(),
            FakeTailor(),
            FakeCritic(),
            FakeCoach(),
            store,
        )
    )

    assert len(reader.calls) == 1
    assert store.saved[-1].status is RunStatus.SUCCEEDED


def test_state_store_failure_is_raised_and_nothing_is_checked_or_read() -> None:
    reader, safety = FakeReader(), FakeSafety()

    with pytest.raises(RunStateError):
        asyncio.run(
            process_run(
                RUN,
                safety,
                reader,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                BrokenStore(),
            )
        )

    assert reader.calls == []
    assert safety.checked == []


def test_failure_to_save_the_result_is_raised_so_the_run_is_delivered_again() -> None:
    store = FailsOnSave(failing_save=2)

    with pytest.raises(RunStateError):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                FakeReader(),
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                store,
            )
        )

    assert [state.status for state in store.saved] == [RunStatus.RUNNING]


def test_failure_to_save_a_model_failure_is_raised_too() -> None:
    reader = FakeReader(error=ChatModelError("Could not reach the model: APITimeoutError"))

    with pytest.raises(RunStateError):
        asyncio.run(
            process_run(
                RUN,
                FakeSafety(),
                reader,
                FakeProfiler(),
                FakeMatcher(),
                FakeTailor(),
                FakeCritic(),
                FakeCoach(),
                FailsOnSave(failing_save=2),
            )
        )


class FailingProfiler:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def profile(self, resume_file: str) -> str:
        raise self._error


@pytest.mark.parametrize(
    "error",
    [
        DocumentReadError("The resume file was not found"),
        FileStoreError("Dapr refused to read a file: HTTP 500 ERR_INVOKE_OUTPUT_BINDING"),
        EmbeddingError("Could not reach the embedding model: APIConnectionError"),
        ResumeStoreError("Could not store resume 9f2c: ServerSelectionTimeoutError"),
    ],
)
def test_a_resume_that_cannot_be_profiled_fails_the_run_with_the_reason(error: Exception) -> None:
    store = FakeStore()

    asyncio.run(
        process_run(
            RUN,
            FakeSafety(),
            FakeReader(),
            FailingProfiler(error),
            FakeMatcher(),
            FakeTailor(),
            FakeCritic(),
            FakeCoach(),
            store,
        )
    )

    assert store.saved[-1] == RunState(run_id=RUN.run_id, status=RunStatus.FAILED, error=str(error))


class FailingMatcher:
    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        raise ResumeToolsError("Could not reach the resume tools: ConnectError")


def test_a_resume_that_cannot_be_searched_fails_the_run_with_the_reason() -> None:
    store = FakeStore()

    asyncio.run(
        process_run(
            RUN,
            FakeSafety(),
            FakeReader(),
            FakeProfiler(),
            FailingMatcher(),
            FakeTailor(),
            FakeCritic(),
            FakeCoach(),
            store,
        )
    )

    assert store.saved[-1] == RunState(
        run_id=RUN.run_id,
        status=RunStatus.FAILED,
        error="Could not reach the resume tools: ConnectError",
    )


class FailingTailor(FakeTailor):
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        raise self._error


class FailingCritic:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        raise self._error


@pytest.mark.parametrize(
    "error",
    [
        ChatModelError("Could not reach the model: APITimeoutError"),
        ResumeToolsError("Could not reach the resume tools: ConnectError"),
    ],
)
@pytest.mark.parametrize("failing", ["tailor", "critic"])
def test_a_tailor_or_critic_that_cannot_work_fails_the_run_with_the_reason(
    failing: str, error: Exception
) -> None:
    store = FakeStore()
    tailor = FailingTailor(error) if failing == "tailor" else FakeTailor()
    critic = FailingCritic(error) if failing == "critic" else FakeCritic()

    asyncio.run(
        process_run(
            RUN,
            FakeSafety(),
            FakeReader(),
            FakeProfiler(),
            FakeMatcher(),
            tailor,
            critic,
            FakeCoach(),
            store,
        )
    )

    assert store.saved[-1] == RunState(run_id=RUN.run_id, status=RunStatus.FAILED, error=str(error))


class MemoryEvents:
    def __init__(self) -> None:
        self.events: list[RunEvent] = []

    async def append(self, event: RunEvent) -> None:
        self.events.append(event)

    async def read(self, run_id: str) -> list[RunEvent]:
        return list(self.events)


def _process(events: MemoryEvents, store: FakeStore, tailor: object | None = None) -> None:
    asyncio.run(
        process_run(
            RUN,
            FakeSafety(),
            FakeReader(),
            FakeProfiler(),
            FakeMatcher(),
            tailor or FakeTailor(),  # type: ignore[arg-type]
            FakeCritic(),
            FakeCoach(),
            store,
            events=events,
        )
    )


def test_a_run_is_recorded_from_its_start_through_every_step_to_its_end() -> None:
    events = MemoryEvents()

    _process(events, FakeStore())

    kinds = [event.type for event in events.events]
    assert (kinds[0], kinds[-1]) == (RunEventType.RUN_STARTED, RunEventType.RUN_FINISHED)
    assert kinds.count(RunEventType.STEP_STARTED) == kinds.count(RunEventType.STEP_FINISHED) == 7


def test_a_failed_run_ends_with_an_error_event_that_gives_the_saved_reason() -> None:
    events = MemoryEvents()
    error = ChatModelError("Could not reach the model: APITimeoutError")

    _process(events, FakeStore(), FailingTailor(error))

    last = events.events[-1]
    assert (last.type, last.detail) == (RunEventType.RUN_ERROR, str(error))
    assert RunEventType.RUN_FINISHED not in [event.type for event in events.events]


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.FAILED])
def test_a_repeated_delivery_of_a_finished_run_records_nothing(status: RunStatus) -> None:
    events = MemoryEvents()

    _process(events, FakeStore(existing=RunState(run_id=RUN.run_id, status=status)))

    assert events.events == []


def test_a_long_failure_reason_is_cut_to_fit_the_event_and_the_run_still_ends_failed() -> None:
    events = MemoryEvents()
    store = FakeStore()
    error = ResumeToolsError("The resume tool search_resume failed: " + "x" * 200)

    _process(events, store, FailingTailor(error))

    assert store.saved[-1].status is RunStatus.FAILED
    last = events.events[-1]
    assert (last.type, last.detail) == (RunEventType.RUN_ERROR, str(error)[:120])
