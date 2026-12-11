"""Entry point for the PyInstaller bundle (the console script is not available when frozen)."""

import multiprocessing
import os

# The Logfire plugin for pydantic reads source code with `inspect`, which a frozen app does not
# have. It only matters for `logfire.instrument_pydantic`, which scenshop never uses.
os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")

from scenshop.interfaces.cli.app import app

if __name__ == "__main__":
    multiprocessing.freeze_support()  # spawned job workers re-run this executable
    app()
