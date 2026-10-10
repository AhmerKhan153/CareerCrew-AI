"""Eval for the Match step: the real matcher, through the live MCP server, on the sample resume.

Run with `make eval`. Not part of `make check`: it needs the local stack (`make up`,
`make models`), the MCP server (`make mcp`) and the sample resume stored once (post a run
with `resumes/sample_resume.docx`; see the README). It checks that the lowest score that
counts as evidence, `MATCH_MIN_SCORE`, separates what the resume says from what it does not.
"""

import asyncio
import hashlib
from functools import cache
from pathlib import Path

import pytest

from careercrew_agents import ResumeMatcher
from careercrew_contracts import Importance, JobRequirement, JobRequirements, MatchReport
from careercrew_worker.resume_tools import McpResumeTools
from careercrew_worker.settings import load_settings

SAMPLE = Path(__file__).resolve().parents[1] / "apps/worker/tests/fixtures/sample_resume.docx"

# A requirement the sample resume supports, and the line that says so.
SUPPORTED = {
    "PostgreSQL database migrations": 2,
    "Python": 6,
    "Docker": 6,
    "Kubernetes": 6,
    "REST API development": 1,
    "Mentoring junior engineers": 4,
    "Cloud cost optimization": 3,
    "Bachelor's degree in computer science": 5,
}
UNSUPPORTED = [
    "Experience flying helicopters",
    "SAP ABAP development",
    "Oil painting",
    "React and TypeScript",
    "5+ years of C#",
    "Bicep",
]
# On the resume's topic, but not what it says: "Fluent in English and Urdu" scores 0.68 for
# Japanese (measured on 2026-10-11). A score tells how close the subject is, not whether the
# claim holds; the Critic reads the line itself (P2-05).
SAME_TOPIC_ONLY = ["Fluent in Japanese"]


@cache
def _report() -> MatchReport:
    """Match every requirement above in one go."""
    settings = load_settings()
    resume_id = hashlib.sha256(SAMPLE.read_bytes()).hexdigest()
    asked = JobRequirements(
        run_id="eval",
        role_title="Backend Engineer",
        requirements=[
            JobRequirement(requirement=text, importance=Importance.MUST)
            for text in [*SUPPORTED, *UNSUPPORTED, *SAME_TOPIC_ONLY]
        ],
    )
    tools = McpResumeTools(settings.mcp_url, timeout_seconds=settings.mcp_timeout_seconds)

    async def match() -> MatchReport:
        if await tools.get_resume_line(resume_id, 0) is None:
            pytest.fail("The sample resume is not stored: post a run with it first (README)")
        return await ResumeMatcher(tools, settings.match_min_score).match(asked, resume_id)

    return asyncio.run(match())


def _gaps() -> list[str]:
    return [gap.requirement for gap in _report().gaps]


@pytest.mark.parametrize("requirement", sorted(SUPPORTED))
def test_a_requirement_the_resume_supports_is_met_by_the_line_that_says_so(
    requirement: str,
) -> None:
    met = {match.requirement.requirement: match.evidence for match in _report().met}

    assert requirement in met, f"a gap; lowest score that counts: {load_settings().match_min_score}"
    assert met[requirement][0].n == SUPPORTED[requirement]


@pytest.mark.parametrize("requirement", UNSUPPORTED)
def test_a_requirement_the_resume_says_nothing_about_is_a_gap(requirement: str) -> None:
    assert requirement in _gaps()


@pytest.mark.parametrize("requirement", SAME_TOPIC_ONLY)
@pytest.mark.xfail(reason="A similarity score cannot tell a claim from its neighbour", strict=False)
def test_a_requirement_on_the_same_topic_as_a_line_is_still_a_gap(requirement: str) -> None:
    assert requirement in _gaps()
