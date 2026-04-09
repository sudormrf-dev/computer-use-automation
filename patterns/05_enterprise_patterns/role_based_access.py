"""
Role-based access control (RBAC) for computer-use automation.

Restricts which computer-use actions a session is allowed to perform
based on the role assigned to it. Provides a decorator for protecting
action handlers and a manager for role/permission administration.
"""

from __future__ import annotations

import functools
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------


class Permission(StrEnum):
    """Granular permissions for computer-use actions."""

    # Read-only
    SCREENSHOT = "screenshot"
    CURSOR_POSITION = "cursor_position"

    # Mouse
    MOUSE_MOVE = "mouse_move"
    LEFT_CLICK = "left_click"
    RIGHT_CLICK = "right_click"
    DOUBLE_CLICK = "double_click"
    SCROLL = "scroll"
    DRAG = "drag"

    # Keyboard
    TYPE = "type"
    KEY_PRESS = "key_press"

    # System
    SHELL_EXECUTE = "shell_execute"
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    CLIPBOARD = "clipboard"

    # Meta
    ALL = "*"  # Grants every permission


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


@dataclass
class Role:
    """A named set of permissions."""

    name: str
    permissions: set[Permission] = field(default_factory=set)
    description: str = ""

    def has_permission(self, perm: Permission) -> bool:
        """Return True if this role grants the given permission."""
        return Permission.ALL in self.permissions or perm in self.permissions

    def grant(self, *perms: Permission) -> Role:
        """Add permissions to this role (fluent API)."""
        self.permissions.update(perms)
        return self

    def revoke(self, *perms: Permission) -> Role:
        """Remove permissions from this role."""
        self.permissions.difference_update(perms)
        return self


# ---------------------------------------------------------------------------
# Built-in roles
# ---------------------------------------------------------------------------


def read_only_role() -> Role:
    """Can only observe the screen, no interaction."""
    return Role(
        name="read_only",
        permissions={Permission.SCREENSHOT, Permission.CURSOR_POSITION},
        description="Observe-only; no input allowed",
    )


def standard_user_role() -> Role:
    """Typical end-user actions: mouse + keyboard, no shell."""
    return Role(
        name="standard_user",
        permissions={
            Permission.SCREENSHOT,
            Permission.CURSOR_POSITION,
            Permission.MOUSE_MOVE,
            Permission.LEFT_CLICK,
            Permission.RIGHT_CLICK,
            Permission.DOUBLE_CLICK,
            Permission.SCROLL,
            Permission.TYPE,
            Permission.KEY_PRESS,
            Permission.CLIPBOARD,
        },
        description="Standard user: mouse and keyboard, no shell or file system access",
    )


def admin_role() -> Role:
    """Full access including shell and file system."""
    return Role(
        name="admin",
        permissions={Permission.ALL},
        description="Full access",
    )


# ---------------------------------------------------------------------------
# RBAC manager
# ---------------------------------------------------------------------------


class PermissionDeniedError(PermissionError):
    """Raised when an action is not permitted for the current role."""


class RBACManager:
    """
    Manages roles and checks permissions for a session.

    Example::

        rbac = RBACManager()
        rbac.assign_role("session_abc", standard_user_role())

        # Check before executing
        try:
            rbac.require(Permission.SHELL_EXECUTE, session_id="session_abc")
        except PermissionDeniedError:
            logger.warning("Shell access denied")

        # Or use the decorator
        @rbac_required(Permission.LEFT_CLICK, rbac_manager=rbac)
        def handle_click(session_id, x, y):
            ...
    """

    def __init__(self) -> None:
        self._roles: dict[str, Role] = {}  # session_id -> Role
        self._lock = threading.RLock()  # guards _roles for concurrent access

    def assign_role(self, session_id: str, role: Role) -> None:
        """Assign a role to a session."""
        with self._lock:
            self._roles[session_id] = role
        logger.info("Assigned role %r to session %s", role.name, session_id)

    def get_role(self, session_id: str) -> Role | None:
        """Return the role assigned to a session, or None."""
        with self._lock:
            return self._roles.get(session_id)

    def has_permission(self, session_id: str, perm: Permission) -> bool:
        """Return True if the session's role grants the permission."""
        with self._lock:
            role = self._roles.get(session_id)
        if role is None:
            logger.warning("No role assigned to session %s; denying %s", session_id, perm)
            return False
        return role.has_permission(perm)

    def require(self, perm: Permission, session_id: str) -> None:
        """
        Assert that a session has a permission.

        Raises:
            PermissionDeniedError: if the permission is not granted.
        """
        if not self.has_permission(session_id, perm):
            with self._lock:
                role = self._roles.get(session_id)
            role_name = role.name if role else "unassigned"
            msg = (
                f"Permission denied: session={session_id} role={role_name} "
                f"required={perm.value}"
            )
            logger.warning(msg)
            raise PermissionDeniedError(msg)

    def check_action(self, session_id: str, action_type: str) -> bool:
        """
        Map a computer-use action_type string to a Permission and check it.

        Returns True if allowed, False if denied.
        """
        perm = _ACTION_TO_PERMISSION.get(action_type)
        if perm is None:
            # Unknown action — deny by default (fail secure)
            logger.warning("Unknown action type %r; denying", action_type)
            return False
        return self.has_permission(session_id, perm)


# ---------------------------------------------------------------------------
# Decorator
# ---------------------------------------------------------------------------


def rbac_required(
    permission: Permission,
    rbac_manager: RBACManager,
    session_id_arg: str = "session_id",
) -> Callable[[F], F]:
    """
    Decorator that enforces RBAC before calling the wrapped function.

    The decorated function must accept a ``session_id`` keyword argument
    (or the name specified by ``session_id_arg``).

    Example::

        @rbac_required(Permission.LEFT_CLICK, rbac_manager=my_rbac)
        def perform_click(session_id: str, x: int, y: int) -> None:
            ...
    """

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            sid = kwargs.get(session_id_arg)
            if sid is None and args:
                # Try positional arg (first arg is usually session_id)
                sid = args[0]
            if sid is None:
                msg = f"Cannot determine session_id for RBAC check on {fn.__name__}"
                raise PermissionDeniedError(msg)
            rbac_manager.require(permission, session_id=str(sid))
            return fn(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


# ---------------------------------------------------------------------------
# Action → permission mapping
# ---------------------------------------------------------------------------

_ACTION_TO_PERMISSION: dict[str, Permission] = {
    "screenshot": Permission.SCREENSHOT,
    "cursor_position": Permission.CURSOR_POSITION,
    "mouse_move": Permission.MOUSE_MOVE,
    "left_click": Permission.LEFT_CLICK,
    "right_click": Permission.RIGHT_CLICK,
    "double_click": Permission.DOUBLE_CLICK,
    "scroll": Permission.SCROLL,
    "drag": Permission.DRAG,
    "type": Permission.TYPE,
    "key": Permission.KEY_PRESS,
    "key_press": Permission.KEY_PRESS,
    "shell": Permission.SHELL_EXECUTE,
    "bash": Permission.SHELL_EXECUTE,
    "read_file": Permission.FILE_READ,
    "write_file": Permission.FILE_WRITE,
    "clipboard_copy": Permission.CLIPBOARD,
    "clipboard_paste": Permission.CLIPBOARD,
}
