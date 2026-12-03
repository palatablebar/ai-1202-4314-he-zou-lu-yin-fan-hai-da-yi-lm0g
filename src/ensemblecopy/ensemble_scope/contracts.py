from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class RequestDialogue:
    part: str
    custodian: str
    requested_take: str
    edition_tag: str
    quote_limit: int
    quote_budget: int | None

    @classmethod
    def read(cls, values):
        supported = {'custodian', 'edition_tag', 'locale', 'part', 'quote_limit',
                     'quote_budget', 'requested_take'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        budget_raw = values.get('quote_budget')
        parsed = cls(
            part=text(values.get('part'), 'part'),
            custodian=text(values.get('custodian'), 'custodian'),
            requested_take=text(values.get('requested_take'), 'requested_take'),
            edition_tag=text(values.get('edition_tag'), 'edition_tag'),
            quote_limit=integer(values.get('quote_limit'), 'quote_limit', 1, 10),
            quote_budget=None if budget_raw is None
            else integer(budget_raw, 'quote_budget', 1, 4096),
        )
        return parsed
