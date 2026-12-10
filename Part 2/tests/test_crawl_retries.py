import io
import json
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

from app import crawl, quality


class Response:
    def __init__(self, value):
        self.body = io.BytesIO(json.dumps(value).encode())

    def __enter__(self):
        return self.body

    def __exit__(self, *args):
        self.body.close()


def http_error(code, headers=None):
    return urllib.error.HTTPError('http://example.test', code, 'failure', headers or {}, None)


class RetryTests(unittest.TestCase):
    def test_waiting_worker_obeys_new_shared_cooldown(self):
        now = [0.0]
        starts = []
        extended = [False]

        def sleep(seconds):
            if not extended[0]:
                extended[0] = True
                crawl.defer_requests(5)
            now[0] += seconds

        def open_url(*args, **kwargs):
            starts.append(now[0])
            return Response({'ok': True})

        with patch.object(crawl, 'next_slot', 1.0), patch.object(crawl.time, 'monotonic', side_effect=lambda: now[0]), \
             patch.object(crawl.time, 'sleep', side_effect=sleep), patch.object(crawl.urllib.request, 'urlopen', side_effect=open_url):
            self.assertEqual(crawl.get('/test'), {'ok': True})
        self.assertGreaterEqual(starts[0], 5.0)

    def test_transient_error_recovers_within_total_attempt_budget(self):
        with patch.object(crawl, 'wait_for_request'), patch.object(crawl.time, 'sleep'), \
             patch.object(crawl.urllib.request, 'urlopen', side_effect=[urllib.error.URLError('temporary'), Response({'ok': True})]) as request:
            self.assertEqual(crawl.get('/test'), {'ok': True})
        self.assertEqual(request.call_count, 2)

    def test_429_delays_retry_and_following_requests(self):
        now = [0.0]
        starts = []

        def open_url(*args, **kwargs):
            starts.append(now[0])
            if len(starts) == 1:
                raise http_error(429, {'Retry-After': '3'})
            return Response({'ok': True})

        with patch.object(crawl, 'next_slot', 0.0), patch.object(crawl.time, 'monotonic', side_effect=lambda: now[0]), \
             patch.object(crawl.time, 'sleep', side_effect=lambda delay: now.__setitem__(0, now[0] + delay)), \
             patch.object(crawl.random, 'uniform', return_value=0), patch.object(crawl.urllib.request, 'urlopen', side_effect=open_url):
            self.assertEqual(crawl.get('/test'), {'ok': True})
            self.assertEqual(crawl.get('/other'), {'ok': True})
        self.assertGreaterEqual(starts[1], 3.0)
        self.assertGreaterEqual(starts[2] - starts[1], 0.109)

    def test_persistent_failure_is_bounded_and_remains_resumable(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(crawl, 'DB', directory + '/data.db'):
            crawl.setup()
            with crawl.db() as connection:
                connection.execute('INSERT INTO stores VALUES(?,?,?,?,?)', ('S1', 'One', 'City', 0, 0))
                connection.execute('INSERT INTO keywords VALUES(?,?)', ('x', 100))
                connection.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES(?,?,?,?,?)', ('S1', 'x', '2026-11-01', 1, 'pending'))
            rows = [{'position': i, 'product_id': str(i), 'title': 'Product', 'brand': 'Peakfuel',
                     'price': 10, 'mrp': 10, 'in_stock': True, 'sponsored': False} for i in range(1, 10)]
            first_response = {'store_id':'S1', 'keyword':'x', 'day':'2026-11-01', 'page':1,
                              'total':9, 'has_next':True, 'results':rows[:8]}
            with patch.object(crawl, 'get', return_value=first_response):
                self.assertTrue(crawl.collect(('S1', 'x', '2026-11-01', 1)))
            with patch.object(crawl, 'wait_for_request'), patch.object(crawl.time, 'sleep'), \
                 patch.object(crawl.urllib.request, 'urlopen', side_effect=lambda *a, **k: (_ for _ in ()).throw(http_error(502))) as request:
                self.assertFalse(crawl.collect(('S1', 'x', '2026-11-01', 2)))
            self.assertEqual(request.call_count, 3)
            with crawl.db() as connection:
                first = connection.execute('SELECT status FROM pages WHERE page=1').fetchone()
                failed = connection.execute('SELECT status,error FROM pages WHERE page=2').fetchone()
            self.assertEqual(first[0], 'ok')
            self.assertEqual(failed[0], 'failed')
            self.assertIn('502', failed[1])
            self.assertGreater(quality.assess(crawl.DB)['incomplete_searches'], 0)
            response = {'store_id':'S1', 'keyword':'x', 'day':'2026-11-01', 'page':2,
                        'total':9, 'has_next':False, 'results':rows[8:]}
            with patch.object(crawl, 'get', return_value=response):
                self.assertTrue(crawl.collect(('S1', 'x', '2026-11-01', 2)))
            with crawl.db() as connection:
                self.assertEqual(connection.execute('SELECT status FROM pages WHERE page=2').fetchone()[0], 'ok')
            self.assertEqual(quality.assess(crawl.DB)['complete_searches'], 1)


if __name__ == '__main__':
    unittest.main()
