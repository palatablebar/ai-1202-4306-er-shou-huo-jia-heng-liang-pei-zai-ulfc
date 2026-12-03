from ..primitives import Problem
from decimal import Decimal

from .contracts import allow, refuse


def derated_kg(rating, condition):
    scale = Decimal(condition) / 100
    return Decimal(str(rating)) * scale


def evaluate(hits, spec, frame, states, intent):
    accepted, exclusions = [], []
    for hit in hits:
        beam = hit.row['fields']
        geometry = (beam['step_mm'], beam['holes'], beam['maker'])
        if geometry != (spec.step_mm, spec.holes, spec.maker) or beam['height_mm'] > spec.clearance_mm:
            exclusions.append(refuse(hit, 'UPRIGHT_DOES_NOT_MATCH', supplied_mm=beam['step_mm']))
            continue
        condition = beam['condition']
        if not spec.min_condition <= condition <= 100 or not beam['pairing']:
            exclusions.append(refuse(hit, 'CONDITION_OR_PAIR_UNVERIFIED'))
            continue
        supported = derated_kg(beam['rating_kg'], condition)
        capacity = supported - Decimal(str(spec.load_kg))
        if capacity < 0:
            exclusions.append(refuse(hit, 'DERATED_LOAD_INSUFFICIENT', supported_kg=str(supported)))
            continue
        accepted.append(allow(hit, 'BEAM_FITS', float(capacity), beam_pair=beam['pairing'], supported_kg=str(supported),
                              spare_height_mm=spec.clearance_mm-beam['height_mm'], extra_capacity_kg=str(capacity)))
    accepted.sort(key=lambda row: (-row.value, row.details['spare_height_mm'], row.hit.row['key']))
    return accepted + exclusions


def pair_inventory(approved):
    grouped = {}
    available = set()
    for proposal in approved:
        key = proposal.details['beam_pair']
        entry = (Decimal(proposal.details['supported_kg']), proposal.hit.row['key'])
        grouped.setdefault(key, []).append(entry)
        available.add(proposal.hit.row['fields']['maker'])
    return {
        'verified_manufacturers': sorted(available),
        'per_pair': {tag: {'lowest_supported_kg':str(min(load for load,_ in members)),
                          'components':[name for _,name in sorted(members)]}
                     for tag,members in sorted(grouped.items())},
    }



def upright_dimensions(hit, requirements, frame):
    """The fit evidence retains the measured clearance."""
    listing = hit.row
    row = listing['fields']
    value = requirements.clearance_mm-row['height_mm']
    return {
        'clearance_mm_remaining': round(value, 6),
        'published_height_mm': row['height_mm'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.clearance_mm < 1:
        raise Problem('NO_INSTALLATION_CLEARANCE')



def pair_disposition(requirements, confirmed, excluded):
    review = {
        'required_beam_holes': requirements.holes,
        'requested_load': requirements.load_kg,
        'required_step_mm': requirements.step_mm,
    }
    effects = {reason:0 for reason in ('DERATED_LOAD_INSUFFICIENT', 'UPRIGHT_DOES_NOT_MATCH')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('supported_kg')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_supported_kg'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    review['pair_inventory'] = pair_inventory(confirmed)
    return {'beam_installation':review}
