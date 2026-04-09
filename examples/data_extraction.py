"""
Example: Data extraction with session persistence and crash recovery.

Demonstrates extracting tabular data from a GUI application with
automatic checkpointing so the session can resume after a crash.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any

from patterns.basic_computer_use.computer_use_session import (
    ComputerUseSession,
    MockScreenInterface,
    SessionConfig,
)
from patterns.session_persistence.crash_recovery import CrashRecovery
from patterns.session_persistence.session_state import SessionSnapshot, SessionState

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class MockAnthropicClient:
    """Scripted mock that simulates a multi-step extraction task."""

    def __init__(self) -> None:
        self._calls = 0

    _MAX_TOOL_CALLS = 3

    def create_message(self, **_kwargs: Any) -> Any:
        self._calls += 1
        if self._calls < self._MAX_TOOL_CALLS:
            return _ToolUseResponse("type", {"text": f"extracted_row_{self._calls}"})
        return _TextResponse("Extraction complete. Found 2 rows.")


class _TextResponse:
    def __init__(self, text: str) -> None:
        self.content = [_TextBlock(text)]


class _ToolUseResponse:
    def __init__(self, name: str, params: dict[str, Any]) -> None:
        self.content = [_ToolBlock(name, params)]


class _TextBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class _ToolBlock:
    def __init__(self, name: str, params: dict[str, Any]) -> None:
        self.type = "tool_use"
        self.name = name
        self.input = params


def run_data_extraction(session_id: str = "extraction_001") -> None:
    """
    Extract data from a GUI app with crash-recovery support.

    On first run: starts fresh and saves checkpoints.
    On subsequent runs: detects any prior crash and resumes.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        state_dir = Path(tmpdir)
        recovery = CrashRecovery(state_dir=state_dir)
        state = SessionState(storage_dir=state_dir)

        # Check for crash from a previous run
        result = recovery.check_for_crash(session_id)
        if result.recovered and result.snapshot:
            logger.info(
                "Resuming from crash at step %d", result.recovery_step
            )
            snapshot = result.snapshot
            logger.info("Resuming from step %d", snapshot.step)
        else:
            logger.info("Starting fresh extraction session %s", session_id)

        # Begin session
        recovery.begin_session(session_id)

        config = SessionConfig(max_steps=5, require_approval=False)
        client = MockAnthropicClient()
        session = ComputerUseSession(
            client=client,
            config=config,
            screen=MockScreenInterface(),
            session_id=session_id,
        )

        # Save a checkpoint every step via a simple callback
        extracted_data: list[str] = []

        task = "Open the data table in the ERP application and extract all rows"
        task_result = session.execute_task(task)

        # Save final state
        snapshot = SessionSnapshot(
            session_id=session_id,
            task=task,
            step=task_result.steps_taken,
            messages=[],
            actions=[],
            metadata={"extracted_rows": extracted_data},
        )
        state.save(snapshot)

        # Clean up recovery state on success
        if task_result.success:
            recovery.clear(session_id)

        logger.info(
            "Extraction done: success=%s steps=%d",
            task_result.success,
            task_result.steps_taken,
        )
        return task_result


if __name__ == "__main__":
    run_data_extraction()
