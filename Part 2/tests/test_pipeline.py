import json, os, tempfile, unittest
from unittest.mock import patch
from app import crawl, server, quality

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=os.path.join(self.tmp.name,'test.db')
        self.patch1=patch.object(crawl,'DB',self.path); self.patch2=patch.object(server,'DB',self.path); self.patch1.start(); self.patch2.start(); crawl.setup()
    def tearDown(self): self.patch1.stop(); self.patch2.stop(); self.tmp.cleanup()
    def test_rejects_soft_success_and_store_mismatch_but_accepts_empty(self):
        empty={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':0,'has_next':False,'results':[]}
        crawl.validate(empty,'S1','x','2026-11-01',1)
        with self.assertRaises(ValueError): crawl.validate({k:v for k,v in empty.items() if k!='total'},'S1','x','2026-11-01',1)
        with self.assertRaises(ValueError): crawl.validate(empty,'S2','x','2026-11-01',1)
    def test_measurement_does_not_treat_missing_as_zero(self):
        with crawl.db() as c:
            c.execute('INSERT INTO stores VALUES(?,?,?,?,?)',('S1','One','City',0,0)); c.executemany('INSERT INTO keywords VALUES(?,?)',[('x',100),('y',10)])
            c.executemany('INSERT INTO pages(store,keyword,day,page,status,total) VALUES(?,?,?,?,?,?)',[('S1','x','2026-11-01',1,'ok',2),('S1','y','2026-11-01',1,'failed',None)])
            c.executemany('INSERT INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',[('S1','x','2026-11-01',1,1,'P1','Product','Peakfuel',10,10,0,0),('S1','x','2026-11-01',1,2,'P2','Other','Brawn',10,10,1,0)])
            raw={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':2,'has_next':False,'results':[{'position':1,'product_id':'P1','title':'Product','brand':'Peakfuel','price':10,'mrp':10,'in_stock':False,'sponsored':False},{'position':2,'product_id':'P2','title':'Other','brand':'Brawn','price':10,'mrp':10,'in_stock':True,'sponsored':False}]}
            c.execute('UPDATE pages SET raw=?,has_next=0 WHERE store=? AND keyword=?',(json.dumps(raw),'S1','x'))
        result=server.report('2026-11-01'); self.assertEqual(result['coverage']['measured'],1); self.assertEqual(result['coverage']['unmeasured'],1); self.assertEqual(result['weighted_top8_share_percent']['organic'],50); self.assertIsNone(result['weighted_top8_share_percent']['sponsored']); self.assertEqual(result['out_of_stock_observations'],1)
        with crawl.db() as c: c.execute("UPDATE results SET brand='Peakfuel' WHERE product_id='P2'")
        result=server.report('2026-11-01'); self.assertEqual(result['coverage']['measured'],0); self.assertIsNone(result['weighted_top8_share_percent']['organic'])
        checked=quality.assess(self.path); self.assertEqual(checked['incomplete_searches'],2)
    def test_page_commit_and_resume(self):
        with crawl.db() as c: c.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES(?,?,?,?,?)',('S1','x','2026-11-01',1,'pending'))
        response={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':0,'has_next':False,'results':[]}
        with patch.object(crawl,'get',return_value=response): self.assertTrue(crawl.collect(('S1','x','2026-11-01',1)))
        with crawl.db() as c: self.assertEqual(c.execute('SELECT status,total FROM pages').fetchone(),('ok',0))

    def test_missing_continuation_is_incomplete(self):
        with crawl.db() as c:
            c.execute('INSERT INTO stores VALUES(?,?,?,?,?)',('S1','One','City',0,0))
            c.execute('INSERT INTO keywords VALUES(?,?)',('x',100))
            c.execute('INSERT INTO pages(store,keyword,day,page,status) VALUES(?,?,?,?,?)',('S1','x','2026-11-01',1,'pending'))
        rows=[{'position':i,'product_id':str(i),'title':'Product','brand':'Peakfuel','price':10,'mrp':10,'in_stock':True,'sponsored':False} for i in range(1,9)]
        response={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':9,'has_next':True,'results':rows}
        with patch.object(crawl,'get',return_value=response): self.assertTrue(crawl.collect(('S1','x','2026-11-01',1)))
        result=quality.assess(self.path)
        self.assertEqual(result['valid_first_pages'],1)
        self.assertEqual(result['complete_searches'],0)
        self.assertEqual(result['incomplete_searches'],1)
        self.assertIn('pending',result['issues'][0]['issues'][0])
        report = server.report('2026-11-01')
        self.assertEqual(report['coverage']['measured'], 1)
        self.assertEqual(report['coverage']['full_search_complete'], 0)
        self.assertEqual(report['coverage']['full_search_incomplete'], 1)
        self.assertEqual(report['weighted_top8_share_percent']['overall'], 100)

    def test_report_counts_an_unscheduled_search_as_unmeasured(self):
        with crawl.db() as c:
            c.execute('INSERT INTO stores VALUES(?,?,?,?,?)',('S1','One','City',0,0))
            c.executemany('INSERT INTO keywords VALUES(?,?)',[('x',100),('y',10)])
            response={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':0,'has_next':False,'results':[]}
            c.execute('INSERT INTO pages(store,keyword,day,page,status,total,has_next,raw) VALUES(?,?,?,?,?,?,?,?)',('S1','x','2026-11-01',1,'ok',0,0,json.dumps(response)))
        result=server.report('2026-11-01')
        self.assertEqual(result['coverage']['expected'],2)
        self.assertEqual(result['coverage']['measured'],1)
        self.assertEqual(result['coverage']['unmeasured'],1)
        self.assertEqual(result['coverage']['valid_empty'],1)
        self.assertEqual(quality.assess(self.path)['incomplete_searches'],1)

    def test_rejects_invalid_product_values(self):
        data={'store_id':'S1','keyword':'x','day':'2026-11-01','page':1,'total':1,'has_next':False,'results':[{'position':1,'product_id':[], 'title':'A','brand':'Peakfuel','price':1,'mrp':1,'in_stock':True,'sponsored':False}]}
        with self.assertRaises(ValueError): crawl.validate(data,'S1','x','2026-11-01',1)
        data['results'][0]['product_id']='P1'; data['results'][0]['price']=float('nan')
        with self.assertRaises(ValueError): crawl.validate(data,'S1','x','2026-11-01',1)

if __name__=='__main__': unittest.main()
