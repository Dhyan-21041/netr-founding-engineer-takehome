import unittest
from unittest.mock import patch
from app import model_summary

class ModelSummaryTests(unittest.TestCase):
    def setUp(self):
        self.result = {'answer': 'trusted fallback', 'scope': {'metric': 'overall', 'start': '2026-11-14',
                       'end': '2026-11-14', 'keyword': 'protein bar', 'city': 'Pune'},
                       'evidence': {'operation': 'status', 'values': {'overall': 25.0},
                                    'coverage': {'measured': 1, 'expected': 2, 'full_search_complete': 1}}}

    def test_model_selects_only_verified_text_and_partial_coverage_is_mandatory(self):
        with patch.object(model_summary, 'model_json', return_value={'facts': ['limitation']}) as model:
            result = model_summary.summarize('How visible are we?', 'bedrock', self.result)
        self.assertIn('25.0%', result['answer'])
        self.assertIn('1 of 2 first screens measured', result['answer'])
        prompt = model.call_args.args[1]
        self.assertIn("A number they can't trust is worse than no number.", prompt)
        self.assertIn('One clear message beats ten charts.', prompt)
        self.assertIn('Trends and shares are more useful than exact counts.', prompt)
        self.assertIn('25.0%', prompt)

    def test_hallucinated_text_or_provider_failure_uses_fallback(self):
        for output in ({'facts': ['share', '99%']}, {'answer': '99%'}, {'facts': ['share', 'share']}):
            with self.subTest(output=output), patch.object(model_summary, 'model_json', return_value=output):
                result = model_summary.summarize('How visible?', 'bedrock', self.result)
                self.assertIn('25.0%', result['answer'])
                self.assertEqual(result['answer_source'], 'verified deterministic answer')
        with patch.object(model_summary, 'model_json', side_effect=model_summary.ProviderError('failed')):
            self.assertIn('25.0%', model_summary.summarize('How visible?', 'bedrock', self.result)['answer'])

    def test_unavailable_does_not_turn_into_zero_and_off_never_calls_model(self):
        self.result['evidence']['values']['overall'] = None
        with patch.object(model_summary, 'model_json', return_value={'facts': ['share']}):
            self.assertIn('unavailable', model_summary.summarize('Share?', 'bedrock', self.result)['answer'])
        with patch.object(model_summary, 'model_json') as model:
            model_summary.summarize('Share?', 'off', self.result)
            model.assert_not_called()

    def test_trend_peak_uses_matched_series_not_final_day_headline(self):
        self.result['scope'].update(start='2026-11-12', end='2026-11-14')
        self.result['evidence'].update(operation='overview', values={
            'status': {'overall': 32.5}, 'stock': [],
            'comparison': {'matched': 4, 'overall': {'change_pp': 2.5}},
            'trend': {'matched': 3, 'points': [
                {'day':'2026-11-12', 'overall':30.0},
                {'day':'2026-11-13', 'overall':40.0},
                {'day':'2026-11-14', 'overall':35.0},
            ]}
        })
        with patch.object(model_summary, 'model_json', return_value={'facts':['peak','trend_summary','stock']}):
            answer = model_summary.summarize('How did we do this week?', 'bedrock', self.result)['answer']
        self.assertIn('32.5%', answer)
        self.assertIn('40.0% on 2026-11-13', answer)
        self.assertIn('35.0% on 2026-11-14', answer)
        self.assertIn('same 3 searches', answer)
        self.assertIn('No Peakfuel listings were observed', answer)
        self.assertIn('1 of 2 first screens measured', answer)

    def test_missing_trend_points_are_never_called_zero(self):
        self.result['evidence'].update(operation='trend', values={'matched': 0, 'points':[
            {'day':'2026-11-13','overall':None}, {'day':'2026-11-14','overall':None}]})
        with patch.object(model_summary, 'model_json', return_value={'facts':['trend_2026-11-13']}):
            answer = model_summary.summarize('How did visibility change?', 'bedrock', self.result)['answer']
        self.assertIn('unavailable', answer)
        self.assertNotIn('0.0%', answer)
