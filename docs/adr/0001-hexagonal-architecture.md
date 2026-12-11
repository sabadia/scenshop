# 0001 — Hexagonal architecture with a shared core

**Status:** Accepted (2026-12-11)

## Context
A Typer CLI and a FastAPI server (and later a Flutter client) must expose identical behaviour. Vendors and models change quickly.

## Decision
Layers `domain ← ports ← engine ← services ← interfaces`. `domain` holds Pydantic models only. `ports` are `typing.Protocol` interfaces. `engine` orchestrates stages without vendor imports. `adapters` implement ports and are loaded lazily by name (entry point group `scenshop.providers`). `services` (job manager, inspect, model manager) are the only API the interfaces call. The contract is enforced by import-linter in CI.

## Consequences
- CLI and API share Pydantic request, event and result models; OpenAPI is generated from the same types.
- Heavy ML imports stay out of the CLI start-up path.
- Tests use deterministic fake adapters; real models run only in nightly e2e.
