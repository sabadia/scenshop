# Architecture Decision Records

Short records of decisions that are expensive to reverse. Format: context, decision, consequences.
Superseding a decision means adding a new ADR and marking the old one `Superseded by`.

| # | Title | Status |
|---|---|---|
| [0001](0001-hexagonal-architecture.md) | Hexagonal architecture with a shared core | Accepted |
| [0002](0002-model-licensing-policy.md) | Commercially usable defaults only | Accepted |
| [0003](0003-job-runner.md) | In-process JobManager over SQLite | Accepted |
| [0004](0004-sync-strategy.md) | Sync via length-budgeted translation, then time-stretch | Accepted |
| [0005](0005-logging-and-privacy.md) | Logfire-based observability that never carries content | Accepted |
| [0006](0006-adult-content-and-cloning-policy.md) | Content rating, provider routing and cloning policy | Accepted |
| [0007](0007-translation-providers-and-content-policy.md) | Translation providers and vendor content policy | Accepted |
| [0008](0008-speech-recognition-spikes.md) | Spikes: Parakeet, whisper.cpp, content-rating classifier | Accepted |
| [0009](0009-voice-cloning.md) | Voice cloning: consent, references, lifecycle, audit log | Accepted |
