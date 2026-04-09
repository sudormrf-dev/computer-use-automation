"""Alias package — maps patterns.sandboxing.* to patterns/02_sandboxing/.*"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_dir = Path(__file__).parent.parent / "02_sandboxing"

def _reg(short: str) -> None:
    full = f"patterns.sandboxing.{short}"
    if full in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(full, _dir / f"{short}.py")
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

_reg("docker_sandbox")
_reg("display_virtual")
_reg("resource_limits")
