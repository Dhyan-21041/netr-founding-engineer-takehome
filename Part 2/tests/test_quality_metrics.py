import json
import os
import tempfile
import unittest
from unittest.mock import patch
from app import crawl, server
from app.dashboard import dashboard

class QualityMetricTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, 'test.db')
        self.crawl_patch = patch.object(crawl, 'DB', path)
        self.server_patch = patch.object(server, 'DB', path)
        self.crawl_patch.start(); self.server_patch.start(); crawl.setup()
        with crawl.db() as c:
            c.execute('INSERT INTO stores VALUES(?,?,?,?,?)', ('S1','Store','City',0,0))
            c.executemany('INSERT INTO keywords VALUES(?,?)', [('x',90),('y',10)])
    def tearDown(self):
        self.server_patch.stop(); self.crawl_patch.stop(); self.tmp.cleanup()
    def save(self, keyword, listings):
        day = '2026-11-14'
        response = {'store_id':'S1','keyword':keyword,'day':day,'page':1,'total':len(listings),'has_next':False,'results':listings}
        with crawl.db() as c:
            c.execute('INSERT INTO pages(store,keyword,day,page,status,total,has_next,raw) VALUES(?,?,?,?,?,?,?,?)', ('S1',keyword,day,1,'ok',len(listings),0,json.dumps(response)))
            for r in listings:
                c.execute('INSERT INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', ('S1',keyword,day,1,r['position'],r['product_id'],r['title'],r['brand'],r['price'],r['mrp'],int(r['in_stock']),int(r['sponsored'])))
    def listing(self, pos, brand, sponsored=False):
        return {'position':pos,'product_id':str(pos),'title':'item','brand':brand,'price':1,'mrp':1,'in_stock':True,'sponsored':sponsored}
    def test_overall_and_position_evidence_exclude_invalid_searches(self):
        self.save('x', [self.listing(1,'Peakfuel',True), self.listing(2,'Other')])
        r = server.report('2026-11-14')
        self.assertEqual(r['weighted_top8_share_percent']['overall'],50.0)
        self.assertEqual(r['coverage']['measured'],1)
        self.assertEqual(r['coverage']['expected'],2)
        self.assertEqual(r['ranking']['top3_present'],1)
        self.assertEqual(r['details'][0]['best_peakfuel_position'],1)
        self.assertEqual(r['details'][0]['best_peakfuel_sponsored'],True)
    def test_missing_sponsored_is_invalid(self):
        row = self.listing(1,'Peakfuel'); del row['sponsored']
        response={'store_id':'S1','keyword':'x','day':'2026-11-14','page':1,'total':1,'has_next':False,'results':[row]}
        with self.assertRaises(ValueError): crawl.validate(response,'S1','x','2026-11-14',1)
    def test_empty_search_and_pending_search_have_distinct_product_states(self):
        self.save('x', [])
        products=[{'product_id':'P1','name':'Product','keywords':['x','y']}]
        with patch.object(server, 'load_config', return_value=products):
            result=server.report('2026-11-14')
        states={item['keyword']:item['state'] for item in result['tracked_products']}
        self.assertEqual(states, {'x':'not_found_first_screen','y':'location_not_measured'})
        self.assertEqual(result['coverage']['valid_empty'],1)
        self.assertIsNone(result['weighted_top8_share_percent']['overall'])
        self.assertIsNone(result['weighted_top8_share_percent']['sponsored'])
    def test_weight_change_does_not_change_comparison(self):
        def row(weight, peak):
            return {'store_id':'S1','keyword':'x','store':'Store','city':'City','monthly_searches':weight,'organic_peakfuel':peak,'organic_slots':2,'sponsored_peakfuel':0,'sponsored_slots':0,'organic_brands':{'Peakfuel':peak},'sponsored_brands':{},'peakfuel_out_of_stock':[]}
        def report(day, keyword=None, city=None):
            data=[row(200,1),dict(row(100,0),store_id='S2')] if day=='2026-11-14' else [row(100,1),dict(row(100,0),store_id='S2')]
            return {'day':day,'details':data,'coverage':{'measured':2,'expected':2,'valid_empty':0},'weighted_top8_share_percent':{'organic':0,'sponsored':None}}
        out=dashboard(report,'2026-11-14')
        self.assertEqual(out['comparison']['organic']['change_pp'],0)

if __name__ == '__main__': unittest.main()
