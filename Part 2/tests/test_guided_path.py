import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import assistant, server
from bedrock_acceptance import CONTEXT, seed_database


class GuidedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = Path(folder.name) / 'fixture.db'
        seed_database(db)
        db_patch = patch.object(server, 'DB', db)
        db_patch.start()
        self.addCleanup(db_patch.stop)

    def test_explicit_text_and_form_agree_without_provider(self):
        with patch.object(assistant, 'model_json', side_effect=AssertionError('unexpected model call')):
            text = server.answer('Show sponsored visibility for peanut butter in Pune today', CONTEXT, 'bedrock')
            form = server.answer('', {**CONTEXT, 'city':'Pune', 'keyword':'peanut butter'}, 'off',
                                 dict(operation='status', metric='sponsored', period='selected_day'))
            self.assertEqual(text['answer'], 'Peakfuel held 50.0% of the sponsored first-screen slots on 2026-11-02.')
            self.assertEqual(form['evidence'], text['evidence'])
            self.assertEqual(text['scope']['filter_sources']['keyword'], 'specific')
            self.assertIsNone(server.answer('Show visibility for jelly today', CONTEXT, 'off')['evidence'])

    def test_unresolved_request_never_executes_model_plan(self):
        for bad in (None, {'operation':'status', 'metric':'organic', 'keyword':'wrong'},
                    {'operation':'unrecognized'}, assistant.ProviderError('bad JSON')):
            with self.subTest(bad=bad), patch.object(assistant, 'model_json') as model:
                if isinstance(bad, Exception):
                    model.side_effect = bad
                else:
                    model.return_value = bad
                result = server.answer('Can you unpack the numbers?', CONTEXT, 'bedrock')
                model.assert_called_once()
                self.assertTrue(result['answer'])
                self.assertIsNone(result['evidence'])
        with patch.object(assistant, 'model_json') as model:
            self.assertIsNone(server.answer('Can you unpack the numbers?', CONTEXT, 'off')['evidence'])
            model.assert_not_called()

    def test_model_plan_requires_confirmation(self):
        plan = {'operation':'status', 'metric':'overall', 'period':{'kind':'selected_day'},
                'city':{'mode':'inherit'}, 'keyword':{'mode':'inherit'}}
        with patch.object(assistant, 'model_json', return_value=plan):
            result = server.answer('How are we performing?', CONTEXT, 'bedrock')
            self.assertIsNone(result['evidence'])
            self.assertEqual(result['proposal'], plan)
            confirmed = server.answer('How are we performing?', CONTEXT, 'bedrock', result['proposal'])
            self.assertEqual(confirmed['scope']['operation'], 'status')
            self.assertIsNotNone(confirmed['evidence'])
