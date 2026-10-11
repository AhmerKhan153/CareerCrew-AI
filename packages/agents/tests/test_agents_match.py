import asyncio

import pytest

from careercrew_agents.match import EVIDENCE_PER_REQUIREMENT, ResumeMatcher
from careercrew_contracts import (
    Importance,
    JobRequirement,
    JobRequirements,
    LineEvidence,
    MatchReport,
    RequirementMatch,
    ResumeLine,
    ResumeLineMatch,
)
from careercrew_ports import MAX_QUERY_CHARS, ResumeToolsError

RESUME_ID = "9f2c"
POSTGRES = JobRequirement(requirement="PostgreSQL migrations", importance=Importance.MUST)
HELICOPTERS = JobRequirement(requirement="Flying helicopters", importance=Importance.NICE)


def _match(n: int, score: float) -> ResumeLineMatch:
    return ResumeLineMatch(line=ResumeLine(n=n, text=f"line {n}"), score=score)


class FakeTools:
    """Answers each query from a fixed table and remembers what it was asked."""

    def __init__(self, found: dict[str, list[ResumeLineMatch]] | None = None) -> None:
        self._found = found or {}
        self.searches: list[tuple[str, str, int]] = []
        self.error: Exception | None = None

    async def search_resume(self, resume_id: str, query: str, k: int) -> list[ResumeLineMatch]:
        if self.error is not None:
            raise self.error
        self.searches.append((resume_id, query, k))
        return self._found.get(query, [])

    async def get_resume_line(self, resume_id: str, n: int) -> ResumeLine | None:
        raise AssertionError("matching needs scores, not the lines' words")


def _report(tools: FakeTools, *requirements: JobRequirement, min_score: float = 0.6) -> MatchReport:
    asked = JobRequirements(run_id="abc", role_title="Engineer", requirements=list(requirements))
    return asyncio.run(ResumeMatcher(tools, min_score).match(asked, RESUME_ID))


def test_a_requirement_with_a_close_line_is_met_and_one_without_is_a_gap() -> None:
    tools = FakeTools(
        {
            POSTGRES.requirement: [_match(2, 0.74), _match(1, 0.61), _match(6, 0.40)],
            HELICOPTERS.requirement: [_match(7, 0.45), _match(3, 0.41)],
        }
    )

    report = _report(tools, POSTGRES, HELICOPTERS)

    assert report == MatchReport(
        run_id="abc",
        resume_id=RESUME_ID,
        met=[
            RequirementMatch(
                requirement=POSTGRES,
                evidence=[LineEvidence(n=2, score=0.74), LineEvidence(n=1, score=0.61)],
            )
        ],
        gaps=[HELICOPTERS],
    )
    assert tools.searches == [
        (RESUME_ID, "PostgreSQL migrations", EVIDENCE_PER_REQUIREMENT),
        (RESUME_ID, "Flying helicopters", EVIDENCE_PER_REQUIREMENT),
    ]


def test_a_line_exactly_at_the_lowest_score_counts() -> None:
    tools = FakeTools({POSTGRES.requirement: [_match(2, 0.6)]})

    assert _report(tools, POSTGRES).gaps == []
    assert _report(tools, POSTGRES, min_score=0.61).gaps == [POSTGRES]


def test_a_resume_with_no_lines_supports_nothing() -> None:
    report = _report(FakeTools(), POSTGRES, HELICOPTERS)

    assert (report.met, report.gaps) == ([], [POSTGRES, HELICOPTERS])


def test_more_lines_than_were_asked_for_are_not_kept() -> None:
    tools = FakeTools({POSTGRES.requirement: [_match(n, 0.9) for n in range(5)]})

    [met] = _report(tools, POSTGRES).met

    assert [evidence.n for evidence in met.evidence] == [0, 1, 2]


def test_a_requirement_longer_than_the_tools_accept_is_cut() -> None:
    tools = FakeTools()
    long = JobRequirement(requirement="x" * (MAX_QUERY_CHARS + 50), importance=Importance.MUST)

    _report(tools, long)

    assert tools.searches == [(RESUME_ID, "x" * MAX_QUERY_CHARS, EVIDENCE_PER_REQUIREMENT)]


def test_a_search_that_fails_is_passed_on() -> None:
    tools = FakeTools()
    tools.error = ResumeToolsError("Could not reach the resume tools: ConnectError")

    with pytest.raises(ResumeToolsError, match="ConnectError"):
        _report(tools, POSTGRES)
