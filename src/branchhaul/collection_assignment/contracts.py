from dataclasses import dataclass, field


@dataclass(frozen=True)
class CollectionAssignmentCandidate:
    entry: object
    match: object
    feature: object

    @property
    def haul_reference(self):
        return self.entry.haul_reference


@dataclass(frozen=True)
class CollectionAssignmentLine:
    candidate: CollectionAssignmentCandidate
    quantity: int
    reason: str

    def describe(self):
        truck_record = self.candidate.entry
        return {'identifier': truck_record.haul_reference, 'title': truck_record.rota_caption, 'source': truck_record.source,
                'district': truck_record.pickup_zone, 'category': truck_record.load_type, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': truck_record.kilograms, 'branch_cm': truck_record.max_branch_cm,
                'until': truck_record.load_until, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class CollectionAssignmentDecision:
    lines: tuple[CollectionAssignmentLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class CollectionAssignmentDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
