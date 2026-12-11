"""Usage and cost records (metadata only: never any content)."""

from typing import Annotated

from pydantic import BaseModel, Field

NonNegInt = Annotated[int, Field(ge=0)]


class ProviderUsage(BaseModel):
    provider: str
    model: str
    requests: NonNegInt = 0
    input_tokens: NonNegInt = 0
    output_tokens: NonNegInt = 0
    characters: NonNegInt = 0  # billed characters (speech synthesis)
    cost_usd: Annotated[float, Field(ge=0.0)] | None = None  # None: price unknown
