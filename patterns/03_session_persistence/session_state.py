"""
Session state serialization and deserialization.

Allows a ComputerUseSession to be paused and resumed across process
restarts, network failures, or scheduled maintenance windows.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SessionSnapshot:
    """
    Serializable snapshot of a computer-use session.

    Fields:
        session_id:    Unique identifier for the session.
        task:          Original task description.
        step:          Last completed step index.
        messages:      Full conversation history (JSON-serialisable).
        actions:       List of executed actions (dicts).
        metadata:      Arbitrary key/value pairs for application use.
        created_at:    Unix timestamp when session was created.
        updated_at:    Unix timestamp when snapshot was last written.
        version:       Schema version for forward compatibility.
    """

    session_id: str
    task: str
    step: int
    messages: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    version: str = "1.0"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict suitable for json.dumps."""
        d = asdict(self)
        d["updated_at"] = time.time()
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionSnapshot:
        """Deserialize from a plain dict (e.g. from json.loads)."""
        # Allow forward compatibility: drop unknown fields
        known = set(cls.__dataclass_fields__)
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def to_json(self, indent: int = 2) -> str:
        """Serialize to a JSON string."""
        return json.dumps(self.to_dict(), indent=indent, default=str)

    @classmethod
    def from_json(cls, json_str: str) -> SessionSnapshot:
        """Deserialize from a JSON string."""
        return cls.from_dict(json.loads(json_str))


class SessionState:
    """
    Persists and loads SessionSnapshot objects to/from the filesystem.

    Example::

        state = SessionState(storage_dir=Path("/tmp/sessions"))
        snapshot = SessionSnapshot(
            session_id="abc123",
            task="Fill out the TPS report",
            step=0,
            messages=[],
            actions=[],
        )
        state.save(snapshot)

        loaded = state.load("abc123")
        assert loaded.task == "Fill out the TPS report"
    """

    def __init__(self, storage_dir: Path | str = Path("/tmp/cu_sessions")) -> None:  # noqa: S108  # nosec B108
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def save(self, snapshot: SessionSnapshot) -> Path:
        """
        Write a snapshot to disk atomically (write-then-rename).

        Returns:
            Path to the saved file.
        """
        target = self._path(snapshot.session_id)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(snapshot.to_json(), encoding="utf-8")
        tmp.rename(target)
        logger.debug("Saved session %s (step=%d)", snapshot.session_id, snapshot.step)
        return target

    def load(self, session_id: str) -> SessionSnapshot:
        """
        Load a snapshot by session ID.

        Raises:
            FileNotFoundError: if no snapshot exists for the given ID.
        """
        path = self._path(session_id)
        if not path.exists():
            msg = f"No session found: {session_id}"
            raise FileNotFoundError(msg)
        data = json.loads(path.read_text(encoding="utf-8"))
        snapshot = SessionSnapshot.from_dict(data)
        logger.debug("Loaded session %s (step=%d)", session_id, snapshot.step)
        return snapshot

    def delete(self, session_id: str) -> None:
        """Remove a session snapshot from disk."""
        path = self._path(session_id)
        if path.exists():
            path.unlink()
            logger.info("Deleted session %s", session_id)

    def list_sessions(self) -> list[str]:
        """Return a list of all known session IDs."""
        return [p.stem for p in self.storage_dir.glob("*.json")]

    def exists(self, session_id: str) -> bool:
        """Return True if a snapshot for the given session ID exists."""
        return self._path(session_id).exists()

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _path(self, session_id: str) -> Path:
        # Sanitize to prevent path traversal
        safe = session_id.replace("/", "_").replace("..", "_")
        return self.storage_dir / f"{safe}.json"


def new_session_id() -> str:
    """Generate a collision-resistant session identifier."""
    return uuid.uuid4().hex
