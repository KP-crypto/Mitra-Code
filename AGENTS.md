# MitraCode — Agent Instructions

## Project
MitraCode is a terminal coding agent (Python 3.11–3.13, Typer + Rich).
Users bring their own model access; every file change is human-reviewed.

## Rules
- Never bypass approval gates, allowlists, or safety policy checks.
- Never read or write secret files (.env, credentials, tokens).
- Keep ask/plan modes read-only; only agent mode applies changes.
- Preserve existing test assertions; add tests for every behaviour change.
- Multi-language runners: Python, JS/TS, Java, Go, Rust, C/C++.
  SQL/HTML/CSS have no runner — say so honestly, never fake a run.
- MCP tools are discovered automatically and called only after approval.
- Custom agents live in .mitracode/agents/*.agent.md; a selected agent's
  instructions guide the model but never override safety rules.

## Workflow
- Run the full test suite and Bandit before proposing a release.
- Batch changes: GitLab compute minutes are limited.
- Deployment is GitLab CI only; GitHub is a public mirror.
- Bump version in pyproject.toml, README and __version__ together.

## Style
- Small, focused modules; no new dependency without justification.
- Friendly one-line errors for users, never raw tracebacks.
