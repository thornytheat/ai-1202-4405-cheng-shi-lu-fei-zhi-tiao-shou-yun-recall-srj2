from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import LoadAcceptanceGate, LoadAcceptanceReview
from .eligibility import prefilter


def compiled_gates(haul_roster_rows):
    warnings = []
    parsed = []
    for position, haul_roster_row in enumerate(many(haul_roster_rows, 'rules'), 1):
        try:
            gate = LoadAcceptanceGate.read(haul_roster_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    from dataclasses import replace

    rules = {}
    for item in parsed:
        signature = item.kind,item.selector,item.subject,item.reason
        rules.setdefault(signature, []).append(item)
    load_result = []
    for _, similar in sorted(rules.items()):
        last = None
        for route_detail in sorted(similar, key=lambda truck_record:(truck_record.load_from, -truck_record.load_until)):
            if last is None or last.load_until < route_detail.load_from:
                load_result.append(route_detail)
            elif route_detail.load_until > last.load_until:
                load_result[-1] = replace(last,load_until=route_detail.load_until)
            last = load_result[-1]
    return load_result,warnings



class LoadAcceptanceRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, haul_roster_transaction, dispatch_manifest_form):
        rules = dispatch_manifest_form.get('rules')
        parsed, dispatch_manifest_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if dispatch_manifest_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {dispatch_manifest_rejects}')
        haul_roster_edition = haul_roster_transaction.append('restrictions', dispatch_manifest_form.get('expected_generation'), dispatch_manifest_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': haul_roster_edition.marker, 'rules': len(parsed), 'rejected': dispatch_manifest_rejects}

    def apply(self, haul_roster_transaction, truck_entries, collection_terms, collection_demand, at):
        haul_roster_edition = haul_roster_transaction.edition('restrictions', at=at)
        gates = tuple(LoadAcceptanceGate(**rule) for rule in haul_roster_edition.value or ())
        dispatch_manifest_issued, dispatch_manifest_rejects = prefilter(truck_entries, gates, collection_terms, collection_demand, at, self.settings)
        return LoadAcceptanceReview(dispatch_manifest_issued, dispatch_manifest_rejects, haul_roster_edition.marker)

    def covers(self, haul_roster_transaction, loader_principal, truck_entries, at):
        from .eligibility import active_policy, blocked

        stored = haul_roster_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(LoadAcceptanceGate(**haul_roster_row) for haul_roster_row in stored.value or ()), at, loader_principal)
        return {truck.haul_reference for truck in truck_entries if truck.load_from <= at < truck.load_until and
                grants.intersection(truck.registered_carriers) and not blocked(truck, suspended)}
