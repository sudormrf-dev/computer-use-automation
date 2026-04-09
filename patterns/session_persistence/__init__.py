"""Alias package — maps patterns.session_persistence.* to patterns/03_session_persistence/.*"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_dir = Path(__file__).parent.parent / "03_session_persistence"

def _reg(short: str) -> None:
    full = f"patterns.session_persistence.{short}"
    if full in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(full, _dir / f"{short}.py")
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

_reg("session_state")
_reg("crash_recovery")
_reg("checkpoint_system")
