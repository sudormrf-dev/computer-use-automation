"""Alias package — maps patterns.basic_computer_use.* to patterns/01_basic_computer_use/.*"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_dir = Path(__file__).parent.parent / "01_basic_computer_use"

def _reg(short: str) -> None:
    full = f"patterns.basic_computer_use.{short}"
    if full in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(full, _dir / f"{short}.py")
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

_reg("computer_use_session")
