"""Tests for sandboxing utilities (resource limits, virtual display config)."""

from __future__ import annotations

import pytest
from patterns.sandboxing.display_virtual import DisplayConfig, VirtualDisplay
from patterns.sandboxing.docker_sandbox import DockerSandbox, SandboxConfig, SandboxError
from patterns.sandboxing.resource_limits import ResourceLimits, get_current_limits

# ---------------------------------------------------------------------------
# DockerSandbox config tests (no Docker daemon required)
# ---------------------------------------------------------------------------


def test_sandbox_config_defaults() -> None:
    cfg = SandboxConfig()
    assert cfg.network == "none"
    assert cfg.memory_limit == "2g"
    assert cfg.screen_width == 1920


def test_sandbox_config_custom() -> None:
    cfg = SandboxConfig(memory_limit="512m", network="bridge", screen_width=1280)
    assert cfg.memory_limit == "512m"
    assert cfg.network == "bridge"


def test_sandbox_raises_without_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """DockerSandbox.start should raise SandboxError if Docker is not found."""
    import subprocess

    def mock_run(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr(subprocess, "run", mock_run)
    sandbox = DockerSandbox(SandboxConfig())
    with pytest.raises(SandboxError):
        sandbox.start()


def test_sandbox_container_id_raises_before_start() -> None:
    sandbox = DockerSandbox()
    with pytest.raises(SandboxError):
        _ = sandbox.container_id


# ---------------------------------------------------------------------------
# VirtualDisplay config tests
# ---------------------------------------------------------------------------


def test_virtual_display_config() -> None:
    cfg = DisplayConfig(display_number=42, width=2560, height=1440)
    vd = VirtualDisplay(cfg)
    assert vd.display_string == ":42"
    assert not vd.is_running


def test_virtual_display_default_config() -> None:
    vd = VirtualDisplay()
    assert vd.display_string == ":99"


def test_virtual_display_raises_without_xvfb(monkeypatch: pytest.MonkeyPatch) -> None:
    """VirtualDisplay.start should raise DisplayError if Xvfb is not found."""
    import subprocess

    from patterns.sandboxing.display_virtual import DisplayError

    def mock_popen(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("Xvfb not found")

    monkeypatch.setattr(subprocess, "Popen", mock_popen)
    vd = VirtualDisplay()
    with pytest.raises(DisplayError):
        vd.start()


# ---------------------------------------------------------------------------
# Resource limits (can run safely as current user)
# ---------------------------------------------------------------------------


def test_get_current_limits_returns_dict() -> None:
    limits = get_current_limits()
    assert isinstance(limits, dict)
    assert "open_files" in limits
    assert "soft" in limits["open_files"]


def test_resource_limits_dataclass() -> None:
    rl = ResourceLimits(max_memory_mb=512, max_cpu_seconds=30, max_open_files=256)
    assert rl.max_memory_mb == 512
    assert rl.no_new_privs is True


def test_resource_limits_defaults() -> None:
    rl = ResourceLimits()
    assert rl.max_memory_mb == 0
    assert rl.max_processes == 256
