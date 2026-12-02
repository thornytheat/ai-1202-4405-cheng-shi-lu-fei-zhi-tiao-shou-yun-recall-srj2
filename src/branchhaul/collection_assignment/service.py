from math import isfinite

from ..storage import Problem
from .contracts import CollectionAssignmentCandidate, CollectionAssignmentDecisionInput
from .selection import explain, plan


class CollectionAssignmentDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, truck_entries, truck_hits, payload_signals, inquiry, collection_demand, collection, at, route_events, control=None):
        by_identifier = {truck.haul_reference: truck for truck in truck_entries}
        truck_candidates = []
        for match in truck_hits:
            item = by_identifier.get(match.haul_reference)
            payload_feature = payload_signals.get(match.haul_reference)
            if item is None or payload_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            truck_candidates.append(CollectionAssignmentCandidate(item, match, payload_feature))
        environment = CollectionAssignmentDecisionInput(inquiry, collection_demand, at, collection['limit'], collection['subject'],
                                    collection['request_id'], tuple(route_events), control or {})
        dispatch_manifest_selection = plan(tuple(truck_candidates), environment, self.settings)
        self.validate(dispatch_manifest_selection, by_identifier, environment)
        dispatch_manifest_selection.details['allocation_notes'] = explain(dispatch_manifest_selection, truck_candidates, environment)
        return dispatch_manifest_selection

    def validate(self, plan_result, indexed, collection):
        lines = plan_result.lines
        truck_refs = tuple(item.candidate.haul_reference for item in lines)
        if len(set(truck_refs)) != len(lines) or len(lines) > collection.limit:
            raise Problem('invalid_selection_count','candidate count outside limit',409)
        quantity = {item.candidate.haul_reference:item.quantity for item in lines}
        if any(not 1 <= amount <= indexed[truck_ref].kilograms for truck_ref,amount in quantity.items()) or any(
                not isfinite(pick.candidate.feature.value) for pick in lines):
            raise Problem('invalid_selection_quantity','out-of-range forecast or quantity',409)
        if self.settings.get('collective_amount') and sum(quantity.values()) > collection.demand.amount:
            raise Problem('invalid_selection_quantity','requested total exceeded',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.haul_reference for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            truck_ref = span['identifier']
            truck = indexed.get(truck_ref)
            if truck is None or truck.loading_notes[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(truck_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
