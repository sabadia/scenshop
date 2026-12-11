"""pyannote community-1 speaker diarization (local; the weights are gated on Hugging Face).

Needs ``HF_TOKEN`` and acceptance of the model's conditions on huggingface.co. Audio is decoded
here and passed to the pipeline as a waveform, which avoids pyannote 4's torchcodec decoder (it
needs system ffmpeg libraries). Nothing leaves the machine, so it is safe for adult jobs.
"""

from pathlib import Path
from typing import Any

from scenshop.adapters._optional import import_optional
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import Accelerator, HardwareProfile
from scenshop.domain.transcript import Transcript
from scenshop.ports.speech import ProgressFn
from scenshop.speech.diarize import Turn, assign_speakers
from scenshop.speech.windows import load_pcm16

MODEL = "pyannote/speaker-diarization-community-1"
INSTALL_HINT = "uv sync --extra diarization"


def turns_from(annotation: Any) -> list[Turn]:
    """Convert a pyannote ``Annotation`` into plain turns."""
    return [
        Turn(float(segment.start), float(segment.end), str(label))
        for segment, _track, label in annotation.itertracks(yield_label=True)
    ]


class PyannoteDiarizer:
    name = "pyannote"

    def __init__(self, *, settings: Settings, hardware: HardwareProfile) -> None:
        token = settings.secret("hf_token")
        if not token:
            msg = "HF_TOKEN is not set (pyannote weights are gated on Hugging Face)"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        self._token = token
        self._model = settings.diarization_model or MODEL
        self._accelerator = hardware.preferred_accelerator
        self._pipeline: Any = None

    def _load(self) -> Any:
        if self._pipeline is None:
            module = import_optional("pyannote.audio", INSTALL_HINT)
            torch = import_optional("torch", INSTALL_HINT)
            try:
                pipeline = module.Pipeline.from_pretrained(self._model, token=self._token)
            except Exception as exc:  # gated access, bad token, offline: never echo the message
                msg = (
                    f"could not load the pyannote pipeline ({type(exc).__name__}); check HF_TOKEN "
                    "and that you accepted the model conditions on huggingface.co"
                )
                raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE) from exc
            if pipeline is None:  # from_pretrained returns None when access is denied
                msg = (
                    "pyannote refused access to the model: accept its conditions on huggingface.co"
                )
                raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
            if self._accelerator is Accelerator.CUDA:
                pipeline.to(torch.device("cuda"))
            elif self._accelerator is Accelerator.MPS:
                pipeline.to(torch.device("mps"))
            self._pipeline = pipeline
        return self._pipeline

    def diarize(self, audio: Path, transcript: Transcript, progress: ProgressFn) -> Transcript:
        pipeline = self._load()
        torch = import_optional("torch", INSTALL_HINT)
        samples, rate = load_pcm16(audio)
        waveform = torch.from_numpy(samples).unsqueeze(0)  # (channel, time)

        def hook(
            step_name: str, step_artifact: Any = None, file: Any = None,
            total: int | None = None, completed: int | None = None,
        ) -> None:  # fmt: skip
            if total and completed is not None:
                progress(min(completed / total, 1.0), step_name)

        progress(0.0, "identifying speakers")
        try:
            output = pipeline({"waveform": waveform, "sample_rate": rate}, hook=hook)
        except Exception as exc:  # keep library messages (may quote paths) out of the job
            msg = f"pyannote diarization failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        # the "exclusive" annotation has no overlapping speech, which suits transcription
        annotation = getattr(output, "exclusive_speaker_diarization", None) or getattr(
            output, "speaker_diarization", output
        )
        return assign_speakers(transcript, turns_from(annotation))
