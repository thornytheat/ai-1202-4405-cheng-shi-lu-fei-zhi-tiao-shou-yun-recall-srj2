from dataclasses import dataclass

from ..storage import Problem, as_object, fingerprint, key, many, whole

CAPACITY = 'capacity'
REDISPATCH = 'redispatch'
RESOLUTIONS = (CAPACITY, REDISPATCH)


def idempotent(payload):
    return fingerprint(payload)


@dataclass(frozen=True)
class PickupBookingItem:
    identifier: str
    kilograms: int
    opens: int
    closes: int

    def describe(self):
        return {'identifier': self.identifier, 'kilograms': self.kilograms,
                'opens': self.opens, 'closes': self.closes}


@dataclass(frozen=True)
class PickupBookingOrder:
    booking_id: str
    request_id: str
    resolution: str
    items: tuple[PickupBookingItem, ...]

    @classmethod
    def read(cls, raw, fallback_resolution=CAPACITY):
        haul_roster_row = as_object(raw, 'booking')
        resolution = key(haul_roster_row.get('resolution', fallback_resolution), 'resolution')
        if resolution not in RESOLUTIONS:
            raise Problem('unknown_resolution', f'resolution must be one of {", ".join(RESOLUTIONS)}')
        items = tuple(_item(entry) for entry in many(haul_roster_row.get('items'), 'items', 64))
        if not items:
            raise Problem('empty_booking', 'at least one vehicle and loading window is required')
        identity = haul_roster_row.get('booking_id')
        booking_id = key(identity, 'booking_id', 240) if identity is not None else 'auto-' + idempotent(
            {'request_id': haul_roster_row.get('request_id'), 'resolution': resolution,
             'items': sorted((item.identifier, item.kilograms, item.opens, item.closes) for item in items)})[:24]
        return cls(booking_id, key(haul_roster_row.get('request_id'), 'request_id'), resolution, items)


def _item(raw):
    item = as_object(raw, 'booking item')
    return PickupBookingItem(key(item.get('identifier'), 'identifier'),
                             whole(item.get('kilograms'), 'kilograms', 1, 1_000_000),
                             whole(item.get('opens'), 'opens', high=9_007_199_254_740_991),
                             whole(item.get('closes'), 'closes', high=9_007_199_254_740_991))


def validate_window(item, entry):
    if item.closes <= item.opens:
        raise Problem('invalid_window', 'booking closes must be after opens')
    if item.opens < entry.load_from or item.closes > entry.load_until:
        raise Problem('window_outside_roster', f'{item.identifier} is only open within its published window')
