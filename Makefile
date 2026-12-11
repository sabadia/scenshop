.PHONY: setup lint fmt type arch test test-int cov check build serve docs-ref docs docs-serve openapi dart-client bench

setup:
	uv sync --all-groups
	uv run pre-commit install

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

type:
	uv run ty check

arch:
	uv run lint-imports

test:
	uv run pytest -m "not integration and not e2e"

test-int:
	uv run pytest -m integration

cov:
	uv run pytest -m "not e2e" --cov --cov-report=term-missing

check: lint type arch test

build:
	uv build
	uv run twine check dist/*

serve:
	uv run scenshop serve

docs-ref:
	uv run python scripts/gen_docs_reference.py

docs: docs-ref
	uv run --group docs zensical build --strict --clean

docs-serve: docs-ref
	uv run --group docs zensical serve

openapi:
	uv run python -m scenshop.interfaces.api.openapi > openapi.json

dart-client:
	cd clients/dart_smoke && dart pub get --enforce-lockfile && dart run swagger_parser \
		&& dart run build_runner build && dart analyze

LABEL ?= local
bench:
	uv run --extra separation --extra local-tts --extra local-stt python scripts/bench_dub.py \
		--out docs/benchmarks --label $(LABEL) $(if $(KOKORO_DIR),--kokoro-dir $(KOKORO_DIR),)
