"""Exercise the crawler entry point and the default collection coverage contract."""

import concurrent.futures
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from app import analytics, crawl, quality

ROOT = Path(__file__).resolve().parents[1]
DAY = '2026-11-01'
INTENDED_DAYS = [f'2026-11-{day:02}' for day in range(1, 15)]


def response(page, day=DAY, total=9):
    positions = range(1 + (page - 1) * 8, min(total, page * 8) + 1)
    return {
        'store_id': 'S1', 'keyword': 'protein bar', 'day': day, 'page': page,
        'total': total, 'has_next': total > page * 8,
        'results': [
            dict(position=position, product_id=f'P{position}', title=f'Bar {position}',
                 brand='Peakfuel', price=10, mrp=10, in_stock=True, sponsored=False)
            for position in positions
        ],
    }


class CollectionAcceptanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.db_path = self.folder / crawl.DB

    def cli(self, module, *args):
        return dict(
            args=[sys.executable, '-m', module, *args],
            cwd=self.folder,
            env={**os.environ, 'PYTHONPATH': str(ROOT)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def initialize(self):
        with patch.object(crawl, 'DB', str(self.db_path)):
            crawl.setup()
            with crawl.db() as conn:
                conn.execute("INSERT INTO stores VALUES ('S1','Store','City',0,0)")
                conn.execute("INSERT INTO keywords VALUES ('protein bar',100)")

    def test_resume_accepts_numerically_equal_coordinates_but_rejects_changes(self):
        with patch.object(crawl, 'DB', str(self.db_path)):
            crawl.setup()
            stores = [{'store_id': 'S1', 'name': 'Store', 'city': 'City', 'lat': 0, 'lng': 1}]
            keywords = [{'keyword': 'protein bar', 'monthly_searches': 100}]

            def fetch(path, params=None, **kwargs):
                if path == '/v1/stores': return {'stores': stores}
                if path == '/v1/keywords': return {'keywords': keywords}
                return response(params['page'], params['day'], 0)

            args = SimpleNamespace(days=[DAY], workers=1)
            with patch.object(crawl, 'get', side_effect=fetch):
                crawl.run(args)
                crawl.run(args)
                stores[0]['lat'] = 2
                with self.assertRaisesRegex(ValueError, 'Metadata changed'):
                    crawl.run(args)

    def test_reprocessing_accepted_page_cannot_replace_or_downgrade_it(self):
        self.initialize()
        job = ('S1', 'protein bar', DAY, 1)
        with patch.object(crawl, 'DB', str(self.db_path)):
            with crawl.db() as conn:
                conn.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES (?,?,?,?,?)', (*job, 'pending'))
            original = response(1, total=1)
            with patch.object(crawl, 'get', return_value=original):
                self.assertTrue(crawl.collect(job))
            with crawl.db() as conn:
                before_page = conn.execute('SELECT * FROM pages').fetchall()
                before_rows = conn.execute('SELECT * FROM results').fetchall()
            replacement = response(1, total=1)
            replacement['results'][0]['product_id'] = 'different'
            for outcome in (original, replacement, RuntimeError('temporary failure')):
                with self.subTest(outcome=outcome), patch.object(crawl, 'get', side_effect=[outcome]):
                    self.assertTrue(crawl.collect(job))
                with crawl.db() as conn:
                    self.assertEqual(conn.execute('SELECT * FROM pages').fetchall(), before_page)
                    self.assertEqual(conn.execute('SELECT * FROM results').fetchall(), before_rows)

    def test_concurrent_attempts_do_not_replace_the_first_accepted_page(self):
        self.initialize()
        job = ('S1', 'protein bar', DAY, 1)
        barrier = threading.Barrier(2)
        attempts = iter(('A', 'B'))
        lock = threading.Lock()
        with patch.object(crawl, 'DB', str(self.db_path)):
            with crawl.db() as conn:
                conn.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES (?,?,?,?,?)', (*job, 'pending'))

            def fetch(*args, **kwargs):
                with lock: product = next(attempts)
                value = response(1, total=1)
                value['results'][0]['product_id'] = product
                barrier.wait(timeout=5)
                return value

            with patch.object(crawl, 'get', side_effect=fetch), concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(crawl.collect, [job, job])), [True, True])
            with crawl.db() as conn:
                status, raw, count = conn.execute('SELECT status,raw,attempts FROM pages').fetchone()
                product = conn.execute('SELECT product_id FROM results').fetchone()[0]
            self.assertEqual((status, count), ('ok', 1))
            self.assertIn(product, ('A', 'B'))
            self.assertEqual(json.loads(raw)['results'][0]['product_id'], product)

    def test_requested_days_also_resume_other_unfinished_work(self):
        self.initialize()
        new_day = '2026-11-14'
        requested = []
        with patch.object(crawl, 'DB', str(self.db_path)):
            with crawl.db() as conn:
                conn.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES (?,?,?,?,?)',
                             ('S1', 'protein bar', DAY, 1, 'failed'))

            def fetch(path, params=None, **kwargs):
                if path == '/v1/stores':
                    return {'stores': [dict(store_id='S1', name='Store', city='City', lat=0.0, lng=0.0)]}
                if path == '/v1/keywords':
                    return {'keywords': [dict(keyword='protein bar', monthly_searches=100)]}
                requested.append(params['day'])
                if params['day'] == DAY: raise RuntimeError('still failed')
                return response(params['page'], params['day'], 0)

            with patch.object(crawl, 'get', side_effect=fetch):
                with self.assertRaises(SystemExit) as result:
                    crawl.run(SimpleNamespace(days=[new_day], workers=1))
            self.assertEqual(result.exception.code, 1)
            self.assertEqual(set(requested), {DAY, new_day})
            with crawl.db() as conn:
                self.assertEqual(conn.execute('SELECT day,status FROM pages ORDER BY day').fetchall(),
                                 [(DAY, 'failed'), (new_day, 'ok')])

    def test_sigkill_and_restart_preserves_accepted_page_and_finishes_continuation(self):
        page_two_requested = threading.Event()
        release_first_request = threading.Event()
        requests = []
        lock = threading.Lock()

        class FixtureHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path == '/v1/stores':
                    body = {'stores': [dict(store_id='S1', name='Store', city='City', lat=0.0, lng=0.0)]}
                elif url.path == '/v1/keywords':
                    body = {'keywords': [dict(keyword='protein bar', monthly_searches=100)]}
                elif url.path == '/v1/search':
                    query = parse_qs(url.query)
                    page = int(query['page'][0])
                    with lock:
                        first_page_two = page == 2 and page not in requests
                        requests.append(page)
                    if first_page_two:
                        page_two_requested.set()
                        release_first_request.wait(timeout=12)
                    body = response(page, query['day'][0])
                else:
                    return self.send_error(404)
                data = json.dumps(body).encode()
                try:
                    self.send_response(200)
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    # The killed crawler may have closed the socket.
                    pass

        with ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler) as fixture:
            thread = threading.Thread(target=fixture.serve_forever)
            thread.start()
            try:
                cli = self.cli('app.crawl', '--base', f'http://127.0.0.1:{fixture.server_port}',
                               '--workers', '1', '--days', DAY)
                with subprocess.Popen(**cli) as child:
                    reached_checkpoint = False
                    try:
                        reached_checkpoint = page_two_requested.wait(timeout=8)
                    finally:
                        if child.poll() is None:
                            child.kill()
                        output, _ = child.communicate(timeout=5)
                        release_first_request.set()
                    self.assertTrue(reached_checkpoint, output)
                    self.assertEqual(child.returncode, -signal.SIGKILL)
                with closing(sqlite3.connect(self.db_path)) as conn:
                    checkpoint = conn.execute(
                        'SELECT raw, attempts, updated_at FROM pages WHERE page=1'
                    ).fetchone()
                    self.assertEqual(conn.execute('SELECT page,status FROM pages ORDER BY page').fetchall(),
                                     [(1, 'ok'), (2, 'pending')])
                    self.assertEqual(conn.execute('SELECT position FROM results ORDER BY position').fetchall(),
                                     [(n,) for n in range(1, 9)])

                resumed = subprocess.run(**cli, timeout=10)
                self.assertEqual(resumed.returncode, 0, resumed.stdout)
                with lock:
                    self.assertEqual(requests, [1, 2, 2])
                with closing(sqlite3.connect(self.db_path)) as conn:
                    self.assertEqual(conn.execute(
                        'SELECT raw, attempts, updated_at FROM pages WHERE page=1'
                    ).fetchone(), checkpoint)
                    self.assertEqual(conn.execute('SELECT page,status FROM pages ORDER BY page').fetchall(),
                                     [(1, 'ok'), (2, 'ok')])
                    self.assertEqual(conn.execute('SELECT position FROM results ORDER BY position').fetchall(),
                                     [(n,) for n in range(1, 10)])
                self.assertEqual(quality.assess(self.db_path)['complete_searches'], 1)
            finally:
                release_first_request.set()
                fixture.shutdown()
                thread.join(timeout=5)

    def test_failure_saving_continuation_rolls_back_rows_and_checkpoint(self):
        self.initialize()
        with patch.object(crawl, 'DB', str(self.db_path)):
            with crawl.db() as conn:
                conn.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES (?,?,?,?,?)',
                             ('S1', 'protein bar', DAY, 1, 'pending'))
                conn.execute("""
                    CREATE TRIGGER fail_continuation BEFORE INSERT ON pages
                    WHEN NEW.page = 2 BEGIN SELECT RAISE(ABORT, 'injected disk write failure'); END
                """)
            first = ('S1', 'protein bar', DAY, 1)
            with patch.object(crawl, 'get', return_value=response(1)):
                with self.assertRaisesRegex(sqlite3.IntegrityError, 'injected disk write failure'):
                    crawl.collect(first)
                with crawl.db() as conn:
                    self.assertEqual(conn.execute(
                        'SELECT page,status,raw,attempts FROM pages ORDER BY page'
                    ).fetchall(), [(1, 'pending', None, 0)])
                    self.assertEqual(conn.execute('SELECT COUNT(*) FROM results').fetchone(), (0,))
                    conn.execute('DROP TRIGGER fail_continuation')
                self.assertTrue(crawl.collect(first))
            with crawl.db() as conn:
                self.assertEqual(conn.execute('SELECT page,status FROM pages ORDER BY page').fetchall(),
                                 [(1, 'ok'), (2, 'pending')])
                self.assertEqual(conn.execute('SELECT position FROM results ORDER BY position').fetchall(),
                                 [(n,) for n in range(1, 9)])

    def test_full_window_counts_missing_day_empty_page_and_failed_continuation_separately(self):
        self.initialize()
        missing_day, empty_day, failed_day = '2026-11-06', '2026-11-07', '2026-11-09'
        with patch.object(crawl, 'DB', str(self.db_path)):
            for day in INTENDED_DAYS:
                if day == missing_day:
                    continue
                with crawl.db() as conn:
                    conn.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES (?,?,?,?,?)',
                                 ('S1', 'protein bar', day, 1, 'pending'))
                total = 0 if day == empty_day else 9 if day == failed_day else 1
                with patch.object(crawl, 'get', return_value=response(1, day, total)):
                    self.assertTrue(crawl.collect(('S1', 'protein bar', day, 1)))
            with patch.object(crawl, 'get', side_effect=RuntimeError('HTTP Error 502')):
                self.assertFalse(crawl.collect(('S1', 'protein bar', failed_day, 2)))

        run = subprocess.run(**self.cli('app.quality', '--full-window'), timeout=10)
        self.assertEqual(run.returncode, 1, run.stdout)
        summary = json.loads(run.stdout)
        self.assertEqual(summary['expected_days'], INTENDED_DAYS)
        self.assertEqual(summary['missing_days'], [missing_day])
        self.assertEqual(
            tuple(summary[key] for key in ('expected_searches', 'valid_first_pages', 'valid_empty_searches',
                                           'complete_searches', 'incomplete_searches')),
            (14, 13, 1, 12, 2),
        )
        reasons = {issue['day']: issue['issues'] for issue in summary['issues']}
        self.assertEqual(reasons, {missing_day: ['first page not scheduled'],
                                  failed_day: ['page 2: HTTP Error 502']})
        self.assertEqual(quality.assess(self.db_path)['expected_searches'], 13)
        failed_report = analytics.report(self.db_path, failed_day, config_loader=lambda: [])
        empty_report = analytics.report(self.db_path, empty_day, config_loader=lambda: [])
        self.assertEqual(failed_report['weighted_slot_evidence']['overall'], {'peakfuel': 800, 'all': 800})
        self.assertEqual(failed_report['coverage']['full_search_incomplete'], 1)
        self.assertEqual(empty_report['coverage']['measured'], 1)
        self.assertIsNone(empty_report['weighted_top8_share_percent']['overall'])
        self.assertIn('error', analytics.report(self.db_path, missing_day))
