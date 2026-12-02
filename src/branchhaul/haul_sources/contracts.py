from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class HaulSourcesMatch:
    haul_reference: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {truck_name: round(payload_value, 6) for truck_name, payload_value in self.strengths}}


@dataclass(frozen=True)
class HaulSourcesRetrieval:
    matches: tuple[HaulSourcesMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, conversion_permitted):
    return {truck_reference: payload_value for truck_reference, payload_value in scores.items() if truck_reference in conversion_permitted
            and isfinite(payload_value) and payload_value > 0}
