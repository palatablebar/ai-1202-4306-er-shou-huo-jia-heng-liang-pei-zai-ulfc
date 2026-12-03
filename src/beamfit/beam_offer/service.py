from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    item = connection.execute('SELECT * FROM served_requests WHERE owner=? AND request_id=?', (owner,request)).fetchone()
    if item is None:
        return None
    return {'edition':item['edition'],'signal_head':item['signal_head'],
            'question':item['question'],'input_stamp':item['input_stamp'],'result':decode(item['response'])}


def guard(connection, owner, request, message):
    key = fingerprint(message)
    old = stored(connection, owner, request)
    if old and old['input_stamp'] != key:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return old,key


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    receipt = render(frame,terms,retrieval,policy)
    response = receipt.summary()
    payload = stable(response)
    if original and payload == stable(original['result']):
        return response
    connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(owner, request_id) DO UPDATE SET edition=excluded.edition,
                       signal_head=excluded.signal_head, question=excluded.question,response=excluded.response''',
                       (owner,frame.request,stamp,receipt.edition,receipt.signal_head,terms.original,payload))
    return response


def previous(connection, actor, follows):
    if follows is None:
        return None
    line = stored(connection, actor, follows)
    if line is None:
        return None
    return {'edition':line['edition'],'question':line['question']}


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'rated_beams':inspect_beam_fit(receipts)}


def inspect_beam_fit(receipts):
    from decimal import Decimal

    pair_ceilings, thin_clearance = {}, set()
    for order in receipts:
        for candidate in order['rows']:
            beam = candidate['details']
            name = beam['beam_pair']
            load = Decimal(beam['supported_kg'])
            pair_ceilings[name] = min(pair_ceilings.get(name, load), load)
            if beam['spare_height_mm'] < 5:
                thin_clearance.add(candidate['key'])
    return {'min_observed_supported_kg': {pair: str(rating) for pair,rating in sorted(pair_ceilings.items())},
            'components_with_under_5mm_clearance': sorted(thin_clearance),
            'pair_mounting_margins': tally_headroom(receipts), 'derating_refusals': sum(response['filters'].get('DERATED_LOAD_INSUFFICIENT', 0) for response in receipts)}


def tally_headroom(receipts):
    from decimal import Decimal

    upper_clearance = {}
    for proposal in receipts:
        for option in proposal['rows']:
            slot = option['details']
            pairing = slot['beam_pair']
            extra = Decimal(slot['extra_capacity_kg'])
            measurements = upper_clearance.setdefault(pairing,[])
            measurements.append((slot['spare_height_mm'],extra))
    return {name:{'worst_mounting_space_mm':min(head for head,_ in measured),
                  'worst_load_margin_kg':str(min(load for _,load in measured)),
                  'observations':len(measured)} for name,measured in sorted(upper_clearance.items())}
