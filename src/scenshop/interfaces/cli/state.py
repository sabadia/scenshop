"""Per-invocation CLI state shared through the Typer context."""

from dataclasses import dataclass

import typer

from scenshop.config.settings import Settings
from scenshop.services.container import Container


@dataclass
class AppState:
    settings: Settings
    container: Container


def get_state(ctx: typer.Context) -> AppState:
    state = ctx.obj
    if not isinstance(state, AppState):  # pragma: no cover - callback always sets it
        msg = "CLI state not initialised"
        raise RuntimeError(msg)
    return state
