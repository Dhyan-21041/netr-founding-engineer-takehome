import unittest
from unittest.mock import patch

from app import zepto_capsolver


class SolverTests(unittest.TestCase):
    def test_ready_solution_replaces_only_waf_cookie(self):
        responses = [
            {'errorId': 0, 'taskId': 'task'},
            {'errorId': 0, 'status': 'processing'},
            {'errorId': 0, 'status': 'ready', 'solution': {'cookie': 'new-token'}},
        ]
        with patch.object(zepto_capsolver, 'post_json', side_effect=responses) as post, \
             patch.object(zepto_capsolver.time, 'sleep'):
            updated = zepto_capsolver.refresh_waf_cookie(
                [('Cookie', 'other=1; aws-waf-token=old'), ('store_id', 'store')], 'key'
            )
        self.assertEqual(updated, [('Cookie', 'other=1; aws-waf-token=new-token'), ('store_id', 'store')])
        self.assertEqual(post.call_count, 3)
        self.assertEqual(post.call_args_list[0].args[1]['task']['type'], 'AntiAwsWafTaskProxyLess')

    def test_invalid_solution_does_not_modify_headers(self):
        for token in ('', 'bad;injected', 'bad\r\nheader'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                zepto_capsolver.replace_waf_cookie([('Cookie', 'aws-waf-token=old')], token)

    def test_provider_failure_is_sanitized(self):
        with patch.object(zepto_capsolver, 'post_json', return_value={'errorId': 1, 'errorDescription': 'sensitive-value'}):
            with self.assertRaises(RuntimeError) as error:
                zepto_capsolver.refresh_waf_cookie([], 'key')
        self.assertNotIn('sensitive-value', str(error.exception))

    def test_no_task_created_without_key(self):
        with patch.object(zepto_capsolver, 'post_json') as post:
            with self.assertRaises(ValueError):
                zepto_capsolver.refresh_waf_cookie([], '')
        post.assert_not_called()
