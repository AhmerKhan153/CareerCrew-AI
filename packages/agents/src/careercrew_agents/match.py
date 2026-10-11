"""Sorts a posting's requirements into met and gaps by searching the resume. Plain code: no
model judges anything here.

A requirement is met when at least one resume line is close enough in meaning to it. The
lines are found through the resume tools; "close enough" is a similarity score the embedding
model's answers were measured against (`evals/test_match.py`).
"""

import logging
from typing import Protocol

from careercrew_contracts import (
    JobRequirement,
    JobRequirements,
    LineEvidence,
    MatchReport,
    RequirementMatch,
)
from careercrew_ports import MAX_QUERY_CHARS, ResumeTools

logger = logging.getLogger(__name__)

# How many lines are asked for, and at most kept as evidence, for one requirement.
EVIDENCE_PER_REQUIREMENT = 3


class Matcher(Protocol):
    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        """Say for every requirement whether the stored resume `resume_id` supports it.

        Raises `ResumeToolsError` when the resume cannot be searched.
        """
        ...


class ResumeMatcher:
    """One search per requirement; lines scoring `min_score` or more are its evidence."""

    def __init__(self, tools: ResumeTools, min_score: float) -> None:
        self._tools = tools
        self._min_score = min_score

    async def match(self, requirements: JobRequirements, resume_id: str) -> MatchReport:
        met: list[RequirementMatch] = []
        gaps: list[JobRequirement] = []
        for item in requirements.requirements:
            found = await self._tools.search_resume(
                resume_id, item.requirement[:MAX_QUERY_CHARS], EVIDENCE_PER_REQUIREMENT
            )
            evidence = [
                LineEvidence(n=match.line.n, score=match.score)
                for match in found[:EVIDENCE_PER_REQUIREMENT]
                if match.score >= self._min_score
            ]
            if evidence:
                met.append(RequirementMatch(requirement=item, evidence=evidence))
            else:
                gaps.append(item)
        logger.info(
            "Run %s: the resume supports %d of %d requirements",
            requirements.run_id,
            len(met),
            len(met) + len(gaps),
        )
        return MatchReport(run_id=requirements.run_id, resume_id=resume_id, met=met, gaps=gaps)
