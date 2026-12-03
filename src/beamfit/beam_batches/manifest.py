from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class BeamBatchesAttributes:
    step_mm: int
    holes: int
    height_mm: int
    rating_kg: float
    condition: int
    maker: str
    pairing: str

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'step_mm', 'holes', 'height_mm', 'rating_kg', 'condition', 'maker', 'pairing'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'step_mm' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'step_mm')
        step_mm = integer(attributes['step_mm'], 'step_mm', 5, 2000)
        if 'holes' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'holes')
        holes = integer(attributes['holes'], 'holes')
        if holes not in range(1, 21):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'holes')
        if 'height_mm' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'height_mm')
        height_mm = integer(attributes['height_mm'], 'height_mm', 1, 500)
        if 'rating_kg' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'rating_kg')
        rating_kg = real(attributes['rating_kg'], 'rating_kg', 0, 100000)
        if 'condition' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'condition')
        condition = integer(attributes['condition'], 'condition', 0, 100)
        if 'maker' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'maker')
        maker = text(attributes['maker'], 'maker', 96)
        if 'pairing' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'pairing')
        pairing = text(attributes['pairing'], 'pairing', 96)
        return cls(
            step_mm=step_mm,
            holes=holes,
            height_mm=height_mm,
            rating_kg=rating_kg,
            condition=condition,
            maker=maker,
            pairing=pairing,
        )

    def export(self):
        return {
            'step_mm': self.step_mm,
            'holes': self.holes,
            'height_mm': self.height_mm,
            'rating_kg': self.rating_kg,
            'condition': self.condition,
            'maker': self.maker,
            'pairing': self.pairing,
        }


def beam_identity(fields):
    if fields['pairing'].split('-')[0] == '' or fields['rating_kg'] == 0:
        raise Problem('BEAM_PAIR_UNCERTIFIED')


def validate_fields(fields, schema):
    verified = BeamBatchesAttributes.read(fields).export()
    beam_identity(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, deliveries in sorted(versions.items()):
        ranked = sorted(deliveries, key=lambda record: (-record[1]['revision'], record[0]))
        _, nominated = ranked[0]
        verified_revision = nominated['revision']
        fresh = [(line, edition) for line, edition in ranked if edition['revision'] == verified_revision]
        if all(edition == nominated for _, edition in fresh):
            ordered.append(nominated)
            fresh = fresh[1:]
            for line, duplicate in fresh:
                rejected.append({'line': line, 'error': 'DUPLICATE_INTAKE_VERSION', 'key': identity})
        else:
            for line, disputed in fresh:
                rejected.append({'line': line, 'error': 'INCONSISTENT_INTAKE_VERSION', 'key': identity})
        for line, discarded in ranked:
            if discarded['revision'] != verified_revision:
                rejected.append({'line': line, 'error': 'VERSION_SUPERSEDED_IN_DELIVERY', 'key': identity})
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
