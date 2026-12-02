import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, occurrences, outcome_view, verified
from .contracts import DispatchNoteAction


class DispatchNoteReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, collection):
        # An omitted time stays absent from the retry signature.
        return fingerprint(collection)

    def cached(self, haul_roster_transaction, loader, request_id, digest, editions):
        haul_roster_previous = haul_roster_transaction.receipt(loader, request_id)
        if haul_roster_previous is None:
            return None
        token, load_result = haul_roster_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(load_result, editions)

    def retrieve(self, haul_roster_transaction, loader, request_id, editions):
        stored = haul_roster_transaction.receipt(loader, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, haul_roster_transaction, loader, collection, digest, collection_terms, truck_hits, collection_review, dispatch_manifest, binding):
        load_result = assemble(collection, collection_terms, truck_hits, collection_review, dispatch_manifest, binding, outcome_view)
        haul_roster_transaction.save_receipt(loader, collection['request_id'], digest, load_result)
        return json.loads(encoded(load_result))

    def recheck(self, haul_roster_transaction, load_result, loader, now, haul_roster, collection_constraints):
        saved = {line['identifier'] for line in load_result['haul_slots']}
        if not saved:
            return load_result
        generation = load_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = haul_roster.at(haul_roster_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = haul_roster.at(haul_roster_transaction, load_result['as_of'])[1]
        targets = tuple(truck for truck in current_entries if truck.haul_reference in saved)
        conversion_permitted = collection_constraints.covers(haul_roster_transaction, loader, targets, now)
        if saved != conversion_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return load_result

    def history(self, haul_roster_transaction, loader, subject, at):
        return occurrences(haul_roster_transaction, loader, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def feedback(self, haul_roster_transaction, loader, raw, time, editions, recheck):
        action = DispatchNoteAction.read(raw)
        if self.settings['shared_history'] and loader not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        haul_roster_previous = haul_roster_transaction.action(loader, action.action_id)
        if haul_roster_previous is not None:
            if json.loads(haul_roster_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': haul_roster_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(haul_roster_transaction, loader, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        conversion_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        haul_roster_transaction.save_action(loader, action.action_id, action.request_id, conversion_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
