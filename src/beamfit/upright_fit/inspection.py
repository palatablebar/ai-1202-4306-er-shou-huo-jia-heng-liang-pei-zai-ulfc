from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Assessment:
    """Inspection outcome for one beam: how many readings exist, whether they
    confirm each other, and the condition penalties for gating and ranking."""
    readings: int
    confirmed: bool
    gate_penalty: Decimal
    rank_penalty: Decimal
    governing_age: int | None

    def details(self, gate_condition):
        return {'readings': self.readings, 'confirmed': self.confirmed,
                'condition_effective': str(gate_condition), 'penalty_points': str(self.gate_penalty),
                'governing_reading_age_s': self.governing_age}


def effective_condition(catalog_condition, penalty):
    value = Decimal(catalog_condition) - penalty
    return max(Decimal(0), min(Decimal(100), value))


def defect_points(reading, policy):
    corrosion = float(reading.get('corrosion_pct', 0))
    bending = float(reading.get('bending_mm', 0))
    return policy['rust_points_per_pct'] * corrosion + policy['bend_points_per_mm'] * bending


def assess(readings, at, policy):
    """Combine the inspection readings retained for one beam.

    Heavier defects lower the release gate at once, so a deformed beam is not
    shipped while waiting for a second measurement. Only confirmed readings
    (two or more) move the ranking, so a single reading cannot reshuffle the
    approved list. Influence decays with the configured half-life: the older
    the inspection, the smaller its say on the capacity judgment.
    """
    half_life = max(1.0, float(policy['half_life_days']) * 86400)
    scans = [entry for entry in readings if entry.get('schema') == policy['schema']]
    worst, governing = 0.0, None
    for entry in scans:
        age = max(0, int(at) - int(entry['observed_at']))
        influence = defect_points(entry, policy) * 0.5 ** (age / half_life)
        if influence > worst:
            worst, governing = influence, age
    confirmed = len(scans) >= int(policy['confirm_readings'])
    gate = Decimal(str(round(worst, 6)))
    return Assessment(len(scans), confirmed, gate, gate if confirmed else Decimal(0), governing)
