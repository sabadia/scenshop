"""Content and cloning policy rules (ADR 0006)."""

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import ContentRating, DubRequest
from scenshop.domain.providers import ProviderInfo


def provider_permitted(
    info: ProviderInfo, rating: ContentRating, adult_allowed_cloud: list[str] | tuple[str, ...] = ()
) -> bool:
    """Explicit content only goes to providers reviewed as permitting it, or operator opt-ins."""
    if rating is not ContentRating.ADULT:
        return True
    return info.allows_explicit_content or info.name in adult_allowed_cloud


def ensure_cloning_allowed(request: DubRequest) -> None:
    """Cloning needs consent and is never allowed for adult-rated jobs."""
    if not request.clone_voice:
        return
    if request.content_rating is ContentRating.ADULT:
        msg = "voice cloning is disabled for adult-rated jobs"
        raise ScenshopError(msg, code=ErrorCode.CLONING_NOT_ALLOWED)
    if not request.consent_acknowledged:
        msg = "voice cloning requires explicit consent"
        raise ScenshopError(msg, code=ErrorCode.CLONING_NOT_ALLOWED)
