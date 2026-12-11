"""The language-confirmation prompt shows what the job is expected to cost."""

from scenshop.domain.jobs import CostEstimate, CostLine
from scenshop.interfaces.cli.commands.dub import _cost_summary


def test_local_only_jobs_say_so() -> None:
    assert "$0.00" in _cost_summary(CostEstimate())
    assert "local" in _cost_summary(CostEstimate())


def test_paid_providers_are_listed_with_their_share() -> None:
    cost = CostEstimate(
        lines=[
            CostLine(provider="groq-whisper", unit="audio hour", quantity=0.5, usd=0.02),
            CostLine(provider="elevenlabs-tts", unit="1k characters", quantity=9, usd=0.36),
        ]
    )
    text = _cost_summary(cost)
    assert "~$0.3800" in text
    assert "groq-whisper $0.0200" in text
    assert "elevenlabs-tts $0.3600" in text
