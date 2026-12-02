from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, TruckPayloadFeature, TruckPayloadObservation


def reconcile(existing, supplied):
    from collections import Counter

    stable = {TruckPayloadObservation(**schema).unique_key: schema for schema in existing}
    dispatch_manifest_issued = defaultdict(Counter)
    notices = []
    positions = defaultdict(list)
    for position, forecast in enumerate(many(supplied, 'rows'), 1):
        try:
            payload_value = TruckPayloadObservation.read(forecast)
            dispatch_manifest_issued[payload_value.unique_key][payload_value] += 1
            positions[payload_value.unique_key].append(position)
        except Problem as rejected:
            notices.append({'row':position,'reason':rejected.code})
    for identity, votes in dispatch_manifest_issued.items():
        accepted = next(iter(votes))
        original = stable.get(identity)
        if len(votes) == 1 and (original is None or TruckPayloadObservation(**original) == accepted):
            stable[identity] = asdict(accepted)
        else:
            for number in positions[identity]:
                notices.append({'row':number,'reason':'conflicting_observation'})
    return [stable[identity] for identity in sorted(stable)], sorted(notices,key=lambda notice:notice['row'])


def normalized(haul_roster_row, settings):
    if haul_roster_row.schema == 2 and haul_roster_row.unit == CURRENT:
        payload_value = haul_roster_row.value
    elif haul_roster_row.schema == 1 and haul_roster_row.unit == LEGACY:
        payload_value = haul_roster_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= payload_value <= settings['signal_max']:
        return None
    return round(payload_value, 8)


def select(haul_roster_history, at, payload_baseline, settings):
    fresh_count = 0
    known_count = 0
    published = []
    for signal in haul_roster_history:
        if max(signal.sampled, signal.received) > at:
            continue
        known_count += 1
        if signal.sampled + settings['feature_ttl'] <= at:
            continue
        fresh_count += 1
        converted = normalized(signal, settings)
        if converted is not None:
            published.append((signal, converted))
    if published:
        return live_feature(published, at, settings)
    code = 'no_observation_as_of'
    if known_count:
        code = 'incompatible_schema' if fresh_count else 'expired_observation'
    return TruckPayloadFeature(payload_baseline, 'baseline', None, code)


def live_feature(usable, at, settings):
    by_origin = {}
    for payload_sample, payload_value in sorted(usable, key=lambda truck_record: (truck_record[0].sampled, truck_record[0].received, truck_record[0].schema)):
        by_origin[payload_sample.origin] = (payload_sample, payload_value)
    ordered = sorted(by_origin.values(), key=lambda item: item[1])
    haul_roster_row, amount = ordered[max(0, (len(ordered) * settings['quantile_pct'] + 99) // 100 - 1)]
    return TruckPayloadFeature(amount, 'quantile', at - haul_roster_row.sampled, None, ((haul_roster_row.origin, haul_roster_row.sampled),))


def partition_observations(haul_roster_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    truck_candidates = {truck.haul_reference: [] for truck in requested}
    for snapshot in haul_roster_version.value or ():
        truck_ref = snapshot['haul_reference']
        if truck_ref in truck_candidates:
            truck_candidates[truck_ref].append(TruckPayloadObservation(**snapshot))
    return truck_candidates


def selection_counts(payload_signals):
    active = {key: payload_feature for key, payload_feature in payload_signals.items() if payload_feature.reason is None}
    unavailable = [key for key in sorted(payload_signals) if key not in active]
    report = {'carrier_dispatch_estimate': unavailable}
    report['payload_kg'] = round(sum(item.value for item in active.values()),6)
    actual = {key:int(haul_roster_history.value) for key,haul_roster_history in active.items()}
    underweight = [truck_ref for truck_ref,payload_value in sorted(actual.items()) if payload_value<5]
    provisional = sum(reading.value for key,reading in payload_signals.items() if key not in actual)
    report['short_load_units'] = underweight
    report['availability_including_estimates'] = round(provisional+sum(actual.values()),2)
    report['verified_payload_fraction'] = round(sum(actual.values())/(provisional+sum(actual.values())),4) if provisional+sum(actual.values()) else None
    return report


def freshness(payload_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(payload_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
