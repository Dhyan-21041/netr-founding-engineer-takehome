import csv
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from app import zepto_browser_v1 as v1
from app.zepto import RateLimited


def page(name, position, following):
    return {'pageProductCount': 1, 'hasReachedEnd': following is None,
            'nextPageParams': {'pageNumber': following, 'filterMode': 1},
            'layout': [{'widgetName': 'SEARCHED_PRODUCTS_0', 'data': {'resolver': {'data': {'items': [
                {'position': position, 'productResponse': {'product': {'name': name}}}
            ]}}}}]}


class BrowserV1Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / 'run'
        self.out.mkdir()
        self.args = Namespace(address='Koramangala 5th Block, 560095', keyword='protein bar',
                              resume=False, browser_executable=None, delay=1, max_pages=10)
        self.url = 'https://bff-gateway.zepto.com/search-federator-service/api/v1/search?query=protein+bar&pageNumber=0&filterMode=0'
        self.headers = {'store_id': 'store', 'cookie': 'secret'}

    def test_url_updates_all_continuation_parameters_and_refuses_other_hosts(self):
        url = v1.page_url(self.url, {'pageNumber': 4, 'filterMode': 1})
        self.assertEqual(parse_qs(urlsplit(url).query)['pageNumber'], ['4'])
        self.assertEqual(parse_qs(urlsplit(url).query)['filterMode'], ['1'])
        with self.assertRaises(ValueError):
            v1.page_url('https://example.com/search', {'pageNumber': 1})

    def test_address_selection_prefers_shortest_match(self):
        self.assertEqual(v1.choose_description(['A longer address', 'Short']), 'Short')
        with self.assertRaises(ValueError):
            v1.choose_description([])

    def test_autocomplete_is_not_treated_as_a_complete_empty_search(self):
        suggestions = {'pageProductCount': 0, 'hasReachedEnd': True,
                       'layout': [{'widgetName': 'AUTO_SUGGEST_SEARCH'}]}
        self.assertFalse(v1.is_search_grid(suggestions))
        self.assertTrue(v1.is_search_grid(page('first', 0, 1)))
        self.assertTrue(v1.is_search_grid({'layout': [{'widgetName': 'SEARCH_TITLE_WIDGET'}]}))

    def test_null_layout_empty_continuation_requires_matching_page(self):
        data = {'pageProductCount': 0, 'hasReachedEnd': False, 'layout': None,
                'currentPage': 5, 'nextPageParams': {'pageNumber': 6}}
        state = v1.new_state(self.args.address, self.args.keyword)
        state['pages'] = [0, 1, 2, 3, 4]
        state['next_page'] = 5
        v1.accept_page(self.out, state, data, 5)
        self.assertEqual(state['next_page'], 6)
        self.assertIsNone(json.loads((self.out / 'page-005.json').read_text())['layout'])
        with self.assertRaises(ValueError):
            v1.accept_page(self.out, state, data, 6)

    def test_first_and_second_pages_are_checkpointed(self):
        capture = (self.url, self.headers, page('first', 0, 1), 'selected')
        with patch.object(v1, 'capture_browser', return_value=capture), \
             patch.object(v1, 'request_page', return_value=page('second', 1, None)) as request, \
             patch.object(v1.time, 'sleep'):
            v1.collect(self.args, self.out)
        status = json.loads((self.out / 'status.json').read_text())
        self.assertTrue(status['complete'])
        self.assertEqual((status['pages'], status['rows']), (2, 2))
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)['pageNumber'], ['1'])
        self.assertNotIn('secret', (self.out / 'checkpoint.json').read_text())

    def test_resume_continues_saved_page_without_repeating_prior_rows(self):
        capture = (self.url, self.headers, page('first', 0, 3), 'selected')
        self.args.max_pages = 1
        with patch.object(v1, 'capture_browser', return_value=capture), self.assertRaises(RuntimeError):
            v1.collect(self.args, self.out)
        self.args.resume = True
        self.args.max_pages = 10
        with patch.object(v1, 'capture_browser', return_value=capture), \
             patch.object(v1, 'request_page', return_value=page('second', 1, None)) as request, \
             patch.object(v1.time, 'sleep'), patch.object(v1.time, 'time', return_value=10**12):
            v1.collect(self.args, self.out)
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)['pageNumber'], ['3'])
        with (self.out / 'results.csv').open(newline='') as handle:
            self.assertEqual([row['product'] for row in csv.DictReader(handle)], ['first', 'second'])
        self.assertTrue(json.loads((self.out / 'status.json').read_text())['complete'])

    def test_resume_rebuilds_outputs_after_completed_checkpoint(self):
        capture = (self.url, self.headers, page('first', 0, None), 'selected')
        with patch.object(v1, 'capture_browser', return_value=capture):
            v1.collect(self.args, self.out)
        (self.out / 'results.csv').write_text('stale')
        (self.out / 'status.json').write_text('stale')
        self.args.resume = True
        with patch.object(v1, 'capture_browser') as browser:
            v1.collect(self.args, self.out)
        browser.assert_not_called()
        with (self.out / 'results.csv').open(newline='') as handle:
            self.assertEqual([row['product'] for row in csv.DictReader(handle)], ['first'])
        self.assertTrue(json.loads((self.out / 'status.json').read_text())['complete'])

    def test_resume_rejects_changed_store_before_direct_request(self):
        capture = (self.url, self.headers, page('first', 0, 1), 'selected')
        self.args.max_pages = 1
        with patch.object(v1, 'capture_browser', return_value=capture), self.assertRaises(RuntimeError):
            v1.collect(self.args, self.out)
        self.args.resume = True
        changed = (self.url, {'store_id': 'different'}, page('first', 0, 1), 'selected')
        with patch.object(v1, 'capture_browser', return_value=changed), \
             patch.object(v1, 'request_page') as request, \
             patch.object(v1.time, 'time', return_value=10**12), self.assertRaises(ValueError):
            v1.collect(self.args, self.out)
        request.assert_not_called()

    def test_reference_checkpoint_pins_address_and_rejects_changed_store(self):
        reference = self.out.parent / 'reference.json'
        reference.write_text(json.dumps({'locality': self.args.address, 'selected_address': 'selected',
                                         'store_context': v1.store_fingerprint(self.headers)}))
        self.args.reference_checkpoint = str(reference)
        changed = (self.url, {'store_id': 'different'}, page('first', 0, 1), 'selected')
        with patch.object(v1, 'capture_browser', return_value=changed) as capture, \
             self.assertRaises(ValueError):
            v1.collect(self.args, self.out)
        self.assertEqual(capture.call_args.args[3], 'selected')
        self.assertFalse((self.out / 'page-000.json').exists())

    def test_429_preserves_checkpoint_and_records_shared_cooldown(self):
        capture = (self.url, self.headers, page('first', 0, 1), 'selected')
        with patch.object(v1, 'capture_browser', return_value=capture), \
             patch.object(v1, 'request_page', side_effect=RateLimited('120')), \
             patch.object(v1.time, 'sleep'), patch.object(v1.time, 'time', return_value=1000), \
             self.assertRaises(RuntimeError):
            v1.collect(self.args, self.out)
        self.assertEqual(json.loads((self.out / 'status.json').read_text())['next_page'], 1)
        self.assertEqual(json.loads((self.out.parent / '.zepto-rate-state.json').read_text())['next_request_at'], 1120)

    def test_browser_429_records_retry_after(self):
        with patch.object(v1, 'capture_browser', side_effect=v1.BrowserRateLimited('200')), \
             patch.object(v1.time, 'time', return_value=1000), self.assertRaises(v1.BrowserRateLimited):
            v1.collect(self.args, self.out)
        self.assertEqual(json.loads((self.out.parent / '.zepto-rate-state.json').read_text())['next_request_at'], 1200)
