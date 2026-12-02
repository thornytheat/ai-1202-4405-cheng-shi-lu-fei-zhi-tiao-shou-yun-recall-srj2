from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import HaulerRotasChange, HaulerRotasEntry


def change_feed(haul_roster_rows):
    accepted = defaultdict(list)
    dispatch_manifest_rejects = []
    for line, raw in enumerate(many(haul_roster_rows, 'changes'), 1):
        try:
            haul_roster_row = as_object(raw, 'change')
            truck_reference = key(haul_roster_row.get('identifier'), 'identifier')
            operation = haul_roster_row.get('operation')
            sequence = whole(haul_roster_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            truck = HaulerRotasEntry.read(haul_roster_row) if operation == 'upsert' else None
            accepted[truck_reference].append(HaulerRotasChange(line, truck_reference, sequence, truck))
        except Problem as error:
            dispatch_manifest_rejects.append({'row': line, 'reason': error.code})
    return accepted, dispatch_manifest_rejects


def consolidate(haul_roster_rows, haul_roster_previous):
    from itertools import groupby

    truck_candidates, faults = change_feed(haul_roster_rows)
    revised = haul_roster_previous.copy()
    committed = []
    changes = sorted((change for feed in truck_candidates.values() for change in feed),
                     key=lambda change: (change.haul_reference, -change.sequence, change.row))
    for truck_reference, batch in groupby(changes, key=lambda item: item.haul_reference):
        revisions = groupby(batch, key=lambda item: item.sequence)
        serial, newest = next(revisions)
        truck_records = list(newest)
        wanted = truck_records[0].entry
        if len({truck_record.entry for truck_record in truck_records}) > 1:
            faults += [{'row': truck_record.row, 'reason': 'conflicting_change'} for truck_record in truck_records]
            continue
        state = revised.get(truck_reference)
        content = asdict(wanted) if wanted else None
        if state is not None and serial <= state['sequence']:
            known = HaulerRotasEntry.from_snapshot(state['entry']) if state['entry'] else None
            if (serial, wanted) != (state['sequence'], known):
                faults.append({'row': truck_records[0].row, 'reason': 'stale_row_sequence'})
        else:
            committed.append(truck_reference)
            revised[truck_reference] = dict(sequence=serial, entry=content)
    return revised, sorted(faults, key=lambda item: item['row']), committed


def restore_heads(prior, latest):
    return dict((truck_ref, {
        'sequence': max(*(snapshot[truck_ref]['sequence'] for snapshot in (prior,latest) if truck_ref in snapshot), 0),
        'entry': prior.get(truck_ref, {}).get('entry'),
    }) for truck_ref in set(prior) | set(latest))


def visible_entries(haul_roster_version):
    source = haul_roster_version.value or {}
    return tuple(HaulerRotasEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
