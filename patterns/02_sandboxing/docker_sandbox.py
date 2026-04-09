"""
Docker sandbox management for computer use.

Wraps Docker CLI via subprocess to create isolated containers with
virtual framebuffers (Xvfb). Provides a clean context manager API.
"""

from __future__ import annotations

import logging
import subprocess
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Self

logger = logging.getLogger(__name__)

_DEFAULT_IMAGE = "ghcr.io/anthropics/anthropic-quickstarts:computer-use-demo-latest"


@dataclass
class SandboxConfig:
    """Configuration for a Docker-based computer-use sandbox."""

    image: str = _DEFAULT_IMAGE
    display: str = ":99"
    screen_width: int = 1920
    screen_height: int = 1080
    screen_depth: int = 24
    memory_limit: str = "2g"
    cpu_quota: int = 100000  # microseconds per period (100% of one core)
    cpu_period: int = 100000
    network: str = "none"  # isolated by default
    extra_env: dict[str, str] = field(default_factory=dict)
    volumes: dict[str, str] = field(default_factory=dict)  # host_path -> container_path
    timeout_seconds: float = 60.0


class SandboxError(RuntimeError):
    """Raised when sandbox operations fail."""


class DockerSandbox:
    """
    Manages an ephemeral Docker container for computer-use automation.

    The container exposes a virtual X display backed by Xvfb so that
    Claude's computer-use tool can take screenshots and emit actions.

    Usage::

        config = SandboxConfig(network="none", memory_limit="1g")
        with DockerSandbox(config) as sandbox:
            container_id = sandbox.container_id
            screenshot = sandbox.take_screenshot()
    """

    def __init__(self, config: SandboxConfig | None = None) -> None:
        self.config = config or SandboxConfig()
        self._container_id: str | None = None
        self._started = False

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> str:
        """
        Create and start the Docker container.

        Returns:
            The container ID (short form).

        Raises:
            SandboxError: if Docker is unavailable or the container fails to start.
        """
        cfg = self.config
        env_args: list[str] = []
        for k, v in {
            "DISPLAY": cfg.display,
            "SCREEN_WIDTH": str(cfg.screen_width),
            "SCREEN_HEIGHT": str(cfg.screen_height),
            "SCREEN_DEPTH": str(cfg.screen_depth),
            **cfg.extra_env,
        }.items():
            env_args += ["-e", f"{k}={v}"]

        vol_args: list[str] = []
        for host, container in cfg.volumes.items():
            vol_args += ["-v", f"{host}:{container}"]

        cmd = [
            "docker",
            "run",
            "-d",
            "--rm",
            f"--memory={cfg.memory_limit}",
            f"--cpu-period={cfg.cpu_period}",
            f"--cpu-quota={cfg.cpu_quota}",
            f"--network={cfg.network}",
            *env_args,
            *vol_args,
            cfg.image,
        ]

        logger.info("Starting sandbox: %s", " ".join(cmd))
        result = self._run(cmd)
        self._container_id = result.stdout.strip()[:12]
        self._started = True
        logger.info("Sandbox started: %s", self._container_id)

        self._wait_for_display()
        return self._container_id

    def stop(self) -> None:
        """Stop and remove the container (--rm handles cleanup)."""
        if self._container_id and self._started:
            logger.info("Stopping sandbox: %s", self._container_id)
            subprocess.run(
                ["docker", "stop", self._container_id],
                capture_output=True,
                timeout=30,
                check=False,
            )
            self._started = False

    # ------------------------------------------------------------------
    # Operations
    # ------------------------------------------------------------------

    @property
    def container_id(self) -> str:
        if not self._container_id:
            msg = "Sandbox not started"
            raise SandboxError(msg)
        return self._container_id

    def exec(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        """Run a command inside the sandbox container."""
        full_cmd = ["docker", "exec", self.container_id, *command]
        return self._run(full_cmd)

    def take_screenshot(self) -> bytes:
        """
        Capture a screenshot from the container's virtual display.

        Returns:
            Raw PNG bytes.
        """
        result = self.exec(
            ["import", "-window", "root", "-display", self.config.display, "png:-"]
        )
        return result.stdout.encode("latin-1")  # binary stdout

    def copy_to(self, host_path: str, container_path: str) -> None:
        """Copy a file from the host into the container."""
        self._run(["docker", "cp", host_path, f"{self.container_id}:{container_path}"])

    def copy_from(self, container_path: str, host_path: str) -> None:
        """Copy a file from the container to the host."""
        self._run(["docker", "cp", f"{self.container_id}:{container_path}", host_path])

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _wait_for_display(self, retries: int = 10, delay: float = 0.5) -> None:
        """Poll until Xvfb is ready inside the container."""
        for i in range(retries):
            try:
                result = self.exec(["xdpyinfo", "-display", self.config.display])
                if result.returncode == 0:
                    logger.debug("Display ready after %d retries", i)
                    return
            except SandboxError:
                pass
            time.sleep(delay)
        logger.warning("Display may not be ready; proceeding anyway")

    @staticmethod
    def _run(cmd: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if result.returncode != 0:
                msg = f"Command {cmd[0]} failed (rc={result.returncode}): {result.stderr[:200]}"
                raise SandboxError(msg)
        except FileNotFoundError as exc:
            msg = f"Docker not found: {exc}"
            raise SandboxError(msg) from exc
        except subprocess.TimeoutExpired as exc:
            msg = f"Command timed out: {cmd}"
            raise SandboxError(msg) from exc
        else:
            return result
