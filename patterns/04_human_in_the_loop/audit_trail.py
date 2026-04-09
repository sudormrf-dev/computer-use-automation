"""
Structured audit trail for computer-use sessions.

Records every action, decision, and system event with timestamps,
severity levels, and JSON-serialisable payloads. Supports writing
to file, in-memory storage, and custom sinks.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, TextIO

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Self

logger = logging.getLogger(__name__)


class EventSeverity(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class EventCategory(StrEnum):
    ACTION = "action"
    APPROVAL = "approval"
    SESSION = "session"
    SYSTEM = "system"
    SECURITY = "security"


@dataclass
class AuditEvent:
    """
    A single immutable audit event.

    All fields are JSON-serialisable by design so audit logs can be
    shipped to SIEM / log aggregation systems without transformation.
    """

    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    session_id: str = ""
    timestamp: float = field(default_factory=time.time)
    severity: EventSeverity = EventSeverity.INFO
    category: EventCategory = EventCategory.ACTION
    event_type: str = ""
    actor: str = "system"
    description: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        d["category"] = self.category.value
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditEvent:
        data = dict(data)
        data["severity"] = EventSeverity(data.get("severity", "info"))
        data["category"] = EventCategory(data.get("category", "action"))
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


# Type alias for audit sinks
AuditSink = Callable[[AuditEvent], None]


class AuditTrail:
    """
    Collects and persists audit events for a computer-use session.

    Supports:
    - In-memory storage for testing
    - JSONL file output
    - Custom sink callbacks (e.g. send to Splunk, DataDog, etc.)

    Example::

        trail = AuditTrail(session_id="abc123", log_file=Path("/tmp/audit.jsonl"))
        trail.log_action(
            action_type="left_click",
            parameters={"coordinate": [100, 200]},
            step=1,
        )
        events = trail.get_events(category=EventCategory.ACTION)
    """

    def __init__(
        self,
        session_id: str = "",
        log_file: Path | None = None,
        sinks: list[AuditSink] | None = None,
        min_severity: EventSeverity = EventSeverity.DEBUG,
    ) -> None:
        self.session_id = session_id
        self._events: list[AuditEvent] = []
        self._file: TextIO | None = None
        self._sinks: list[AuditSink] = sinks or []
        self._min_severity = min_severity

        if log_file:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            # Open with mode 0o600 so audit logs are not world-readable.
            fd = log_file.open("a", encoding="utf-8")
            with contextlib.suppress(OSError):
                log_file.chmod(0o600)
            self._file = fd

    # ------------------------------------------------------------------
    # Public logging helpers
    # ------------------------------------------------------------------

    def log_action(
        self,
        action_type: str,
        parameters: dict[str, Any],
        step: int,
        actor: str = "claude",
        tags: list[str] | None = None,
    ) -> AuditEvent:
        """Record a computer-use action."""
        return self._emit(
            AuditEvent(
                session_id=self.session_id,
                severity=EventSeverity.INFO,
                category=EventCategory.ACTION,
                event_type="action_executed",
                actor=actor,
                description=f"Step {step}: {action_type}",
                payload={"action_type": action_type, "parameters": parameters, "step": step},
                tags=tags or [],
            )
        )

    def log_approval(
        self,
        request_id: str,
        decision: str,
        reviewer: str,
        action_type: str,
        reason: str = "",
    ) -> AuditEvent:
        """Record a human approval decision."""
        severity = (
            EventSeverity.WARNING if decision in ("rejected", "timed_out") else EventSeverity.INFO
        )
        return self._emit(
            AuditEvent(
                session_id=self.session_id,
                severity=severity,
                category=EventCategory.APPROVAL,
                event_type="approval_decision",
                actor=reviewer,
                description=f"{decision.upper()} by {reviewer}: {action_type}",
                payload={
                    "request_id": request_id,
                    "decision": decision,
                    "action_type": action_type,
                    "reason": reason,
                },
            )
        )

    def log_session_event(
        self,
        event_type: str,
        description: str,
        payload: dict[str, Any] | None = None,
        severity: EventSeverity = EventSeverity.INFO,
    ) -> AuditEvent:
        """Record a session lifecycle event (start, stop, crash, etc.)."""
        return self._emit(
            AuditEvent(
                session_id=self.session_id,
                severity=severity,
                category=EventCategory.SESSION,
                event_type=event_type,
                description=description,
                payload=payload or {},
            )
        )

    def log_security_event(
        self,
        event_type: str,
        description: str,
        payload: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Record a security-relevant event (RBAC denial, suspicious action)."""
        return self._emit(
            AuditEvent(
                session_id=self.session_id,
                severity=EventSeverity.WARNING,
                category=EventCategory.SECURITY,
                event_type=event_type,
                description=description,
                payload=payload or {},
                tags=["security"],
            )
        )

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def get_events(
        self,
        category: EventCategory | None = None,
        severity: EventSeverity | None = None,
        event_type: str | None = None,
    ) -> list[AuditEvent]:
        """Filter events by optional criteria."""
        result = self._events
        if category:
            result = [e for e in result if e.category == category]
        if severity:
            result = [e for e in result if e.severity == severity]
        if event_type:
            result = [e for e in result if e.event_type == event_type]
        return list(result)

    def all_events(self) -> list[AuditEvent]:
        return list(self._events)

    def summary(self) -> dict[str, Any]:
        """Return a brief summary of the audit trail."""
        counts: dict[str, int] = {}
        for e in self._events:
            counts[e.category.value] = counts.get(e.category.value, 0) + 1
        return {
            "session_id": self.session_id,
            "total_events": len(self._events),
            "by_category": counts,
        }

    def close(self) -> None:
        """Flush and close the log file, if any."""
        if self._file:
            self._file.flush()
            self._file.close()
            self._file = None

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    _SEVERITY_ORDER: ClassVar[dict[str, int]] = {
        "debug": 0,
        "info": 1,
        "warning": 2,
        "error": 3,
        "critical": 4,
    }

    def _emit(self, event: AuditEvent) -> AuditEvent:
        """Store event, write to file, invoke sinks — respects min_severity."""
        if self._SEVERITY_ORDER.get(event.severity.value, 0) < self._SEVERITY_ORDER.get(
            self._min_severity.value, 0
        ):
            return event
        self._events.append(event)
        if self._file:
            self._file.write(event.to_json() + "\n")
            self._file.flush()
        for sink in self._sinks:
            try:
                sink(event)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Audit sink error: %s", exc)
        logger.debug("Audit: %s", event.description)
        return event

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
