"""Port for checking untrusted text before a model reads it.

Adapters pick the provider: Llama Guard on Ollama locally, Prompt Shields in Azure.
"""

from typing import Protocol

from careercrew_contracts import SafetyVerdict


class SafetyCheckError(Exception):
    """The check could not be made. Adapters raise this instead of their own errors."""


class SafetyCheck(Protocol):
    async def check(self, text: str) -> SafetyVerdict:
        """Say whether `text` seems to carry hidden instructions, or raise `SafetyCheckError`.

        A verdict is advice from a classifier, not a guarantee: callers must stay safe when it
        is wrong (the Reader has no tools for that reason).
        """
        ...
