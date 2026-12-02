from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import CollectionAssignmentDecision, CollectionAssignmentLine


def ordered(truck_candidates, penalty):
    return sorted(truck_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.haul_reference))


def allocate(truck_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for truck_candidate in truck_candidates:
        allocated = min(remaining, truck_candidate.entry.kilograms)
        if allocated > 0:
            accepted.append(CollectionAssignmentLine(truck_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(depot_records, limit, quantity, why):
    return tuple(CollectionAssignmentLine(item, quantity, why) for item in depot_records[:limit])


def diversify(depot_records, limit, per_group, attribute, penalty):
    remaining = list(depot_records)
    used = Counter()
    dispatch_manifest_issued = []
    while remaining and len(dispatch_manifest_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.haul_reference))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        dispatch_manifest_issued.append(choice)
    return dispatch_manifest_issued, dict(used)


def plan(truck_candidates, view, settings):
    if not truck_candidates:
        return CollectionAssignmentDecision(reasons={'no_candidates': 1})
    return decide(truck_candidates, view, settings)


allocation_reason = 'vehicle_payload_reserved'


def supply(truck_candidate):
    return min(truck_candidate.entry.kilograms, int(truck_candidate.feature.value))


def order_cost(truck_candidate):
    return 10 * (truck_candidate.entry.load_until - truck_candidate.entry.load_from) + int((1 - truck_candidate.entry.driver_reliability) * 100)


def decide(truck_candidates, view, settings):
    permitted = [item for item in truck_candidates if supply(item)]
    conversion_target = view.demand.amount
    bundle, shortage = grouped_cover(permitted, conversion_target, view.limit)
    return CollectionAssignmentDecision(bundle, 'load_covered' if bundle and not shortage else 'load_unfilled',
                    details={'scheduled_kg': conversion_target - shortage, 'unassigned_kg': shortage})

def grouped_cover(truck_candidates, conversion_target, limit):
    # Keep the strongest offer per origin and reachable total. Above target only the excess matters.
    groups = {}
    for item in truck_candidates:
        groups.setdefault(item.entry.source, []).append(item)
    reachable = {(0, 0): (0, (), ())}
    for _, truck_entries in sorted(groups.items()):
        next_states = dict(reachable)
        for (size, fulfilled), (cost, ids, bundle) in reachable.items():
            if size == limit or fulfilled == conversion_target:
                continue
            for truck_candidate in truck_entries:
                quantity = min(conversion_target - fulfilled, supply(truck_candidate))
                if quantity <= 0:
                    continue
                next_key = (size + 1, fulfilled + quantity)
                load_result = (cost + order_cost(truck_candidate), tuple(sorted((*ids, truck_candidate.haul_reference))),
                          (*bundle, (truck_candidate, quantity)))
                if next_key not in next_states or load_result[:2] < next_states[next_key][:2]:
                    next_states[next_key] = load_result
            reachable = next_states
    dispatch_manifest_issued = min(reachable, key=lambda slot: (-slot[1], slot[0], *reachable[slot][:2]))
    return tuple(CollectionAssignmentLine(truck_candidate, quantity, allocation_reason)
                 for truck_candidate, quantity in reachable[dispatch_manifest_issued][2]), conversion_target - dispatch_manifest_issued[1]


def explain(plan, truck_candidates, view):
    compartments = {line.candidate.haul_reference:line.candidate.entry.kilograms-line.quantity for line in plan.lines}
    onboard = [line.candidate.haul_reference for line in plan.lines if 'chipper_onboard' in line.candidate.entry.vehicle_equipment]
    return {'unused_payload_by_vehicle':compartments,'chipping_service_vehicles':onboard,
            'accepted_vehicle_count':len(plan.lines),'branch_limit_cm':view.demand.max_branch_cm}
