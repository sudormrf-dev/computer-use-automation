"""
Multi-screen / multi-monitor support for computer-use automation.

Manages screen topology — which monitor is active, how coordinates
map across displays, and how to route actions to the correct screen.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class Screen:
    """Represents a single physical or virtual monitor."""

    screen_id: int
    x_offset: int
    y_offset: int
    width: int
    height: int
    name: str = ""
    is_primary: bool = False
    display: str = ":0"

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) in global coordinate space."""
        return (
            self.x_offset,
            self.y_offset,
            self.x_offset + self.width,
            self.y_offset + self.height,
        )

    def contains(self, x: int, y: int) -> bool:
        """Return True if (x, y) falls within this screen."""
        left, top, right, bottom = self.bounds
        return left <= x < right and top <= y < bottom

    def to_local(self, x: int, y: int) -> tuple[int, int]:
        """Convert global coordinates to screen-local coordinates."""
        return x - self.x_offset, y - self.y_offset

    def to_global(self, local_x: int, local_y: int) -> tuple[int, int]:
        """Convert screen-local coordinates to global coordinates."""
        return local_x + self.x_offset, local_y + self.y_offset


@dataclass
class ScreenLayout:
    """The complete set of screens in a multi-monitor setup."""

    screens: list[Screen] = field(default_factory=list)

    def primary(self) -> Screen | None:
        """Return the primary screen, or the first one if none is flagged."""
        for s in self.screens:
            if s.is_primary:
                return s
        return self.screens[0] if self.screens else None

    def find_screen(self, x: int, y: int) -> Screen | None:
        """Return the screen that contains global position (x, y)."""
        for s in self.screens:
            if s.contains(x, y):
                return s
        return None

    def total_bounds(self) -> tuple[int, int, int, int]:
        """Bounding box covering all screens."""
        if not self.screens:
            return (0, 0, 0, 0)
        left = min(s.x_offset for s in self.screens)
        top = min(s.y_offset for s in self.screens)
        right = max(s.x_offset + s.width for s in self.screens)
        bottom = max(s.y_offset + s.height for s in self.screens)
        return (left, top, right, bottom)

    @classmethod
    def single(cls, width: int = 1920, height: int = 1080) -> ScreenLayout:
        """Convenience constructor for a single-monitor layout."""
        return cls(
            screens=[
                Screen(
                    screen_id=0,
                    x_offset=0,
                    y_offset=0,
                    width=width,
                    height=height,
                    name="primary",
                    is_primary=True,
                )
            ]
        )

    @classmethod
    def dual_horizontal(
        cls,
        width: int = 1920,
        height: int = 1080,
    ) -> ScreenLayout:
        """Convenience: two monitors side by side."""
        return cls(
            screens=[
                Screen(
                    screen_id=0,
                    x_offset=0,
                    y_offset=0,
                    width=width,
                    height=height,
                    name="left",
                    is_primary=True,
                ),
                Screen(
                    screen_id=1,
                    x_offset=width,
                    y_offset=0,
                    width=width,
                    height=height,
                    name="right",
                ),
            ]
        )


class MultiScreenManager:
    """
    Routes computer-use actions to the correct screen in a multi-monitor setup.

    Example::

        layout = ScreenLayout.dual_horizontal()
        manager = MultiScreenManager(layout)

        screen = manager.resolve_screen(2500, 400)  # on the right monitor
        local_x, local_y = screen.to_local(2500, 400)
    """

    def __init__(self, layout: ScreenLayout | None = None) -> None:
        self.layout = layout or ScreenLayout.single()
        self._active_screen_id: int = 0

    def resolve_screen(self, global_x: int, global_y: int) -> Screen:
        """
        Find which screen owns a given global coordinate.

        Falls back to the primary screen if coordinates are outside all screens.

        Args:
            global_x: X coordinate in the global coordinate space.
            global_y: Y coordinate in the global coordinate space.

        Returns:
            The Screen that contains (global_x, global_y).
        """
        screen = self.layout.find_screen(global_x, global_y)
        if screen is None:
            logger.warning(
                "Coordinate (%d, %d) is outside all screens; using primary",
                global_x,
                global_y,
            )
            screen = self.layout.primary()
        if screen is None:
            msg = "No screens configured in layout"
            raise RuntimeError(msg)
        return screen

    def set_active_screen(self, screen_id: int) -> None:
        """Set the 'active' screen context for relative coordinate operations."""
        self._active_screen_id = screen_id

    def active_screen(self) -> Screen | None:
        """Return the currently active screen."""
        for s in self.layout.screens:
            if s.screen_id == self._active_screen_id:
                return s
        return self.layout.primary()

    def describe_layout(self) -> dict[str, Any]:
        """Return a JSON-serialisable description of the screen layout."""
        return {
            "total_bounds": self.layout.total_bounds(),
            "screen_count": len(self.layout.screens),
            "screens": [
                {
                    "id": s.screen_id,
                    "name": s.name,
                    "bounds": s.bounds,
                    "primary": s.is_primary,
                }
                for s in self.layout.screens
            ],
        }
