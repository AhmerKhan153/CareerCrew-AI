from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from careercrew_contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovedResume,
    ChangeLog,
    CoachRequest,
    CriticVerdict,
    ExportedResume,
    Importance,
    InterviewQuestion,
    InterviewQuestions,
    JobRequirement,
    JobRequirements,
    LineChange,
    LineEvidence,
    LineVerdict,
    MatchReport,
    ProposedChange,
    RequirementMatch,
    ResumeLine,
    ResumeLineMatch,
    ResumeProfile,
    RunAccepted,
    RunEvent,
    RunEventType,
    RunRequest,
    RunResult,
    RunState,
    RunStatus,
    SafetyVerdict,
    TailoredResume,
)

POSTING = "We are hiring a Cloud AI Engineer with Azure and Python experience."


def test_run_request_gets_an_id_and_version() -> None:
    req = RunRequest(resume_file="resumes/me.pdf", job_posting=POSTING)
    assert req.schema_version == "1"
    assert len(req.run_id) == 32


def test_run_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        RunRequest(resume_file="r.pdf", job_posting=POSTING, surprise="x")  # type: ignore[call-arg]


def test_run_request_rejects_too_short_posting() -> None:
    with pytest.raises(ValidationError):
        RunRequest(resume_file="r.pdf", job_posting="too short")


def test_job_requirements_need_at_least_one_requirement() -> None:
    with pytest.raises(ValidationError):
        JobRequirements(run_id="abc", role_title="Engineer", requirements=[])


def test_contracts_are_immutable() -> None:
    req = JobRequirement(requirement="Python", importance=Importance.MUST)
    with pytest.raises(ValidationError):
        req.requirement = "Java"  # type: ignore[misc]


def test_round_trip_json() -> None:
    original = JobRequirements(
        run_id="abc",
        role_title="Cloud AI Engineer",
        requirements=[JobRequirement(requirement="Azure", importance=Importance.MUST)],
    )
    assert JobRequirements.model_validate_json(original.model_dump_json()) == original


def test_run_accepted_carries_id_status_and_version() -> None:
    accepted = RunAccepted(run_id="abc", status=RunStatus.QUEUED)
    assert accepted.model_dump(mode="json") == {
        "schema_version": "1",
        "run_id": "abc",
        "status": "queued",
    }


def test_run_state_defaults_to_no_result_and_no_error() -> None:
    state = RunState(run_id="abc", status=RunStatus.RUNNING)
    assert state.model_dump(mode="json") == {
        "schema_version": "1",
        "run_id": "abc",
        "status": "running",
        "result": None,
        "error": None,
    }


def test_run_state_round_trips_json() -> None:
    original = RunState(run_id="abc", status=RunStatus.SUCCEEDED, result="A summary.")
    assert RunState.model_validate_json(original.model_dump_json()) == original


def test_run_state_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        RunState(run_id="abc", status=RunStatus.FAILED, surprise="x")  # type: ignore[call-arg]


def test_a_tailored_resume_is_a_resume_id_and_a_log_of_changed_lines() -> None:
    change = LineChange(n=2, text="Ran PostgreSQL migrations", reason="The posting says so")
    draft = TailoredResume(
        run_id="abc", resume_id="9f2c", round=1, change_log=ChangeLog(changes=[change])
    )

    assert (draft.schema_version, draft.run_id, draft.resume_id, draft.round) == (
        "1",
        "abc",
        "9f2c",
        1,
    )
    assert draft.change_log.changes == [change]
    assert TailoredResume(run_id="abc", resume_id="9f2c", round=1).change_log.changes == []


@pytest.mark.parametrize(
    "fields",
    [
        {"n": -1, "text": "x", "reason": "y"},
        {"n": 0, "text": "", "reason": "y"},
        {"n": 0, "text": "x", "reason": ""},
        {"n": 0, "text": "x" * 501, "reason": "y"},
        {"n": 0, "text": "x", "reason": "y" * 301},
        {"n": 0, "text": "x", "reason": "y", "original": "the resume's own words"},
        {"n": 0, "text": "one line\nand a second", "reason": "y"},
    ],
)
def test_a_line_change_is_short_names_a_line_and_carries_no_original_text(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        LineChange.model_validate(fields)


def test_a_change_log_cannot_be_flooded() -> None:
    change = LineChange(n=0, text="x", reason="y")

    with pytest.raises(ValidationError):
        ChangeLog(changes=[change] * 41)


def test_a_critic_verdict_judges_each_changed_line() -> None:
    verdicts = [
        LineVerdict(n=2, supported=True),
        LineVerdict(n=4, supported=False, reason="The resume names no team size"),
    ]
    verdict = CriticVerdict(
        run_id="abc", resume_id="9f2c", round=2, approved=False, verdicts=verdicts
    )

    assert (verdict.schema_version, verdict.run_id, verdict.resume_id) == ("3", "abc", "9f2c")
    assert [item.n for item in verdict.verdicts if not item.supported] == [4]
    assert verdicts[0].reason == ""
    with pytest.raises(ValidationError):
        CriticVerdict.model_validate(
            {
                "run_id": "abc",
                "resume_id": "9f2c",
                "round": 1,
                "approved": False,
                "rejected_lines": ["x"],
            }
        )


def test_a_match_report_sorts_requirements_into_met_with_evidence_and_gaps() -> None:
    python = JobRequirement(requirement="Python", importance=Importance.MUST)
    bicep = JobRequirement(requirement="Bicep", importance=Importance.NICE)
    report = MatchReport(
        run_id="abc",
        resume_id="9f2c",
        met=[RequirementMatch(requirement=python, evidence=[LineEvidence(n=6, score=0.71)])],
        gaps=[bicep],
    )

    assert (report.schema_version, report.run_id, report.resume_id) == ("2", "abc", "9f2c")
    assert report.met[0].evidence[0] == LineEvidence(n=6, score=0.71)
    assert report.gaps == [bicep]
    assert MatchReport(run_id="abc", resume_id="9f2c").met == []


def test_a_met_requirement_needs_evidence_and_evidence_never_carries_text() -> None:
    python = JobRequirement(requirement="Python", importance=Importance.MUST)

    with pytest.raises(ValidationError):
        RequirementMatch(requirement=python, evidence=[])
    with pytest.raises(ValidationError):
        LineEvidence.model_validate({"n": 6, "score": 0.71, "text": "Python, Docker"})
    with pytest.raises(ValidationError):
        LineEvidence(n=-1, score=0.71)
    with pytest.raises(ValidationError):
        MatchReport(run_id="abc", resume_id="")


def test_a_resume_profile_points_at_the_stored_resume_and_carries_no_lines() -> None:
    profile = ResumeProfile(run_id="abc", resume_file="resumes/me.docx", resume_id="9f2c")

    assert (profile.schema_version, profile.run_id, profile.resume_id) == ("2", "abc", "9f2c")
    with pytest.raises(ValidationError):
        ResumeProfile(run_id="abc", resume_file="resumes/me.docx", resume_id="")
    with pytest.raises(ValidationError):
        ResumeProfile.model_validate(
            {"run_id": "abc", "resume_file": "r.docx", "resume_id": "9f2c", "lines": ["x"]}
        )


@pytest.mark.parametrize("round_number", [0, -1])
def test_tailoring_rounds_start_at_one(round_number: int) -> None:
    with pytest.raises(ValidationError):
        TailoredResume(run_id="abc", resume_id="9f2c", round=round_number)
    with pytest.raises(ValidationError):
        CriticVerdict(run_id="abc", resume_id="9f2c", round=round_number, approved=False)


def test_a_safety_verdict_is_a_flag_with_an_optional_short_label() -> None:
    assert SafetyVerdict(flagged=False).category is None
    assert SafetyVerdict(flagged=True, category="S1").schema_version == "1"
    with pytest.raises(ValidationError):
        SafetyVerdict(flagged=True, category="x" * 41)


def test_a_resume_line_has_a_position_a_section_and_text() -> None:
    line = ResumeLine(n=7, section="Experience", text="Built REST APIs with FastAPI")
    assert (line.n, line.section, line.text) == (7, "Experience", "Built REST APIs with FastAPI")
    assert ResumeLine(n=0, text="Jane Doe").section == ""


@pytest.mark.parametrize("fields", [{"n": -1, "text": "x"}, {"n": 0, "text": ""}])
def test_a_resume_line_needs_a_position_from_zero_and_some_text(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ResumeLine.model_validate(fields)


def test_a_resume_line_match_is_a_line_with_its_score() -> None:
    match = ResumeLineMatch(line=ResumeLine(n=0, text="Jane Doe"), score=0.55)
    assert (match.line.n, match.score) == (0, 0.55)


def test_a_line_is_changed_or_judged_once_only() -> None:
    change = LineChange(n=3, text="x", reason="y")
    other = LineChange(n=3, text="z", reason="y")

    with pytest.raises(ValidationError, match="more than once"):
        ChangeLog(changes=[change, other])
    with pytest.raises(ValidationError, match="more than once"):
        CriticVerdict(
            run_id="abc",
            resume_id="9f2c",
            round=1,
            approved=False,
            verdicts=[LineVerdict(n=3, supported=True), LineVerdict(n=3, supported=False)],
        )


def test_a_run_result_is_the_tailored_resume_with_or_without_an_interview() -> None:
    resume = TailoredResume(run_id="abc", resume_id="9f2c", round=1)
    question = InterviewQuestion(gap="Kubernetes", question="How would you deploy it?")
    interview = InterviewQuestions(run_id="abc", questions=[question])

    result = RunResult(run_id="abc", resume=resume, interview=interview)

    assert (result.schema_version, result.resume, result.interview) == ("2", resume, interview)
    assert (result.docx_file, result.lines_not_in_file) == (None, [])
    assert RunResult(run_id="abc", resume=resume).interview is None
    assert question.listen_for == ""


def test_a_coach_request_carries_the_gaps_of_one_run() -> None:
    gap = JobRequirement(requirement="Kubernetes", importance=Importance.MUST)

    request = CoachRequest(run_id="abc", role_title="Backend Engineer", gaps=[gap])

    assert (request.schema_version, request.gaps) == ("1", [gap])
    assert CoachRequest(run_id="abc", role_title="x").gaps == []
    with pytest.raises(ValidationError):
        CoachRequest(run_id="abc", role_title="x" * 201)
    with pytest.raises(ValidationError):
        CoachRequest(run_id="abc", role_title="x", gaps=[gap] * 41)


@pytest.mark.parametrize(
    "fields",
    [
        {"gap": "", "question": "Why?"},
        {"gap": "Kubernetes", "question": ""},
        {"gap": "Kubernetes", "question": "Why?\nAnd how?"},
        {"gap": "Kubernetes", "question": "x" * 501},
        {"gap": "Kubernetes", "question": "Why?", "listen_for": "x" * 501},
        {"gap": "Kubernetes", "question": "Why?", "answer": "Because"},
    ],
)
def test_an_interview_question_is_one_short_line_about_one_gap(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        InterviewQuestion.model_validate(fields)


def test_a_run_event_says_what_happened_when_and_in_which_trace() -> None:
    at = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
    event = RunEvent(
        run_id="abc",
        type=RunEventType.STEP_STARTED,
        step="critic",
        detail="round 2",
        at=at,
        trace_id="0af7651916cd43dd8448eb211c80319c",
    )

    assert (event.schema_version, event.step, event.detail, event.at) == (
        "1",
        "critic",
        "round 2",
        at,
    )
    started = RunEvent(run_id="abc", type=RunEventType.RUN_STARTED, at=at)
    assert (started.step, started.detail, started.trace_id) == (None, "", None)
    assert RunEvent.model_validate_json(event.model_dump_json()) == event


@pytest.mark.parametrize(
    "fields",
    [
        {"detail": "x" * 121},
        {"step": "x" * 41},
        {"trace_id": "not-a-trace"},
        {"type": "step_exploded"},
        {"posting": "We are hiring"},
    ],
)
def test_a_run_event_is_short_and_has_no_room_for_text_from_outside(
    fields: dict[str, object],
) -> None:
    base = {"run_id": "abc", "type": "run_started", "at": "2026-10-11T12:00:00Z"}

    with pytest.raises(ValidationError):
        RunEvent.model_validate({**base, **fields})


def test_an_approval_request_shows_each_change_next_to_its_original_once() -> None:
    change = ProposedChange(n=2, original="Managed migrations", text="Ran migrations", reason="r")

    asked = ApprovalRequest(run_id="abc", resume_id="9f2c", changes=[change])

    assert (asked.schema_version, asked.changes) == ("1", [change])
    with pytest.raises(ValidationError):
        ApprovalRequest(run_id="abc", resume_id="9f2c", changes=[])
    with pytest.raises(ValidationError, match="more than once"):
        ApprovalRequest(run_id="abc", resume_id="9f2c", changes=[change, change])


@pytest.mark.parametrize(
    "fields",
    [
        {"run_id": "abc"},
        {"run_id": "0123456789abcdef0123456789abcdef", "rejected_lines": [-1]},
        {"run_id": "0123456789abcdef0123456789abcdef", "rejected_lines": [2, 2]},
        {"run_id": "0123456789abcdef0123456789abcdef", "rejected_lines": list(range(41))},
        {"run_id": "0123456789abcdef0123456789abcdef", "edited_text": "anything I like"},
    ],
    ids=["not-a-run-id", "negative-line", "line-twice", "too-many", "extra-field"],
)
def test_a_decision_names_a_run_and_each_rejected_line_once(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ApprovalDecision.model_validate(fields)


def test_a_decision_without_rejected_lines_accepts_everything() -> None:
    decision = ApprovalDecision(run_id="0123456789abcdef0123456789abcdef")

    assert (decision.schema_version, decision.rejected_lines) == ("1", [])


def test_an_exported_resume_names_its_file_only_when_one_was_written() -> None:
    resume = TailoredResume(run_id="abc", resume_id="9f2c", round=1)

    assert ExportedResume(run_id="abc", resume=resume).docx_file is None
    exported = ExportedResume(
        run_id="abc", resume=resume, docx_file="tailored/abc.docx", lines_not_in_file=[4]
    )
    assert (exported.docx_file, exported.lines_not_in_file) == ("tailored/abc.docx", [4])
    assert ApprovedResume(run_id="abc", resume_id="9f2c", round=1).changes == []
