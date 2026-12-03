from ..primitives import Problem
from decimal import Decimal

from .contracts import allow, refuse
from .inspection import assess, effective_condition


def derated_kg(rating, condition):
    scale = Decimal(condition) / 100
    return Decimal(str(rating)) * scale


def evaluate(hits, spec, frame, states, intent, policy):
    accepted, exclusions = [], []
    required = Decimal(str(spec.load_kg))
    for hit in hits:
        beam = hit.row['fields']
        geometry = (beam['step_mm'], beam['holes'], beam['maker'])
        if geometry != (spec.step_mm, spec.holes, spec.maker) or beam['height_mm'] > spec.clearance_mm:
            exclusions.append(refuse(hit, 'UPRIGHT_DOES_NOT_MATCH', supplied_mm=beam['step_mm']))
            continue
        if not beam['pairing']:
            exclusions.append(refuse(hit, 'CONDITION_OR_PAIR_UNVERIFIED'))
            continue
        signal = states.get(hit.row['key'])
        verdict = assess(() if signal is None else signal.readings, frame.at, policy)
        gate_condition = effective_condition(beam['condition'], verdict.gate_penalty)
        rank_condition = effective_condition(beam['condition'], verdict.rank_penalty)
        evidence = {'inspection': verdict.details(gate_condition)} if verdict.readings else {}
        if not spec.min_condition <= gate_condition <= 100:
            reason = 'INSPECTION_UNCONFIRMED' if spec.min_condition <= rank_condition else 'CONDITION_OR_PAIR_UNVERIFIED'
            exclusions.append(refuse(hit, reason, **evidence))
            continue
        supported = derated_kg(beam['rating_kg'], gate_condition)
        capacity = supported - required
        if capacity < 0:
            rank_supported = derated_kg(beam['rating_kg'], rank_condition)
            reason = 'INSPECTION_UNCONFIRMED' if rank_supported >= required else 'DERATED_LOAD_INSUFFICIENT'
            exclusions.append(refuse(hit, reason, supported_kg=str(supported), **evidence))
            continue
        margin = derated_kg(beam['rating_kg'], rank_condition) - required
        accepted.append(allow(hit, 'BEAM_FITS', float(margin), beam_pair=beam['pairing'], supported_kg=str(supported),
                              spare_height_mm=spec.clearance_mm-beam['height_mm'], extra_capacity_kg=str(capacity), **evidence))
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
