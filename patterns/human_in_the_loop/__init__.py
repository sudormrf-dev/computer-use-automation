"""Alias package — maps patterns.human_in_the_loop.* to patterns/04_human_in_the_loop/.*"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_dir = Path(__file__).parent.parent / "04_human_in_the_loop"

def _reg(short: str) -> None:
    full = f"patterns.human_in_the_loop.{short}"
    if full in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(full, _dir / f"{short}.py")
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

_reg("approval_workflow")
_reg("action_preview")
_reg("audit_trail")
