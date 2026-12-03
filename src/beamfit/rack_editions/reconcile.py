from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR
from ..primitives import Problem


def apply_changes(previous, incoming):
    keyed = {entry['key']:entry for entry in incoming}
    removed = dict(previous.tombstones)
    visible = dict(previous.rows)
    policy = dict(previous.scoped)
    changed, noops = [], []
    for ref,current in keyed.items():
        source = visible.get(ref)
        revision = current['revision']
        last_removed = removed.get(ref,0)
        last_served = source['revision'] if source else 0
        if revision < max(last_removed,last_served):
            raise Problem('STALE_SOURCE_REVISION',ref,409)
        if revision == max(last_removed,last_served):
            if current != source and not (current['withdraw'] and revision == last_removed):
                raise Problem('EDITION_RECORD_CONFLICT',ref,409)
            noops.append(ref)
            continue
        changed.append(ref)
        if current['withdraw']:
            removed[ref] = revision
            visible.pop(ref,None)
            policy.pop(ref,None)
            continue
        visible[ref] = current
        policy[ref] = current['audience']
    return visible, removed, policy, sorted(changed), sorted(noops)


def recover_rows(active, archive):
    view = {}
    for ref, entry in archive.rows.items():
        if active.tombstones.get(ref,0) < entry['revision']:
            old = set(entry['audience'])
            now = set(active.scoped.get(ref,entry['audience']))
            shared = old & now
            if 'all' in old|now:
                shared = now if 'all' in old else old
            view[ref] = dict(entry,audience=sorted(shared))
    return view, active.tombstones.copy(), active.scoped.copy()


def audited_rating(spec):
    nominal = Decimal(str(spec['rating_kg']))
    factor = Decimal(spec['condition'])/100
    return str((nominal*factor).quantize(Decimal('0.01'), rounding=ROUND_FLOOR))


def summarize_change(before, after):
    gauges = defaultdict(list)
    downgraded, recut = {}, []
    for beam_key, listing in sorted(after.items()):
        spec = listing['fields']
        gauge = spec['maker'], spec['step_mm'], spec['holes']
        safe = audited_rating(spec)
        gauges[gauge].append({'beam': beam_key, 'derated_kg': safe, 'height_mm': spec['height_mm'],
                              'pairing': spec['pairing']})
        old_listing = before.get(beam_key)
        if old_listing is not None:
            older = old_listing['fields']
            old_rating = audited_rating(older)
            if Decimal(safe) < Decimal(old_rating):
                downgraded[beam_key] = {'from_kg': old_rating, 'to_kg': safe, 'inspection_condition': spec['condition']}
            if (older['maker'], older['step_mm'], older['holes'], older['pairing']) != (*gauge, spec['pairing']):
                recut.append(beam_key)
    compatibility = [dict(maker=maker, step_mm=step, holes=holes, beam_options=sorted(items,
                         key=lambda item: (-Decimal(item['derated_kg']), item['beam'])))
                     for (maker, step, holes), items in sorted(gauges.items())]
    return {'gauge_classes': compatibility, 'inspection_deratings': downgraded,
            'paired_safety_limits': paired_safety_limits(after),
            'reidentified_beams': recut, 'delisted_beams': sorted(before.keys()-after.keys())}



def paired_safety_limits(entries):
    grouped = defaultdict(list)
    for asset, listing in entries.items():
        member = listing['fields']
        together = (member['maker'],member['step_mm'],member['holes'],member['pairing'])
        grouped[together].append((Decimal(audited_rating(member)),asset))
    limits = []
    for (maker,pitch,hooks,mark), siblings in sorted(grouped.items()):
        rating, source = min(siblings)
        group = {'maker':maker,'pitch_mm':pitch,'hooks':hooks,'pair_code':mark,
                 'limiting_component':source,'pair_upper_kg':str(rating)}
        group['related_components'] = [asset for _,asset in sorted(siblings)]
        limits.append(group)
    return limits
