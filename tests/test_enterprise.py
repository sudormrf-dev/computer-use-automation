"""Tests for enterprise patterns: session state, RBAC, multi-screen, VDI."""

from __future__ import annotations

from pathlib import Path

import pytest
from patterns.enterprise_patterns.multi_screen import (
    MultiScreenManager,
    Screen,
    ScreenLayout,
)
from patterns.enterprise_patterns.role_based_access import (
    Permission,
    PermissionDeniedError,
    RBACManager,
    admin_role,
    rbac_required,
    read_only_role,
    standard_user_role,
)
from patterns.enterprise_patterns.vdi_integration import (
    VDIConfig,
    VDIProvider,
    VDISession,
)
from patterns.session_persistence.checkpoint_system import CheckpointSystem
from patterns.session_persistence.crash_recovery import CrashRecovery
from patterns.session_persistence.session_state import (
    SessionSnapshot,
    SessionState,
    new_session_id,
)

# ---------------------------------------------------------------------------
# SessionState / serialization round-trip
# ---------------------------------------------------------------------------


def test_session_snapshot_round_trip() -> None:
    snap = SessionSnapshot(
        session_id="test_123",
        task="click the button",
        step=5,
        messages=[{"role": "user", "content": "hello"}],
        actions=[{"action_type": "left_click", "step": 1}],
        metadata={"env": "prod"},
    )
    json_str = snap.to_json()
    restored = SessionSnapshot.from_json(json_str)
    assert restored.session_id == "test_123"
    assert restored.step == 5
    assert restored.metadata["env"] == "prod"
    assert restored.messages[0]["role"] == "user"


def test_session_state_save_and_load(tmp_path: Path) -> None:
    state = SessionState(storage_dir=tmp_path)
    snap = SessionSnapshot(
        session_id="abc", task="test task", step=3, messages=[], actions=[]
    )
    state.save(snap)
    loaded = state.load("abc")
    assert loaded.task == "test task"
    assert loaded.step == 3


def test_session_state_list_sessions(tmp_path: Path) -> None:
    state = SessionState(storage_dir=tmp_path)
    for sid in ["s1", "s2", "s3"]:
        state.save(SessionSnapshot(session_id=sid, task="t", step=0, messages=[], actions=[]))
    sessions = state.list_sessions()
    assert set(sessions) == {"s1", "s2", "s3"}


def test_session_state_not_found_raises(tmp_path: Path) -> None:
    state = SessionState(storage_dir=tmp_path)
    with pytest.raises(FileNotFoundError):
        state.load("nonexistent")


def test_new_session_id_unique() -> None:
    ids = {new_session_id() for _ in range(100)}
    assert len(ids) == 100


# ---------------------------------------------------------------------------
# CrashRecovery
# ---------------------------------------------------------------------------


def test_crash_recovery_no_crash(tmp_path: Path) -> None:
    recovery = CrashRecovery(state_dir=tmp_path)
    result = recovery.check_for_crash("clean_session")
    assert not result.recovered


def test_crash_recovery_detects_crash(tmp_path: Path) -> None:
    recovery = CrashRecovery(state_dir=tmp_path)
    sid = "crashed_session"
    # Simulate: begin session (writes lock) + heartbeat (writes snapshot)
    recovery.begin_session(sid)
    recovery.record_heartbeat(sid, step=3, task="my task", messages=[], actions=[])
    # Now simulate crash by NOT calling recovery.clear()
    # Re-check
    result = recovery.check_for_crash(sid)
    assert result.recovered
    assert result.snapshot is not None
    assert result.recovery_step == 3


def test_crash_recovery_clear_removes_state(tmp_path: Path) -> None:
    recovery = CrashRecovery(state_dir=tmp_path)
    sid = "clean_exit"
    recovery.begin_session(sid)
    recovery.record_heartbeat(sid, step=1, task="t", messages=[], actions=[])
    recovery.clear(sid)
    result = recovery.check_for_crash(sid)
    assert not result.recovered


# ---------------------------------------------------------------------------
# CheckpointSystem
# ---------------------------------------------------------------------------


def test_checkpoint_save_and_restore(tmp_path: Path) -> None:
    system = CheckpointSystem(storage_dir=tmp_path)
    snap = SessionSnapshot(
        session_id="ckpt_session", task="big task", step=7, messages=[], actions=[]
    )
    system.save("ckpt_session", label="after_login", step=7, snapshot=snap)
    restored = system.restore("ckpt_session", label="after_login")
    assert restored.step == 7
    assert restored.snapshot.task == "big task"


def test_checkpoint_pruning(tmp_path: Path) -> None:
    system = CheckpointSystem(storage_dir=tmp_path, max_per_session=3)
    sid = "prune_test"
    for i in range(5):
        snap = SessionSnapshot(
            session_id=sid, task="t", step=i, messages=[], actions=[]
        )
        system.save(sid, label=f"step_{i}", step=i, snapshot=snap)
    remaining = system.list(sid)
    assert len(remaining) <= 3


# ---------------------------------------------------------------------------
# RBAC tests
# ---------------------------------------------------------------------------


def test_rbac_allows_permitted_action() -> None:
    rbac = RBACManager()
    rbac.assign_role("s1", standard_user_role())
    assert rbac.has_permission("s1", Permission.LEFT_CLICK)
    assert rbac.has_permission("s1", Permission.TYPE)


def test_rbac_denies_unpermitted_action() -> None:
    rbac = RBACManager()
    rbac.assign_role("s1", standard_user_role())
    assert not rbac.has_permission("s1", Permission.SHELL_EXECUTE)


def test_rbac_require_raises_on_deny() -> None:
    rbac = RBACManager()
    rbac.assign_role("s1", read_only_role())
    with pytest.raises(PermissionDeniedError):
        rbac.require(Permission.TYPE, session_id="s1")


def test_rbac_admin_has_all_permissions() -> None:
    rbac = RBACManager()
    rbac.assign_role("admin_session", admin_role())
    for perm in [Permission.SHELL_EXECUTE, Permission.FILE_WRITE, Permission.TYPE]:
        assert rbac.has_permission("admin_session", perm)


def test_rbac_no_role_denies() -> None:
    rbac = RBACManager()
    assert not rbac.has_permission("unknown_session", Permission.SCREENSHOT)


def test_rbac_decorator_allows() -> None:
    rbac = RBACManager()
    rbac.assign_role("sess", standard_user_role())

    @rbac_required(Permission.LEFT_CLICK, rbac_manager=rbac)
    def click(session_id: str, x: int, y: int) -> str:
        return f"clicked {x},{y}"

    result = click(session_id="sess", x=10, y=20)
    assert result == "clicked 10,20"


def test_rbac_decorator_denies() -> None:
    rbac = RBACManager()
    rbac.assign_role("sess", read_only_role())

    @rbac_required(Permission.SHELL_EXECUTE, rbac_manager=rbac)
    def run_shell(session_id: str, cmd: str) -> str:
        return cmd

    with pytest.raises(PermissionDeniedError):
        run_shell(session_id="sess", cmd="ls")


def test_rbac_check_action_unknown_returns_false() -> None:
    rbac = RBACManager()
    rbac.assign_role("s", admin_role())
    assert not rbac.check_action("s", "totally_unknown_action")


# ---------------------------------------------------------------------------
# MultiScreenManager
# ---------------------------------------------------------------------------


def test_single_screen_layout() -> None:
    layout = ScreenLayout.single()
    assert len(layout.screens) == 1
    assert layout.primary().is_primary


def test_dual_horizontal_layout() -> None:
    layout = ScreenLayout.dual_horizontal()
    manager = MultiScreenManager(layout)
    # Left screen
    screen = manager.resolve_screen(100, 100)
    assert screen.name == "left"
    # Right screen
    screen = manager.resolve_screen(2000, 100)
    assert screen.name == "right"


def test_screen_coordinate_conversion() -> None:
    screen = Screen(
        screen_id=1, x_offset=1920, y_offset=0, width=1920, height=1080, name="right"
    )
    local_x, local_y = screen.to_local(2100, 300)
    assert local_x == 180
    assert local_y == 300
    gx, gy = screen.to_global(180, 300)
    assert gx == 2100
    assert gy == 300


def test_multi_screen_describe_layout() -> None:
    manager = MultiScreenManager(ScreenLayout.dual_horizontal())
    desc = manager.describe_layout()
    assert desc["screen_count"] == 2
    assert len(desc["screens"]) == 2


# ---------------------------------------------------------------------------
# VDI mock session
# ---------------------------------------------------------------------------


def test_vdi_mock_connect_disconnect() -> None:
    config = VDIConfig(provider=VDIProvider.MOCK, host="mock-server")
    with VDISession(config) as vdi:
        assert vdi.is_connected
        screenshot = vdi.take_screenshot()
        assert isinstance(screenshot, bytes)
        assert screenshot[:4] == b"\x89PNG"
    assert not vdi.is_connected


# ---------------------------------------------------------------------------
# New: CrashRecovery stale lock cleanup
# ---------------------------------------------------------------------------


def test_crash_recovery_stale_lock_is_ignored(tmp_path: Path) -> None:
    """A lock file older than max_lock_age_seconds must be cleaned up, not recovered."""
    import time

    recovery = CrashRecovery(state_dir=tmp_path, max_lock_age_seconds=1)
    sid = "stale_session"
    recovery.begin_session(sid)
    recovery.record_heartbeat(sid, step=2, task="stale task", messages=[], actions=[])

    # Backdate the lock file so it appears very old.
    lock_path = tmp_path / f"{sid}.lock"
    old_timestamp = time.time() - 3600  # 1 hour ago
    lock_path.write_text(str(old_timestamp), encoding="utf-8")

    result = recovery.check_for_crash(sid)
    assert not result.recovered
    assert not lock_path.exists(), "Stale lock should have been removed"


def test_crash_recovery_fresh_lock_still_recovered(tmp_path: Path) -> None:
    """A lock file within max_lock_age must still trigger recovery."""
    recovery = CrashRecovery(state_dir=tmp_path, max_lock_age_seconds=3600)
    sid = "fresh_crash"
    recovery.begin_session(sid)
    recovery.record_heartbeat(sid, step=5, task="fresh task", messages=[], actions=[])

    # Lock timestamp is current (written by begin_session), well within age limit.
    result = recovery.check_for_crash(sid)
    assert result.recovered
    assert result.recovery_step == 5


def test_crash_recovery_corrupt_lock_treated_as_fresh(tmp_path: Path) -> None:
    """A lock file with non-numeric content defaults to age=0 (not stale)."""
    recovery = CrashRecovery(state_dir=tmp_path, max_lock_age_seconds=1)
    sid = "corrupt_lock"
    recovery.begin_session(sid)
    recovery.record_heartbeat(sid, step=1, task="t", messages=[], actions=[])

    lock_path = tmp_path / f"{sid}.lock"
    lock_path.write_text("not-a-timestamp", encoding="utf-8")

    # Age defaults to 0 which is < max_lock_age=1, so lock stays and recovery triggers.
    result = recovery.check_for_crash(sid)
    assert result.recovered


# ---------------------------------------------------------------------------
# New: RBAC role mutation (grant / revoke)
# ---------------------------------------------------------------------------


def test_rbac_role_grant_and_revoke() -> None:
    """Role.grant() and Role.revoke() mutate permissions correctly."""
    role = standard_user_role()
    assert not role.has_permission(Permission.SHELL_EXECUTE)

    role.grant(Permission.SHELL_EXECUTE)
    assert role.has_permission(Permission.SHELL_EXECUTE)

    role.revoke(Permission.SHELL_EXECUTE)
    assert not role.has_permission(Permission.SHELL_EXECUTE)


def test_rbac_check_action_maps_correctly() -> None:
    """check_action must map known action strings to the right permission."""
    rbac = RBACManager()
    rbac.assign_role("s", standard_user_role())

    assert rbac.check_action("s", "left_click")
    assert rbac.check_action("s", "screenshot")
    assert not rbac.check_action("s", "bash")
    assert not rbac.check_action("s", "write_file")
