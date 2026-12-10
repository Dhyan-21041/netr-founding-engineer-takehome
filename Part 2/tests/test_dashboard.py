import unittest
from app.dashboard import dashboard


def row(store, organic, brands, volume=100):
    return {'store_id':store, 'store':store, 'city':'City', 'keyword':'protein bar',
            'monthly_searches':volume, 'organic_peakfuel':organic, 'organic_slots':4,
            'sponsored_peakfuel':0, 'sponsored_slots':0, 'organic_brands':brands,
            'sponsored_brands':{}, 'peakfuel_out_of_stock':[]}


def report_for(day, keyword=None, city=None):
    rows = {'2026-11-14':[row('A',1,{'Peakfuel':1,'Brawn':3}),row('B',4,{'Peakfuel':4})],
            '2026-11-13':[row('A',2,{'Peakfuel':2,'Brawn':2}),row('C',0,{'Brawn':4})]}.get(day,[])
    return {'day':day,'details':rows,'coverage':{'measured':len(rows),'expected':3,'valid_empty':0},
            'weighted_top8_share_percent':{'organic':50 if rows else None,'sponsored':None}}


class DashboardTests(unittest.TestCase):
    def test_compares_only_matched_searches_and_attributes_competitor_context(self):
        result=dashboard(report_for,'2026-11-14')
        self.assertEqual(result['comparison']['matched'],1)
        self.assertEqual(result['comparison']['organic']['current'],25)
        self.assertEqual(result['comparison']['organic']['previous'],50)
        self.assertEqual(result['comparison']['organic']['change_pp'],-25)
        self.assertIsNone(result['comparison']['sponsored']['change_pp'])
        self.assertEqual(result['losses'][0]['competitor_gain'],{'brand':'Brawn','slots':1})
        self.assertEqual(result['competitors'][0]['organic'],37.5)

    def test_no_matched_searches_is_not_a_zero_change(self):
        result=dashboard(report_for,'2026-11-13')
        self.assertEqual(result['comparison']['matched'],0)
        self.assertIsNone(result['comparison']['organic']['change_pp'])
        self.assertEqual(result['losses'],[])


if __name__ == '__main__': unittest.main()

class LensAndTrendTests(unittest.TestCase):
    def test_rank_only_drop_and_comparable_seven_day_trend(self):
        def make(store, position, volume):
            result = row(store, 1, {'Peakfuel': 1, 'Brawn': 3}, volume)
            result.update(best_peakfuel_position=position, best_peakfuel_sponsored=False,
                          first_screen=[{'position': position, 'brand': 'Peakfuel', 'sponsored': False,
                                         'in_stock': True, 'product_id': 'P1', 'title': 'Bar'}])
            return result
        def report(day, keyword=None, city=None):
            position = 5 if day == '2026-11-14' else 2
            rows = [make('A', position, 100 if day == '2026-11-14' else 5)]
            if day != '2026-11-09':
                rows.append(make('B', 1, 300))
            return {'day': day, 'details': rows, 'coverage': {'measured':len(rows), 'expected':2, 'valid_empty':0},
                    'weighted_top8_share_percent': {'organic':25, 'sponsored':None}}
        result = dashboard(report, '2026-11-14')
        self.assertEqual(result['lens'][0]['kind'], 'ranking_drop')
        self.assertEqual(result['lens'][0]['previous']['best_peakfuel_position'], 2)
        self.assertEqual(result['lens'][0]['current']['best_peakfuel_position'], 5)
        self.assertEqual(result['matched_trend']['matched'], 1)
        self.assertEqual(len(result['matched_trend']['points']), 7)
        self.assertTrue(all(point['overall'] == 25 for point in result['matched_trend']['points']))

    def test_missing_day_makes_full_trend_unavailable(self):
        def report(day, keyword=None, city=None):
            return {'error': 'missing'} if day == '2026-11-10' else report_for(day, keyword, city)
        result = dashboard(report, '2026-11-14')
        self.assertIsNone(result['matched_trend']['matched'])
        self.assertEqual(result['matched_trend']['points'], [])

class StockGroupingTests(unittest.TestCase):
    def test_groups_product_store_and_orders_by_highest_keyword_volume(self):
        def report(day, keyword=None, city=None):
            rows = []
            for keyword_name, volume, product in [('first', 10, 'P1'), ('second', 50, 'P1'), ('third', 20, 'P2')]:
                r = row('A', 1, {'Peakfuel': 1}, volume)
                r['keyword'] = keyword_name
                r['first_screen'] = [{'position': 2, 'brand': 'Peakfuel', 'in_stock': False,
                                      'product_id': product, 'title': product, 'sponsored': False}]
                rows.append(r)
            return {'day': day, 'details': rows, 'coverage': {'measured':3, 'expected':3, 'valid_empty':0},
                    'weighted_top8_share_percent': {'organic':25, 'sponsored':None}}
        result = dashboard(report, '2026-11-14')
        self.assertEqual([item['product_id'] for item in result['stock']], ['P1', 'P2'])
        self.assertEqual(result['stock'][0]['monthly_searches'], 50)
        self.assertEqual(len(result['stock'][0]['keywords']), 2)
