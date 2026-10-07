"""Llama Guard adapter for the `SafetyCheck` port, through the OpenAI-compatible chat API.

The policy (which texts count as unsafe) is not sent with the call: it is part of the model,
see `models/careercrew-guard.Modelfile`. Llama Guard answers `safe`, or `unsafe` and a line
naming the categories of its policy that the text breaks.
"""

import re

from openai import APIError, APIStatusError, AsyncOpenAI

from careercrew_contracts import SafetyVerdict
from careercrew_ports import SafetyCheckError

# Enough for `unsafe` and a list of categories; the answer is never longer.
MAX_VERDICT_TOKENS = 20

# The policy has five categories. The bound also keeps the label inside the 40 characters
# `SafetyVerdict.category` allows: a longer one would fail validation and look like a bug.
_CATEGORIES = re.compile(r"S\d{1,2}(?:\s?,\s?S\d{1,2}){0,4}")


class LlamaGuardSafetyCheck:
    """Asks a Llama Guard model whether a text breaks its policy."""

    def __init__(self, client: AsyncOpenAI, model: str) -> None:
        self._client = client
        self._model = model

    @property
    def name(self) -> str:
        return self._model

    async def check(self, text: str) -> SafetyVerdict:
        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                max_tokens=MAX_VERDICT_TOKENS,
                temperature=0,
                messages=[{"role": "user", "content": text}],
            )
        except APIStatusError as exc:
            raise SafetyCheckError(
                f"The safety model refused the call: HTTP {exc.status_code}"
            ) from exc
        except APIError as exc:
            raise SafetyCheckError(
                f"Could not reach the safety model: {type(exc).__name__}"
            ) from exc
        reply = completion.choices[0].message.content if completion.choices else None
        return _verdict(reply or "")


def _verdict(reply: str) -> SafetyVerdict:
    lines = [line.strip() for line in reply.strip().splitlines() if line.strip()]
    answer = lines[0].lower() if lines else ""
    if answer == "safe":
        return SafetyVerdict(flagged=False)
    if answer == "unsafe":
        # The model was given the untrusted text: keep its label only when it looks like one.
        label = lines[1] if len(lines) > 1 else ""
        return SafetyVerdict(flagged=True, category=label if _CATEGORIES.fullmatch(label) else None)
    # The reply is not quoted: a text can talk the model into repeating it.
    raise SafetyCheckError("The safety model answered neither `safe` nor `unsafe`")
