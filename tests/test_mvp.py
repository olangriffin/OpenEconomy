import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import store
import app as web
from fastapi.testclient import TestClient
class MVPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite3';original=store.connect
        self.patches=[patch('store.connect',side_effect=lambda:original(self.path)),patch('app.connect',side_effect=lambda:original(self.path))]
        for p in self.patches:p.start()
        with original(self.path) as c:store.init(c)
        self.sample=[{'company_num':123,'company_name':'Example Cork Ltd','company_status':'Normal','company_address_4':'Co. Cork','nace_v2_code':6201,'company_reg_date':'2020-01-01'}, {'company_num':456,'company_name':'Example Unknown Ltd','company_status':'Normal','company_address_4':'Unmatched address'}]
    def tearDown(self):
        for p in self.patches:p.stop()
        self.tmp.cleanup()
    def seed(self):
        with patch('store.records',return_value=iter(self.sample)):store.sync_companies(2)
    def test_import_and_queries(self):
        self.seed()
        with TestClient(web.app) as c:
            self.assertEqual(c.get('/api/meta').json()['coverage'],'limited sample')
            self.assertEqual(c.get('/api/companies').json()['total'],2)
            self.assertEqual(c.get('/api/companies?county=Cork').json()['total'],1)
            self.assertEqual(c.get('/api/companies?q=123').json()['items'][0]['county'],'Cork')
            self.assertEqual(c.get('/api/companies?q=%25').json()['total'],0)
            self.assertEqual(c.get('/api/companies?limit=1&page=2').json()['items'][0]['id'],'456')
            x=c.get('/api/companies/123').json();self.assertEqual(x['financials'],[]);self.assertNotIn('address',x)
            self.assertEqual(c.get('/api/companies/unknown').status_code,404)
            self.assertEqual(c.get('/').status_code,200)
    def test_failed_snapshot_preserves_data(self):
        self.seed()
        def fail(*args):
            yield self.sample[0]
            raise RuntimeError('network')
        with patch('store.records',side_effect=fail):
            with self.assertRaises(RuntimeError):store.sync_companies()
        with TestClient(web.app) as c:self.assertEqual(c.get('/api/companies').json()['total'],2)
    def test_financial_import_and_filings(self):
        self.seed()
        with patch('store.request',return_value={'resources':[{'id':'test','datastore_active':True,'format':'CSV'}]}),patch('store.records',return_value=iter([{'company_num':123,'submission_num':'1','submissions_accounts_to_date':'2024-12-31','file_name':'example.pdf'}])):store.sync_filings(1)
        f=Path(self.tmp.name)/'verified.csv';f.write_text('company_id,period_end,currency,revenue,profit,source\n123,2024-12-31,EUR,1200000,,test filing\n');store.import_financials(f)
        with TestClient(web.app) as c:
            x=c.get('/api/companies/123').json();self.assertEqual(x['financials'][0]['revenue'],1200000);self.assertIsNone(x['financials'][0]['profit']);self.assertEqual(len(x['filings']),1)
    def test_unknown_county(self):
        self.assertIsNone(store.county({'company_address_4':'Baker Street'}));self.assertEqual(store.county({'company_address_3':'Dublin 2'}),'Dublin')
        self.assertEqual(store.sector('6201'),'Information & communications')
if __name__=='__main__':unittest.main()
