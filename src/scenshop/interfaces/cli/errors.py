"""Turn expected domain errors into clean CLI exits."""

import functools
from collections.abc import Callable

import typer
from rich.console import Console

from scenshop.domain.errors import ErrorCode, ScenshopError

_err = Console(stderr=True)

EXIT_CODES: dict[ErrorCode, int] = {
    ErrorCode.INVALID_REQUEST: 2,
    ErrorCode.MEDIA_NOT_FOUND: 2,
    ErrorCode.PROVIDER_UNAVAILABLE: 3,
    ErrorCode.TOOL_MISSING: 4,
    ErrorCode.CLONING_NOT_ALLOWED: 5,
    ErrorCode.CANCELLED: 130,
}


def guarded[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except ScenshopError as exc:
            _err.print(f"[red]error[/red] ({exc.code.value}): {exc.message}", markup=True)
            raise typer.Exit(EXIT_CODES.get(exc.code, 1)) from exc

    return wrapper
