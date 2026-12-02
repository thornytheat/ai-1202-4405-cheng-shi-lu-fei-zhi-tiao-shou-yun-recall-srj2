from dataclasses import replace
import unittest

from branchhaul.fixtures import load_scenario, load_settings
from branchhaul.hauler_rotas.contracts import HaulerRotasEntry
from branchhaul.load_acceptance.contracts import LoadAcceptanceDemand
from branchhaul.waste_intake.contracts import WasteIntakeInquiry
from branchhaul.waste_intake.service import token_values
from branchhaul.truck_payload.contracts import TruckPayloadFeature
from branchhaul.haul_sources.contracts import HaulSourcesMatch
from branchhaul.collection_assignment.contracts import CollectionAssignmentCandidate, CollectionAssignmentDecisionInput
from branchhaul.collection_assignment.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(CollectionAssignmentCandidate(HaulerRotasEntry.read(row), HaulSourcesMatch(row['identifier'],(),0.17,0.85),
                                          TruckPayloadFeature(value,'live',0,None))
                                for row, value in zip(rows, (6, 8, 5)))
        first = scenario['query']
        terms = token_values('枝条收运')
        self.view = CollectionAssignmentDecisionInput(WasteIntakeInquiry('枝条收运', terms, (), (), (), (), {}), LoadAcceptanceDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'load_covered')
        self.assertTrue(result.lines)
        supplied = {item.haul_reference:item.entry.kilograms for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.haul_reference] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        view = replace(self.view,limit=1)
        proposal = self.decide(view=view)
        self.assertEqual(proposal.status,'load_unfilled')
        self.assertEqual(proposal.details['scheduled_kg']+proposal.details['unassigned_kg'],view.demand.amount)

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.haul_reference:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
