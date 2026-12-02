from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'branch_cm'


def words(haul_roster_row, field, default=None):
    supplied = haul_roster_row.get(field, [] if default is None else default)
    return tuple(sorted({key(payload_value, field) for payload_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class HaulerRotasEntry:
    haul_reference: str
    rota_caption: str
    loading_notes: str
    source: str
    pickup_zone: str
    load_type: str
    waste_codes: tuple[str, ...]
    registered_carriers: tuple[str, ...]
    load_from: int
    load_until: int
    kilograms: int
    max_branch_cm: float
    reserved_payload: float
    driver_reliability: float
    vehicle_equipment: tuple[str, ...]
    dispatch_partner: str

    @classmethod
    def read(cls, raw):
        haul_roster_row = as_object(raw, 'catalog entry')
        opens = whole(haul_roster_row.get('opens'), 'opens')
        closes = whole(haul_roster_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            haul_reference=key(haul_roster_row.get('identifier'), 'identifier'), rota_caption=key(haul_roster_row.get('title'), 'title', 240),
            loading_notes=key(haul_roster_row.get('detail'), 'detail', 3000), source=key(haul_roster_row.get('source'), 'source'),
            pickup_zone=key(haul_roster_row.get('district'), 'district'), load_type=key(haul_roster_row.get('category'), 'category'),
            waste_codes=words(haul_roster_row, 'tags'), registered_carriers=words(haul_roster_row, 'audience', ['public']),
            load_from=opens, load_until=closes, kilograms=whole(haul_roster_row.get('capacity'), 'capacity', 0, 1_000_000),
            max_branch_cm=number(haul_roster_row.get(MEASURE), MEASURE), reserved_payload=number(haul_roster_row.get('fallback'), 'fallback'),
            driver_reliability=number(haul_roster_row.get('quality'), 'quality', 0.0, 1.0), vehicle_equipment=words(haul_roster_row, 'flags'),
            dispatch_partner=key(haul_roster_row.get('partner', haul_roster_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, haul_roster_row):
        return cls(**(haul_roster_row | {field: tuple(haul_roster_row[field]) for field in ('waste_codes', 'registered_carriers', 'vehicle_equipment')}))


@dataclass(frozen=True)
class HaulerRotasChange:
    row: int
    haul_reference: str
    sequence: int
    entry: HaulerRotasEntry | None
