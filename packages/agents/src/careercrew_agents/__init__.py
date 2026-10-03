"""Agent prompts, kept as versioned files in `prompts/` (AGENTS.md §4), and how to load them."""

import re
from importlib import resources

__all__ = ["load_prompt"]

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
