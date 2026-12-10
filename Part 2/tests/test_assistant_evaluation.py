"""Exercise the assistant boundary with controlled model plans."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from app import assistant
from test_assistant_analytics import fixture


class AssistantEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'data.sqlite')
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript("CREATE TABLE pages(day TEXT); CREATE TABLE stores(city TEXT); CREATE TABLE keywords(keyword TEXT); INSERT INTO pages VALUES('2026-11-14'); INSERT INTO stores VALUES('Mumbai'); INSERT INTO keywords VALUES('protein bar');")
        self.context = {'day': '2026-11-14', 'city': 'Mumbai', 'keyword': 'protein bar'}

    def plan(self, **changes):
        return {'operation': 'status', 'metric': 'overall', 'city': {'mode': 'inherit'},
                'keyword': {'mode': 'inherit'}, 'period': {'kind': 'selected_day'}, **changes}

    def ask(self, question, plan):
        return assistant.answer(question, self.path, fixture, self.context, lambda *_: plan)

    def test_supported_plan_displays_measurement_scope_and_coverage(self):
        result = self.ask('What was our visibility today?', self.plan())
        self.assertEqual(result['answer'], 'Overall first-screen share: 75.0%.')
        self.assertIn('first-screen', result['interpretation'])
        self.assertEqual((result['scope']['city'], result['scope']['keyword']), ('Mumbai', 'protein bar'))
        self.assertEqual((result['scope']['start'], result['scope']['end']), ('2026-11-14', '2026-11-14'))
        self.assertEqual((result['evidence']['coverage']['measured'], result['evidence']['coverage']['expected']), (2, 2))

    def test_unsupported_and_ambiguous_plans_do_not_execute(self):
        cases = [('How many units sold?', 'unsupported'),
                 ('What was our revenue and visibility?', 'unsupported'),
                 ('How much did the competitor spend on ads?', 'unsupported'),
                 ('What will our performance be next week?', 'unsupported'),
                 ('What is our customer conversion rate?', 'unsupported'),
                 ('What do you mean by performance?', 'clarify')]
        for question, operation in cases:
            with self.subTest(question=question), patch.object(assistant, 'execute') as execute:
                result = self.ask(question, {'operation': operation})
                self.assertIsNone(result['evidence'])
                self.assertTrue(result['answer'])
                execute.assert_not_called()

    def test_invalid_plan_and_unmeasured_city_do_not_execute(self):
        plans = [self.plan(operation='revenue'), self.plan(metric='sales'),
                 self.plan(city={'mode': 'specific', 'value': 'Unmeasured City'}),
                 self.plan(period={'kind': 'unknown'})]
        for plan in plans:
            with self.subTest(plan=plan), patch.object(assistant, 'execute') as execute:
                result = self.ask('Question', plan)
                self.assertIsNone(result['evidence'])
                execute.assert_not_called()

    def test_missing_date_is_unavailable_not_zero(self):
        result = self.ask('Show the trend', self.plan(operation='trend', period={
            'kind': 'explicit', 'start': '2026-11-07', 'end': '2026-11-14'}))
        self.assertIn('unavailable', result['answer'])
        self.assertEqual(result['evidence']['missing_dates'], ['2026-11-07'])
        self.assertNotIn('values', result['evidence'])

    def test_explicit_sales_requests_never_reach_the_interpreter(self):
        for question in ('How many units did we sell?', 'Show visibility and revenue.'):
            with self.subTest(question=question), patch.object(assistant, 'model_json') as model:
                result = assistant.answer(question, self.path, fixture, self.context)
                model.assert_not_called()
                self.assertIsNone(result['evidence'])

    def test_this_week_and_named_keyword_override_model_scope(self):
        for city in ({'mode': 'all'}, {'mode': 'specific', 'value': 'Mumbai'}):
            with self.subTest(city=city):
                result = self.ask('How did we do on protein bar this week?', self.plan(
                    operation='overview', metric=None, city=city, keyword={'mode': 'all'},
                    period={'kind': 'last_seven_days'}))
                scope = result['scope']
                self.assertEqual((scope['start'], scope['end']), ('2026-11-09', '2026-11-14'))
                self.assertEqual((scope['city'], scope['keyword']), ('Mumbai', 'protein bar'))
                self.assertEqual(scope['filter_sources']['city'], 'inherit')
                self.assertEqual(scope['metric'], 'overall')

    def test_multiple_keywords_need_clarification(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO keywords VALUES ('peanut butter')")
        result = self.ask('Show visibility for protein bar and peanut butter.', self.plan())
        self.assertIn('clarify', result['answer'])
        self.assertIsNone(result['evidence'])

    def test_explicit_unknown_keyword_cannot_fall_back_to_dashboard(self):
        for question in ('Show visibility for breakfast cereal today.',
                         'How did we do on protein bar multipacks this week?',
                         'Show coverage for the search term "almond drink".'):
            for plan in (self.plan(), {'operation': 'unsupported'}):
                with self.subTest(question=question, plan=plan), patch.object(assistant, 'execute') as execute:
                    result = self.ask(question, plan)
                    self.assertIn('clarify the requested keyword', result['answer'])
                    self.assertIsNone(result['evidence'])
                    execute.assert_not_called()

    def test_placement_modifiers_cannot_fall_back_to_overall(self):
        for phrase, metric in (('advertised listings', 'sponsored'),
                               ('non-sponsored results', 'organic'),
                               ('all first-page results', 'overall')):
            with self.subTest(phrase=phrase):
                wrong_metric = 'organic' if metric == 'overall' else 'overall'
                result = self.ask(f'What share of {phrase} did we have today?', self.plan(metric=wrong_metric))
                self.assertEqual(result['scope']['metric'], metric)

    def test_unclear_or_conflicting_placement_scope_does_not_calculate(self):
        for phrase in ('premium placements', 'organic and sponsored slots'):
            with self.subTest(phrase=phrase), patch.object(assistant, 'execute') as execute:
                result = self.ask(f'What share of {phrase} did we have today?', self.plan())
                self.assertIn('clarify', result['answer'])
                self.assertIsNone(result['evidence'])
                execute.assert_not_called()

    def test_context_reference_does_not_become_a_keyword(self):
        result = self.ask('Show our visibility for the selected date.', self.plan())
        self.assertEqual(result['scope']['keyword'], 'protein bar')

    def test_clear_scope_problem_does_not_depend_on_provider(self):
        with patch.object(assistant, 'model_json', side_effect=assistant.ProviderError('unavailable')) as model:
            result = assistant.answer('Show first-screen visibility for ginger ale.', self.path, fixture, self.context)
        model.assert_not_called()
        self.assertIn('clarify the requested keyword', result['answer'])
        self.assertIsNone(result['evidence'])

    def test_only_one_model_call_and_no_generated_explanation(self):
        with patch.object(assistant, 'model_json', return_value=self.plan()) as model:
            result = assistant.answer('Visibility?', self.path, fixture, self.context)
        model.assert_called_once()
        self.assertNotIn('explanation', result)
        instruction = model.call_args.args[1]
        self.assertIn('Never replace a requested unsupported metric with visibility', instruction)
        self.assertIn('mixed question', instruction)


if __name__ == '__main__':
    unittest.main()
