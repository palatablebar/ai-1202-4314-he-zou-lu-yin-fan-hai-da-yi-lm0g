from collections import Counter


def delivery_view(selected, position):
    ref = selected.hit.row
    ranking = {'rank':position,'score':round(selected.value,6),'reason':selected.reason}
    contract = {'key':ref['key'],'group':ref['group'],'label':ref['label'],'revision':ref['revision'],'until':ref['closes']}
    provenance = {'details':dict(selected.details),'sources':list(selected.hit.routes),'matched':list(selected.hit.overlap)}
    return contract | ranking | provenance


def total_quote_chars(choices):
    return sum(len(excerpt['text'])
               for choice in choices
               for excerpt in choice.details.get('citations', ()))


def enforce_quote_budget(choices, budget):
    """跨场次轮询裁剪，使整份引文不超过字符预算。

    每轮从当前引文最长的约定末尾丢弃一整句（该约定内优先级最低的一句），
    从而在预算受挤时尽量保住每个场次至少一句，且绝不切断原文区间。
    单句本身超过预算时无法再分，保留该句以维持逐字可核对性。
    """
    if budget is None:
        return choices
    trimmed = [replace(choice, details={**choice.details,
                                        'citations': tuple(choice.details.get('citations', ()))})
               for choice in choices]
    while total_quote_chars(trimmed) > budget:
        movable = [choice for choice in trimmed if len(choice.details['citations']) > 1]
        if not movable:
            break
        donor = max(movable, key=lambda choice: total_quote_chars([choice]))
        kept = donor.details['citations'][:-1]
        trimmed[trimmed.index(donor)] = replace(donor,
                                                details={**donor.details, 'citations': kept})
    return trimmed


def compile_result(frame, query, retrieved, decided):
    offered = len(decided.allowed)
    kept = min(offered,frame.size)
    survivors = enforce_quote_budget(decided.allowed[:kept], query.facts.get('quote_budget'))
    slices = [(choice,index) for index,choice in enumerate(survivors,1)]
    output = [delivery_view(choice,rating) for choice,rating in slices]
    withheld = Counter()
    for violation in decided.withheld:
        withheld.update([violation.reason])
    assessed = len(retrieved.hits)
    if assessed != offered+sum(withheld.values()):
        raise RuntimeError('result ledger differs from the reviewed shortlist')
    indicators = {concept:False for concept in query.positive}
    for document in output:
        for term in document['matched']:
            if term in indicators:
                indicators[term] = True
    coverage = sum(indicators.values())/len(indicators) if indicators else 0
    metrics = dict(rendered=kept,eligible=offered,withheld=len(decided.withheld),
                   considered=assessed,indexed=retrieved.pool_size,query_coverage=coverage)
    return output,withheld,metrics


from collections import Counter
from dataclasses import asdict, replace

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'ask-recording',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'copy_authorization': copy_authorization(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    citations, revisions = [], {}
    for doc in rows:
        revisions[doc['key']] = doc['revision']
        for passage in doc['details'].get('citations',()):
            citations.append(passage)
    return {'answer': '\n'.join(quote['text'] for quote in citations) or None,
            'citations':citations,'cited_revisions':revisions,'has_evidence':bool(citations)}


def copy_authorization(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    maximum_citation_count = sum(len(line['details'].get('citations',())) for line in issued)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'maximum_citation_count':maximum_citation_count,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
