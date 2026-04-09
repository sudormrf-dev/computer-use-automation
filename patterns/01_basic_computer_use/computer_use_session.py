"""
Core computer use session management.

Provides a mockable, type-safe wrapper around the Anthropic computer use API.
The AnthropicClient Protocol allows dependency injection and testing without
a live API key.
"""

from __future__ import annotations

import base64
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Protocol — makes the Anthropic client mockable in tests
# ---------------------------------------------------------------------------


@runtime_checkable
class AnthropicClient(Protocol):
    """Minimal protocol for a computer-use client.

    Satisfied by :class:`AnthropicClientAdapter` and test doubles.

    Note: the real ``anthropic.Anthropic`` SDK exposes ``client.messages.create(...)``
    rather than a flat ``create_message`` method.  Use :class:`AnthropicClientAdapter`
    to wrap a real SDK client so it satisfies this Protocol.
    """

    def create_message(
        self,
        *,
        model: str,
        max_tokens: int,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
    ) -> Any: ...


class AnthropicClientAdapter:
    """Wraps the real ``anthropic.Anthropic`` SDK client to satisfy :class:`AnthropicClient`.

    The Anthropic SDK exposes ``client.messages.create(...)``; this adapter
    bridges that to the ``create_message`` interface used by :class:`ComputerUseSession`.

    Example::

        import anthropic
        from patterns.basic_computer_use.computer_use_session import (
            AnthropicClientAdapter, ComputerUseSession, SessionConfig,
        )

        session = ComputerUseSession(
            client=AnthropicClientAdapter(anthropic.Anthropic()),
            config=SessionConfig(max_steps=20),
        )
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    def create_message(
        self,
        *,
        model: str,
        max_tokens: int,
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
    ) -> Any:
        """Delegate to ``client.messages.create``."""
        return self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            tools=tools,
            messages=messages,
        )


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    AWAITING_APPROVAL = "awaiting_approval"


@dataclass
class SessionConfig:
    """Configuration for a ComputerUseSession."""

    model: str = "claude-opus-4-5"
    max_steps: int = 50
    require_approval: bool = False
    screenshot_interval_ms: int = 500
    max_tokens: int = 4096
    timeout_seconds: float = 300.0
    display: str = ":0"
    tags: dict[str, str] = field(default_factory=dict)


@dataclass
class ActionRecord:
    """One computer-use action executed during a session."""

    step: int
    action_type: str
    parameters: dict[str, Any]
    timestamp: float
    screenshot_before: str | None = None  # base64-encoded PNG
    screenshot_after: str | None = None
    status: StepStatus = StepStatus.PENDING
    error: str | None = None


@dataclass
class TaskResult:
    """Final result of a computer-use task."""

    task: str
    success: bool
    steps_taken: int
    actions: list[ActionRecord]
    final_message: str
    elapsed_seconds: float
    session_id: str


# ---------------------------------------------------------------------------
# Mock screenshot/action interface (used when no real display is available)
# ---------------------------------------------------------------------------


class MockScreenInterface:
    """Simulates screenshot capture and action execution for testing."""

    def take_screenshot(self) -> str:
        """Return a 1x1 transparent PNG as base64."""
        # Minimal valid PNG (1x1 transparent pixel)
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
            b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
            b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        return base64.b64encode(png_bytes).decode()

    def execute_action(self, action_type: str, parameters: dict[str, Any]) -> bool:
        """Simulate executing a computer action; always succeeds."""
        logger.debug("MockScreen: %s %s", action_type, parameters)
        return True


# ---------------------------------------------------------------------------
# Main session class
# ---------------------------------------------------------------------------


class ComputerUseSession:
    """
    Manages a single computer-use task session with Claude.

    Responsibilities:
    - Maintain conversation history
    - Handle the screenshot → action → screenshot loop
    - Enforce max_steps and timeout limits
    - Optionally gate every action behind an approval callback
    - Record every action for downstream audit / persistence

    Example::

        import anthropic
        session = ComputerUseSession(
            client=anthropic.Anthropic(),
            config=SessionConfig(max_steps=20, require_approval=False),
        )
        result = session.execute_task("Open the browser and go to example.com")
        print(result.success, result.steps_taken)
    """

    COMPUTER_TOOL: ClassVar[dict[str, Any]] = {
        "type": "computer_20250124",
        "name": "computer",
        "display_width_px": 1920,
        "display_height_px": 1080,
        "display_number": 1,
    }

    def __init__(
        self,
        client: AnthropicClient,
        config: SessionConfig | None = None,
        screen: MockScreenInterface | None = None,
        session_id: str | None = None,
    ) -> None:
        self.client = client
        self.config = config or SessionConfig()
        self.screen = screen or MockScreenInterface()
        self.session_id = session_id or _generate_id()
        self._messages: list[dict[str, Any]] = []
        self._actions: list[ActionRecord] = []
        self._approval_callback: Any = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_approval_callback(self, callback: Any) -> None:
        """
        Register a callable invoked before each action when require_approval=True.

        The callback receives an ActionRecord and must return True to proceed,
        False to skip/abort.
        """
        self._approval_callback = callback

    def execute_task(self, task: str) -> TaskResult:
        """
        Run a computer-use task to completion or until limits are reached.

        Args:
            task: Natural-language description of the task to perform.

        Returns:
            TaskResult with success flag, action log, and elapsed time.
        """
        logger.info("[%s] Starting task: %s", self.session_id, task)
        start = time.monotonic()

        self._messages = [{"role": "user", "content": task}]
        step = 0
        final_message = ""

        try:
            while step < self.config.max_steps:
                elapsed = time.monotonic() - start
                if elapsed > self.config.timeout_seconds:
                    logger.warning("[%s] Timeout after %.1fs", self.session_id, elapsed)
                    break

                screenshot_b64 = self.screen.take_screenshot()

                # Append screenshot as a tool_result user turn (only after step 0;
                # step 0 already has the task message as the first history entry).
                if step > 0:
                    self._messages.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": f"step_{step}",
                                    "content": [
                                        {
                                            "type": "image",
                                            "source": {
                                                "type": "base64",
                                                "media_type": "image/png",
                                                "data": screenshot_b64,
                                            },
                                        }
                                    ],
                                }
                            ],
                        }
                    )

                response = self.client.create_message(
                    model=self.config.model,
                    max_tokens=self.config.max_tokens,
                    tools=[self.COMPUTER_TOOL],
                    messages=self._messages,
                )

                # Parse response
                done, final_message = self._process_response(
                    response, step, screenshot_b64
                )
                step += 1

                if done:
                    logger.info("[%s] Task complete at step %d", self.session_id, step)
                    break

        except Exception as exc:
            logger.exception("[%s] Unhandled error", self.session_id)
            return TaskResult(
                task=task,
                success=False,
                steps_taken=step,
                actions=list(self._actions),
                final_message=str(exc),
                elapsed_seconds=time.monotonic() - start,
                session_id=self.session_id,
            )

        return TaskResult(
            task=task,
            success=bool(final_message),
            steps_taken=step,
            actions=list(self._actions),
            final_message=final_message,
            elapsed_seconds=time.monotonic() - start,
            session_id=self.session_id,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _process_response(
        self,
        response: Any,
        step: int,
        screenshot_before: str,
    ) -> tuple[bool, str]:
        """
        Interpret a model response: execute tool calls or extract text.

        Returns:
            (done, final_text) where done=True means the loop should stop.
        """
        if not hasattr(response, "content"):
            return True, str(response)

        final_text = ""
        has_tool_use = False

        for block in response.content:
            block_type = getattr(block, "type", None)

            if block_type == "text":
                final_text = getattr(block, "text", "")

            elif block_type == "tool_use":
                has_tool_use = True
                action_type = getattr(block, "name", "unknown")
                params: dict[str, Any] = getattr(block, "input", {})

                record = ActionRecord(
                    step=step,
                    action_type=action_type,
                    parameters=params,
                    timestamp=time.time(),
                    screenshot_before=screenshot_before,
                    status=StepStatus.PENDING,
                )

                # Approval gate
                if self.config.require_approval and self._approval_callback:
                    record.status = StepStatus.AWAITING_APPROVAL
                    approved = self._approval_callback(record)
                    if not approved:
                        record.status = StepStatus.FAILED
                        record.error = "Rejected by human reviewer"
                        self._actions.append(record)
                        continue

                record.status = StepStatus.RUNNING
                success = self.screen.execute_action(action_type, params)
                record.screenshot_after = self.screen.take_screenshot()
                record.status = StepStatus.DONE if success else StepStatus.FAILED
                self._actions.append(record)

                self._messages.append(
                    {
                        "role": "assistant",
                        "content": response.content,
                    }
                )

        # If there were no tool uses, the model is done
        return not has_tool_use, final_text


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _generate_id() -> str:
    return uuid.uuid4().hex[:12]
