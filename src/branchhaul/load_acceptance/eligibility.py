from collections import Counter, defaultdict

from ..waste_intake.contracts import fold


def active_policy(gates, at, loader):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.load_from <= at < gate.load_until:
            continue
        if gate.kind == 'allow':
            loader_principal, role = gate.subject.split(':', 1)
            if loader_principal == loader:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(truck, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for truck_name in ('identifier', 'source', 'district', 'category'):
        truck_hits = policies.get((truck_name, getattr(truck, {'identifier': 'haul_reference', 'district': 'pickup_zone', 'category': 'load_type'}.get(truck_name, truck_name))))
        if truck_hits:
            return sorted(truck_hits)[0]
    return None


def prefilter(truck_entries, gates, collection_terms, collection_demand, at, settings):
    public, collection_constraints = active_policy(gates, at, collection_demand.actor)
    passed = []
    reasons = Counter()
    for truck in truck_entries:
        if not public.intersection(truck.registered_carriers):
            continue
        reason = blocked(truck, collection_constraints) or structural_reason(truck, collection_demand, collection_terms, at)
        reason = reason or domain_reason(truck, collection_demand, settings)
        if reason:
            reasons[reason] += 1
        else:
            passed.append(truck)
    return tuple(passed), dict(sorted(reasons.items()))


def structural_reason(truck, collection_demand, collection_terms, at):
    if not truck.load_from <= at < truck.load_until:
        return 'window_closed'
    if collection_demand.pickup_zone and truck.pickup_zone != collection_demand.pickup_zone:
        return 'district_mismatch'
    if collection_demand.load_type and truck.load_type != collection_demand.load_type:
        return 'category_mismatch'
    if truck.kilograms <= 0:
        return 'no_capacity'
    source = fold(' '.join((truck.haul_reference, truck.rota_caption, truck.loading_notes, *truck.waste_codes)))
    if collection_terms.anchors and not all(anchor in source for anchor in collection_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in collection_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(truck, collection_demand, settings):
    tokens = set(truck.vehicle_equipment)
    if 'mixed_waste_only' in tokens or 'washdown_required' in tokens:
        return 'green_waste_route_ineligible'
    if collection_demand.max_branch_cm and collection_demand.max_branch_cm > truck.max_branch_cm * (1.25 if 'chipper_onboard' in tokens else 1):
        return 'branch_too_wide'
    return None
