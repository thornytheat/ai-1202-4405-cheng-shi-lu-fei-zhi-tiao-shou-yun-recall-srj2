from dataclasses import asdict

from ..storage import fingerprint


CAPACITY = 'capacity'
REDISPATCH = 'redispatch'
RESOLUTIONS = (CAPACITY, REDISPATCH)

# Fields that define what a confirmed place means. Changing any of them
# invalidates old places; re-pricing the rated load does not.
ROSTER_FIELDS = ('source', 'pickup_zone', 'load_type', 'waste_codes', 'registered_carriers',
                 'load_from', 'load_until', 'max_branch_cm', 'vehicle_equipment', 'dispatch_partner')


def roster_signature(entry):
    snapshot = asdict(entry)
    return fingerprint({field: snapshot[field] for field in ROSTER_FIELDS})


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def peak(claims, window):
    """Largest kilograms claimed at any instant of ``window``.

    Each claim keeps its kilograms for its whole life, so overlapping places
    share the rated load while disjoint places may each use it in full.
    """
    events = []
    for opens, closes, kilograms in claims:
        if kilograms <= 0:
            continue
        start, stop = max(opens, window[0]), min(closes, window[1])
        if start >= stop:
            continue
        events.append((start, kilograms))
        events.append((stop, -kilograms))
    active = 0
    largest = 0
    for _, delta in sorted(events):
        active += delta
        largest = max(largest, active)
    return largest


def replay(rows, entries, covers, now, principal):
    """Replay confirmed places against the current roster.

    ``rows`` are the ordered confirmation records from the whole ledger. Every
    confirmed place competes for a vehicle's actual load, whichever dispatcher
    entered it; ``covers`` answers whether one entry is still open to
    ``(actor, entry)`` at ``now``. Only this principal's places are returned in
    the outcome, so a readback shows the caller's own confirmed kilograms and
    the remainder after all places already taken.
    """
    by_reference = {entry.haul_reference: entry for entry in entries}
    markers = {reference: roster_signature(entry) for reference, entry in by_reference.items()}
    claims = {}
    outcome = []
    for row in rows:
        owner = row['principal']
        lines = []
        pending = []
        redispatch = row['resolution'] == REDISPATCH
        for item in row['items']:
            identifier = item['identifier']
            window = item['opens'], item['closes']
            entry = by_reference.get(identifier)
            held = {'identifier': identifier, 'window': {'opens': window[0], 'closes': window[1]},
                    'requested_kg': item['kilograms'], 'retained_kg': 0, 'gap_kg': item['kilograms'],
                    'released_kg': 0, 'remaining_kg': None, 'capacity_kg': None, 'reason': None}
            if entry is None:
                held['reason'] = 'vehicle_missing'
            else:
                held['capacity_kg'] = entry.kilograms
                if markers[identifier] != item['roster_signature']:
                    held['reason'] = 'roster_changed'
                elif not covers(owner, entry):
                    held['reason'] = 'vehicle_suspended'
                else:
                    room = entry.kilograms - peak(claims.get(identifier, ()), window)
                    retained = min(item['kilograms'], max(0, room))
                    held['retained_kg'] = retained
                    if retained < item['kilograms']:
                        held['reason'] = ('capacity_shrunk' if entry.kilograms < item['capacity_kg']
                                          else 'slot_taken')
                    pending.append((identifier, window, retained))
            lines.append(held)
        excess = any(line['retained_kg'] < line['requested_kg']
                     for line in lines if line['reason'] in (None, 'capacity_shrunk', 'slot_taken'))
        if redispatch and excess:
            # Return the whole order, then let the dispatcher rearrange it
            # against what the shrunken load still offers. Lines that lost
            # their vehicle outright are already released on their own.
            for line in lines:
                if line['reason'] in (None, 'capacity_shrunk', 'slot_taken'):
                    line['reason'] = 'redispatch_required'
                    line['retained_kg'] = 0
            pending = []
        for line in lines:
            line['gap_kg'] = line['requested_kg'] - line['retained_kg']
            line['released_kg'] = line['gap_kg']
        for identifier, window, retained in pending:
            claims.setdefault(identifier, []).append((window[0], window[1], retained))
        if owner != principal:
            continue
        outcome.append({'booking_id': row['booking_id'], 'request_id': row['request_id'],
                        'subject': row['subject'], 'resolution': row['resolution'],
                        'recorded_at': row['recorded_at'],
                        'retained_kg': sum(line['retained_kg'] for line in lines),
                        'gap_kg': sum(line['gap_kg'] for line in lines),
                        'released_kg': sum(line['released_kg'] for line in lines),
                        'status': status_of(lines, redispatch), 'items': lines})
    # The vehicle remainder is read after every place has been counted, so a
    # place confirmed later in an overlapping window reduces earlier readbacks.
    for booking in outcome:
        for line in booking['items']:
            line['remaining_kg'] = remainder(by_reference, claims, line['identifier'], line['window'])
    return outcome


def remainder(by_reference, claims, identifier, window):
    entry = by_reference.get(identifier)
    if entry is None:
        return None
    return entry.kilograms - peak(claims.get(identifier, ()), (window['opens'], window['closes']))


def status_of(lines, redispatch):
    if not lines:
        return 'released'
    reasons = {line['reason'] for line in lines}
    if all(line['retained_kg'] == line['requested_kg'] for line in lines):
        return 'confirmed'
    if redispatch and 'redispatch_required' in reasons:
        return 'needs_redispatch'
    if any(line['retained_kg'] for line in lines):
        return 'partially_confirmed'
    if 'vehicle_missing' in reasons:
        return 'withdrawn'
    if 'vehicle_suspended' in reasons:
        return 'suspended'
    if 'roster_changed' in reasons:
        return 'invalidated'
    return 'released'
