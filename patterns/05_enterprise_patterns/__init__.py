"""Enterprise patterns: VDI integration, multi-screen support, RBAC."""

from .multi_screen import MultiScreenManager, ScreenLayout
from .role_based_access import (
    Permission,
    RBACManager,
    Role,
    rbac_required,
)
from .vdi_integration import VDIConfig, VDIProvider, VDISession

__all__ = [
    "MultiScreenManager",
    "Permission",
    "RBACManager",
    "Role",
    "ScreenLayout",
    "VDIConfig",
    "VDIProvider",
    "VDISession",
    "rbac_required",
]
