"""Tests for human-in-the-loop patterns: approval workflow and audit trail."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from patterns.human_in_the_loop.action_preview import ActionPreview
from patterns.human_in_the_loop.approval_workflow import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalResponse,
    ApprovalWorkflow,
    make_auto_approve_backend,
    make_auto_reject_backend,
)
from patterns.human_in_the_loop.audit_trail import (
    AuditEvent,
    AuditTrail,
    EventCategory,
    EventSeverity,
)

# ---------------------------------------------------------------------------
# ApprovalWorkflow tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_approval_workflow_approves() -> None:
    workflow = ApprovalWorkflow(backend=make_auto_approve_backend())
    req = ApprovalRequest(action_type="left_click", parameters={"coordinate": [100, 100]})
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.APPROVED


@pytest.mark.asyncio
async def test_approval_workflow_rejects() -> None:
    workflow = ApprovalWorkflow(backend=make_auto_reject_backend())
    req = ApprovalRequest(action_type="type", parameters={"text": "rm -rf /"})
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.REJECTED


@pytest.mark.asyncio
async def test_approval_workflow_timeout() -> None:
    """A slow backend should cause a TIMED_OUT decision."""

    async def slow_backend(req: ApprovalRequest) -> ApprovalResponse:
        await asyncio.sleep(10)  # will be cancelled
        return ApprovalResponse(request_id=req.request_id, decision=ApprovalDecision.APPROVED)

    workflow = ApprovalWorkflow(backend=slow_backend, timeout_seconds=0.05)
    req = ApprovalRequest(action_type="screenshot", parameters={})
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.TIMED_OUT


@pytest.mark.asyncio
async def test_approval_workflow_auto_approve_low_risk() -> None:
    """Low-risk actions should be auto-approved when flag is set."""
    workflow = ApprovalWorkflow(
        backend=make_auto_reject_backend(),  # would reject if called
        auto_approve_low_risk=True,
    )
    req = ApprovalRequest(action_type="screenshot", parameters={}, risk_level="low")
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.APPROVED
    assert resp.reviewer == "auto"


# ---------------------------------------------------------------------------
# ActionPreview tests
# ---------------------------------------------------------------------------


def test_action_preview_safe_click() -> None:
    preview = ActionPreview()
    result = preview.assess("left_click", {"coordinate": [100, 200]})
    assert result.action_type == "left_click"
    assert result.risk_level in ("low", "medium")
    assert "100" in result.description or "200" in result.description


def test_action_preview_high_risk_delete() -> None:
    preview = ActionPreview()
    result = preview.assess("type", {"text": "rm -rf / delete everything"})
    assert result.risk_level in ("high", "critical")
    assert not result.reversible


def test_action_preview_critical_password() -> None:
    preview = ActionPreview()
    result = preview.assess("type", {"text": "enter your password here"})
    assert result.risk_level == "critical"


def test_action_preview_screenshot_is_safe() -> None:
    preview = ActionPreview()
    result = preview.assess("screenshot", {})
    assert result.risk_level == "low"
    assert result.reversible


# ---------------------------------------------------------------------------
# AuditTrail tests
# ---------------------------------------------------------------------------


def test_audit_trail_captures_actions() -> None:
    trail = AuditTrail(session_id="s1")
    trail.log_action("left_click", {"coordinate": [0, 0]}, step=1)
    trail.log_action("type", {"text": "hello"}, step=2)
    events = trail.get_events(category=EventCategory.ACTION)
    assert len(events) == 2


def test_audit_trail_captures_approvals() -> None:
    trail = AuditTrail(session_id="s2")
    trail.log_approval("req_001", "approved", "alice", "left_click")
    trail.log_approval("req_002", "rejected", "bob", "type", reason="too risky")
    approvals = trail.get_events(category=EventCategory.APPROVAL)
    assert len(approvals) == 2
    assert approvals[1].severity == EventSeverity.WARNING


def test_audit_trail_summary() -> None:
    trail = AuditTrail(session_id="s3")
    trail.log_action("screenshot", {}, step=0)
    trail.log_session_event("session_start", "started")
    summary = trail.summary()
    assert summary["total_events"] == 2
    assert "action" in summary["by_category"] or "session" in summary["by_category"]


def test_audit_trail_writes_jsonl(tmp_path: Path) -> None:
    log_file = tmp_path / "audit.jsonl"
    with AuditTrail(session_id="s4", log_file=log_file) as trail:
        trail.log_action("type", {"text": "test"}, step=1)
        trail.log_session_event("done", "finished")

    lines = log_file.read_text().strip().split("\n")
    assert len(lines) == 2
    import json

    parsed = json.loads(lines[0])
    assert parsed["session_id"] == "s4"


def test_audit_event_serialization_round_trip() -> None:
    event = AuditEvent(
        session_id="abc",
        event_type="test_event",
        description="hello",
        payload={"x": 1},
    )
    d = event.to_dict()
    restored = AuditEvent.from_dict(d)
    assert restored.session_id == "abc"
    assert restored.payload == {"x": 1}
