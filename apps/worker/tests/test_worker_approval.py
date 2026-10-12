"""A run that waits for its owner, the decision, and the DOCX that comes out.

The workflow, the checkpoint pause and the DOCX writer are real; models, tools and stores are
fakes. The sample resume is the real file the other tests use.
"""

import asyncio
import json
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

import docx
import httpx
import pytest
from docx.oxml.ns import qn

from careercrew_agents import (
    CHECKPOINT_CONTRACTS,
    ResumeExporter,
    in_memory_checkpoints,
    tailored_file,
)
from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ChangeLog,
    CoachRequest,
    CriticVerdict,
    Importance,
    InterviewQuestions,
    JobRequirement,
    JobRequirements,
    LineChange,
    LineVerdict,
    MatchReport,
    RunEvent,
    RunEventType,
    RunRequest,
    RunResult,
    RunState,
    RunStatus,
    TailoredResume,
)
from careercrew_dapr.checkpoints import DaprCheckpointStorage
from careercrew_ports import DocumentReadError
from careercrew_worker.docx_writer import DocxResumeWriter
from careercrew_worker.processor import process_decision, process_run

SAMPLE = (Path(__file__).parent / "fixtures" / "sample_resume.docx").read_bytes()
RESUME_FILE = "resumes/sample_resume.docx"
RUN = RunRequest(resume_file=RESUME_FILE, job_posting="Backend Engineer. Must have: PostgreSQL.")

MIGRATIONS = "Managed PostgreSQL schema migrations with zero downtime"
MENTORING = "Mentored four junior engineers through code reviews and pairing"
NEW_MIGRATIONS = "Managed PostgreSQL database migrations with zero downtime"
NEW_MENTORING = "Coached four junior engineers through code reviews and pairing"
CHANGES = [
    LineChange(n=2, text=NEW_MIGRATIONS, reason="The posting's words"),
    LineChange(n=4, text=NEW_MENTORING, reason="The posting's words"),
]
ORIGINALS = {2: MIGRATIONS, 4: MENTORING}


class Fakes:
    """Every collaborator of a run, as fakes that agree on one draft with two changes."""

    def __init__(self, originals: dict[int, str] | None = None) -> None:
        self.states: dict[str, RunState] = {}
        self.saved: list[RunState] = []
        self.files: dict[str, bytes] = {RESUME_FILE: SAMPLE}
        self.events: list[RunEvent] = []
        self.drafts = 0
        self._originals = ORIGINALS if originals is None else originals
        self.checkpoints = in_memory_checkpoints()

    # safety, reader, profiler, matcher
    async def check(self, text: str) -> object:
        from careercrew_contracts import SafetyVerdict

        return SafetyVerdict(flagged=False)

    async def extract(self, request: RunRequest) -> JobRequirements:
        gap = JobRequirement(requirement="PostgreSQL", importance=Importance.MUST)
        return JobRequirements(run_id=request.run_id, role_title="Engineer", requirements=[gap])

    async def profile(self, resume_file: str) -> str:
        return "resume-1"

    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        return MatchReport(run_id=requirements.run_id, resume_id=resume_id)

    # tailor, critic, coach
    async def first_draft(
        self, requirements: JobRequirements, report: MatchReport
    ) -> TailoredResume:
        self.drafts += 1
        return TailoredResume(
            run_id=report.run_id,
            resume_id=report.resume_id,
            round=1,
            change_log=ChangeLog(changes=CHANGES),
        )

    async def next_draft(self, *_: object) -> TailoredResume:
        raise AssertionError("the Critic supports everything here")

    async def review(self, draft: TailoredResume) -> CriticVerdict:
        verdicts = [
            LineVerdict(n=c.n, supported=True, original=self._originals.get(c.n, ""))
            for c in draft.change_log.changes
        ]
        return CriticVerdict(
            run_id=draft.run_id,
            resume_id=draft.resume_id,
            round=draft.round,
            approved=True,
            verdicts=verdicts,
        )

    async def questions(self, request: CoachRequest) -> InterviewQuestions:
        return InterviewQuestions(run_id=request.run_id)

    # run states, file store, event log
    async def save(self, state: RunState) -> None:
        self.saved.append(state)
        self.states[state.run_id] = state

    async def get(self, run_id: str) -> RunState | None:
        return self.states.get(run_id)

    async def read(self, key: str) -> bytes | None:  # the file store's read
        return self.files.get(key)

    async def write(self, key: str, content: bytes) -> None:
        self.files[key] = content

    async def append(self, event: RunEvent) -> None:
        self.events.append(event)

    def collaborators(self) -> tuple[object, ...]:
        return (self, self, self, self, self, self, self, self)

    def surroundings(self) -> dict[str, object]:
        log = _Log(self.events)
        exporter = ResumeExporter(self, DocxResumeWriter())  # type: ignore[arg-type]
        return {"checkpoints": self.checkpoints, "events": log, "exporter": exporter}


class _Log:
    def __init__(self, events: list[RunEvent]) -> None:
        self._events = events

    async def append(self, event: RunEvent) -> None:
        self._events.append(event)

    async def read(self, run_id: str) -> list[RunEvent]:
        return list(self._events)


def _start(fakes: Fakes) -> RunState:
    asyncio.run(process_run(RUN, *fakes.collaborators(), **fakes.surroundings()))  # type: ignore[arg-type]
    return fakes.states[RUN.run_id]


def _decide(fakes: Fakes, *rejected: int) -> RunState:
    decision = ApprovalDecision(run_id=RUN.run_id, rejected_lines=list(rejected))
    asyncio.run(process_decision(decision, *fakes.collaborators(), **fakes.surroundings()))  # type: ignore[arg-type]
    return fakes.states[RUN.run_id]


def _paragraphs(content: bytes) -> list[str]:
    return [paragraph.text for paragraph in docx.Document(BytesIO(content)).paragraphs]


def test_a_run_with_supported_changes_waits_and_shows_each_change_next_to_its_original() -> None:
    fakes = Fakes()

    state = _start(fakes)

    assert state.status is RunStatus.WAITING_FOR_APPROVAL
    assert state.result is not None
    asked = ApprovalRequest.model_validate_json(state.result)
    assert [(c.n, c.original, c.text) for c in asked.changes] == [
        (2, MIGRATIONS, NEW_MIGRATIONS),
        (4, MENTORING, NEW_MENTORING),
    ]
    assert fakes.events[-1].type is RunEventType.APPROVAL_REQUESTED
    assert tailored_file(RUN.run_id) not in fakes.files


def test_a_run_that_waits_is_left_alone_when_it_is_delivered_again() -> None:
    fakes = Fakes()
    _start(fakes)
    saves, events = len(fakes.saved), len(fakes.events)

    _start(fakes)

    assert (len(fakes.saved), len(fakes.events), fakes.drafts) == (saves, events, 1)


def test_accepting_everything_writes_both_changes_into_a_copy_of_the_file() -> None:
    fakes = Fakes()
    _start(fakes)

    state = _decide(fakes)

    assert state.status is RunStatus.SUCCEEDED and state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert result.docx_file == tailored_file(RUN.run_id) == f"tailored/{RUN.run_id}.docx"
    assert result.lines_not_in_file == []
    assert [change.n for change in result.resume.change_log.changes] == [2, 4]
    paragraphs = _paragraphs(fakes.files[result.docx_file])
    assert NEW_MIGRATIONS in paragraphs and NEW_MENTORING in paragraphs
    assert MIGRATIONS not in paragraphs and MENTORING not in paragraphs
    # The original file is untouched, and so is everything that was not changed.
    assert fakes.files[RESUME_FILE] == SAMPLE
    assert "Python, Docker, Kubernetes, Azure" in paragraphs
    assert len(paragraphs) == len(_paragraphs(SAMPLE))


def test_rejecting_a_line_keeps_the_resumes_own_wording_of_it_in_the_file() -> None:
    fakes = Fakes()
    _start(fakes)

    state = _decide(fakes, 4)

    assert state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert [change.n for change in result.resume.change_log.changes] == [2]
    assert result.docx_file is not None
    paragraphs = _paragraphs(fakes.files[result.docx_file])
    assert NEW_MIGRATIONS in paragraphs
    assert NEW_MENTORING not in paragraphs
    assert MENTORING in paragraphs


def test_rejecting_everything_writes_no_file() -> None:
    fakes = Fakes()
    _start(fakes)

    state = _decide(fakes, 2, 4)

    assert state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert (result.docx_file, result.resume.change_log.changes) == (None, [])
    assert list(fakes.files) == [RESUME_FILE]


def test_an_accepted_line_that_is_not_in_the_file_is_reported_and_the_rest_is_written() -> None:
    fakes = Fakes(originals={2: MIGRATIONS, 4: "A line the parser saw differently"})
    _start(fakes)

    state = _decide(fakes)

    assert state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert result.lines_not_in_file == [4]
    assert result.docx_file is not None
    paragraphs = _paragraphs(fakes.files[result.docx_file])
    assert NEW_MIGRATIONS in paragraphs and MENTORING in paragraphs


def test_a_decision_that_is_delivered_twice_changes_nothing_the_second_time() -> None:
    fakes = Fakes()
    _start(fakes)
    first = _decide(fakes, 4)
    saves = len(fakes.saved)

    second = _decide(fakes)  # a different answer, too late

    assert second == first
    assert len(fakes.saved) == saves


def test_a_decision_on_a_run_nobody_knows_is_skipped() -> None:
    fakes = Fakes()

    asyncio.run(
        process_decision(
            ApprovalDecision(run_id="0" * 32),
            *fakes.collaborators(),  # type: ignore[arg-type]
            **fakes.surroundings(),  # type: ignore[arg-type]
        )
    )

    assert fakes.saved == []


def test_a_resume_file_that_is_gone_when_the_decision_comes_fails_the_run_with_the_reason() -> None:
    fakes = Fakes()
    _start(fakes)
    del fakes.files[RESUME_FILE]

    state = _decide(fakes)

    assert (state.status, state.error) == (RunStatus.FAILED, "The resume file was not found")
    assert fakes.events[-1].type is RunEventType.RUN_ERROR


def test_the_writer_keeps_the_look_of_a_line_and_refuses_what_is_not_a_docx() -> None:
    writer = DocxResumeWriter()

    rewritten, missing = asyncio.run(
        writer.rewrite(SAMPLE, [(f"  {MIGRATIONS}  ", NEW_MIGRATIONS), ("Not in the file", "x")])
    )

    assert missing == [1]
    before = docx.Document(BytesIO(SAMPLE)).paragraphs
    after = docx.Document(BytesIO(rewritten)).paragraphs
    index = [p.text for p in before].index(MIGRATIONS)
    assert after[index].text == NEW_MIGRATIONS
    assert after[index].style.name == before[index].style.name
    with pytest.raises(DocumentReadError, match="not a DOCX document"):
        asyncio.run(writer.rewrite(b"not a zip file", [("a", "b")]))


class DaprState:
    """The sidecar's state API over a dict: what Redis keeps while a Worker comes and goes."""

    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            for item in json.loads(request.content):
                self.values[item["key"]] = item["value"]
            return httpx.Response(204)
        key = unquote(request.url.raw_path.decode().removeprefix("/v1.0/state/statestore/"))
        if key not in self.values:
            return httpx.Response(204)
        return httpx.Response(200, json=self.values[key])

    def checkpoints(self) -> DaprCheckpointStorage:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self), base_url="http://dapr.test")
        return DaprCheckpointStorage(client, "statestore", RUN.run_id, CHECKPOINT_CONTRACTS)


def test_a_waiting_run_survives_a_worker_restart_as_json_in_the_state_store() -> None:
    """The pause is in the checkpoint, so another Worker can go on with the decision."""
    dapr = DaprState()
    fakes = Fakes()
    fakes.checkpoints = dapr.checkpoints()
    assert _start(fakes).status is RunStatus.WAITING_FOR_APPROVAL

    # Everything a checkpoint holds went through JSON, the pending question included.
    stored = json.dumps(dapr.values)
    assert "__request__" in stored and "ApprovalDecision" in stored

    restarted = Fakes()
    restarted.states, restarted.files = fakes.states, fakes.files
    restarted.checkpoints = dapr.checkpoints()
    state = _decide(restarted, 4)

    assert state.status is RunStatus.SUCCEEDED and state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert [change.n for change in result.resume.change_log.changes] == [2]
    assert restarted.drafts == 0  # no step before the pause ran again


def _docx(*paragraphs: str) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    content = BytesIO()
    document.save(content)
    return content.getvalue()


def _rewritten(content: bytes, *replacements: tuple[str, str]) -> tuple[list[str], list[int]]:
    rewritten, missing = asyncio.run(DocxResumeWriter().rewrite(content, list(replacements)))
    return _paragraphs(rewritten), missing


def test_a_new_wording_is_never_taken_for_another_lines_original() -> None:
    content = _docx("Python", "Other", "Python")

    paragraphs, missing = _rewritten(content, ("Python", "Other"), ("Other", "Third"))

    # Each line is found in the file as it was: the first "Python" and the real "Other".
    assert paragraphs == ["Other", "Third", "Python"]
    assert missing == []


def test_two_lines_with_the_same_text_are_two_paragraphs() -> None:
    paragraphs, missing = _rewritten(
        _docx("Python", "Python"), ("Python", "First"), ("Python", "Second"), ("Python", "x")
    )

    assert (paragraphs, missing) == (["First", "Second"], [2])


def test_a_line_with_a_link_in_it_is_left_alone_and_reported() -> None:
    document = docx.Document()
    paragraph = document.add_paragraph("Built a tool, see ")
    link = paragraph._p.makeelement(qn("w:hyperlink"), {})
    run = paragraph._p.makeelement(qn("w:r"), {})
    text = paragraph._p.makeelement(qn("w:t"), {})
    text.text = "github.com/me"
    run.append(text)
    link.append(run)
    paragraph._p.append(link)
    content = BytesIO()
    document.save(content)

    paragraphs, missing = _rewritten(content.getvalue(), ("Built a tool, see github.com/me", "New"))

    assert paragraphs == ["Built a tool, see github.com/me"]
    assert missing == [0]


def test_characters_a_docx_cannot_hold_are_dropped_from_a_wording() -> None:
    paragraphs, missing = _rewritten(_docx("Old"), ("Old", "New\x00 wor\x0bding\x1b"))

    assert (paragraphs, missing) == (["New wording"], [])


def test_a_wording_with_nothing_printable_in_it_changes_nothing() -> None:
    paragraphs, missing = _rewritten(_docx("Old"), ("Old", "\x00\x1b"))

    assert (paragraphs, missing) == (["Old"], [0])


def test_a_docx_whose_inside_is_damaged_is_a_read_error_and_not_a_crash() -> None:
    damaged = BytesIO()
    with ZipFile(BytesIO(SAMPLE)) as source, ZipFile(damaged, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            target.writestr(item, b"<not xml" if item.filename == "word/document.xml" else data)

    with pytest.raises(DocumentReadError, match="not a DOCX document"):
        asyncio.run(DocxResumeWriter().rewrite(damaged.getvalue(), [("a", "b")]))


class WorkerKilled(BaseException):
    """The process died; nothing gets to clean up."""


def test_a_decision_that_arrives_again_after_a_crash_cannot_replace_the_first_one() -> None:
    """The first decision is in the checkpoint; the redelivered one only makes the run go on."""
    fakes = Fakes()
    _start(fakes)
    real_write, calls = fakes.write, 0

    async def die_on_the_first_write(key: str, content: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise WorkerKilled
        await real_write(key, content)

    fakes.write = die_on_the_first_write  # type: ignore[method-assign]
    with pytest.raises(WorkerKilled):
        _decide(fakes, 4)
    assert fakes.states[RUN.run_id].status is RunStatus.RUNNING

    state = _decide(fakes)  # delivered again, and this time it says "accept everything"

    assert state.status is RunStatus.SUCCEEDED and state.result is not None
    result = RunResult.model_validate_json(state.result)
    assert [change.n for change in result.resume.change_log.changes] == [2]
    assert result.docx_file is not None
    assert MENTORING in _paragraphs(fakes.files[result.docx_file])


def test_a_decision_for_a_run_whose_checkpoint_is_gone_fails_the_run_and_says_so() -> None:
    fakes = Fakes()
    _start(fakes)
    fakes.checkpoints = in_memory_checkpoints()  # as after a deployment that changed the workflow

    state = _decide(fakes)

    assert (state.status, state.error) == (
        RunStatus.FAILED,
        "The run can no longer be continued; start it again.",
    )
    assert fakes.events[-1].type is RunEventType.RUN_ERROR
