import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bedrock_acceptance as acceptance


class BedrockAcceptanceScoringTests(unittest.TestCase):
    def test_calculated_case_requires_correct_metric_answer_inputs_and_evidence(self):
        case = acceptance.CASES[0]
        intent = {'operation': 'status', 'metric': 'sponsored', 'city': {'mode': 'inherit'},
                  'keyword': {'mode': 'inherit'}, 'period': {'kind': 'selected_day'}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scoring.sqlite3'
            acceptance.seed_database(path)
            with patch.object(acceptance.assistant, 'model_json', return_value=intent), \
                 patch.object(acceptance, 'score', wraps=acceptance.score) as scorer:
                outcome = acceptance.run_case(case, path)
                self.assertTrue(outcome['passed'], outcome)
                _, valid, _ = scorer.call_args.args

        mutations = {
            'wrong metric': lambda r: r['scope'].update(metric='overall'),
            'wrong answer': lambda r: r.update(answer='Sponsored first-screen share: 0.0%.'),
            'wrong inputs': lambda r: r['evidence']['inputs']['sponsored'].update(peakfuel=0),
            'missing data': lambda r: r.update(evidence={'missing_dates': ['2026-11-02']}),
            'wrong underlying listings': lambda r: r['evidence']['searches'][0].update(first_screen=[]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                result = copy.deepcopy(valid)
                mutate(result)
                self.assertTrue(acceptance.score(case, result)[1])

    def test_provider_failure_is_distinct_from_a_refusal(self):
        case = next(case for case in acceptance.CASES if case.outcome == 'unsupported')
        result = {'answer': 'I cannot answer all parts of that question.', 'evidence': None}
        self.assertEqual(acceptance.score(case, result), ('unsupported', []))
        self.assertEqual(acceptance.score(case, result, 'Timed out'), ('provider_error', ['Timed out']))
