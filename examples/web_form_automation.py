"""
Example: Web form automation with human-in-the-loop approval.

Demonstrates how to combine ComputerUseSession, ApprovalWorkflow,
and AuditTrail to safely automate filling a web form with human review
before any submit/click action.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from patterns.basic_computer_use.computer_use_session import (
    AnthropicClient,
    ComputerUseSession,
    MockScreenInterface,
    SessionConfig,
)
from patterns.human_in_the_loop.approval_workflow import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalWorkflow,
    make_auto_approve_backend,
)
from patterns.human_in_the_loop.audit_trail import AuditTrail

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class MockAnthropicClient:
    """Test double: returns a scripted sequence of responses."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = iter(responses)

    def create_message(self, **kwargs: Any) -> Any:
        try:
            return next(self._responses)
        except StopIteration:
            return _TextResponse("Task complete — form submitted.")


class _TextResponse:
    def __init__(self, text: str) -> None:
        self.content = [_TextBlock(text)]
        self.stop_reason = "end_turn"


class _TextBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


async def run_form_automation(dry_run: bool = True) -> None:
    """
    Automate filling a web contact form.

    In production, replace MockAnthropicClient with anthropic.Anthropic()
    and MockScreenInterface with a real screenshot adapter.

    Args:
        dry_run: If True, use auto-approve backend (no human prompts).
    """
    logger.info("Starting web form automation (dry_run=%s)", dry_run)

    # --- Approval workflow ---
    if dry_run:
        backend = make_auto_approve_backend(reviewer_name="test_harness")
    else:
        from patterns.human_in_the_loop.approval_workflow import _console_backend

        backend = _console_backend

    workflow = ApprovalWorkflow(backend=backend, timeout_seconds=60)

    # --- Audit trail ---
    trail = AuditTrail(session_id="form_demo")
    trail.log_session_event("session_start", "Web form automation starting")

    # --- Session config (require_approval for all clicks) ---
    config = SessionConfig(
        max_steps=10,
        require_approval=True,
    )

    client: AnthropicClient = MockAnthropicClient(
        [
            _TextResponse("I'll navigate to the form and fill it out."),
            _TextResponse("Form filled. Ready to submit."),
        ]
    )

    session = ComputerUseSession(
        client=client,
        config=config,
        screen=MockScreenInterface(),
        session_id="form_demo",
    )

    # Wire approval workflow into the session
    def sync_approval_gate(action_record: Any) -> bool:
        """Bridge sync session callback to async approval workflow."""
        req = ApprovalRequest(
            session_id=session.session_id,
            step=action_record.step,
            action_type=action_record.action_type,
            parameters=action_record.parameters,
            risk_level="medium" if action_record.action_type == "left_click" else "low",
        )
        loop = asyncio.new_event_loop()
        response = loop.run_until_complete(workflow.request_approval(req))
        loop.close()

        trail.log_approval(
            request_id=req.request_id,
            decision=response.decision.value,
            reviewer=response.reviewer,
            action_type=req.action_type,
            reason=response.reason,
        )
        return response.decision == ApprovalDecision.APPROVED

    session.set_approval_callback(sync_approval_gate)

    # Execute the task
    result = session.execute_task(
        "Open Chrome, navigate to https://example.com/contact, "
        "fill in Name='Alice', Email='alice@example.com', and submit."
    )

    trail.log_session_event(
        "session_end",
        f"Session finished: success={result.success} steps={result.steps_taken}",
        payload={"success": result.success, "steps": result.steps_taken},
    )

    logger.info("Result: success=%s steps=%d", result.success, result.steps_taken)
    logger.info("Audit summary: %s", trail.summary())

    return result


if __name__ == "__main__":
    asyncio.run(run_form_automation(dry_run=True))
