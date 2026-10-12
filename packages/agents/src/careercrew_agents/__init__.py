"""The tailoring workflow and its steps, and the agent prompts: versioned files in `prompts/`."""

import re
from importlib import resources

from agent_framework import CheckpointStorage

from careercrew_agents.coach import CoachAgent, CoachPrompt, InterviewCoach
from careercrew_agents.critic import Critic, CriticAgent, CriticPrompt, ResumeCritic
from careercrew_agents.events import record
from careercrew_agents.export import Exporter, NoExport, ResumeExporter, tailored_file
from careercrew_agents.match import Matcher, ResumeMatcher
from careercrew_agents.profile import Profiler, ResumeProfiler
from careercrew_agents.reader import MAX_POSTING_CHARS, Reader, ReaderAgent, ReaderPrompt
from careercrew_agents.steps import MAX_ROUNDS, CriticStep, Steps, default_steps, supported_only
from careercrew_agents.structured import AgentPrompt, ModelInfo
from careercrew_agents.tailor import ResumeTailor, Tailor, TailorAgent, TailorPrompt
from careercrew_agents.workflow import (
    CHECKPOINT_CONTRACTS,
    WORKFLOW_NAME,
    build_workflow,
    in_memory_checkpoints,
    resume_tailoring,
    run_tailoring,
)

__all__ = [
    "CHECKPOINT_CONTRACTS",
    "MAX_POSTING_CHARS",
    "MAX_ROUNDS",
    "WORKFLOW_NAME",
    "AgentPrompt",
    "CheckpointStorage",
    "CoachAgent",
    "CoachPrompt",
    "Critic",
    "CriticAgent",
    "CriticPrompt",
    "CriticStep",
    "Exporter",
    "InterviewCoach",
    "Matcher",
    "ModelInfo",
    "NoExport",
    "Profiler",
    "Reader",
    "ReaderAgent",
    "ReaderPrompt",
    "ResumeCritic",
    "ResumeExporter",
    "ResumeMatcher",
    "ResumeProfiler",
    "ResumeTailor",
    "Steps",
    "Tailor",
    "TailorAgent",
    "TailorPrompt",
    "build_workflow",
    "default_steps",
    "in_memory_checkpoints",
    "load_prompt",
    "record",
    "resume_tailoring",
    "run_tailoring",
    "supported_only",
    "tailored_file",
]

_NAME = re.compile(r"[a-z0-9_]+")


def load_prompt(name: str, *, version: int) -> str:
    """Return the text of `prompts/<name>.v<version>.md`."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"Invalid prompt name {name!r}: use lower-case letters, digits and _")
    filename = f"{name}.v{version}.md"
    prompt = resources.files(__name__) / "prompts" / filename
    if not prompt.is_file():
        raise FileNotFoundError(f"No prompt file {filename}")
    return prompt.read_text(encoding="utf-8").strip()
