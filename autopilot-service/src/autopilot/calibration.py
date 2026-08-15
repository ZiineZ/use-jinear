from __future__ import annotations

from math import ceil
from statistics import median

from .models import DurationObservation


class DurationCalibrator:
    def adjusted_minutes(
        self,
        base_minutes: int,
        observations: list[DurationObservation],
        category: str,
        deadline_critical: bool,
    ) -> int:
        related = [item for item in observations if item.category == category]
        if len(related) < 5:
            return self._round_to_five(base_minutes * 1.5)
        ratios = sorted(item.actual_minutes / item.estimated_minutes for item in related)
        quantile = 0.85 if deadline_critical else 0.70
        index = min(len(ratios) - 1, ceil(quantile * len(ratios)) - 1)
        ratio = max(1.0, ratios[index], median(ratios))
        return self._round_to_five(base_minutes * ratio)

    @staticmethod
    def _round_to_five(value: float) -> int:
        return max(5, int(ceil(value / 5) * 5))
