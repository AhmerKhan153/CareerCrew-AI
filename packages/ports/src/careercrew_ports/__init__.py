"""Interfaces (ports) that app code depends on. Adapters implement them (AGENTS.md §3)."""

from careercrew_ports.publisher import JobPublisher, JobPublishError

__all__ = ["JobPublishError", "JobPublisher"]
