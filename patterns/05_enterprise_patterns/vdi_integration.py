"""
VDI (Virtual Desktop Infrastructure) integration.

Provides adapters for connecting Claude computer-use to enterprise VDI
platforms: RDP (via xfreerdp), VNC, and a pluggable generic interface.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Self

logger = logging.getLogger(__name__)


class VDIProvider(StrEnum):
    RDP = "rdp"
    VNC = "vnc"
    CITRIX = "citrix"
    VMWARE_HORIZON = "vmware_horizon"
    MOCK = "mock"


@dataclass
class VDIConfig:
    """Connection parameters for a VDI session."""

    provider: VDIProvider = VDIProvider.MOCK
    host: str = "localhost"
    port: int = 3389
    username: str = ""
    password: str = ""
    domain: str = ""
    display: str = ":10"
    width: int = 1920
    height: int = 1080
    color_depth: int = 32
    extra_args: list[str] = field(default_factory=list)
    # Security
    disable_clipboard: bool = True
    disable_drive_redirect: bool = True
    verify_certificate: bool = True


class VDIError(RuntimeError):
    """Raised on VDI connection or operation failures."""


class VDISession:
    """
    Manages a VDI session and exposes a screenshot/action interface
    compatible with ComputerUseSession.

    Example::

        config = VDIConfig(
            provider=VDIProvider.RDP,
            host="192.168.1.100",
            username="corp\\\\alice",
            password="s3cr3t",
        )
        with VDISession(config) as vdi:
            screenshot = vdi.take_screenshot()
    """

    def __init__(self, config: VDIConfig | None = None) -> None:
        self.config = config or VDIConfig()
        self._process: subprocess.Popen[str] | None = None
        self._connected = False

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> Self:
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.disconnect()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """Establish the VDI connection."""
        cfg = self.config
        if cfg.provider == VDIProvider.MOCK:
            logger.info("Mock VDI: connected to %s", cfg.host)
            self._connected = True
            return

        if cfg.provider == VDIProvider.RDP:
            self._connect_rdp()
        elif cfg.provider == VDIProvider.VNC:
            self._connect_vnc()
        else:
            msg = f"Provider {cfg.provider} not yet implemented"
            raise VDIError(msg)

        self._connected = True

    def disconnect(self) -> None:
        """Terminate the VDI connection."""
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._connected = False
        logger.info("VDI disconnected")

    # ------------------------------------------------------------------
    # Operations
    # ------------------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        return self._connected

    def take_screenshot(self) -> bytes:
        """Capture the current VDI screen as raw PNG bytes."""
        if not self._connected:
            msg = "Not connected to VDI"
            raise VDIError(msg)
        if self.config.provider == VDIProvider.MOCK:
            return self._mock_screenshot()
        result = subprocess.run(
            ["import", "-window", "root", "-display", self.config.display, "png:-"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            msg = f"Screenshot failed: {result.stderr.decode()[:200]}"
            raise VDIError(msg)
        return result.stdout

    def send_key(self, key: str) -> None:
        """Send a key event to the VDI session."""
        if self.config.provider == VDIProvider.MOCK:
            logger.debug("Mock VDI: key=%s", key)
            return
        subprocess.run(
            ["xdotool", "key", "--clearmodifiers", key],
            env={"DISPLAY": self.config.display},
            capture_output=True,
            timeout=5,
            check=False,
        )

    def send_type(self, text: str) -> None:
        """Type text into the VDI session."""
        if self.config.provider == VDIProvider.MOCK:
            logger.debug("Mock VDI: type=%r", text[:20])
            return
        subprocess.run(
            ["xdotool", "type", "--clearmodifiers", text],
            env={"DISPLAY": self.config.display},
            capture_output=True,
            timeout=30,
            check=False,
        )

    def click(self, x: int, y: int, button: int = 1) -> None:
        """Click at the given coordinates."""
        if self.config.provider == VDIProvider.MOCK:
            logger.debug("Mock VDI: click=(%d, %d) btn=%d", x, y, button)
            return
        subprocess.run(
            ["xdotool", "mousemove", str(x), str(y), "click", str(button)],
            env={"DISPLAY": self.config.display},
            capture_output=True,
            timeout=5,
            check=False,
        )

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _connect_rdp(self) -> None:
        cfg = self.config
        cmd = [
            "xfreerdp",
            f"/v:{cfg.host}:{cfg.port}",
            f"/u:{cfg.username}",
            f"/p:{cfg.password}",
            f"/w:{cfg.width}",
            f"/h:{cfg.height}",
            f"/bpp:{cfg.color_depth}",
            f"/d:{cfg.domain}" if cfg.domain else "/d:",
            f"/disp:{cfg.display}",
            "/cert:ignore" if not cfg.verify_certificate else "/cert:tofu",
            *(["/disable-clipboard"] if cfg.disable_clipboard else []),
            *cfg.extra_args,
        ]
        logger.info("Connecting RDP: %s@%s:%d", cfg.username, cfg.host, cfg.port)
        self._process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _connect_vnc(self) -> None:
        cfg = self.config
        cmd = [
            "vncviewer",
            f"{cfg.host}:{cfg.port}",
            "-passwd=/dev/stdin",
            *cfg.extra_args,
        ]
        logger.info("Connecting VNC: %s:%d", cfg.host, cfg.port)
        self._process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if self._process.stdin:
            self._process.stdin.write(cfg.password.encode())
            self._process.stdin.close()

    @staticmethod
    def _mock_screenshot() -> bytes:
        return (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
            b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
            b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
