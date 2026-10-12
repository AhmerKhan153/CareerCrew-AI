"""Interfaces (ports) that app code depends on. Adapters implement them (AGENTS.md §3)."""

from careercrew_ports.chat import ChatModelError
from careercrew_ports.checkpoints import CheckpointStoreError
from careercrew_ports.coach import Coach, CoachError
from careercrew_ports.documents import DocumentReader, DocumentReadError, ResumeWriter
from careercrew_ports.embeddings import Embedder, EmbeddingError
from careercrew_ports.files import FileStore, FileStoreError
from careercrew_ports.publisher import JobPublisher, JobPublishError
from careercrew_ports.resume_store import ResumeStore, ResumeStoreError
from careercrew_ports.resume_tools import (
    MAX_MATCHES,
    MAX_QUERY_CHARS,
    ResumeTools,
    ResumeToolsError,
)
from careercrew_ports.run_events import RunEventError, RunEventLog
from careercrew_ports.run_state import RunStateError, RunStateStore
from careercrew_ports.safety import SafetyCheck, SafetyCheckError

__all__ = [
    "MAX_MATCHES",
    "MAX_QUERY_CHARS",
    "ChatModelError",
    "CheckpointStoreError",
    "Coach",
    "CoachError",
    "DocumentReadError",
    "DocumentReader",
    "Embedder",
    "EmbeddingError",
    "FileStore",
    "FileStoreError",
    "JobPublishError",
    "JobPublisher",
    "ResumeStore",
    "ResumeStoreError",
    "ResumeTools",
    "ResumeToolsError",
    "ResumeWriter",
    "RunEventError",
    "RunEventLog",
    "RunStateError",
    "RunStateStore",
    "SafetyCheck",
    "SafetyCheckError",
]
