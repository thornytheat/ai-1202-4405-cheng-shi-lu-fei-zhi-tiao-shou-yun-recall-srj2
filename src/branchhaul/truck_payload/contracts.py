from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'spare_kg'
CURRENT = 'kg'
LEGACY = 't'


@dataclass(frozen=True)
class TruckPayloadObservation:
    haul_reference: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        haul_roster_row = as_object(raw, 'observation')
        if haul_roster_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(haul_roster_row.get('sampled'), 'sampled')
        received = whole(haul_roster_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(haul_roster_row.get('unit'), 'unit')
        schema = whole(haul_roster_row.get('schema'), 'schema', 1, 100)
        payload_value = number(haul_roster_row.get('value'), 'value')
        return cls(key(haul_roster_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, payload_value, key(haul_roster_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.haul_reference, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class TruckPayloadFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
