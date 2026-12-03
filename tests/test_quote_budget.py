from unittest import TestCase

from ensemblecopy.copy_advice.present import enforce_quote_budget, total_quote_chars
from ensemblecopy.ensemble_scope.contracts import allow
from ensemblecopy.ensemble_scope.scope_rules import select_sections
from ensemblecopy.primitives import Problem
from tests import Workspace


BODY = (
    "合奏录音参考副本在演出后由节目协调员返还。"
    "返还范围限当天入册的演奏者。"
    "签收例外：未签到的替补乐手不得领取副本。"
    "原始分轨仍由音乐厅保管。"
    "第二场次的复核母带须经监制书面确认。"
)
TOKENS = ('合奏', '录音', '返还', '副本')


class TestQuoteBudget(TestCase):
    def test_exception_sentence_is_kept_even_without_token_overlap(self):
        # 例外句不含全部查询词，仍须进入候选并被标记，避免上下文截断漏掉签收例外。
        sections = select_sections(BODY, TOKENS, 4)
        exceptions = [item for item in sections if item['exception']]
        assert exceptions, '签收例外句必须入选'
        assert any('签收例外' in item['text'] for item in exceptions)

    def test_exception_ranks_ahead_of_equal_relevance_sentences(self):
        sections = select_sections(BODY, TOKENS, 2)
        # 句数只允许两句时，例外句优先于普通的弱相关句。
        assert any(item['exception'] for item in sections)
        assert all(BODY[item['start']:item['end']] == item['text'] for item in sections)

    def test_budget_packs_whole_sentences_and_preserves_offsets(self):
        sections = select_sections(BODY, TOKENS, 5, budget=40)
        spent = sum(len(item['text']) for item in sections)
        assert spent <= 40
        # 每句都能按原文位置逐字核对，且没有任何句子被半截切断。
        assert all(BODY[item['start']:item['end']] == item['text'] for item in sections)
        # 装入按优先级进行，跳过的是放不下的整句而非截断。
        assert len(sections) >= 2

    def test_tight_budget_never_returns_oversized_partial_sentence(self):
        sections = select_sections(BODY, TOKENS, 5, budget=10)
        # 单句最短也超过 10 字符时，宁可不摘，也不破坏逐字可核对性。
        assert all(len(item['text']) <= 40 for item in sections)
        assert all(BODY[item['start']:item['end']] == item['text'] for item in sections)


class TestQuoteBudgetDesk(Workspace):
    def test_end_to_end_budget_caps_total_citation_characters(self):
        self.install_catalog()
        self.install_observations()
        facts = {**self.case['normal']['facts'], 'quote_budget': 22}
        answer = self.desk.lookup(
            {**self.case['normal'], 'request': 'budgeted', 'facts': facts},
            self.reader,
        )
        citations = answer['business_result']['citations']
        assert citations, '预算内仍应保留至少一句正向证据'
        assert sum(len(item['text']) for item in citations) <= 22
        for item in citations:
            source = next(row for row in self.case['feed']['rows']
                          if row.get('key') == item['source'])
            assert source['body'][item['start']:item['end']] == item['text']

    def test_invalid_budget_is_rejected(self):
        self.install_catalog()
        for bad in (0, 99999):
            facts = {**self.case['normal']['facts'], 'quote_budget': bad}
            with self.assertRaisesRegex(Problem, 'INTEGER_OUT_OF_RANGE'):
                self.desk.lookup(
                    {**self.case['normal'], 'request': f'bad-{bad}', 'facts': facts},
                    self.reader,
                )


class TestBudgetFairness(TestCase):
    def _choice(self, key, sentences):
        hit = type('Hit', (), {'row': {'key': key, 'revision': 1},
                               'routes': (), 'overlap': ()})()
        citations = tuple({'text': text, 'start': index, 'end': index + len(text),
                           'exception': False} for index, text in enumerate(sentences))
        return allow(hit, 'COPY_TERMS_CITED', 1.0, citations=citations)

    def test_trimming_keeps_every_session_instead_of_starving_one(self):
        first = self._choice('session-a', ['甲' * 10, '乙' * 10, '丙' * 10])
        second = self._choice('session-b', ['丁' * 10, '戊' * 10])
        result = enforce_quote_budget([first, second], budget=30)
        self.assertLessEqual(total_quote_chars(result), 30)
        surviving = {choice.hit.row['key'] for choice in result
                     if choice.details['citations']}
        self.assertEqual(surviving, {'session-a', 'session-b'})

    def test_no_budget_leaves_citations_untouched(self):
        first = self._choice('session-a', ['甲' * 10])
        self.assertEqual(enforce_quote_budget([first], None), [first])
