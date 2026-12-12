"""Official US ETF holdings parser reused from BOX & RS v1.1.3."""
from io import BytesIO
import re
import numpy as np
import pandas as pd
import requests

URL='https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{}.xlsx'


def parse_ssga(raw, sector):
    f=pd.read_excel(BytesIO(raw),header=None,dtype=object)
    header=None; stamp=None
    for i,r in f.head(20).iterrows():
        vals=[str(v).strip().lower() for v in r]
        if 'ticker' in vals and ('name' in vals or 'security name' in vals):
            header=i; break
        for v in r:
            m=re.search(r'(?:as of|date)\s*:?\s*(.+)',str(v),re.I)
            candidates=[m.group(1)] if m else ([v] if isinstance(v,(pd.Timestamp,)) else [])
            if str(v).strip().lower() in ('date','as of','as of date'):
                candidates+=r.iloc[1:].tolist()
            for a in candidates:
                try:
                    t=pd.Timestamp(a)
                    if 2000<=t.year<=2100: stamp=t.date().isoformat()
                except Exception: pass
    if header is None: raise ValueError('公式ファイルの銘柄見出しを確認できません')
    f.columns=[str(v).strip().lower() for v in f.iloc[header]]; f=f.iloc[header+1:]
    name='name' if 'name' in f else 'security name'
    weight=next((c for c in f.columns if c in ('weight','weight (%)','weight %','% weight')),None)
    out=[]; excluded=[]
    for _,r in f.iterrows():
        t=str(r['ticker']).strip().upper(); nm=str(r[name]).strip()
        if t in ('NAN','NONE','','-') or not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,11}',t) or re.search(r'\b(cash|currency|future[s]?|swap|money market)\b',nm,re.I):
            if nm not in ('nan','None',''): excluded.append(nm)
            continue
        w=pd.to_numeric(str(r[weight]).replace('%','').replace(',',''),errors='coerce') if weight else np.nan
        out.append(dict(ticker=t.replace('.','-'),name=nm,sector=sector,weight=w,source_date=stamp or '不明'))
    if not out: raise ValueError('株式銘柄なし')
    a=pd.DataFrame(out)
    if a.ticker.duplicated().any(): raise ValueError('公式一覧に銘柄重複：要確認')
    # Percent vs fraction is not inferred. SSGA sheet Weight is typically percent;
    # retain weights only if aggregate is plausibly percent.
    if a.weight.isna().any() or (a.weight<0).any() or not 80<=a.weight.sum()<=105: a['weight']=np.nan
    return a,excluded


def official_us(sector):
    r=requests.get(URL.format(sector.lower()),timeout=25,headers={'User-Agent':'Mozilla/5.0'}); r.raise_for_status()
    return parse_ssga(r.content,sector)


from urllib.parse import urljoin
from bs4 import BeautifulSoup
JP_NAMES=['食品','エネルギー資源','建設・資材','素材・化学','医薬品','自動車・輸送機','鉄鋼・非鉄','機械','電機・精密','情報通信・サービスその他','電力・ガス','運輸・物流','商社・卸売','小売','銀行','金融（除く銀行）','不動産']
JP={f'{1617+i}.T':n for i,n in enumerate(JP_NAMES)}
US=dict(XLB='素材',XLC='通信サービス',XLE='エネルギー',XLF='金融',XLI='資本財',XLK='情報技術',XLP='生活必需品',XLRE='不動産',XLU='公益',XLV='ヘルスケア',XLY='一般消費財')
JPX='https://www.jpx.co.jp/markets/statistics-equities/misc/01.html'
JPX_FALLBACK='https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls'

def jpx_list(upload=None):
    if upload is None:
        resp=requests.get(JPX,timeout=20); resp.raise_for_status()
        soup=BeautifulSoup(resp.text,'html.parser')
        links=[urljoin(JPX,a.get('href','')) for a in soup.select('a[href]') if re.search(r'data_j\.xlsx?(?:\?|$)',a.get('href',''),re.I)]
        url=links[0] if links else JPX_FALLBACK
        r=requests.get(url,timeout=30); r.raise_for_status(); upload=r.content
    f=pd.read_excel(BytesIO(upload),dtype=str)
    f=f[f['市場・商品区分'].str.contains('内国株',na=False)].copy()
    f['ticker']=f['コード'].str.strip()+'.T'; f['name']=f['銘柄名']
    # Match JPX published 17-sector names, not guessed numeric codes.
    aliases={n.replace('・','').replace(' ','').replace('（','(').replace('）',')'):k for k,n in JP.items()}
    def map_sector(n):
        n=str(n).replace('・','').replace(' ','').replace('　','').replace('（','(').replace('）',')')
        return aliases.get(n,'')
    f['sector']=f['17業種区分'].map(map_sector)
    f['size']=pd.to_numeric(f['規模コード'],errors='coerce').fillna(9999) if '規模コード' in f else 9999
    if not f.sector.ne('').all():
        # Rows with no assigned industry are ineligible; unknown industry labels must not be silently remapped.
        unknown=f.loc[f.sector=='','17業種区分'].dropna().unique().tolist()
        if any(str(x) not in ('-','－','その他') for x in unknown): raise ValueError(f'未対応業種名: {unknown}')
    f=f[f.sector!=''].sort_values(['size','ticker'])
    if f.empty: raise ValueError('JPX業種分類の読み取り失敗')
    return f[['ticker','name','sector','size']].drop_duplicates('ticker'),str(f['日付'].iloc[0]) if '日付' in f else '不明'

