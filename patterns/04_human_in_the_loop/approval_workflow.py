"""
Async human-in-the-loop approval workflow.

Blocks computer-use action execution until a human reviewer explicitly
approves or rejects each proposed action. Supports timeouts, automatic
escalation, and pluggable approval backends.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    TIMED_OUT = "timed_out"
    ESCALATED = "escalated"


@dataclass
class ApprovalRequest:
    """A request for human approval of a computer-use action."""

    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    session_id: str = ""
    step: int = 0
    action_type: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    screenshot_before: str | None = None  # base64 PNG
    context: str = ""
    created_at: float = field(default_factory=time.time)
    risk_level: str = "low"  # low | medium | high | critical


@dataclass
class ApprovalResponse:
    """Decision made by a human reviewer."""

    request_id: str
    decision: ApprovalDecision
    reviewer: str = "unknown"
    reason: str = ""
    decided_at: float = field(default_factory=time.time)


# Type aliases
ApprovalBackend = Callable[[ApprovalRequest], Awaitable[ApprovalResponse]]


class ApprovalWorkflow:
    """
    Async gate that pauses execution until a human approves or rejects.

    Usage::

        async def my_reviewer(req: ApprovalRequest) -> ApprovalResponse:
            print(f"Action: {req.action_type} {req.parameters}")
            answer = input("Approve? [y/n]: ")
            decision = ApprovalDecision.APPROVED if answer == "y" else ApprovalDecision.REJECTED
            return ApprovalResponse(request_id=req.request_id, decision=decision)

        workflow = ApprovalWorkflow(backend=my_reviewer, timeout_seconds=120)
        response = await workflow.request_approval(req)
        if response.decision != ApprovalDecision.APPROVED:
            raise RuntimeError("Action rejected")
    """

    def __init__(
        self,
        backend: ApprovalBackend | None = None,
        timeout_seconds: float = 300.0,
        *,
        auto_approve_low_risk: bool = False,
        escalation_backend: ApprovalBackend | None = None,
    ) -> None:
        self._backend = backend or _console_backend
        self._timeout = timeout_seconds
        self._auto_approve_low_risk = auto_approve_low_risk
        self._escalation_backend = escalation_backend
        self._pending: dict[str, asyncio.Future[ApprovalResponse]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def request_approval(self, request: ApprovalRequest) -> ApprovalResponse:
        """
        Submit an action for human review and await the decision.

        Auto-approves low-risk actions if ``auto_approve_low_risk=True``.
        Times out and escalates (or rejects) after ``timeout_seconds``.

        Args:
            request: Fully-populated ApprovalRequest.

        Returns:
            ApprovalResponse with the human's decision.
        """
        logger.info(
            "Approval requested: id=%s action=%s risk=%s",
            request.request_id,
            request.action_type,
            request.risk_level,
        )

        if self._auto_approve_low_risk and request.risk_level == "low":
            logger.debug("Auto-approving low-risk action %s", request.request_id)
            return ApprovalResponse(
                request_id=request.request_id,
                decision=ApprovalDecision.APPROVED,
                reviewer="auto",
                reason="low_risk_auto_approve",
            )

        try:
            response = await asyncio.wait_for(
                self._backend(request),
                timeout=self._timeout,
            )
        except TimeoutError:
            logger.warning(
                "Approval timed out after %.0fs: id=%s",
                self._timeout,
                request.request_id,
            )
            if self._escalation_backend:
                logger.info("Escalating request %s", request.request_id)
                try:
                    response = await self._escalation_backend(request)
                    response.decision = ApprovalDecision.ESCALATED
                except Exception:
                    logger.exception("Escalation failed")
                else:
                    return response

            reason = f"No response within {self._timeout}s"
            return ApprovalResponse(
                request_id=request.request_id,
                decision=ApprovalDecision.TIMED_OUT,
                reviewer="system",
                reason=reason,
            )
        else:
            logger.info(
                "Decision received: id=%s decision=%s reviewer=%s",
                request.request_id,
                response.decision,
                response.reviewer,
            )
            return response

    def resolve_pending(self, request_id: str, response: ApprovalResponse) -> bool:
        """
        Programmatically resolve a pending approval (for webhook/API flows).

        Returns True if the request was found and resolved.
        """
        future = self._pending.get(request_id)
        if future and not future.done():
            future.set_result(response)
            return True
        return False


# ---------------------------------------------------------------------------
# Built-in backends
# ---------------------------------------------------------------------------


async def _console_backend(request: ApprovalRequest) -> ApprovalResponse:
    """
    Simple console-based approval for development.

    Prompts the operator via stdin. Not suitable for production.
    """
    print(  # noqa: T201
        f"\n[APPROVAL REQUIRED]\n"
        f"  Request ID : {request.request_id}\n"
        f"  Session    : {request.session_id}\n"
        f"  Step       : {request.step}\n"
        f"  Action     : {request.action_type}\n"
        f"  Parameters : {request.parameters}\n"
        f"  Risk       : {request.risk_level}\n"
        f"  Context    : {request.context}\n",
        file=sys.stderr,
    )
    loop = asyncio.get_running_loop()
    answer = await loop.run_in_executor(
        None, lambda: input("Approve? [y/n/reason]: ").strip()
    )
    if answer.lower().startswith("y"):
        return ApprovalResponse(
            request_id=request.request_id,
            decision=ApprovalDecision.APPROVED,
            reviewer="console_operator",
        )
    return ApprovalResponse(
        request_id=request.request_id,
        decision=ApprovalDecision.REJECTED,
        reviewer="console_operator",
        reason=answer,
    )


def make_auto_approve_backend(reviewer_name: str = "test") -> ApprovalBackend:
    """Return a backend that always approves — useful in tests."""

    async def _auto(request: ApprovalRequest) -> ApprovalResponse:
        return ApprovalResponse(
            request_id=request.request_id,
            decision=ApprovalDecision.APPROVED,
            reviewer=reviewer_name,
            reason="auto_approved_for_testing",
        )

    return _auto


def make_auto_reject_backend(reviewer_name: str = "test") -> ApprovalBackend:
    """Return a backend that always rejects — useful in tests."""

    async def _reject(request: ApprovalRequest) -> ApprovalResponse:
        return ApprovalResponse(
            request_id=request.request_id,
            decision=ApprovalDecision.REJECTED,
            reviewer=reviewer_name,
            reason="auto_rejected_for_testing",
        )

    return _reject
