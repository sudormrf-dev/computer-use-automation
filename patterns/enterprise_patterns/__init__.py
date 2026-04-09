"""Alias package — maps patterns.enterprise_patterns.* to patterns/05_enterprise_patterns/.*"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_dir = Path(__file__).parent.parent / "05_enterprise_patterns"

def _reg(short: str) -> None:
    full = f"patterns.enterprise_patterns.{short}"
    if full in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(full, _dir / f"{short}.py")
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

_reg("vdi_integration")
_reg("multi_screen")
_reg("role_based_access")
