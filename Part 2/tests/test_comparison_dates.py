import unittest
from app import assistant

class ComparisonDateTests(unittest.TestCase):
    def setUp(self):
        self.context = {'day':'2026-11-14','city':'Pune','keyword':'peanut butter'}
        self.days = ['2026-11-12','2026-11-13','2026-11-14']
        self.plan = {'operation':'comparison','metric':'overall','city':{'mode':'inherit'},
                     'keyword':{'mode':'inherit'},'period':{'kind':'yesterday'}}

    def scope(self, question):
        q = question.casefold()
        intent = assistant.constrain_intent(self.plan, q, self.context, ['Pune'], ['peanut butter'], None)
        return assistant.resolve(intent, self.context, self.days, ['Pune'], ['peanut butter'])

    def test_yesterday_as_comparison_baseline(self):
        for question in ('Compare our visibility with yesterday',
                         'Compare today versus yesterday',
                         'Visibility compared to yesterday'):
            with self.subTest(question=question):
                scope = self.scope(question)
                self.assertEqual((scope['start'],scope['end']),('2026-11-13','2026-11-14'))

    def test_yesterday_as_the_end_of_a_prior_comparison(self):
        scope = self.scope('Compare yesterday with the day before')
        self.assertEqual((scope['start'],scope['end']),('2026-11-12','2026-11-13'))

    def test_conflicting_explicit_date_asks_for_clarification(self):
        with self.assertRaises(ValueError):
            self.scope('Compare 2026-11-10 with yesterday')
