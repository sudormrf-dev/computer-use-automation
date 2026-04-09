# Contributing to computer-use-automation

Thank you for your interest in contributing! This project aims to provide enterprise-grade patterns for Claude computer use automation.

## Getting Started

1. Fork the repository and clone your fork:
   ```bash
   git clone https://github.com/<your-username>/computer-use-automation.git
   cd computer-use-automation
   ```

2. Create a virtual environment and install dev dependencies:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

3. Create a feature branch:
   ```bash
   git checkout -b feat/your-feature-name
   ```

## Development Workflow

### Code Style

We use `ruff` for linting and formatting:
```bash
ruff check .
ruff format .
```

### Type Checking

All public APIs must have full type annotations. Run mypy before submitting:
```bash
mypy patterns/ examples/
```

### Tests

Write tests for every new pattern or feature. We target >80% coverage:
```bash
pytest --cov=patterns -q
```

Tests must use the mock interfaces — **never require a real Anthropic API key or Docker daemon** to run the test suite.

### Security Scanning

```bash
bandit -r patterns/ examples/ -ll
```

## Pull Request Guidelines

- One logical change per PR
- PR title follows [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `test:`, `refactor:`
- Include a short description of the motivation
- All CI checks must pass before merge

## Adding a New Pattern

1. Create a new numbered directory under `patterns/` (e.g. `06_my_pattern/`)
2. Add an `__init__.py` that exports the public API
3. Add at least one example in `examples/`
4. Add tests in `tests/test_my_pattern.py`
5. Document the pattern in the module docstring and update `README.md`

## Reporting Issues

Please include:
- Python version (`python --version`)
- anthropic SDK version (`pip show anthropic`)
- Minimal reproducible example
- Expected vs. actual behavior

## Code of Conduct

Be respectful and constructive. We follow the [Contributor Covenant](https://www.contributor-covenant.org/) v2.1.
