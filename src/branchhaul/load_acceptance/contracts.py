from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class LoadAcceptanceGate:
    selector: str
    subject: str
    kind: str
    load_from: int
    load_until: int
    reason: str

    @classmethod
    def read(cls, raw):
        haul_roster_row = as_object(raw, 'restriction')
        selector = haul_roster_row.get('selector')
        kind = haul_roster_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(haul_roster_row.get('opens'), 'opens')
        closes = whole(haul_roster_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(haul_roster_row.get('subject'), 'subject'), kind, opens, closes,
                   key(haul_roster_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class LoadAcceptanceDemand:
    pickup_zone: str | None
    load_type: str | None
    amount: int
    max_branch_cm: float | None
    actor: str

    @classmethod
    def read(cls, raw, loader):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['branch_cm'], 'branch_cm') if 'branch_cm' in raw else None
        return cls(district, category, amount, measure, loader)


@dataclass(frozen=True)
class LoadAcceptanceReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
