import datetime as dt
import unittest, json, urllib.error, io
from unittest.mock import patch, Mock
import evening_source as es

DAY = "2026-10-28"
NOW = dt.datetime.fromisoformat(DAY+"T21:10:00+09:00")

def fixture():
    return dict(hasNext=True, items=[dict(localTradedAt=str(NOW.date()-dt.timedelta(days=i)),
        krx=dict(closingPrice="105",regularMarketClosingPrice="101",tradingVolume="200",
                 foreignNetVolume="-3",organizationNetVolume="0")) for i in range(20)])

def missing(code=404):
    return urllib.error.HTTPError('https://stock.naver.com/',code,'test',{},io.BytesIO(b'missing'))

class Safety(unittest.TestCase):
    def test_no_bad_alternate(self):
        for k,v in [('foreignNetVolume',None),('organizationNetVolume',''),('closingPrice',0),('tradingVolume',False)]:
            obj=fixture()
            obj['items'][5]['krx'][k]=v
            with self.assertRaises(ValueError):es.check_alternate(obj,'005930',DAY)
        for idx in (0,7):
            obj=fixture()
            obj['items'][idx]['localTradedAt']=obj['items'][idx+1]['localTradedAt']
            with self.assertRaises(ValueError):es.check_alternate(obj,'005930',DAY)
        with self.assertRaises(RuntimeError):es.window_day(NOW.replace(hour=22))
        self.assertFalse(es.was_404(RuntimeError('404')))
        self.assertFalse(es.was_404(missing(429)))

    def test_archive_price_and_fallback(self):
        import shared_history_archive as h
        import tempfile,pathlib,gzip
        from test_shared_history_archive import PRICE
        for status in [200,404,403]:
            def get(url):
                if 'fchart' in url:return PRICE
                if '/paged?' in url and status!=200:raise missing(status)
                return json.dumps(fixture()).encode()
            with tempfile.TemporaryDirectory() as d, patch.object(es,'window_day',return_value=DAY):
                m=Mock(side_effect=get)
                r=h.collect_ticker('005930',DAY,DAY,d,get=m,evening=True)
                self.assertEqual(m.call_count,3 if status==404 else 2)
                if status==403:
                    self.assertEqual(r['prices_rows'],0)
                    continue
                self.assertEqual(r['chart_close_reference'],21)
                self.assertEqual(r['regular_close_reference'],101)
                path=pathlib.Path(d)/'005930'/'prices.jsonl.gz'
                self.assertEqual(json.loads(gzip.decompress(path.read_bytes()))['close'],105)
                self.assertEqual(r['price_flow_close_mismatches'],1)
