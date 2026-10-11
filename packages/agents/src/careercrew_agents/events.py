"""Records what happens in a run, for whoever watches it live.

Watching is an extra: an event that cannot be saved is logged and forgotten, and never fails
the step or the run it describes.
"""

import logging
from datetime import UTC, datetime

from pydantic import ValidationError

from careercrew_contracts import RunEvent, RunEventType
from careercrew_ports import RunEventError, RunEventLog
from careercrew_telemetry import current_trace_id

logger = logging.getLogger(__name__)


async def record(
    log: RunEventLog | None,
    run_id: str,
    event_type: RunEventType,
    *,
    step: str | None = None,
    detail: str = "",
) -> None:
    """Append one event, stamped with the time and the current trace. Does nothing without a log."""
    if log is None:
        return
    try:
        event = RunEvent(
            run_id=run_id,
            type=event_type,
            step=step,
            detail=detail,
            at=datetime.now(UTC),
            trace_id=current_trace_id(),
        )
        await log.append(event)
    except RunEventError as exc:
        logger.warning("Run %s: an event was not recorded: %s", run_id, exc)
    except ValidationError:
        # A caller passed something an event has no room for. Its text is not logged.
        logger.warning("Run %s: an event was not recorded: it is not a valid RunEvent", run_id)
