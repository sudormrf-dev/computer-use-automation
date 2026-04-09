"""
Virtual display management using Xvfb.

Allows running computer-use automation on headless servers without
a physical monitor. Can be used standalone or embedded in DockerSandbox.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Self

logger = logging.getLogger(__name__)


@dataclass
class DisplayConfig:
    """Configuration for a virtual X display."""

    display_number: int = 99
    width: int = 1920
    height: int = 1080
    depth: int = 24
    dpi: int = 96
    xvfb_extra_args: list[str] | None = None


class DisplayError(RuntimeError):
    """Raised when virtual display operations fail."""


class VirtualDisplay:
    """
    Manages an Xvfb virtual framebuffer process.

    Example::

        with VirtualDisplay(DisplayConfig(display_number=99)) as vd:
            os.environ["DISPLAY"] = vd.display_string
            # run GUI apps
    """

    def __init__(self, config: DisplayConfig | None = None) -> None:
        self.config = config or DisplayConfig()
        self._process: subprocess.Popen[str] | None = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def display_string(self) -> str:
        """X display string, e.g. ':99'."""
        return f":{self.config.display_number}"

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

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

    def start(self) -> None:
        """
        Launch an Xvfb process in the background.

        Raises:
            DisplayError: if Xvfb is not installed or fails to start.
        """
        cfg = self.config
        screen_spec = f"{cfg.width}x{cfg.height}x{cfg.depth}"
        cmd = [
            "Xvfb",
            self.display_string,
            "-screen",
            "0",
            screen_spec,
            "-dpi",
            str(cfg.dpi),
            "-nolisten",
            "tcp",
            *(cfg.xvfb_extra_args or []),
        ]

        logger.info("Starting Xvfb: %s", " ".join(cmd))
        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            msg = "Xvfb not found — install xvfb package"
            raise DisplayError(msg) from exc

        self._wait_ready()
        logger.info("Xvfb ready on %s", self.display_string)

    def stop(self) -> None:
        """Terminate the Xvfb process."""
        if self._process and self.is_running:
            logger.info("Stopping Xvfb on %s", self.display_string)
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------

    def set_env(self) -> None:
        """Set DISPLAY environment variable for the current process."""
        os.environ["DISPLAY"] = self.display_string

    def take_screenshot_raw(self, output_path: str) -> None:
        """
        Capture the virtual display to a PNG file using scrot.

        Args:
            output_path: Destination file path (must end in .png).
        """
        if not self.is_running:
            msg = "Virtual display is not running"
            raise DisplayError(msg)
        env = {**os.environ, "DISPLAY": self.display_string}
        result = subprocess.run(
            ["scrot", output_path],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            msg = f"scrot failed: {result.stderr}"
            raise DisplayError(msg)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _wait_ready(self, retries: int = 20, delay: float = 0.1) -> None:
        """Poll xdpyinfo until the display accepts connections."""
        env = {**os.environ, "DISPLAY": self.display_string}
        for i in range(retries):
            result = subprocess.run(
                ["xdpyinfo"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0:
                logger.debug("Display ready after %d attempts", i + 1)
                return
            time.sleep(delay)
        # Non-fatal — Xvfb may still work
        logger.warning("xdpyinfo check failed; display may not be ready")
