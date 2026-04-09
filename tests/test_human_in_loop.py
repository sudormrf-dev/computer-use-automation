"""Tests for human-in-the-loop patterns: approval workflow and audit trail."""

from __future__ import annotations

import asyncio
import json
import stat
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


# ---------------------------------------------------------------------------
# New: approval timeout behavior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_approval_timeout_returns_timed_out_decision() -> None:
    """Timeout must produce TIMED_OUT, not raise an exception to the caller."""

    async def never_responds(req: ApprovalRequest) -> ApprovalResponse:
        await asyncio.sleep(9999)
        return ApprovalResponse(request_id=req.request_id, decision=ApprovalDecision.APPROVED)

    workflow = ApprovalWorkflow(backend=never_responds, timeout_seconds=0.01)
    req = ApprovalRequest(action_type="shell", parameters={"cmd": "ls"}, risk_level="high")
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.TIMED_OUT
    assert resp.reviewer == "system"
    assert "0.01" in resp.reason or "No response" in resp.reason


@pytest.mark.asyncio
async def test_approval_timeout_with_escalation_backend() -> None:
    """When a timeout occurs and an escalation backend is configured, it is called."""

    async def slow_primary(req: ApprovalRequest) -> ApprovalResponse:
        await asyncio.sleep(9999)
        return ApprovalResponse(request_id=req.request_id, decision=ApprovalDecision.APPROVED)

    escalation_called: list[str] = []

    async def escalation_backend(req: ApprovalRequest) -> ApprovalResponse:
        escalation_called.append(req.request_id)
        return ApprovalResponse(
            request_id=req.request_id,
            decision=ApprovalDecision.APPROVED,
            reviewer="escalation_reviewer",
        )

    workflow = ApprovalWorkflow(
        backend=slow_primary,
        timeout_seconds=0.01,
        escalation_backend=escalation_backend,
    )
    req = ApprovalRequest(action_type="type", parameters={}, risk_level="critical")
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.ESCALATED
    assert len(escalation_called) == 1


@pytest.mark.asyncio
async def test_approval_high_risk_not_auto_approved() -> None:
    """High-risk actions must NOT be auto-approved even with auto_approve_low_risk=True."""
    workflow = ApprovalWorkflow(
        backend=make_auto_reject_backend(),
        auto_approve_low_risk=True,
    )
    req = ApprovalRequest(action_type="shell", parameters={}, risk_level="high")
    resp = await workflow.request_approval(req)
    assert resp.decision == ApprovalDecision.REJECTED


# ---------------------------------------------------------------------------
# New: RBAC denial
# ---------------------------------------------------------------------------


def test_rbac_denial_logs_and_raises() -> None:
    """require() must raise PermissionDeniedError with meaningful message."""
    from patterns.enterprise_patterns.role_based_access import (
        Permission,
        PermissionDeniedError,
        RBACManager,
        read_only_role,
    )

    rbac = RBACManager()
    rbac.assign_role("ro_session", read_only_role())
    with pytest.raises(PermissionDeniedError, match="shell_execute"):
        rbac.require(Permission.SHELL_EXECUTE, session_id="ro_session")


def test_rbac_denial_unassigned_session() -> None:
    """Sessions with no assigned role must be denied all permissions."""
    from patterns.enterprise_patterns.role_based_access import (
        Permission,
        PermissionDeniedError,
        RBACManager,
    )

    rbac = RBACManager()
    with pytest.raises(PermissionDeniedError, match="unassigned"):
        rbac.require(Permission.SCREENSHOT, session_id="ghost_session")


def test_rbac_thread_safety() -> None:
    """Concurrent role assignments and checks must not raise or corrupt state."""
    import threading

    from patterns.enterprise_patterns.role_based_access import (
        Permission,
        RBACManager,
        standard_user_role,
    )

    rbac = RBACManager()
    errors: list[Exception] = []

    def worker(session_id: str) -> None:
        try:
            rbac.assign_role(session_id, standard_user_role())
            for _ in range(50):
                rbac.has_permission(session_id, Permission.LEFT_CLICK)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"s{i}",)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [], f"Thread safety errors: {errors}"


# ---------------------------------------------------------------------------
# New: audit trail file integrity
# ---------------------------------------------------------------------------


def test_audit_trail_file_permissions(tmp_path: Path) -> None:
    """Audit log file must be created with mode 0o600 (owner read/write only)."""
    log_file = tmp_path / "secure_audit.jsonl"
    with AuditTrail(session_id="sec1", log_file=log_file) as trail:
        trail.log_action("screenshot", {}, step=0)

    file_mode = stat.S_IMODE(log_file.stat().st_mode)
    assert file_mode == 0o600, f"Expected 0o600, got {oct(file_mode)}"


def test_audit_trail_jsonl_integrity(tmp_path: Path) -> None:
    """Every line in the JSONL file must be valid JSON with required fields."""
    log_file = tmp_path / "integrity.jsonl"
    with AuditTrail(session_id="integ1", log_file=log_file) as trail:
        trail.log_action("left_click", {"coordinate": [10, 20]}, step=1)
        trail.log_approval("req_x", "approved", "alice", "left_click")
        trail.log_security_event("rbac_denial", "denied shell access")
        trail.log_session_event("session_end", "completed normally")

    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    for line in lines:
        record = json.loads(line)
        assert "event_id" in record
        assert "session_id" in record
        assert "timestamp" in record
        assert "severity" in record
        assert "category" in record
        assert record["session_id"] == "integ1"


def test_audit_trail_min_severity_filters_events(tmp_path: Path) -> None:
    """Events below min_severity must not appear in memory or file."""
    log_file = tmp_path / "filtered.jsonl"
    with AuditTrail(
        session_id="filt1", log_file=log_file, min_severity=EventSeverity.WARNING
    ) as trail:
        trail.log_action("screenshot", {}, step=0)  # INFO — should be filtered
        trail.log_session_event(
            "low_event", "debug noise", severity=EventSeverity.DEBUG
        )  # DEBUG — filtered
        trail.log_security_event("suspicious_action", "risky cmd")  # WARNING — kept

    assert len(trail.all_events()) == 1
    assert trail.all_events()[0].category.value == "security"
    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1


def test_audit_trail_sink_called_for_each_event() -> None:
    """Custom sinks must receive every emitted event."""
    received: list[str] = []

    def my_sink(event: AuditEvent) -> None:
        received.append(event.event_type)

    trail = AuditTrail(session_id="sink1", sinks=[my_sink])
    trail.log_action("type", {"text": "hello"}, step=1)
    trail.log_session_event("done", "finished")
    trail.close()

    assert received == ["action_executed", "done"]


def test_audit_trail_sink_error_does_not_propagate() -> None:
    """A failing sink must not prevent the event from being recorded in memory."""

    def bad_sink(event: AuditEvent) -> None:
        msg = "sink exploded"
        raise RuntimeError(msg)

    trail = AuditTrail(session_id="badsk", sinks=[bad_sink])
    trail.log_action("screenshot", {}, step=0)
    assert len(trail.all_events()) == 1  # event stored despite sink failure
    trail.close()
