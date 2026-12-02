from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import DispatchNoteBinding


OUTPUT = 'haul_slots'


def assemble(collection, collection_terms, truck_hits, collection_review, dispatch_manifest, binding, lookup):
    dispatch_manifest_payload = dispatch_manifest.describe()
    dispatch_manifest_issued, visible, state = dispatch_manifest_payload.pop('items'),collection_review.accepted,dispatch_manifest_payload.pop('status')
    constraints = {'eligible_count':len(visible),'rejected':collection_review.reasons,'binding':binding.describe()}
    readback = {'context_terms':list(dict.fromkeys([*collection_terms.terms,*collection_terms.context_terms])),
                'referenced_receipt':collection.get('from_request') if collection_terms.continuation else None}
    outputs = {'haul_slots':dispatch_manifest_issued,'outcome':state,'details':dispatch_manifest_payload,'selection':lookup(dispatch_manifest_issued,collection,dispatch_manifest_payload)}
    return {**outputs,**constraints,**readback,
            'request_id':collection['request_id'],'subject':collection['subject'],'as_of':collection['at'],
            'query':{'normalized':collection_terms.text,'anchors':collection_terms.anchors,'replacements':collection_terms.replacements},
            'retrieval':{'channels':truck_hits.channels,'diagnostics':truck_hits.diagnostics,'fallback':truck_hits.reason}}


def verified(load_result, versions):
    dispatch_manifest_form = load_result['binding']
    holder = DispatchNoteBinding(dispatch_manifest_form['query_editions'], dispatch_manifest_form['live_editions'], dispatch_manifest_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return load_result


def event_target(load_result, item, kind):
    if kind == 'zero_results':
        if item or load_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in load_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return load_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(haul_roster_transaction, loader, subject, at, window, kinds, global_events):
    bounds = max(0,at-window),at
    collection_terms = 'SELECT * FROM actions WHERE happened>? AND happened<=? ORDER BY happened DESC,action_id'
    matched = []
    for action in haul_roster_transaction.sql.execute(collection_terms,bounds):
        scope = global_events or (action['principal']==loader and json.loads(action['extra'])['subject']==subject)
        if scope and action['kind'] in kinds:
            matched.append({truck_name:action[truck_name] for truck_name in ('kind','item_id','happened')})
            if len(matched)==4000:
                break
    return tuple(matched)


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    dispatch_manifest_chosen = Counter()
    allocated = 0
    for item in picks:
        dispatch_manifest_chosen[item['source']] += 1
        allocated += item['quantity']
    return dispatch_manifest_chosen, allocated


def outcome_view(picks, collection, haul_roster_data):
    sources, carried = pick_totals(picks)
    return {'carried_kg': carried, 'remaining_kg': max(0, collection['amount'] - carried),
            'named_haulers': sorted(sources)}
