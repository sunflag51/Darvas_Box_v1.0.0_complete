import unittest
import pandas as pd
import numpy as np
from darvas import *
from universe import parse_ssga
from io import BytesIO
from pathlib import Path
import zipfile

def sample():
    hi=[110,109,108,107,106,107,108,109,109,112,108,114,113,112,111,110,111,112,113,114,115]; lo=[100,99,99,99,95,96,97,98,99,100,99,104,103,102,101,100,101,102,103,104,105]; c=[(h+l)/2 for h,l in zip(hi,lo)]; c[9]=111
    return pd.DataFrame(dict(Open=c,High=hi,Low=lo,Close=c,Volume=1000),index=pd.bdate_range('2025-01-01',periods=len(hi)))
class Tests(unittest.TestCase):
    def test_fixed_and_no_lookahead(self):
        d=sample(); h=walk(d); self.assertTrue(h.top.iloc[:7].isna().all()); self.assertEqual(h.status.iloc[7],READY); self.assertEqual(h.top.iloc[7],110); self.assertEqual(h.bottom.iloc[7],95); self.assertEqual(h.status.iloc[9],UP)
        for n in range(1,len(d)+1):
            a,b=walk(d.iloc[:n]).astype(object),h.iloc[:n].astype(object); pd.testing.assert_frame_equal(a.where(a.notna(),'__missing__'),b.where(b.notna(),'__missing__'),check_dtype=False)
    def test_higher_and_floor(self):
        h=walk(sample()); self.assertEqual(h.status.iloc[18],HIGHER); self.assertEqual(h.protective_floor.iloc[18],100); self.assertEqual(h.status.iloc[20],FAILED); self.assertEqual(h.protective_floor.iloc[20],100)
    def test_both(self):
        d=sample(); d.iloc[9,d.columns.get_loc('Low')]=94; h=walk(d); self.assertEqual(h.status.iloc[9],BOTH); self.assertTrue(pd.isna(h.protective_floor.iloc[9]))
    def test_down(self):
        d=sample(); d.iloc[8,d.columns.get_loc('Low')]=94; self.assertEqual(walk(d).status.iloc[8],DOWN)
    def test_equal_resets(self):
        d=sample(); d.iloc[2,d.columns.get_loc('High')]=110; self.assertEqual(walk(d).event.iloc[3],'')
    def test_intraday_return_is_distinct(self):
        d=sample(); d.iloc[9,d.columns.get_loc('Close')]=108; h=walk(d); self.assertEqual(h.status.iloc[9],FAILED); self.assertTrue(h.intraday_break.iloc[9]); self.assertFalse(h.close_break.iloc[9])
    def test_quality(self):
        dates=pd.bdate_range('2023-01-01',periods=504); d=pd.DataFrame(dict(Open=100,High=101,Low=99,Close=100,Volume=1000),index=dates)
        self.assertEqual(len(checked(d,dates,dates[-1])),504)
        for bad in [d.drop(dates[2]),d.iloc[:-1],d.assign(Volume=0)]:
            with self.assertRaises(ValueError): checked(bad,dates,dates[-1])
        members=pd.DataFrame([dict(ticker='A',name='A',sector='XLC'),dict(ticker='B',name='B',sector='XLC')]); t,h=screen(members,{'A':d},{'B':'失敗'},dates,dates[-1],'SPY'); self.assertEqual(len(t),2); self.assertEqual(t.iloc[1].status,UNKNOWN); self.assertIn('A',h)
    def test_official_parser(self):
        b=BytesIO(); pd.DataFrame([['As of','2026-12-10',None],['Ticker','Name','Weight'],['META','Meta',99],['','Cash',1]]).to_excel(b,index=False,header=False); a,e=parse_ssga(b.getvalue(),'XLC'); self.assertEqual(a.ticker.tolist(),['META']); self.assertIn('Cash',e)
    def test_legacy_fixture(self):
        p=Path(__file__).parent/'sample'/'box113_darvas_final_2026-12-11.zip'
        with zipfile.ZipFile(p) as z: t=pd.read_csv(z.open('darvas_final_all.csv')); self.assertEqual(len(t),23); self.assertEqual(len(pd.read_csv(z.open('darvas_final_candidates.csv'))),0)
if __name__=='__main__': unittest.main()
