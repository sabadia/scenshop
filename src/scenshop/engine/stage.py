"""Base class for pipeline stages."""

from abc import ABC, abstractmethod
from typing import ClassVar

from scenshop.domain.stage_outputs import StageOutput
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext


class PipelineStage(ABC):
    name: ClassVar[Stage]
    output_type: ClassVar[type[StageOutput]]
    weight: ClassVar[float] = 1.0  # relative share of overall progress

    def cache_key(self, ctx: StageContext) -> str:
        """Parameters (beyond upstream stages) that change this stage's output."""
        return ""

    @abstractmethod
    def run(self, ctx: StageContext) -> StageOutput: ...
