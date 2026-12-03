from ..primitives import Problem
import re

from .contracts import allow, refuse


# 签收例外/但书的语言标记：这些句子即使与查询词没有字面相叠，也必须进入候选。
EXCEPTION_MARKERS = ('例外', '除外', '但书', '不得', '不予', '禁止')


def select_sections(description, tokens, maximum, budget=None):
    scored = []
    for line in re.finditer(r'[^。\n]+(?:。|$)', description):
        passage = line.group()
        folded = passage.casefold()
        locations = {term: folded.find(term) for term in tokens}
        found = [index for index in locations.values() if index >= 0]
        is_exception = any(marker in folded for marker in EXCEPTION_MARKERS)
        if not found and not is_exception:
            continue
        width = (max(found) - min(found) + 1) if found else len(passage)
        # 例外句优先，其次按命中词数、跨度、原文位置排序，保证截取结果可复算。
        ranked_key = (0 if is_exception else 1, -len(found), width, line.start())
        scored.append((ranked_key, line, is_exception))
    ranked = sorted(scored, key=lambda triple: triple[0])[:maximum]
    chosen = []
    spent = 0
    for _, line, is_exception in ranked:
        excerpt = {'start': line.start(), 'end': line.end(), 'text': line.group(),
                   'exception': is_exception}
        # 字符预算按整句装入：宁可跳过放不下的句子，也不破坏逐字可核对的原文区间。
        if budget is not None and spent + len(excerpt['text']) > budget:
            continue
        chosen.append(excerpt)
        spent += len(excerpt['text'])
    # 所有句子都超过预算时，保留优先级最高的一句完整引文，避免误判为无证据。
    if not chosen and ranked and budget is not None:
        _, line, is_exception = ranked[0]
        chosen.append({'start': line.start(), 'end': line.end(), 'text': line.group(),
                       'exception': is_exception})
    return chosen


def evaluate(hits, request, frame, states, intent):
    eligible, uncovered = [], []
    for hit in hits:
        agreement = hit.row
        conditions = agreement['fields']
        authorized = request.part in conditions['roster'] and request.custodian == conditions['custodian']
        edition_seen = conditions['edition_tag'] == request.edition_tag and conditions['release_at'] <= frame.at
        returned_take = conditions['take'] == request.requested_take
        if not authorized or not edition_seen or not returned_take or conditions['copy_mode'] == 'internal':
            uncovered.append(refuse(hit, 'RETURN_CONTRACT_UNAVAILABLE'))
            continue
        quotations = select_sections(agreement['body'], hit.overlap, request.quote_limit,
                                     request.quote_budget)
        if not quotations:
            uncovered.append(refuse(hit, 'COPY_TERM_UNSUPPORTED'))
            continue
        quote_credit = 0
        for excerpt in quotations:
            quote_credit += len(excerpt['text'])
            excerpt.update(source=agreement['key'], revision=agreement['revision'], tagged_edition=conditions['edition_tag'])
        specificity = len(hit.overlap)*10 + len(quotations) - quote_credit/1000
        eligible.append(allow(hit, 'COPY_TERMS_CITED', specificity, citations=quotations, copy_mode=conditions['copy_mode'],
                              custodian=conditions['custodian'], take=conditions['take']))
    return sorted(eligible, key=lambda row: (-row.value, -row.hit.row['revision'], row.hit.row['key'])) + uncovered


def custody_overview(results):
    custodian = {}
    for receipt in results:
        owner = receipt.details['custodian']
        custodian.setdefault(owner,[]).append(receipt.hit.row['revision'])
    return {owner:sorted(versions) for owner,versions in sorted(custodian.items())}



def performer_roster(hit, requirements, frame):
    """A return quotation accompanies an already released agreement."""
    listing = hit.row
    row = listing['fields']
    value = frame.at-row['release_at']
    return {
        'seconds_since_release': round(value, 6),
        'published_release_at': row['release_at'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.requested_take not in ('raw','final','rehearsal'):
        raise Problem('REQUESTED_TAKE_UNKNOWN')



def copy_disposition(requirements, confirmed, excluded):
    review = {
        'requested_take': requirements.requested_take,
        'authorized_part': requirements.part,
        'program_edition': requirements.edition_tag,
    }
    effects = {reason:0 for reason in ('RETURN_CONTRACT_UNAVAILABLE', 'COPY_TERM_UNSUPPORTED')}
    measurements = {}
    for decision in confirmed:
        part = len(decision.details.get('citations',()))
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_citations'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    review['custody_overview'] = custody_overview(confirmed)
    return {'copy_request':review}
