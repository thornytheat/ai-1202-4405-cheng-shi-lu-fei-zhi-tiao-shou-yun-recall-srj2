from ..storage import Problem, fingerprint
from .contracts import PickupBookingOrder, validate_window
from .ledger import replay, roster_signature


class PickupBookingDesk:
    def __init__(self, settings):
        self.settings = settings

    def confirm(self, haul_roster_transaction, loader, raw, answer, now, entries, covers):
        order = PickupBookingOrder.read(raw)
        signature = fingerprint({'request_id': order.request_id, 'resolution': order.resolution,
                                 'items': [item.describe() for item in order.items]})
        haul_roster_previous = haul_roster_transaction.booking(loader, order.booking_id)
        if haul_roster_previous is not None:
            if haul_roster_previous['signature'] != signature:
                raise Problem('booking_conflict', 'same booking_id with different parameters', 409)
            return self.readback(haul_roster_transaction, loader, order.booking_id, now, entries, covers, duplicate=True)
        if answer['request_id'] != order.request_id:
            raise Problem('booking_requires_receipt', 'confirm only against the receipt being quoted', 409)
        by_reference = {entry.haul_reference: entry for entry in entries}
        offered = {line['identifier'] for line in answer['haul_slots']}
        for item in order.items:
            entry = by_reference.get(item.identifier)
            if entry is None or item.identifier not in offered:
                raise Problem('item_not_presented', f'{item.identifier} is not part of this receipt')
            validate_window(item, entry)
            if not covers(loader, entry):
                raise Problem('vehicle_not_bookable', f'{item.identifier} is not currently open to the dispatcher')
        rows = [{'identifier': item.identifier, 'opens': item.opens, 'closes': item.closes,
                 'kilograms': item.kilograms, 'capacity_kg': by_reference[item.identifier].kilograms,
                 'roster_signature': roster_signature(by_reference[item.identifier])} for item in order.items]
        haul_roster_transaction.save_booking(loader, order.booking_id, order.request_id, answer['subject'], order.resolution,
                                             now, signature, rows)
        return self.readback(haul_roster_transaction, loader, order.booking_id, now, entries, covers, duplicate=False)

    def readback(self, haul_roster_transaction, loader, booking_id, now, entries, covers, duplicate=False):
        stored = haul_roster_transaction.booking(loader, booking_id)
        if stored is None:
            raise Problem('booking_missing', 'no such booking for the current dispatcher', 404)
        outcome = replay(haul_roster_transaction.booking_ledger(), entries, covers, now, loader)
        current = next(entry for entry in outcome if entry['booking_id'] == booking_id)
        receipt = haul_roster_transaction.receipt(loader, stored['request_id'])
        return current | {'duplicate': duplicate, 'quoted_request': stored['request_id'],
                          'quoted_binding': receipt[1]['binding'] if receipt is not None else None}
