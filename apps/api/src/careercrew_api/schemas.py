"""What callers may send to the API. Stricter than the contracts: this input is untrusted."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_JOB_POSTING_CHARS = 5_000_000
MAX_RESUME_FILE_CHARS = 255

_RESUME_FILE = re.compile(r"[A-Za-z0-9._/ -]+")


class RunSubmission(BaseModel):
    """Body of `POST /runs`. The run ID is minted by the server, so it is not accepted here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    resume_file: Annotated[str, StringConstraints(min_length=1, max_length=MAX_RESUME_FILE_CHARS)]
    job_posting: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=20, max_length=MAX_JOB_POSTING_CHARS),
    ]

    @field_validator("resume_file")
    @classmethod
    def _resume_file_is_a_relative_key(cls, value: str) -> str:
        """The value becomes a file key later, so it must not be able to leave its folder."""
        if not _RESUME_FILE.fullmatch(value):
            raise ValueError("only letters, digits, spaces and . _ - / are allowed")
        if value.startswith("/") or ".." in value:
            raise ValueError("must be a relative path without '..'")
        return value


class DecisionSubmission(BaseModel):
    """Body of `POST /runs/{run_id}/decision`: the lines whose change the owner rejects."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rejected_lines: list[Annotated[int, Field(ge=0, le=100_000)]] = Field(
        default_factory=list, max_length=40
    )
