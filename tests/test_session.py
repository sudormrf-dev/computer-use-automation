"""Tests for ComputerUseSession and basic computer use patterns."""

from __future__ import annotations

from typing import Any

from patterns.basic_computer_use.computer_use_session import (
    AnthropicClient,
    ComputerUseSession,
    MockScreenInterface,
    SessionConfig,
    StepStatus,
)

# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class _TextBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class _ToolBlock:
    def __init__(self, name: str, params: dict[str, Any]) -> None:
        self.type = "tool_use"
        self.name = name
        self.input = params


class _Response:
    def __init__(self, *blocks: Any) -> None:
        self.content = list(blocks)


def text_response(text: str) -> _Response:
    return _Response(_TextBlock(text))


def tool_response(name: str, params: dict[str, Any]) -> _Response:
    return _Response(_ToolBlock(name, params))


class ScriptedClient:
    """Returns scripted responses in order."""

    def __init__(self, responses: list[Any]) -> None:
        self._it = iter(responses)

    def create_message(self, **kwargs: Any) -> Any:
        return next(self._it, text_response("done"))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_session_is_anthropic_client_protocol() -> None:
    """ScriptedClient satisfies the AnthropicClient protocol."""
    client = ScriptedClient([text_response("hi")])
    assert isinstance(client, AnthropicClient)


def test_execute_task_returns_task_result() -> None:
    client = ScriptedClient([text_response("Task complete")])
    session = ComputerUseSession(client=client, config=SessionConfig(max_steps=3))
    result = session.execute_task("click the button")
    assert result.task == "click the button"
    assert result.session_id


def test_execute_task_success_on_text_response() -> None:
    """A text-only response (no tool calls) should mark success=True."""
    client = ScriptedClient([text_response("All done")])
    session = ComputerUseSession(client=client)
    result = session.execute_task("do something")
    assert result.success is True
    assert result.steps_taken == 1


def test_execute_task_records_actions() -> None:
    """Tool-use blocks should be recorded in result.actions."""
    client = ScriptedClient(
        [
            tool_response("left_click", {"coordinate": [100, 200]}),
            text_response("done"),
        ]
    )
    session = ComputerUseSession(client=client, config=SessionConfig(max_steps=5))
    result = session.execute_task("click something")
    assert len(result.actions) >= 1
    assert result.actions[0].action_type == "left_click"


def test_execute_task_respects_max_steps() -> None:
    """Session should stop after max_steps even if model keeps using tools."""
    infinite_tools = [tool_response("screenshot", {})] * 100
    client = ScriptedClient(infinite_tools)
    session = ComputerUseSession(client=client, config=SessionConfig(max_steps=3))
    result = session.execute_task("loop forever")
    assert result.steps_taken <= 3


def test_approval_callback_blocks_action() -> None:
    """With require_approval=True and a rejecting callback, actions are not executed."""
    client = ScriptedClient(
        [tool_response("left_click", {"coordinate": [10, 10]}), text_response("done")]
    )
    session = ComputerUseSession(
        client=client,
        config=SessionConfig(require_approval=True, max_steps=5),
    )
    # Always reject
    session.set_approval_callback(lambda _: False)
    result = session.execute_task("click something risky")
    rejected = [a for a in result.actions if a.status == StepStatus.FAILED]
    assert len(rejected) >= 1


def test_approval_callback_allows_action() -> None:
    """With require_approval=True and an approving callback, actions execute."""
    client = ScriptedClient(
        [tool_response("screenshot", {}), text_response("done")]
    )
    session = ComputerUseSession(
        client=client,
        config=SessionConfig(require_approval=True, max_steps=5),
    )
    session.set_approval_callback(lambda _: True)
    result = session.execute_task("take a screenshot")
    approved = [a for a in result.actions if a.status == StepStatus.DONE]
    assert len(approved) >= 1


def test_mock_screen_returns_valid_png() -> None:
    """MockScreenInterface.take_screenshot should return a non-empty base64 string."""
    import base64

    screen = MockScreenInterface()
    b64 = screen.take_screenshot()
    assert isinstance(b64, str)
    # Should be valid base64
    decoded = base64.b64decode(b64)
    assert decoded[:4] == b"\x89PNG"


def test_session_elapsed_time_positive() -> None:
    client = ScriptedClient([text_response("done")])
    session = ComputerUseSession(client=client)
    result = session.execute_task("measure time")
    assert result.elapsed_seconds >= 0
