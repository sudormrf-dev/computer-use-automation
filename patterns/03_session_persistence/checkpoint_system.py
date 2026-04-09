"""
Checkpoint system with retention and rollback support.

Maintains multiple named checkpoints per session so you can roll back
to any prior state, not just the most recent one.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .session_state import SessionSnapshot

logger = logging.getLogger(__name__)


@dataclass
class Checkpoint:
    """A named point-in-time snapshot of a session."""

    checkpoint_id: str
    session_id: str
    label: str
    step: int
    snapshot: SessionSnapshot
    created_at: float = field(default_factory=time.time)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "checkpoint_id": self.checkpoint_id,
            "session_id": self.session_id,
            "label": self.label,
            "step": self.step,
            "created_at": self.created_at,
            "tags": self.tags,
            "snapshot": self.snapshot.to_dict(),
        }
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Checkpoint:
        snapshot = SessionSnapshot.from_dict(data["snapshot"])
        return cls(
            checkpoint_id=data["checkpoint_id"],
            session_id=data["session_id"],
            label=data["label"],
            step=data["step"],
            snapshot=snapshot,
            created_at=data.get("created_at", time.time()),
            tags=data.get("tags", []),
        )


class CheckpointSystem:
    """
    Named checkpoints with configurable retention.

    Example::

        ckpt = CheckpointSystem(storage_dir=Path("/tmp/ckpts"), max_per_session=5)

        # Save after a significant step
        ckpt.save(session_id, label="after_login", step=3, snapshot=snap)

        # List what's available
        for c in ckpt.list(session_id):
            print(c.label, c.step)

        # Roll back
        old = ckpt.restore(session_id, label="after_login")
    """

    def __init__(
        self,
        storage_dir: Path | str = Path("/tmp/cu_checkpoints"),  # noqa: S108  # nosec B108
        max_per_session: int = 10,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.max_per_session = max_per_session

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def save(
        self,
        session_id: str,
        label: str,
        step: int,
        snapshot: SessionSnapshot,
        tags: list[str] | None = None,
    ) -> Checkpoint:
        """
        Save a new checkpoint for the given session.

        If the session already has ``max_per_session`` checkpoints, the
        oldest one is automatically pruned (unless tagged "pinned").

        Args:
            session_id: Active session identifier.
            label:      Human-readable label (e.g. "after_login").
            step:       Step number at which the checkpoint was taken.
            snapshot:   The SessionSnapshot to store.
            tags:       Optional tags (use "pinned" to prevent pruning).

        Returns:
            The created Checkpoint.
        """
        ckpt = Checkpoint(
            checkpoint_id=uuid.uuid4().hex[:8],
            session_id=session_id,
            label=label,
            step=step,
            snapshot=snapshot,
            tags=tags or [],
        )
        path = self._ckpt_path(session_id, ckpt.checkpoint_id)
        path.write_text(
            json.dumps(ckpt.to_dict(), indent=2, default=str), encoding="utf-8"
        )
        logger.info(
            "Checkpoint saved: session=%s label=%s step=%d id=%s",
            session_id,
            label,
            step,
            ckpt.checkpoint_id,
        )
        self._prune(session_id)
        return ckpt

    def list(self, session_id: str) -> list[Checkpoint]:
        """Return all checkpoints for a session, sorted oldest first."""
        checkpoints = []
        for p in self._session_dir(session_id).glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                checkpoints.append(Checkpoint.from_dict(data))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Skipping corrupt checkpoint %s: %s", p, exc)
        return sorted(checkpoints, key=lambda c: c.created_at)

    def restore(
        self,
        session_id: str,
        label: str | None = None,
        checkpoint_id: str | None = None,
        step: int | None = None,
    ) -> Checkpoint:
        """
        Retrieve a specific checkpoint.

        Provide exactly one of ``label``, ``checkpoint_id``, or ``step``.

        Raises:
            ValueError: if no matching checkpoint is found.
        """
        candidates = self.list(session_id)
        for c in candidates:
            if label and c.label == label:
                return c
            if checkpoint_id and c.checkpoint_id == checkpoint_id:
                return c
            if step is not None and c.step == step:
                return c
        msg = (
            f"No checkpoint found for session={session_id} "
            f"label={label} id={checkpoint_id} step={step}"
        )
        raise ValueError(msg)

    def delete(self, session_id: str, checkpoint_id: str) -> None:
        """Delete a single checkpoint by ID."""
        path = self._ckpt_path(session_id, checkpoint_id)
        if path.exists():
            path.unlink()
            logger.info("Deleted checkpoint %s", checkpoint_id)

    def purge_session(self, session_id: str) -> int:
        """Delete all checkpoints for a session. Returns count deleted."""
        count = 0
        for p in self._session_dir(session_id).glob("*.json"):
            p.unlink()
            count += 1
        logger.info("Purged %d checkpoints for session %s", count, session_id)
        return count

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _session_dir(self, session_id: str) -> Path:
        safe = session_id.replace("/", "_").replace("..", "_")
        d = self.storage_dir / safe
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _ckpt_path(self, session_id: str, checkpoint_id: str) -> Path:
        return self._session_dir(session_id) / f"{checkpoint_id}.json"

    def _prune(self, session_id: str) -> None:
        """Remove oldest non-pinned checkpoints when over the limit."""
        all_ckpts = self.list(session_id)
        unpinned = [c for c in all_ckpts if "pinned" not in c.tags]
        while len(all_ckpts) > self.max_per_session and unpinned:
            oldest = unpinned.pop(0)
            self.delete(session_id, oldest.checkpoint_id)
            all_ckpts.remove(oldest)
            logger.debug("Pruned checkpoint %s", oldest.checkpoint_id)
