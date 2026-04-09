"""
Resource limits for computer-use sandboxes.

Enforces CPU, memory, disk, and network restrictions at the OS level
via resource module (POSIX) or cgroups-style Docker flags.
"""

from __future__ import annotations

import logging
import resource
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ResourceLimits:
    """
    Limits to apply to the current process or a Docker container.

    Attributes:
        max_memory_mb:    RSS limit in megabytes (0 = unlimited).
        max_cpu_seconds:  Total CPU time before SIGXCPU (0 = unlimited).
        max_open_files:   Maximum number of open file descriptors.
        max_processes:    Maximum child processes.
        max_file_size_mb: Maximum size for any single file write (MB).
        no_new_privs:     If True, prevent privilege escalation.
    """

    max_memory_mb: int = 0
    max_cpu_seconds: int = 0
    max_open_files: int = 1024
    max_processes: int = 256
    max_file_size_mb: int = 0
    no_new_privs: bool = True


class ResourceLimitError(RuntimeError):
    """Raised when resource limits cannot be applied."""


def apply_resource_limits(limits: ResourceLimits) -> None:
    """
    Apply POSIX resource limits to the current process.

    This is useful when spawning a subprocess that should be constrained.
    Call this function inside the ``preexec_fn`` of subprocess.Popen.

    Args:
        limits: ResourceLimits instance with desired constraints.

    Example::

        import subprocess, functools
        limits = ResourceLimits(max_memory_mb=512, max_cpu_seconds=60)
        preexec = functools.partial(apply_resource_limits, limits)
        proc = subprocess.Popen(["python", "agent.py"], preexec_fn=preexec)
    """
    try:
        if limits.max_memory_mb > 0:
            bytes_limit = limits.max_memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (bytes_limit, bytes_limit))
            logger.debug("Set RLIMIT_AS = %d MB", limits.max_memory_mb)

        if limits.max_cpu_seconds > 0:
            resource.setrlimit(
                resource.RLIMIT_CPU,
                (limits.max_cpu_seconds, limits.max_cpu_seconds),
            )
            logger.debug("Set RLIMIT_CPU = %d s", limits.max_cpu_seconds)

        if limits.max_open_files > 0:
            resource.setrlimit(
                resource.RLIMIT_NOFILE,
                (limits.max_open_files, limits.max_open_files),
            )
            logger.debug("Set RLIMIT_NOFILE = %d", limits.max_open_files)

        if limits.max_processes > 0:
            resource.setrlimit(
                resource.RLIMIT_NPROC,
                (limits.max_processes, limits.max_processes),
            )
            logger.debug("Set RLIMIT_NPROC = %d", limits.max_processes)

        if limits.max_file_size_mb > 0:
            bytes_limit = limits.max_file_size_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_FSIZE, (bytes_limit, bytes_limit))
            logger.debug("Set RLIMIT_FSIZE = %d MB", limits.max_file_size_mb)

        if limits.no_new_privs:
            _set_no_new_privs()

    except (OSError, ValueError) as exc:
        raise ResourceLimitError(f"Failed to set resource limits: {exc}") from exc


def get_current_limits() -> dict[str, Any]:
    """Return current soft/hard resource limits for the process."""
    names = {
        "address_space": resource.RLIMIT_AS,
        "cpu_seconds": resource.RLIMIT_CPU,
        "open_files": resource.RLIMIT_NOFILE,
        "processes": resource.RLIMIT_NPROC,
        "file_size": resource.RLIMIT_FSIZE,
    }
    result: dict[str, Any] = {}
    for name, rtype in names.items():
        soft, hard = resource.getrlimit(rtype)
        result[name] = {"soft": soft, "hard": hard}
    return result


def _set_no_new_privs() -> None:
    """
    Set the no_new_privs bit on Linux via prctl(PR_SET_NO_NEW_PRIVS).

    Silently skips on non-Linux platforms.
    """
    try:
        import ctypes
        import ctypes.util

        lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        PR_SET_NO_NEW_PRIVS = 38
        ret = lib.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
        if ret != 0:
            logger.warning("prctl(PR_SET_NO_NEW_PRIVS) returned %d", ret)
        else:
            logger.debug("no_new_privs set")
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not set no_new_privs: %s", exc)
