import datetime as dt,gzip,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import shared_history_archive as h

PRICE=b'<protocol><chartdata><item data="20230102|10|12|9|11|100"/><item data="20261028|20|22|19|21|200"/></chartdata></protocol>'
def flow(day,**kw):
 r={'localTradedAt':day,'krx':{'closingPrice':'21','tradingVolume':'200','foreignNetVolume':'-10','organizationNetVolume':'0'},'nxt':{'foreignNetVolume':'999'}};r['krx'].update(kw);return r

class HistoryArchiveTests(unittest.TestCase):
 def test_scheduled_collection_outside_window_makes_zero_source_requests(self):
  for hour in (4,20,23):
   now=dt.datetime(2026,11,19,hour,30,tzinfo=h.TZ)
   with tempfile.TemporaryDirectory() as tmp,patch.object(h.dt,'datetime',wraps=dt.datetime) as clock,patch.object(h,'get_bytes') as fetch:
    clock.now.return_value=now
    with self.assertRaisesRegex(RuntimeError,'OUTSIDE_COLLECTION_WINDOW'):
     h.collect('2026-11-19','2026-11-19',tmp,enforce_window=True)
    fetch.assert_not_called()
    guard=json.loads((Path(tmp)/'collection_window_guard.json').read_text())
    self.assertEqual(guard['source_requests_sent'],0);self.assertEqual(guard['status'],'BLOCKED')
 def test_window_is_timezone_aware_same_day_and_has_exact_bounds(self):
  for stamp in ('2026-11-19T21:00:00+09:00','2026-11-19T22:00:00+09:00','2026-11-19T12:30:00+00:00'):
   h.require_evening_window(dt.datetime.fromisoformat(stamp),'2026-11-19')
  for stamp in ('2026-11-19T20:59:59+09:00','2026-11-19T22:00:01+09:00','2026-11-20T21:30:00+09:00','2026-11-19T21:30:00'):
   with self.assertRaises((RuntimeError,ValueError)):h.require_evening_window(dt.datetime.fromisoformat(stamp),'2026-11-19')
 def test_crossing_deadline_prevents_next_request_and_cannot_report_collection_success(self):
  now=dt.datetime(2026,11,19,21,59,tzinfo=h.TZ);late=now+dt.timedelta(minutes=2)
  with tempfile.TemporaryDirectory() as tmp,patch.object(h.dt,'datetime',wraps=dt.datetime) as clock,patch.object(h,'get_bytes') as fetch:
   clock.now.side_effect=[now,now,late,late,late,late]
   summary=h.collect('2026-11-19','2026-11-19',tmp,['005930'],enforce_window=True)
   fetch.assert_not_called();self.assertFalse(summary['collection_window_pass'])
   self.assertEqual(summary['available_history'],0)
 def test_prices_date_range_and_no_money_estimation(self):
  rows,dates=h.parse_prices(PRICE,'2023-01-01','2026-10-28');self.assertEqual(len(rows),2);self.assertIsNone(rows[0]['trading_value']);self.assertEqual(rows[0]['date'],'2023-01-02')
 def test_xml_korean_encoding(self):
  raw=('<?xml version="1.0" encoding="euc-kr"?><protocol name="삼성"><item data="20230102|10|12|9|11|100"/></protocol>').encode('euc-kr')
  self.assertEqual(len(h.parse_prices(raw,'2023-01-01','2026-10-28')[0]),1)
 def test_prices_reject_duplicate_negative_future(self):
  for data in [PRICE.replace(b'20261028',b'20230102'),PRICE.replace(b'|200',b'|-200'),PRICE.replace(b'20261028',b'20990101')]:
   with self.assertRaises(ValueError):h.parse_prices(data,'2023-01-01','2026-10-28')
 def test_historical_end_filters_later_observations(self):
  rows,_=h.parse_prices(PRICE,'2023-01-01','2024-01-01');self.assertEqual(len(rows),1)
 def test_krx_only_signed_zero_missing(self):
  r,_,_=h.parse_flows({'items':[flow('2026-10-28')],'hasNext':False},'005930','2023-01-01','2026-10-28')
  self.assertEqual(r[0]['foreign_net_buy_quantity'],-10);self.assertEqual(r[0]['institution_net_buy_quantity'],0);self.assertIsNone(r[0]['individual_net_buy_quantity'])
 def test_no_nxt_fallback(self):
  x=flow('2026-10-28');x['krx']=None;r,_,_=h.parse_flows({'items':[x],'hasNext':False},'005930','2023-01-01','2026-10-28');self.assertEqual(r,[])
 def test_flow_schema_ticker_date_guards(self):
  for x in [{'items':[]},{'items':[dict(flow('2099-01-01'))],'hasNext':False},{'items':[dict(flow('2026-10-28'),itemCode='000660')],'hasNext':False}]:
   with self.assertRaises(ValueError):h.parse_flows(x,'005930','2023-01-01','2026-10-28')
 def fetch(self,url):
  if 'fchart' in url:return PRICE
  if 'index=0' in url:return json.dumps({'items':[flow('2026-10-28')],'hasNext':True}).encode()
  return json.dumps({'items':[flow('2023-01-02')],'hasNext':False}).encode()
 def test_paginated_history_preserved_and_compressed(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=h.collect_ticker('005930','2023-01-01','2026-10-28',tmp,get=self.fetch)
   self.assertEqual(r['status'],'AVAILABLE_HISTORY_ARCHIVED');self.assertEqual(r['flows_rows'],2);self.assertEqual(r['flow_pages'],2)
   self.assertEqual(gzip.decompress((Path(tmp)/'005930/price.raw.gz').read_bytes()),PRICE)
   with self.assertRaises(ValueError):h.collect_ticker('005930','2023-01-01','2026-10-28',tmp,get=self.fetch)
 def test_repeating_pagination_is_error_not_complete(self):
  def repeated(url):return PRICE if 'fchart' in url else json.dumps({'items':[flow('2026-10-28')],'hasNext':True}).encode()
  with tempfile.TemporaryDirectory() as tmp:
   r=h.collect_ticker('005930','2023-01-01','2026-10-28',tmp,get=repeated);self.assertEqual(r['status'],'PARTIAL_OR_MISSING');self.assertIn('flow',r['errors'])
 def test_page_bound_and_source_error_remain_partial(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=h.collect_ticker('005930','2023-01-01','2026-10-28',tmp,get=self.fetch,max_pages=1);self.assertFalse(r['flow_range_boundary_reached']);self.assertEqual(r['status'],'PARTIAL_OR_MISSING')
 def test_bounds_and_no_operating_outputs(self):
  with tempfile.TemporaryDirectory() as tmp:
   with self.assertRaises(ValueError):h.collect('2022-01-01','2026-10-28',tmp,['005930'])
   with self.assertRaises(ValueError):h.collect('2023-01-01','2026-10-28',tmp,['005930'],workers=10)
   r=h.collect_ticker('005930','2023-01-01','2026-10-28',tmp,get=self.fetch)
   self.assertFalse(r['prediction_eligible']);self.assertEqual(r['orders_sent'],0);self.assertFalse((Path(tmp)/'v2_research_ledger').exists())

if __name__=='__main__':unittest.main()


def _claim_worker(dbfile, owner, phase='collect', fail=False, **override):
    import sqlite3
    from evening_claim import execute_once
    now = dt.datetime.fromisoformat('2026-12-11T12:00:00+00:00')

    def action(deadline):
        with open(dbfile+'.calls','a') as calls:
            calls.write(phase+' '+owner+'\n')
        if fail:
            raise TimeoutError('Lost response')

    options = dict(repo='v1', workflow='evening', day=dt.date(2026,12,11),
                   phase=phase, owner=owner, sessions={dt.date(2026,12,11)},
                   clock=lambda:now, budget_seconds=900, action=action, test_sqlite=True)
    options.update(override)
    return execute_once(lambda:sqlite3.connect(dbfile), **options)


class EveningProtectionTests(unittest.TestCase):
    def test_no_retry_after_deadline(self):
        now = dt.datetime(2026,11,19,21,59,59,tzinfo=h.TZ)
        with patch.object(h.dt,'datetime',wraps=dt.datetime) as clock, \
             patch.object(h.urllib.request,'urlopen',side_effect=TimeoutError) as net, \
             patch.object(h.time,'sleep'), patch.object(h,'preserve_failure') as log:
            clock.now.side_effect=[now,now+dt.timedelta(seconds=3)]
            with self.assertRaisesRegex(RuntimeError,'OUTSIDE_COLLECTION_WINDOW'):
                h.get_bytes('https://example.invalid',window_day='2026-11-19')
            self.assertEqual(net.call_count,1)
            self.assertEqual(net.call_args.kwargs['timeout'],1)
            log.assert_called_once()

    def setUp(self):
        import sqlite3
        from evening_claim import DDL
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=tmp.name+'/claims.db'
        db=sqlite3.connect(self.path)
        db.execute(DDL)
        db.close()

    def test_concurrent_schedule_and_fallback(self):
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=4) as pool:
            for phase in ('send','collect'):
                results=[pool.submit(_claim_worker,self.path,str(i),phase) for i in range(12)]
                self.assertEqual(sum(x.result() for x in results),1)
        self.assertEqual(len(Path(self.path+'.calls').read_text().splitlines()),2)

    def test_crash_or_lost_reply_no_retry(self):
        for phase in ('send','collect'):
            with self.assertRaises(TimeoutError):
                _claim_worker(self.path,'first',phase,True)
            self.assertFalse(_claim_worker(self.path,'restart',phase))

    def test_insufficient_budget_holiday_date_and_post_commit_deadline(self):
        for kwargs in [dict(sessions=set()),dict(budget_seconds=None),dict(budget_seconds=0),
                       dict(clock=lambda:dt.datetime.fromisoformat('2026-12-11T15:00:00+00:00'))]:
            self.assertFalse(_claim_worker(self.path,'blocked',**kwargs))
        times=iter(dt.datetime.fromisoformat('2026-12-11T'+s+'+00:00') for s in ('12:00:00','12:45:00'))
        self.assertFalse(_claim_worker(self.path,'late',clock=lambda:next(times)))
        self.assertFalse(_claim_worker(self.path,'restart'))
        self.assertFalse(Path(self.path+'.calls').exists())
