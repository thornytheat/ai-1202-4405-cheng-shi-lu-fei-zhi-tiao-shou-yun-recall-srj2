from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from branchhaul.desk import HaulDesk
from branchhaul.fixtures import follow_changes, load_scenario, load_settings, stage_initial
from branchhaul.server import ROOT_ROUTE, Service
from branchhaul.storage import Problem


@contextmanager
def running(desk):
    with Service(('127.0.0.1', 0), desk, 'terminal-operator', {'staff':'staff-roster-demo'}) as service:
        thread = Thread(target=service.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(service.server_port)
        finally:
            service.shutdown()
            thread.join(timeout=2)


def ask(site, route, body=None, token=None):
    headers = {'Content-Type':'application/json'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(site+route, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=5) as result:
            return result.status, json.load(result)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


class TestBusinessEntry(unittest.TestCase):
    def setUp(self):
        self.sample = load_scenario()
        self.modified = load_scenario(True)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = self.sample['query']['at']
        self.desk = HaulDesk(Path(temp.name)/'live.sqlite3', load_settings(), lambda: self.now)
        self.assertTrue(stage_initial(self.desk, self.sample))

    def test_http_normal_and_dirty_version_lifecycle(self):
        with running(self.desk) as site:
            self.assertEqual(ask(site,'/healthz')[1]['status'],'ok')
            self.assertIn(f'POST {ROOT_ROUTE}',ask(site,'/routes')[1]['routes'])
            status, ordinary = ask(site, ROOT_ROUTE, self.sample['query'])
            self.assertEqual(status,200)
            self.assertEqual(ordinary['outcome'],'load_covered')
            self.assertGreater(len(ordinary['haul_slots']),0)
            self.assertEqual(ask(site,'/api/admin/editions')[0],401)
            self.assertEqual(ask(site,'/api/admin/editions',token='terminal-operator')[0],200)
            report = follow_changes(self.desk, self.modified)
            self.assertGreaterEqual(sum(len(report[role]['rejected']) for role in ('feed','observations','lexicon')), 7)
            self.now = self.modified['query']['at']
            modified_status, modified = ask(site, ROOT_ROUTE, self.modified['query'])
            self.assertEqual(modified_status,200)
            self.assertEqual(modified['binding']['query_editions']['catalog']['generation'],2)
            self.assertNotEqual(ordinary['binding']['retrieval_key'], modified['binding']['retrieval_key'])
            self.assertEqual(ask(site, ROOT_ROUTE+'/receipt?request_id=first-look')[0],409)
            self.assertEqual(ask(site, ROOT_ROUTE+'/receipt?request_id=after-feed')[1],modified)

    def test_cli_walkthrough_runs_the_same_path(self):
        command = [sys.executable,'-m','branchhaul','demo','--dirty']
        env = os.environ | {'PYTHONPATH': str(Path(__file__).resolve().parents[1]/'src')}
        proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(proc.returncode,0,proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['initial']['outcome'],'load_covered')
        self.assertEqual(data['current']['binding']['query_editions']['observations']['generation'], 2)

    def test_simultaneous_retries_return_a_single_receipt(self):
        with running(self.desk) as site, ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda work: ask(site, ROOT_ROUTE,self.sample['query']), range(3)))
        self.assertEqual(replies[0],replies[-1])
        self.assertTrue(all(status == 200 for status, _ in replies))
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM receipts').fetchone()[0],1)

    def test_booking_round_trip_over_http(self):
        with running(self.desk) as site:
            status, ordinary = ask(site, ROOT_ROUTE, self.sample['query'])
            self.assertEqual(status, 200)
            window = {'opens': self.now, 'closes': self.now + 200}
            body = {'request_id': ordinary['request_id'], 'booking_id': 'http-place','resolution': 'capacity',
                    'items': [{'identifier': ordinary['haul_slots'][0]['identifier'],
                               'kilograms': 2, **window}]}
            status, confirmed = ask(site, ROOT_ROUTE + '/booking', body)
            self.assertEqual(status, 200)
            self.assertEqual(confirmed['status'], 'confirmed')
            self.assertEqual(confirmed['retained_kg'], 2)
            self.assertEqual(confirmed['items'][0]['remaining_kg'], ordinary['haul_slots'][0]['capacity'] - 2)
            status, again = ask(site, ROOT_ROUTE + '/booking', body)
            self.assertEqual(status, 200)
            self.assertTrue(again['duplicate'])
            status, readback = ask(site, ROOT_ROUTE + '/booking?booking_id=http-place')
            self.assertEqual(status, 200)
            self.assertEqual(readback['retained_kg'], 2)
            self.assertEqual(ask(site, ROOT_ROUTE + '/booking')[0], 400)
            with self.assertRaises(Problem) as foreign:
                self.desk.booking_readback('other-reader', 'http-place')
            self.assertEqual(foreign.exception.code, 'booking_missing')

    def test_booking_cli_confirm_and_readback(self):
        root = Path(__file__).resolve().parents[1]
        env = os.environ | {'PYTHONPATH': str(root/'src')}
        db = str(self.desk.ledger.path)
        with TemporaryDirectory() as folder:
            query = Path(folder)/'query.json'
            query.write_text(json.dumps(self.sample['query']))
            receipt = json.loads(subprocess.run([sys.executable,'-m','branchhaul','--db',db,'haul','--input',str(query)],
                                               capture_output=True, text=True, env=env, check=True).stdout)
            body = Path(folder)/'booking.json'
            body.write_text(json.dumps({'request_id': receipt['request_id'], 'booking_id': 'cli-place',
                                        'items': [{'identifier': receipt['haul_slots'][0]['identifier'],
                                                   'kilograms': 2, 'opens': self.now, 'closes': self.now + 200}]}))
            confirmed = json.loads(subprocess.run([sys.executable,'-m','branchhaul','--db',db,'booking','--input',str(body)],
                                                  capture_output=True, text=True, env=env, check=True).stdout)
            self.assertEqual(confirmed['retained_kg'], 2)
        readback = json.loads(subprocess.run([sys.executable,'-m','branchhaul','--db',db,'booking','cli-place',
                                              '--at',str(self.now)], capture_output=True, text=True, env=env, check=True).stdout)
        self.assertEqual(readback['status'], 'confirmed')

    def test_simultaneous_booking_retries_add_a_single_place(self):
        with running(self.desk) as site:
            status, ordinary = ask(site, ROOT_ROUTE, self.sample['query'])
            self.assertEqual(status, 200)
            body = {'request_id': ordinary['request_id'],
                    'items': [{'identifier': ordinary['haul_slots'][0]['identifier'], 'kilograms': 3,
                               'opens': self.now, 'closes': self.now + 200}]}
            with ThreadPoolExecutor(max_workers=3) as pool:
                replies = list(pool.map(lambda work: ask(site, ROOT_ROUTE + '/booking', body), range(3)))
        self.assertTrue(all(status == 200 for status, _ in replies))
        self.assertEqual([reply['booking_id'] for _, reply in replies], [replies[0][1]['booking_id']] * 3)
        self.assertEqual([reply['retained_kg'] for _, reply in replies], [3] * 3)
        self.assertEqual(sum(reply['duplicate'] for _, reply in replies), 2)
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM bookings').fetchone()[0], 1)
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM booking_items').fetchone()[0], 1)

    def test_rollback_must_not_resurrect_suspended_result(self):
        # TRAP-35
        follow_changes(self.desk, self.modified)
        self.now = self.modified['query']['at'] + 1
        self.desk.manage('restore', {'target_generation':1,'expected_generation':2,'effective_at': self.now})
        suspend = [{'kind':'suspend','selector':'category','subject':item['category'],
                    'opens':self.now,'closes':self.now+100,'reason':'site_suspended'}
                   for item in self.sample['catalog']['changes']]
        self.desk.manage('restrictions', {'expected_generation':2,'effective_at':self.now,'rules':suspend})
        result = self.desk.search(self.modified['query'] | {'request_id':'after-restore','at':self.now},'reader')
        self.assertEqual(result['binding']['query_editions']['catalog']['generation'],3)
        self.assertEqual(result['retrieval']['fallback'],'all_candidates_filtered')
        self.assertEqual(result['haul_slots'],[])
