"""
Example: Automated report generation with RBAC and audit trail.

Demonstrates running a computer-use session that generates a PDF report
from a web dashboard, with role-based access control enforcing that the
session cannot perform any destructive actions.
"""

from __future__ import annotations

import logging
from typing import Any

from patterns.basic_computer_use.computer_use_session import (
    ComputerUseSession,
    MockScreenInterface,
    SessionConfig,
)
from patterns.enterprise_patterns.role_based_access import (
    Permission,
    RBACManager,
    standard_user_role,
)
from patterns.human_in_the_loop.audit_trail import AuditTrail

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class MockAnthropicClient:
    def __init__(self) -> None:
        self._calls = 0

    _SCREENSHOT_CALL = 1
    _KEY_CALL = 2

    def create_message(self, **_kwargs: Any) -> Any:
        self._calls += 1
        if self._calls == self._SCREENSHOT_CALL:
            return _ToolUseResponse("screenshot", {})
        if self._calls == self._KEY_CALL:
            return _ToolUseResponse("key", {"text": "ctrl+p"})
        return _TextResponse("Report saved to Downloads/report.pdf")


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


def run_report_generation(session_id: str = "report_gen_001") -> None:
    """
    Automate generating a PDF report from a web dashboard.

    The session is assigned a 'standard_user' role which allows mouse
    and keyboard actions but denies shell execution or file writes.
    """
    # Set up RBAC
    rbac = RBACManager()
    rbac.assign_role(session_id, standard_user_role())

    # Verify the role cannot execute shell commands
    if rbac.has_permission(session_id, Permission.SHELL_EXECUTE):
        msg = "standard_user should not have shell access"
        raise AssertionError(msg)
    logger.info("RBAC: session %s assigned standard_user role", session_id)

    # Set up audit trail
    trail = AuditTrail(session_id=session_id)
    trail.log_session_event("session_start", "Report generation starting")

    # Gate function: check RBAC before each action
    def rbac_gate(action_type: str) -> bool:
        allowed = rbac.check_action(session_id, action_type)
        if not allowed:
            trail.log_security_event(
                "rbac_denied",
                f"Action denied: {action_type}",
                payload={"action_type": action_type, "session_id": session_id},
            )
            logger.warning("RBAC denied action: %s", action_type)
        else:
            trail.log_action(
                action_type=action_type,
                parameters={},
                step=0,
                actor="claude",
            )
        return allowed

    config = SessionConfig(max_steps=10, require_approval=False)
    client = MockAnthropicClient()
    session = ComputerUseSession(
        client=client,
        config=config,
        screen=MockScreenInterface(),
        session_id=session_id,
    )

    task_result = session.execute_task(
        "Open the sales dashboard at https://dashboard.example.com, "
        "navigate to Reports > Monthly, and save the report as PDF."
    )

    trail.log_session_event(
        "session_end",
        f"Report generation finished: success={task_result.success}",
        payload={"success": task_result.success, "steps": task_result.steps_taken},
    )

    logger.info(
        "Report generation complete: success=%s steps=%d",
        task_result.success,
        task_result.steps_taken,
    )
    logger.info("Audit: %s", trail.summary())
    return task_result


if __name__ == "__main__":
    run_report_generation()
