# computer-use-automation

[![CI](https://github.com/YOUR_USERNAME/computer-use-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR_USERNAME/computer-use-automation/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Claude can see and control your screen. Here's how to build that into production systems safely.**

Anthropic's computer use demos show you the PoC. This repo shows you the production patterns — session persistence that survives crashes, sandboxed execution that isolates blast radius, human-in-the-loop gates that block dangerous actions, and RBAC that limits what Claude is even allowed to try.

---

## The gap this fills

| What Anthropic ships | What production needs |
|---|---|
| Single-file demo script | Modular, testable patterns |
| No sandboxing | Docker + Xvfb isolation |
| No recovery logic | Checkpoint-based crash recovery |
| All-or-nothing execution | Human approval gates per action |
| No access control | Role-based action permissions |
| No audit log | Structured JSONL event trail |

---

## Architecture

```mermaid
flowchart LR
    Task["Task\n(natural language)"]
    Agent["Claude Agent\nComputerUseSession"]
    Sandbox["Sandbox\nDocker + Xvfb"]
    GUI["GUI\nVirtual Display"]
    Verify["Verification\nAction Preview\n+ Risk Assessment"]
    Human["Human Approval\nGate"]
    Audit["Audit Trail\nJSONL log"]
    RBAC["RBAC\nRole check"]
    Persist["Session State\nCheckpoint"]

    Task --> Agent
    Agent --> RBAC
    RBAC -->|allowed| Verify
    RBAC -->|denied| Audit
    Verify --> Human
    Human -->|approved| Sandbox
    Human -->|rejected| Audit
    Sandbox --> GUI
    GUI -->|screenshot| Agent
    Agent --> Persist
    Persist -->|on crash| Agent
    Sandbox --> Audit
```

---

## Quick start

**1. Install**

```bash
git clone https://github.com/YOUR_USERNAME/computer-use-automation.git
cd computer-use-automation
pip install -e ".[dev]"
```

**2. Run your first computer-use task (mock mode — no API key needed)**

```bash
python examples/web_form_automation.py
```

**3. Run with a real Claude API key**

```python
import anthropic
from patterns.basic_computer_use.computer_use_session import (
    AnthropicClientAdapter, ComputerUseSession, SessionConfig,
)

session = ComputerUseSession(
    client=AnthropicClientAdapter(anthropic.Anthropic()),  # reads ANTHROPIC_API_KEY from env
    config=SessionConfig(max_steps=20, require_approval=True),
)
result = session.execute_task("Open Chrome and navigate to example.com")
print(result.success, result.steps_taken)
```

---

## Pattern catalogue

### Pattern 01 — Basic computer use session

`patterns/01_basic_computer_use/computer_use_session.py`

The foundation. `ComputerUseSession` wraps the Claude API behind a mockable `AnthropicClient` Protocol, manages the screenshot → tool-call → screenshot loop, enforces step limits and timeouts, and records every action.

```python
from patterns.basic_computer_use.computer_use_session import ComputerUseSession, SessionConfig

session = ComputerUseSession(
    client=my_client,
    config=SessionConfig(max_steps=30, timeout_seconds=120),
)
result = session.execute_task("Fill out the quarterly expense report")
```

### Pattern 02 — Sandboxing

`patterns/02_sandboxing/`

Run computer-use inside an ephemeral Docker container with a virtual X display. The container has no network access, capped memory, and no privilege escalation.

```python
from patterns.sandboxing.docker_sandbox import DockerSandbox, SandboxConfig

with DockerSandbox(SandboxConfig(memory_limit="1g", network="none")) as sandbox:
    screenshot = sandbox.take_screenshot()
```

`ResourceLimits` can also be applied to any subprocess via `preexec_fn`:

```python
import functools, subprocess
from patterns.sandboxing.resource_limits import ResourceLimits, apply_resource_limits

limits = ResourceLimits(max_memory_mb=512, max_cpu_seconds=60)
proc = subprocess.Popen(["python", "agent.py"],
                        preexec_fn=functools.partial(apply_resource_limits, limits))
```

### Pattern 03 — Session persistence

`patterns/03_session_persistence/`

Three complementary mechanisms:

- **`SessionState`** — atomic JSON serialisation/deserialisation of the full conversation state
- **`CrashRecovery`** — heartbeat + lock-file pattern that detects abnormal termination and restores the last checkpoint on restart
- **`CheckpointSystem`** — named, tagged checkpoints with configurable retention and rollback

```python
from patterns.session_persistence.crash_recovery import CrashRecovery

recovery = CrashRecovery()
result = recovery.check_for_crash(session_id)
if result.recovered:
    session.restore_from_snapshot(result.snapshot)  # pick up where we left off

recovery.begin_session(session_id)
# ... run session, call recovery.record_heartbeat() each step ...
recovery.clear(session_id)  # clean up on success
```

### Pattern 04 — Human in the loop

`patterns/04_human_in_the_loop/`

- **`ApprovalWorkflow`** — async gate with configurable timeout, escalation, and pluggable backends (console, Slack webhook, REST API, …)
- **`ActionPreview`** — risk-assess any action before it is executed; detects destructive keywords, sensitive data patterns, and irreversible operations
- **`AuditTrail`** — structured JSONL log of every action, approval decision, and session event; supports custom sinks for SIEM integration

```python
from patterns.human_in_the_loop.approval_workflow import ApprovalWorkflow, ApprovalRequest

workflow = ApprovalWorkflow(backend=my_slack_backend, timeout_seconds=300)
response = await workflow.request_approval(
    ApprovalRequest(action_type="left_click", risk_level="high", ...)
)
if response.decision != ApprovalDecision.APPROVED:
    abort()
```

### Pattern 05 — Enterprise patterns

`patterns/05_enterprise_patterns/`

- **`RBACManager`** — assign roles to sessions; check or require permissions before any action; `@rbac_required` decorator for clean enforcement
- **`MultiScreenManager`** — multi-monitor coordinate routing with global ↔ screen-local conversion
- **`VDISession`** — connect Claude computer use to RDP/VNC/Citrix endpoints

```python
from patterns.enterprise_patterns.role_based_access import RBACManager, standard_user_role, rbac_required, Permission

rbac = RBACManager()
rbac.assign_role("session_abc", standard_user_role())

@rbac_required(Permission.LEFT_CLICK, rbac_manager=rbac)
def perform_click(session_id: str, x: int, y: int) -> None:
    ...
```

---

## Production safety checklist

Before deploying computer-use automation to production:

- [ ] **Sandbox every session** — run inside a Docker container with `--network=none` and memory limits
- [ ] **Enable human approval** — set `require_approval=True` and configure a real approval backend (not the console backend)
- [ ] **Assign the minimum role** — use `read_only_role()` or `standard_user_role()` unless the task genuinely needs more
- [ ] **Enable the audit trail** — write to a JSONL file and ship it to your SIEM / log aggregation
- [ ] **Set a timeout** — always configure `SessionConfig(timeout_seconds=...)` to bound runaway sessions
- [ ] **Set `max_steps`** — cap the number of tool calls to prevent infinite loops
- [ ] **Use crash recovery** — call `recovery.begin_session()` before the loop and `recovery.record_heartbeat()` after each step
- [ ] **Review high-risk actions** — integrate `ActionPreview` so you can route `risk_level=high|critical` to a senior reviewer
- [ ] **Never run as root** — the process executing computer-use actions should have minimal OS privileges
- [ ] **Rotate credentials** — do not hard-code API keys; use environment variables or a secrets manager

---

## Running tests

```bash
pytest --cov=patterns -q
```

All tests work offline — no Docker daemon, no Xvfb, and no Anthropic API key required.

---

## Project structure

```
patterns/
├── 01_basic_computer_use/   # Core session loop
├── 02_sandboxing/           # Docker + Xvfb + resource limits
├── 03_session_persistence/  # State, crash recovery, checkpoints
├── 04_human_in_the_loop/    # Approval, preview, audit
└── 05_enterprise_patterns/  # VDI, multi-screen, RBAC
examples/                    # Runnable end-to-end scripts
tests/                       # pytest suite (mock-based, no live API needed)
```

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). PRs welcome — especially new approval backends, VDI adapters, and real-world example scripts.

---

## License

MIT — see [LICENSE](LICENSE).
