import pytest
from pydantic import ValidationError

from careercrew_contracts import (
    CriticVerdict,
    Importance,
    JobRequirement,
    JobRequirements,
    LineEvidence,
    MatchReport,
    RequirementMatch,
    ResumeLine,
    ResumeLineMatch,
    ResumeProfile,
    RunAccepted,
    RunRequest,
    RunState,
    RunStatus,
    SafetyVerdict,
    TailorDraft,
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


def test_workflow_step_messages_carry_the_run_id_and_version() -> None:
    draft = TailorDraft(run_id="abc", round=1)
    verdict = CriticVerdict(run_id="abc", round=1, approved=True)

    for message in (draft, verdict):
        assert message.schema_version == "1"
        assert message.run_id == "abc"
    assert (draft.text, verdict.rejected_lines) == ("", [])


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
        TailorDraft(run_id="abc", round=round_number)
    with pytest.raises(ValidationError):
        CriticVerdict(run_id="abc", round=round_number, approved=False)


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
