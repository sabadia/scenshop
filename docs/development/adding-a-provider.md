# Adding a provider

A provider is a class that implements one of the [ports](architecture.md), plus a catalogue entry that
describes it. This is the whole procedure; nothing in the engine changes.

## 1. Choose the port

| Stage | Protocol (in `scenshop.ports`) | Key methods |
|---|---|---|
| speech to text | `SpeechToText` | `detect_language(audio)`, `transcribe(audio, language, progress)` |
| speakers | `Diarizer` | `diarize(audio, transcript, progress)` |
| separation | `Separator` | `separate(audio, out_dir, progress)` |
| translation | `Translator` | `translate(...)` |
| voices | `Synthesizer` | `voices(language)`, `synthesize(text, voice=, language=, out_path=, unit_id=)` |
| voice cloning | `VoiceCloning` (in addition to `Synthesizer`) | `clone_voice(reference, name=)`, `delete_voice(voice_id)` |
| time stretch | `TimeStretcher` | `stretch(src, dst, ratio)` |
| model files | `ModelManaged` (optional) | `models()`, `pull(progress)`, `remove()` |

Set a `name` attribute equal to the registry name.

## 2. Write the adapter

Put it under `src/scenshop/adapters/<kind>/`. Rules:

- Import only `scenshop.domain` and `scenshop.ports` (plus `scenshop.config.settings` and the helpers in
  `scenshop.adapters`). Import-linter fails the build otherwise.
- Import heavy or optional libraries **inside methods** through `import_optional("module", "install hint")`,
  so importing your class costs nothing and a missing extra gives an actionable `provider_unavailable`.
- Take `settings` and `hardware` in the constructor: `def __init__(self, *, settings, hardware)`.
- Report progress through the callback so the CLI and SSE show movement.
- **Never put content in an error message.** Catch the vendor exception and raise
  `ProviderError("what failed, without text from the media", code=..., retryable=...)`. Map HTTP statuses:
  401 and 403 to a credentials message, 402 to out of credit, 429 and 5xx to `retryable=True`.
- For a cloud provider, set a request timeout and never log request bodies or headers.
- For ONNX models call `prepare_onnxruntime()` before creating a session, so the CUDA image uses the GPU.

```python
class MySynthesizer:
    name = "my-tts"

    def __init__(self, *, settings: Settings, hardware: HardwareProfile) -> None:
        self._key = settings.secret("elevenlabs_api_key")

    def voices(self, language: LanguageCode) -> list[VoiceInfo]:
        ...

    def synthesize(self, text, *, voice, language, out_path, unit_id) -> SynthClip:
        httpx = import_optional("httpx", "uv sync")
        ...
```

## 3. Register it

In `pyproject.toml`:

```toml
[project.entry-points."scenshop.providers"]
my-tts = "scenshop.adapters.tts.my_tts:MySynthesizer"
```

and, if it needs a library, an optional extra under `[project.optional-dependencies]`. Run `uv sync` so the
entry point is installed.

## 4. Describe it in the catalogue

Add a `ProviderInfo` to `scenshop/domain/providers.py`:

```python
ProviderInfo(
    name="my-tts",
    kind=ProviderKind.TTS,
    display="My TTS",
    local=False,
    license="Commercial API",
    requires_keys=("my_api_key",),        # field names on Settings
    python_modules=("httpx",),            # importable modules that must exist
    languages=frozenset({"en", "es"}),    # None means all
    allows_explicit_content=False,        # see below
    supports_cloning=False,
    usd_per_1k_chars=0.02,                # list price, for estimates
)
```

The two fields that need thought:

- **`allows_explicit_content`**: leave `False` for any cloud provider until its usage policy has been
  read and the decision recorded ([ADR 0006](../adr/0006-adult-content-and-cloning-policy.md)). Local
  models may be `True`. Adult jobs are only routed to providers where it is `True` or that the operator
  listed explicitly.
- **`commercial_ok`** and `license`: the default stack must be commercially usable
  ([ADR 0002](../adr/0002-model-licensing-policy.md)); a non-commercial model can exist only as an opt-in.

Then add the name to the preference lists in `hardware/selection.py` so selection considers it. If it has downloadable model weights, also add its name to `MANAGED_PROVIDERS` in `services/models.py` so
`scenshop models pull/ls/rm` can manage it. If you
need an API key, add the field (with `SCENSHOP_` and plain aliases) to `Settings` and to
`KEY_FIELDS`, and mention it in `.env.example`.

## 5. Test it

- Unit-test the adapter with the vendor stubbed: success, each error mapping, and that no error message
  contains text from the media.
- Add it to the selection tests (a case for when it should and should not be chosen).
- If it can synthesize, make sure `GET /v1/voices` lists it (`tests/services/test_voices.py` shows how).
- If you have the model, add an opt-in test guarded by `SCENSHOP_MODEL_TESTS=1`.
- Update [Providers](../concepts/providers.md), the [configuration](../reference/configuration.md) value
  list, and the README table. A provider that has a catalogue entry but no adapter must not be
  documented as usable.
