# API stability policy

This describes what you can rely on from version 1.0 of Scenshop. Versions follow
[semantic versioning](https://semver.org); the same version applies to the package, the CLI, the
REST API and the images.

## What is stable

- **REST API under `/v1`.** Paths, methods, parameter and field names, status codes and error `code`
  values do not change incompatibly within `/v1`.
- **Error codes.** The `code` values in problem responses (for example `job_state_conflict`) are
  stable. The human-readable text is not.
- **CLI.** Commands, options and exit codes (0 success, 1 failure or declined, 2 bad usage) are
  stable. Human-oriented output (tables, progress) is not; use `--json` where offered.
- **Settings.** `SCENSHOP_*` names and their meaning, and the layout of `openapi.json`.
- **Job and artifact ids** are opaque strings and will stay so.

## What may change in a minor release

- New endpoints, new optional request fields, new response fields, new enum values (clients must
  ignore what they do not know), new commands and options, new providers.
- Defaults that choose providers or models, as quality and cost improve. Pin a provider with
  `--stt`, `--translator`, `--tts` or the matching settings if you need a fixed one.
- Performance, progress message text, log and report wording.

## What needs a major version

Removing or renaming an endpoint, field, option or error code; changing the meaning of a field;
making an optional field required; narrowing accepted input; changing the checkpoint or database
format without a migration.

## Deprecation

A feature scheduled for removal is marked in the OpenAPI document (`deprecated: true`) and in
`--help`, noted in the release notes, and keeps working for at least two minor releases or six
months, whichever is longer, before a major release removes it.

## Not covered

Python import paths below `scenshop.interfaces` (the package is an application, not a library),
on-disk job files, the SQLite schema, and the text of translations or reports. Experimental
features are labelled as such where they appear.
