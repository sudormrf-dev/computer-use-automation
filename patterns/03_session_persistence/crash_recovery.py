"""
Crash recovery for computer-use sessions.

Detects abnormal termination by monitoring a heartbeat file and
restores the last valid checkpoint when the process restarts.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .session_state import SessionSnapshot, SessionState

# Default: lock files older than 24 h are considered stale and cleaned up.
_DEFAULT_MAX_LOCK_AGE_SECONDS = 86_400

logger = logging.getLogger(__name__)


@dataclass
class RecoveryResult:
    """Outcome of a crash recovery attempt."""

    recovered: bool
    session_id: str
    snapshot: SessionSnapshot | None
    reason: str
    recovery_step: int = 0


class CrashRecovery:
    """
    Checkpoint-based crash recovery.

    On each session step, call ``record_heartbeat``.  On startup, call
    ``check_for_crash`` — if it returns a RecoveryResult with
    ``recovered=True``, pass the snapshot back to your session instead
    of starting fresh.

    Example::

        recovery = CrashRecovery(state_dir=Path("/tmp/cu_sessions"))

        # At startup:
        result = recovery.check_for_crash(session_id)
        if result.recovered:
            session.restore_from_snapshot(result.snapshot)

        # During the loop:
        recovery.record_heartbeat(session_id, step, messages, actions)

        # On clean exit:
        recovery.clear(session_id)
    """

    _LOCK_SUFFIX = ".lock"

    def __init__(
        self,
        state_dir: Path | str = Path("/tmp/cu_sessions"),  # noqa: S108  # nosec B108
        max_lock_age_seconds: float = _DEFAULT_MAX_LOCK_AGE_SECONDS,
    ) -> None:
        self._state = SessionState(state_dir)
        self._state_dir = Path(state_dir)
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._max_lock_age = max_lock_age_seconds

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def check_for_crash(self, session_id: str) -> RecoveryResult:
        """
        Check whether a previous run of this session crashed.

        A crash is indicated by:
        - A lock file that exists (session was running)
        - A valid snapshot saved on disk

        Stale lock files (older than ``max_lock_age_seconds``) are removed
        automatically and do not trigger recovery.

        Returns:
            RecoveryResult describing whether recovery is needed.
        """
        lock = self._lock_path(session_id)
        has_snapshot = self._state.exists(session_id)

        # Clean up stale locks left by processes that died long ago.
        if lock.exists():
            try:
                lock_age = time.time() - float(lock.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                lock_age = 0.0
            if lock_age > self._max_lock_age:
                logger.warning(
                    "Removing stale lock for session %s (age=%.0fs)", session_id, lock_age
                )
                lock.unlink(missing_ok=True)

        if lock.exists() and has_snapshot:
            logger.warning("Detected crash for session %s; recovering", session_id)
            try:
                snapshot = self._state.load(session_id)
                return RecoveryResult(
                    recovered=True,
                    session_id=session_id,
                    snapshot=snapshot,
                    reason="lock_file_present",
                    recovery_step=snapshot.step,
                )
            except Exception as exc:
                logger.exception("Failed to load crash snapshot")
                return RecoveryResult(
                    recovered=False,
                    session_id=session_id,
                    snapshot=None,
                    reason=f"snapshot_corrupt: {exc}",
                )

        return RecoveryResult(
            recovered=False,
            session_id=session_id,
            snapshot=None,
            reason="no_crash_detected",
        )

    def begin_session(self, session_id: str) -> None:
        """
        Mark a session as active by creating a lock file.

        Call this once before the session loop starts.
        """
        self._lock_path(session_id).write_text(
            str(time.time()), encoding="utf-8"
        )
        logger.debug("Created lock for session %s", session_id)

    def record_heartbeat(  # noqa: PLR0913
        self,
        session_id: str,
        step: int,
        task: str,
        messages: list[dict[str, Any]],
        actions: list[dict[str, Any]],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """
        Save a checkpoint after each completed step.

        Args:
            session_id: Active session identifier.
            step:       Current step number.
            task:       Original task description.
            messages:   Full conversation history so far.
            actions:    Actions executed so far.
            metadata:   Optional extra data to persist.
        """
        snapshot = SessionSnapshot(
            session_id=session_id,
            task=task,
            step=step,
            messages=messages,
            actions=actions,
            metadata=metadata or {},
        )
        self._state.save(snapshot)
        logger.debug("Heartbeat saved: session=%s step=%d", session_id, step)

    def clear(self, session_id: str) -> None:
        """
        Clean up lock and snapshot on a successful session exit.

        Call this at the end of a cleanly completed session.
        """
        lock = self._lock_path(session_id)
        if lock.exists():
            lock.unlink()
        if self._state.exists(session_id):
            self._state.delete(session_id)
        logger.info("Cleared recovery state for session %s", session_id)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _lock_path(self, session_id: str) -> Path:
        safe = session_id.replace("/", "_").replace("..", "_")
        return self._state_dir / f"{safe}{self._LOCK_SUFFIX}"
