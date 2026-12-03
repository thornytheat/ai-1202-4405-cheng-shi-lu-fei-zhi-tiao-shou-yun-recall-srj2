from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from branchhaul.desk import HaulDesk
from branchhaul.fixtures import load_scenario, load_settings, stage_initial
from branchhaul.storage import Problem


WINDOW = (1780000300, 1780000500)


class BookingCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'booking.sqlite3'
        self.data = load_scenario()
        self.now = self.data['query']['at']
        self.desk = self.new_desk()
        stage_initial(self.desk, self.data)
        self.receipt = self.desk.search(dict(self.data['query'] | {'request_id': 'booking-base', 'at': self.now}), 'reader')

    def new_desk(self):
        return HaulDesk(self.path, load_settings(), lambda: self.now)

    def order(self, items, **options):
        return dict(request_id=options.pop('request_id', 'booking-base'), items=items, **options)

    def item(self, identifier, kilograms, window=WINDOW):
        return {'identifier': identifier, 'kilograms': kilograms, 'opens': window[0], 'closes': window[1]}

    def confirm(self, items, **options):
        return self.desk.booking('reader', self.order(items, **options))

    def readback(self, booking_id):
        return self.desk.booking_readback('reader', booking_id, self.now)

    def publish_change(self, change, effective_at=None):
        head = self.desk.editions()['catalog']['head']['generation']
        staged = self.desk.manage('stage', {'draft': 'roster-update-%d' % (effective_at or self.now + 1),
                                            'expected_generation': head, 'changes': [change]})
        self.desk.manage('publish', {'draft': staged['draft'], 'effective_at': effective_at or self.now + 1})
        self.now = effective_at or self.now + 1

    def suspend(self, identifier):
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now,
                                          'rules': [{'kind': 'suspend', 'selector': 'identifier', 'subject': identifier,
                                                     'opens': self.now, 'closes': self.now+1000,
                                                     'reason': 'licence_paused'}]})


class TestConfirmation(BookingCase):
    def test_kilogram_confirmation_reports_occupied_and_remaining(self):
        answer = self.confirm([self.item('haul-north', 4), self.item('haul-central', 3)])
        self.assertEqual(answer['status'], 'confirmed')
        self.assertEqual(answer['retained_kg'], 7)
        self.assertEqual(answer['request_id'], 'booking-base')
        lines = {line['identifier']: line for line in answer['items']}
        self.assertEqual(lines['haul-north']['retained_kg'], 4)
        self.assertEqual(lines['haul-north']['remaining_kg'], 1)
        self.assertEqual(lines['haul-central']['remaining_kg'], 4)
        durable = self.new_desk().booking_readback('reader', answer['booking_id'], self.now)
        self.assertEqual(durable['retained_kg'], 7)

    def test_same_booking_retry_does_not_add_a_second_place(self):
        body = self.order([self.item('haul-north', 4)], booking_id='fixed-place')
        first = self.desk.booking('reader', body)
        again = self.desk.booking('reader', body)
        self.assertTrue(again['duplicate'])
        self.assertEqual(again['retained_kg'], first['retained_kg'])
        self.assertEqual(again['items'][0]['remaining_kg'], 1)
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM bookings').fetchone()[0], 1)
        with self.assertRaises(Problem) as conflict:
            self.desk.booking('reader', body | {'items': [self.item('haul-north', 9)]})
        self.assertEqual(conflict.exception.code, 'booking_conflict')

    def test_overlapping_windows_deduct_from_the_shared_load(self):
        self.confirm([self.item('haul-north', 3)])
        second = self.confirm([self.item('haul-north', 4)], request_id='booking-base',
                              booking_id='second-place')
        self.assertEqual(second['status'], 'partially_confirmed')
        line = second['items'][0]
        self.assertEqual(line['retained_kg'], 2)
        self.assertEqual(line['gap_kg'], 2)
        self.assertEqual(line['remaining_kg'], 0)
        with self.desk.ledger.transaction() as tx:
            first_id = tx.booking_ledger()[0]['booking_id']
        earlier = self.readback(first_id)
        self.assertEqual(earlier['items'][0]['remaining_kg'], 0)

    def test_disjoint_windows_do_not_share_a_single_load(self):
        self.confirm([self.item('haul-north', 5)])
        later = self.confirm([self.item('haul-north', 5, (1780000600, 1780000800))], booking_id='later-place')
        self.assertEqual(later['status'], 'confirmed')
        self.assertEqual(later['items'][0]['remaining_kg'], 0)

    def test_other_dispatchers_share_the_same_vehicle_load(self):
        self.confirm([self.item('haul-north', 4)])
        other_receipt = self.desk.search(dict(self.data['query'] | {'request_id': 'other-base'}), 'staff-roster-demo-holder')
        other = self.desk.booking('staff-roster-demo-holder',
                                  {'request_id': other_receipt['request_id'], 'booking_id': 'other-place',
                                   'items': [self.item('haul-north', 4)]})
        self.assertEqual(other['status'], 'partially_confirmed')
        self.assertEqual(other['retained_kg'], 1)
        self.assertEqual(other['items'][0]['remaining_kg'], 0)


class TestInvalidation(BookingCase):
    def test_roster_rule_change_releases_the_old_place(self):
        confirmed = self.confirm([self.item('haul-north', 4)])
        change = {'operation': 'upsert', 'sequence': 2, 'identifier': 'haul-north',
                  'title': '枝条收运矮斗车', 'detail': '调整载重登记', 'source': '登记点1',
                  'district': '北区', 'category': '枝条类别乙', 'partner': 'compatible-primer',
                  'tags': ['枝条收运', '园林养护'], 'audience': ['public'],
                  'opens': 1780000000, 'closes': 2051193600, 'capacity': 5,
                  'branch_cm': 12.0, 'fallback': 4, 'quality': 0.92, 'flags': []}
        self.publish_change(change)
        stale = self.readback(confirmed['booking_id'])
        self.assertEqual(stale['status'], 'invalidated')
        self.assertEqual(stale['retained_kg'], 0)
        self.assertEqual(stale['released_kg'], 4)
        self.assertEqual(stale['items'][0]['reason'], 'roster_changed')

    def test_suspension_only_reclaims_that_vehicle(self):
        confirmed = self.confirm([self.item('haul-north', 3), self.item('haul-central', 3)])
        self.suspend('haul-north')
        current = self.readback(confirmed['booking_id'])
        lines = {line['identifier']: line for line in current['items']}
        self.assertEqual(lines['haul-north']['retained_kg'], 0)
        self.assertEqual(lines['haul-north']['reason'], 'vehicle_suspended')
        self.assertEqual(lines['haul-central']['retained_kg'], 3)
        self.assertEqual(current['status'], 'partially_confirmed')
        self.assertEqual(current['retained_kg'], 3)
        self.assertEqual(current['released_kg'], 3)

    def test_withdrawn_vehicle_releases_its_place(self):
        confirmed = self.confirm([self.item('haul-north', 3), self.item('haul-central', 3)])
        self.publish_change({'operation':'withdraw','sequence':2,'identifier':'haul-north'})
        current = self.readback(confirmed['booking_id'])
        lines = {line['identifier']: line for line in current['items']}
        self.assertEqual(lines['haul-north']['reason'], 'vehicle_missing')
        self.assertEqual(lines['haul-north']['released_kg'], 3)
        self.assertEqual(lines['haul-central']['retained_kg'], 3)
        self.assertEqual(current['status'], 'partially_confirmed')


class TestShrunkenLoad(BookingCase):
    def shrink(self, identifier, capacity, change=None):
        base = {'operation': 'upsert', 'sequence': 2, 'identifier': identifier,
                'title': '枝条收运矮斗车', 'detail': '额定载重调整', 'source': '登记点1',
                'district': '北区', 'category': '枝条类别甲', 'partner': 'compatible-primer',
                'tags': ['枝条收运', '园林养护'], 'audience': ['public'],
                'opens': 1780000000, 'closes': 2051193600, 'capacity': capacity,
                'branch_cm': 12.0, 'fallback': 4, 'quality': 0.92, 'flags': []}
        self.publish_change(change or base)

    def test_capacity_resolution_keeps_what_still_fits(self):
        confirmed = self.confirm([self.item('haul-north', 4), self.item('haul-central', 3)])
        self.shrink('haul-north', 2)
        current = self.readback(confirmed['booking_id'])
        lines = {line['identifier']: line for line in current['items']}
        self.assertEqual(current['status'], 'partially_confirmed')
        self.assertEqual(lines['haul-north']['retained_kg'], 2)
        self.assertEqual(lines['haul-north']['gap_kg'], 2)
        self.assertEqual(lines['haul-north']['released_kg'], 2)
        self.assertEqual(lines['haul-north']['capacity_kg'], 2)
        self.assertEqual(lines['haul-central']['retained_kg'], 3)
        self.assertEqual(current['retained_kg'], 5)
        self.assertEqual(current['gap_kg'], 2)

    def test_redispatch_resolution_returns_the_whole_order(self):
        confirmed = self.confirm([self.item('haul-north', 4), self.item('haul-central', 3)], resolution='redispatch')
        self.shrink('haul-north', 2)
        current = self.readback(confirmed['booking_id'])
        self.assertEqual(current['status'], 'needs_redispatch')
        self.assertEqual(current['retained_kg'], 0)
        self.assertEqual(current['gap_kg'], 7)
        self.assertEqual(current['released_kg'], 7)
        self.assertEqual([line['reason'] for line in current['items']],
                         ['redispatch_required', 'redispatch_required'])

    def test_redispatch_readback_lists_kept_gap_and_released(self):
        confirmed = self.confirm([self.item('haul-north', 4)], resolution='redispatch')
        self.shrink('haul-north', 1, {'operation': 'upsert', 'sequence': 2, 'identifier': 'haul-north',
                                      'title': '枝条收运矮斗车', 'detail': '额定载重调整', 'source': '登记点1',
                                      'district': '北区', 'category': '枝条类别甲', 'partner': 'compatible-primer',
                                      'tags': ['枝条收运', '园林养护'], 'audience': ['public'],
                                      'opens': 1780000000, 'closes': 2051193600, 'capacity': 1,
                                      'branch_cm': 12.0, 'fallback': 4, 'quality': 0.92, 'flags': []})
        current = self.readback(confirmed['booking_id'])
        line = current['items'][0]
        for key in ('requested_kg', 'retained_kg', 'gap_kg', 'released_kg', 'remaining_kg', 'capacity_kg'):
            self.assertIn(key, line)
        self.assertEqual(line['requested_kg'], 4)
        self.assertEqual(line['retained_kg'] + line['gap_kg'], line['requested_kg'])
        self.assertEqual(current['released_kg'], 4)


if __name__ == '__main__':
    unittest.main()
