from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class BayMeasure:
    step_mm: int
    holes: int
    clearance_mm: int
    load_kg: float
    maker: str
    min_condition: int

    @classmethod
    def read(cls, values):
        supported = {'clearance_mm', 'holes', 'load_kg', 'locale', 'maker', 'min_condition', 'step_mm'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            step_mm=integer(values.get('step_mm'), 'step_mm', 5, 2000),
            holes=integer(values.get('holes'), 'holes', 1, 40),
            clearance_mm=integer(values.get('clearance_mm'), 'clearance_mm', 0, 2000),
            load_kg=real(values.get('load_kg'), 'load_kg', 0.1, 1000000.0),
            maker=text(values.get('maker'), 'maker'),
            min_condition=integer(values.get('min_condition'), 'min_condition', 0, 100),
        )
        return parsed
