"""
Action preview and risk assessment.

Before executing a computer-use action, generate a human-readable
preview describing what will happen and assign a risk level. This
feeds directly into the approval workflow.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class PreviewResult:
    """Human-readable preview and risk assessment for an action."""

    action_type: str
    parameters: dict[str, Any]
    description: str
    risk_level: str  # low | medium | high | critical
    risk_reasons: list[str]
    reversible: bool
    estimated_duration_ms: int = 0


# ---------------------------------------------------------------------------
# Risk rules
# ---------------------------------------------------------------------------

_HIGH_RISK_KEYWORDS = {
    "delete",
    "remove",
    "format",
    "rm",
    "drop",
    "truncate",
    "wipe",
    "erase",
}

_CRITICAL_KEYWORDS = {
    "sudo",
    "admin",
    "root",
    "password",
    "credentials",
    "api_key",
    "secret",
    "token",
    "payment",
    "credit_card",
    "bank",
}

_IRREVERSIBLE_ACTIONS = {"key_press", "type", "left_click"}  # context-dependent

_LARGE_TEXT_THRESHOLD = 500
_PREVIEW_TEXT_LIMIT = 60


class ActionPreview:
    """
    Generates previews and risk assessments for computer-use actions.

    Example::

        preview = ActionPreview()
        result = preview.assess(
            action_type="type",
            parameters={"text": "rm -rf /"},
        )
        print(result.risk_level)  # "high"
        print(result.description)
    """

    def assess(self, action_type: str, parameters: dict[str, Any]) -> PreviewResult:  # noqa: C901
        """
        Evaluate an action and return a PreviewResult.

        Args:
            action_type: The computer-use action type (e.g. "left_click").
            parameters:  Action parameters dict.

        Returns:
            PreviewResult with description, risk level, and reversibility.
        """
        risk_reasons: list[str] = []
        risk_level = "low"
        reversible = True

        description = self._describe(action_type, parameters)

        # Inspect all string values in parameters
        all_text = " ".join(str(v) for v in parameters.values()).lower()

        for kw in _CRITICAL_KEYWORDS:
            if kw in all_text:
                risk_reasons.append(f"References sensitive term: '{kw}'")
                risk_level = "critical"
                reversible = False

        if risk_level != "critical":
            for kw in _HIGH_RISK_KEYWORDS:
                if kw in all_text:
                    risk_reasons.append(f"Contains destructive term: '{kw}'")
                    risk_level = "high"
                    reversible = False

        if risk_level == "low" and action_type in {
            "screenshot",
            "cursor_position",
            "key_press",
        }:
            risk_level = "low"

        if action_type in {"left_click", "double_click", "right_click"} and risk_level == "low":
            risk_reasons.append("Click action — generally reversible")

        if action_type == "type" and risk_level == "low":
            # Typing is usually reversible, but flag large volumes
            text = str(parameters.get("text", ""))
            if len(text) > _LARGE_TEXT_THRESHOLD:
                risk_reasons.append("Large text input")
                risk_level = "medium"

        if action_type == "screenshot":
            reversible = True  # screenshots are always read-only

        return PreviewResult(
            action_type=action_type,
            parameters=parameters,
            description=description,
            risk_level=risk_level,
            risk_reasons=risk_reasons,
            reversible=reversible,
        )

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    @staticmethod
    def _describe(action_type: str, parameters: dict[str, Any]) -> str:  # noqa: PLR0911
        """Generate a human-readable one-line description."""
        if action_type == "screenshot":
            return "Take a screenshot of the current screen"
        if action_type == "left_click":
            x, y = parameters.get("coordinate", [0, 0])
            return f"Left-click at ({x}, {y})"
        if action_type == "double_click":
            x, y = parameters.get("coordinate", [0, 0])
            return f"Double-click at ({x}, {y})"
        if action_type == "right_click":
            x, y = parameters.get("coordinate", [0, 0])
            return f"Right-click at ({x}, {y})"
        if action_type == "type":
            text = str(parameters.get("text", ""))
            preview = text[:_PREVIEW_TEXT_LIMIT] + "…" if len(text) > _PREVIEW_TEXT_LIMIT else text
            return f"Type text: {preview!r}"
        if action_type == "key":
            return f"Press key: {parameters.get('text', '')}"
        if action_type == "mouse_move":
            x, y = parameters.get("coordinate", [0, 0])
            return f"Move mouse to ({x}, {y})"
        if action_type == "scroll":
            x, y = parameters.get("coordinate", [0, 0])
            direction = parameters.get("direction", "down")
            amount = parameters.get("amount", 3)
            return f"Scroll {direction} {amount} clicks at ({x}, {y})"
        # Generic fallback
        param_str = ", ".join(f"{k}={v}" for k, v in list(parameters.items())[:3])
        return f"Execute {action_type}({param_str})"
