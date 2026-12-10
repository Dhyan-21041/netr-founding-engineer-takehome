import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from app import analytics, assistant
from app.dashboard import dashboard


def row(store, keyword, peak, weight=100):
    return {'store_id': store, 'store': store, 'city': 'Mumbai', 'keyword': keyword,
            'monthly_searches': weight, 'organic_peakfuel': peak, 'organic_slots': 4,
            'sponsored_peakfuel': 0, 'sponsored_slots': 0, 'organic_brands': {'Peakfuel': peak},
            'sponsored_brands': {}, 'peakfuel_out_of_stock': [], 'first_screen': []}


def fixture(day, keyword=None, city=None):
    if day < '2026-11-08' or day > '2026-11-14':
        return {'error': 'missing'}
    rows = [row('A', 'protein bar', 1 if day == '2026-11-14' else 2, 100),
            row('B', 'protein bar', 4, 200)]
    if day == '2026-11-13': rows.pop()
    return {'day': day, 'details': rows, 'coverage': {'measured': len(rows), 'expected': 2,
            'valid_empty': 0, 'full_search_complete': len(rows)},
            'weighted_top8_share_percent': {'overall': 75 if len(rows) == 2 else 50, 'organic': 75, 'sponsored': None},
            'weighted_slot_evidence': {'overall': {'peakfuel': 900, 'all': 1200}}, 'method': 'test'}


class SharedAnalyticsTests(unittest.TestCase):
    def test_dashboard_comparison_and_trend_match_service(self):
        dash = dashboard(fixture, '2026-11-14', 'Mumbai', 'protein bar')
        comp = analytics.execute(fixture, 'comparison', '2026-11-13', '2026-11-14', 'protein bar', 'Mumbai')
        trend = analytics.execute(fixture, 'trend', '2026-11-08', '2026-11-14', 'protein bar', 'Mumbai')
        self.assertEqual(dash['comparison'], comp['values'])
        self.assertEqual(dash['matched_trend'], trend['values'])
        self.assertEqual(comp['values']['matched'], 1)
        self.assertEqual(comp['values']['overall']['change_pp'], -25)
        self.assertEqual(comp['values']['evidence']['overall']['current']['peakfuel'], 100)
        self.assertEqual(comp['values']['evidence']['overall']['current']['all'], 400)
        self.assertEqual(trend['values']['matched'], 1)

    def test_missing_day_and_zero_denominator(self):
        self.assertIn('error', analytics.execute(fixture, 'trend', '2026-11-07', '2026-11-14'))
        self.assertIsNone(analytics.slot_evidence([row('A', 'x', 0)], 'sponsored')['share'])

    def test_filters_week_and_comparison_are_resolved(self):
        intent = {'operation': 'overview', 'metric': 'overall', 'city': {'mode': 'inherit'},
                  'keyword': {'mode': 'specific', 'value': 'protein bar'}, 'period': {'kind': 'this_week'}}
        ctx = {'day': '2026-11-14', 'city': 'Mumbai', 'keyword': 'other'}
        scope = assistant.resolve(intent, ctx, ['2026-11-14'], ['Mumbai'], ['protein bar', 'other'])
        self.assertEqual((scope['start'], scope['end']), ('2026-11-09', '2026-11-14'))
        self.assertEqual((scope['city'], scope['keyword']), ('Mumbai', 'protein bar'))
        intent['city'] = {'mode': 'all'}
        self.assertIsNone(assistant.resolve(intent, ctx, ['2026-11-14'], ['Mumbai'], ['protein bar', 'other'])['city'])
        intent['keyword'] = {'mode': 'specific', 'value': 'unknown'}
        with self.assertRaises(ValueError): assistant.resolve(intent, ctx, ['2026-11-14'], ['Mumbai'], ['protein bar', 'other'])

    def test_assistant_path_matches_service_with_model_interpretation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'db')
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.executescript("CREATE TABLE pages(day TEXT); CREATE TABLE stores(city TEXT); CREATE TABLE keywords(keyword TEXT); INSERT INTO pages VALUES('2026-11-14'); INSERT INTO stores VALUES('Mumbai'); INSERT INTO keywords VALUES('protein bar');")
            intent = {'operation': 'trend', 'metric': 'overall', 'city': {'mode': 'inherit'}, 'keyword': {'mode': 'inherit'}, 'period': {'kind': 'last_seven_days'}}
            out = assistant.answer('Trend?', path, fixture, {'day':'2026-11-14','city':'Mumbai','keyword':'protein bar'}, lambda *_: intent)
            self.assertEqual(out['evidence']['values'], dashboard(fixture, '2026-11-14', 'Mumbai', 'protein bar')['matched_trend'])


if __name__ == '__main__': unittest.main()
