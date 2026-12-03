from collections import Counter
from itertools import islice


def project_rows(source, cap):
    for place, decision in enumerate(islice(source,cap),1):
        context, material = decision.hit, decision.hit.row
        yield dict(group=material['group'],key=material['key'],revision=material['revision'],label=material['label'],
                   rank=place,score=round(decision.value,6),reason=decision.reason,details={**decision.details},
                   until=material['closes'],sources=list(context.routes),matched=list(context.overlap))


def compile_result(frame, query, retrieved, decided):
    count = Counter(entry.eligible for entry in (*decided.allowed,*decided.withheld))
    if sum(count.values()) != len(retrieved.hits):
        raise RuntimeError('unaccounted result in ranking projection')
    rendered = list(project_rows(decided.allowed,frame.size))
    contribution = Counter(term for record in rendered for term in record['matched'])
    attribution = Counter(discard.reason for discard in decided.withheld)
    rates = {term: int(contribution[term]>0) for term in query.positive}
    output = dict(rendered=len(rendered),indexed=retrieved.pool_size,considered=len(retrieved.hits),
                  eligible=count[True],withheld=count[False],query_coverage=sum(rates.values())/max(1,len(rates)))
    return rendered,attribution,output


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'select-beam',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'rated_beams': rated_beams(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    routes = set()
    times = []
    for proposal in rows:
        timings = list(proposal['details'].values())
        routes.update(proposal['sources'])
        if proposal.get('until') is not None:
            times.append(proposal['until'])
    return {'promise_count':len(rows),'supply_routes':sorted(routes),'last_catalog_expiry':max(times,default=None),
            'filtered_candidates':sum(suppressed.values())}


def rated_beams(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    available_clearance_mm = min((line['details']['spare_height_mm'] for line in issued if line['details'].get('spare_height_mm') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'available_clearance_mm':available_clearance_mm,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
