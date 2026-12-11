"""Combine per-window language identifications into one verdict."""

from scenshop.domain.language import LanguageDetection, LanguageScore

LOW_CONFIDENCE = 0.6


def aggregate_detections(
    detections: list[tuple[LanguageDetection, float]], *, provider: str | None = None
) -> LanguageDetection:
    """``detections`` are ``(result, weight)`` pairs; the weight is usually the clip length."""
    if not detections:
        msg = "no detections to aggregate"
        raise ValueError(msg)
    mass: dict[str, float] = {}
    total = 0.0
    for detection, weight in detections:
        weight = max(weight, 1e-6)
        total += weight
        mass[detection.language] = mass.get(detection.language, 0.0) + weight * detection.confidence
        for alt in detection.alternatives:
            mass[alt.language] = mass.get(alt.language, 0.0) + weight * alt.probability
    ranked = sorted(((lang, m / total) for lang, m in mass.items()), key=lambda x: -x[1])
    top_lang, top_conf = ranked[0]
    return LanguageDetection(
        language=top_lang,
        confidence=min(round(top_conf, 4), 1.0),
        alternatives=[
            LanguageScore(language=lang, probability=min(round(p, 4), 1.0))
            for lang, p in ranked[1:4]
        ],
        speech_seconds=round(sum(w for _, w in detections), 3),
        provider=provider or detections[0][0].provider,
    )
