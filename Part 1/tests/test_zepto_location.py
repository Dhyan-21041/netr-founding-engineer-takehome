import unittest
from unittest.mock import patch

from app.zepto_location import autocomplete, candidates, choose_candidate, resolve_location, store_headers


class LocationTests(unittest.TestCase):
    def test_candidates_preserve_labels_and_place_ids(self):
        result = candidates({'status': 'OK', 'predictions': [
            {'description': '5th Block, Bengaluru 560095, India', 'place_id': 'place-1'}]})
        self.assertEqual(result, [{'description': '5th Block, Bengaluru 560095, India', 'place_id': 'place-1'}])

    def test_rejects_bad_or_empty_responses(self):
        for response in ({}, {'status': 'ERROR', 'predictions': []},
                         {'status': 'OK', 'predictions': [{'description': 'Area'}]}):
            with self.subTest(response=response), self.assertRaises(ValueError):
                candidates(response)
        self.assertEqual(candidates({'status': 'ZERO_RESULTS', 'predictions': []}), [])

    def test_lookup_encodes_literal_address_and_never_uses_store_headers(self):
        response = {'status': 'ZERO_RESULTS', 'predictions': []}
        with patch('app.zepto_location.request_json', return_value=response) as request:
            self.assertEqual(autocomplete([('Store_id', 'old'), ('Authorization', 'secret')],
                                          'Koramangala 5th Block, 560095'), [])
        url, headers = request.call_args.args
        self.assertIn('place_name=Koramangala+5th+Block%2C+560095', url)
        self.assertNotIn(('Store_id', 'old'), headers)

    def test_rejects_blank_address(self):
        with self.assertRaises(ValueError):
            autocomplete([], '   ')

    def test_selects_matching_area_deterministically_and_rejects_mismatch(self):
        choices = [{'description': 'Road, 5th Block, Koramangala, Bengaluru 560095, India', 'place_id': 'road'},
                   {'description': '5th Block, Koramangala, Bengaluru 560095, India', 'place_id': 'area'}]
        self.assertEqual(choose_candidate('Koramangala 5th Block, 560095', choices)['place_id'], 'area')
        with self.assertRaises(ValueError):
            choose_candidate('Koramangala 5th Block, 560095', [{'description': 'Other 560095', 'place_id': 'bad'}])

    def test_store_headers_derive_context_and_reject_unserviceable(self):
        response = {'storeServiceableResponse': {'storeId': 'primary', 'secondaryStoreIds': ['secondary'], 'serviceable': True},
                    'storeServiceableInfo': {'storeServiceability': {'data': {}, 'version': 'v1'},
                        'storeServiceabilityView': {'primary': {'etaInMinutes': 5}, 'secondary': {'etaInMinutes': 10}}}}
        headers = dict(store_headers([('Store_id', 'stale'), ('Cookie', 'private')], response))
        self.assertEqual(headers['store_ids'], 'primary,secondary')
        self.assertEqual(headers['store_id'], 'primary')
        self.assertNotIn('Store_id', headers)
        response['storeServiceableResponse']['serviceable'] = False
        with self.assertRaises(ValueError):
            store_headers([], response)

    def test_resolves_address_to_search_context(self):
        suggestion = {'status': 'OK', 'predictions': [
            {'description': '5th Block, Koramangala, Bengaluru 560095, India', 'place_id': 'point'}]}
        details = {'result': {'geometry': {'location': {'lat': 12.9, 'lng': 77.6}}}}
        service = {'storeServiceableResponse': {'storeId': 'new', 'serviceable': True},
                   'storeServiceableInfo': {'storeServiceability': {'data': {}, 'version': 'v1'},
                                            'storeServiceabilityView': {'new': {'etaInMinutes': 5}}}}
        with patch('app.zepto_location.request_json', side_effect=[suggestion, details, service]):
            headers, location = resolve_location([('store_id', 'old')], 'Koramangala 5th Block, 560095')
        self.assertEqual(dict(headers)['store_id'], 'new')
        self.assertEqual((location['place_id'], location['latitude']), ('point', 12.9))

    def test_missing_geometry_fails_before_store_lookup(self):
        suggestion = {'status': 'OK', 'predictions': [
            {'description': 'Koramangala 560095', 'place_id': 'point'}]}
        with patch('app.zepto_location.request_json', side_effect=[suggestion, {'result': {}}]) as request:
            with self.assertRaises(ValueError):
                resolve_location([], 'Koramangala 560095')
        self.assertEqual(request.call_count, 2)
