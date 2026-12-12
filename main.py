from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from io import BytesIO
import zipfile
import re
import pandas as pd
import numpy as np
import streamlit as st
import yfinance as yf
import pandas_market_calendars as mcal
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from universe import US,JP,official_us,jpx_list
from price_data import acquire
from copy_ui import consultation
from darvas import *

VERSION='1.0.0'; BASE=Path(__file__).parent
st.set_page_config(page_title='Darvas BOX 専用版',layout='wide')
st.title('Darvas BOX 専用版 v'+VERSION)
st.caption('研究用・原典重視の日足近似。売買指示・自動発注なし。')
mode=st.radio('データ',['新規分析','旧版の結果ZIPを読む','保存日足ZIPを再計算'],horizontal=True)

def csv(x): return x.to_csv(index=False).encode('utf-8-sig')
def pack(files):
    b=BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items(): z.writestr(k,v)
    return b.getvalue()

def read_zip(upload):
    z=zipfile.ZipFile(BytesIO(upload.getvalue()))
    if sum(i.file_size for i in z.infolist())>250_000_000: raise ValueError('展開サイズが大きすぎます')
    return z

def graph(h,t,days):
    x=h.tail(days); fig=make_subplots(rows=2,cols=1,shared_xaxes=True,row_heights=[.76,.24],vertical_spacing=.04)
    fig.add_trace(go.Candlestick(x=x.index,open=x.Open,high=x.High,low=x.Low,close=x.Close,increasing_line_color='#dc2626',decreasing_line_color='#15803d',name='日足'),row=1,col=1)
    for i,g in x.dropna(subset=['box_id']).groupby('box_id'):
        # All visible segments begin on confirmation date or later; never backpaint.
        start=g.index[0]; end=g.index[-1]+pd.Timedelta(hours=15)
        fig.add_shape(type='rect',x0=start-pd.Timedelta(hours=8),x1=end,y0=g.bottom.iloc[0],y1=g.top.iloc[0],line=dict(color='#2563eb',width=1.6),fillcolor='rgba(37,99,235,.12)',layer='below',row=1,col=1)
    fig.add_trace(go.Scatter(x=x.index,y=x.protective_floor,mode='lines',line=dict(color='#7c3aed',dash='dot',shape='hv'),name='参考リスク床（仮想）',connectgaps=False),row=1,col=1)
    for ev,color in [(UP,'#dc2626'),(FAILED,'#d97706'),(DOWN,'#15803d'),(BOTH,'#64748b'),(LOST,'#15803d')]:
        q=x[x.event==ev];
        if len(q): fig.add_trace(go.Scatter(x=q.index,y=q.Close,mode='markers',marker=dict(color=color,size=9),name=ev),row=1,col=1)
    fig.add_trace(go.Bar(x=x.index,y=x.Volume,marker_color=np.where(x.Close>=x.Open,'#dc2626','#15803d'),name='出来高'),row=2,col=1)
    fig.update_layout(template='plotly_white',height=560,title=t,legend=dict(orientation='h'),xaxis_rangeslider_visible=False)
    return fig

if mode=='旧版の結果ZIPを読む':
    up=st.file_uploader('v1.1.3等の darvas_final_all.csv を含むZIP',type='zip')
    if up:
        try:
            with read_zip(up) as z: a=pd.read_csv(z.open('darvas_final_all.csv')); note=z.read('study.txt').decode('utf-8-sig') if 'study.txt' in z.namelist() else '元の集計条件不明'
            st.warning('旧版判定の閲覧のみ。日足がないため、新方式で再計算していません。')
            st.text(note); st.dataframe(a,hide_index=True)
            consultation(st,'旧版相談コピー',note+'\n'+a.head(20).to_csv(index=False),'全件は元のZIPを添付')
        except Exception as e: st.error(str(e))
    st.stop()
region=st.radio('市場',['米国株','日本株'],horizontal=True); japan=region=='日本株'; names=JP if japan else US; bench='1306.T' if japan else 'SPY'
cal=mcal.get_calendar('JPX' if japan else 'NYSE'); tz=ZoneInfo('Asia/Tokyo' if japan else 'America/New_York'); now=datetime.now(tz)
sched=cal.schedule(start_date=now.date()-timedelta(days=20),end_date=now.date()); done=sched[sched.market_close+pd.Timedelta(minutes=30)<=pd.Timestamp(now)]; latest=done.index[-1].date()
if mode=='新規分析':
    asof=st.date_input('株価基準日（確定足）',latest,max_value=latest)
    source=st.radio('対象一覧',['公式業種一覧','旧版同梱の少数監視リスト','手持ち銘柄CSV'],horizontal=True)
    chosen=st.multiselect('業種（全選択可）',list(names),default=['1626.T'] if japan else ['XLC'],format_func=lambda s:f'{s} {names[s]}')
    upload=st.file_uploader('ticker,name,sector のCSV',type='csv') if source=='手持ち銘柄CSV' else None
    st.caption('米国公式＝ETF保有一覧、日本公式＝JPX17業種（ETF実保有ではない）。過去基準日に現在の一覧を使う場合、当時の構成とは限りません。日本株全業種は数千件になるため、最初は1業種を推奨。')
else:
    up=st.file_uploader('専用版が出力した日足ZIP',type='zip')
    if up is None: st.stop()
    try:
        with read_zip(up) as z:
            meta=pd.read_csv(z.open('metadata.csv')).iloc[0]; asof=pd.Timestamp(meta['date']).date();
            if meta['region']!=region or asof>latest: raise ValueError('市場選択または保存基準日を確認してください')
            members=pd.read_csv(z.open('members.csv'),dtype={'ticker':str}); chosen=members.sector.unique().tolist(); saved={}
            for t in set(members.ticker)|set(chosen)|{bench}:
                key=f'prices/{t}.csv'
                if key in z.namelist(): saved[t]=pd.read_csv(z.open(key),index_col=0,parse_dates=True)
    except Exception as e: st.error(str(e)); st.stop()
    source='保存日足'; upload=None; st.write(f'保存日：{asof}／対象 {len(members)}件')
sessions=cal.valid_days(start_date=asof-timedelta(days=1200),end_date=asof).tz_localize(None).normalize(); expected=sessions[-1]
st.caption(f'株価基準日 {expected.date()}｜504営業日で初期化（過去全期間の再現ではない）')
key=(mode,region,str(asof),source,tuple(chosen),upload.getvalue() if upload else None,up.getvalue() if mode!='新規分析' else None)
if st.button('① 分析する',type='primary',disabled=not chosen):
    st.session_state.pop('result',None); issues=[]; excluded=[]; logs=[]; fail={}; data={}
    try:
        if mode=='保存日足ZIPを再計算': data=saved
        else:
            parts=[]
            if source=='公式業種一覧':
                if japan:
                    j,stamp=jpx_list(); j=j[j.sector.isin(chosen)].copy(); j['source_date']=stamp; parts=[j]; issues=[(s,'一覧に該当なし') for s in chosen if s not in set(j.sector)]
                else:
                    for s in chosen:
                        try:
                            a,ex=official_us(s); parts.append(a); excluded.extend((s,v) for v in ex)
                        except Exception as e: issues.append((s,str(e)))
            else:
                if source=='手持ち銘柄CSV' and upload is None: raise ValueError('銘柄CSVを指定してください')
                a=pd.read_csv(upload if upload is not None else BASE/('japan_watchlist.csv' if japan else 'us_watchlist.csv'),dtype=str)
                if not {'ticker','name','sector'}.issubset(a.columns): raise ValueError('CSVに ticker,name,sector が必要です')
                a['ticker']=a.ticker.str.strip().str.upper(); a['sector']=a.sector.str.strip().str.upper(); a=a[a.sector.isin(chosen)].copy(); parts=[a]
                issues=[(s,'一覧に該当なし') for s in chosen if s not in set(a.sector)]
            if not parts: raise ValueError(f'一覧取得失敗：{issues}')
            members=pd.concat(parts,ignore_index=True)
            if 'source_date' not in members: members['source_date']='不明'
            if not members.ticker.str.fullmatch(r'[A-Za-z0-9.\-]+').fillna(False).all() or members.duplicated(['ticker','sector']).any(): raise ValueError('銘柄コード不正・重複')
            if members.empty: raise ValueError('対象銘柄なし')
            # Non-equity exclusions are explicit; do not count as common stock.
            non=members.name.str.contains(r'\b(?:cash|currency|futures?|swap|money market)\b',case=False,regex=True,na=False)
            excluded.extend(zip(members.loc[non,'sector'],members.loc[non,'name'])); members=members.loc[~non].copy()
            if members.empty: raise ValueError('株式候補なし')
            p=st.empty()
            data,fail,logs=acquire(yf,bench,chosen,members.ticker.tolist(),asof-timedelta(days=1100),asof+timedelta(days=1),expected,sessions,20,p.write)
            p.empty()
        if members.empty: raise ValueError('対象銘柄なし')
        table,hist=screen(members,data,fail,sessions,expected,bench)
        st.session_state['result']=(key,table,hist,issues,excluded,logs,data,members)
    except Exception as e: st.error(str(e))
res=st.session_state.get('result')
if not res or res[0]!=key: st.stop()
_,table,hist,issues,excluded,logs,data,members=res
st.subheader('② 結果を見る')
if issues: st.warning(f'一覧取得不足：{issues}')
if UNKNOWN in set(table.status): st.warning('価格比較不可があります。ゼロ候補は全銘柄の確認完了を意味しません。')
if 'source_date' in table and any(str(v)!=str(expected.date()) for v in table.source_date): st.caption('構成一覧日と株価基準日は異なるか不明です。過去の正確な構成の再現ではありません。')
a=table.status.value_counts(); cols=st.columns(5)
for c,label,v in zip(cols,['日中天井突破（順序明瞭）','終値も天井上','上位BOX','BOX成立・待機','比較不可'],[a.get(UP,0)+a.get(FAILED,0),a.get(UP,0),a.get(HIGHER,0),a.get(READY,0),a.get(UNKNOWN,0)]): c.metric(label,int(v))
if not a.get(UP,0) and not a.get(FAILED,0) and not a.get(HIGHER,0): st.info('今回、日中上限突破または上位BOX維持の観察候補は0件。無理に選びません。')
st.dataframe(pd.crosstab(table.sector,table.status).reset_index(),hide_index=True)
labels={'ticker':'銘柄','name':'名称','sector':'業種','status':'状態','Close':'終値','top':'天井','bottom':'床','confirmed':'確定日','candidate_top':'形成中の天井候補','candidate_bottom':'形成中の床候補','stack':'前BOX比較','gap_to_top_pct':'天井まで%','box_position_pct':'箱内位置%','reference_top':'直近上抜けBOX天井','reference_bottom':'直近上抜けBOX床','protective_floor':'参考リスク床','rvol':'RVOL','new_high_252':'252日高値更新','cmf':'CMF20','obv20':'OBV20%','rs20_market':'対市場RS20%','rs20_sector':'対業種RS20%','intraday_break':'日中上限超え（両側含む）','close_break':'終値上限超え','strict_extra':'独自条件','reason':'理由'}
order=[UP,HIGHER,READY,FOLLOW,WAIT_BOTTOM,WAIT_TOP,FAILED,DOWN,LOST,BOTH,UNKNOWN]
view=table.assign(_order=table.status.map({s:i for i,s in enumerate(order)})).sort_values(['_order','ticker']).drop(columns='_order')
flt=st.selectbox('表示',['全件']+order); show=view if flt=='全件' else view[view.status==flt]
st.dataframe(show.reindex(columns=labels).rename(columns=labels).round(3),hide_index=True)
if hist:
    st.subheader('③ 個別のBOX・出来高グラフ')
    opts=list(dict.fromkeys(t for t in view.ticker if t in hist)); t=st.selectbox('銘柄',opts); days=st.select_slider('表示営業日',options=[40,90,180,252,504],value=90)
    h=hist[t]; st.plotly_chart(graph(h,t,days),use_container_width=True)
    st.caption('青＝確定後の固定BOX、紫＝仮想リスク床。上抜け・床割れの順序は日足から特定できません。')
    with st.expander('補助指標・個別時系列'):
        st.line_chart(h[['cmf']].tail(days)); st.line_chart(h[['obv20']].tail(days)); st.dataframe(h.tail(days).reset_index().round(4),hide_index=True)
    picked=view[view.ticker==t].head(1)
else: picked=view.head(0)
with st.expander('取得診断・原典との違い'):
    st.write('原典重視：価格・出来高・上向きBOX・損失限定。3営業日確認は後年の記述を参考にした日足近似。同値で確認をやり直し、天井確定翌日から床を探します。終値と日中の突破は別。RVOL1.5倍・252日高値・CMF・OBV・RSは独自補助指標で、原典の必須条件ではありません。日足データで実際の逆指値や約定、企業業績の選定は再現できません。')
    st.dataframe(pd.DataFrame(logs)); st.write('非株式等除外',excluded)
st.subheader('④ 相談・保存')
summary=pd.crosstab(table.sector,table.status).reset_index(); note=f'【Darvas BOX 専用版 v{VERSION}】{region}／{expected.date()}／{source}\n一覧不足={issues} 非株式等除外={len(excluded)} 独立価格照合なし\n'+summary.to_csv(index=False)
blocks=max(1,(len(show)+19)//20); page=st.selectbox('相談する一覧（20件単位）',range(blocks),format_func=lambda i:f'{i+1}/{blocks}')
consultation(st,'相談用コピー',note+'\n【一覧】\n'+show.iloc[page*20:(page+1)*20].reindex(columns=labels).to_csv(index=False)+'\n【選択銘柄】\n'+picked.reindex(columns=labels).to_csv(index=False),'個別の条件・リスクを研究。全件はZIP添付')
files={'metadata.csv':csv(pd.DataFrame([dict(region=region,date=str(expected.date()),source=source)])),'members.csv':csv(members),'results.csv':csv(table),'summary.csv':csv(summary),'diagnostics.csv':csv(pd.DataFrame(logs)),'consultation.txt':note,'issues.csv':csv(pd.DataFrame(issues,columns=['sector','reason'])),'excluded.csv':csv(pd.DataFrame(excluded,columns=['sector','name']))}
for t,d in data.items(): files[f'prices/{t}.csv']=d.to_csv().encode('utf-8-sig')
for t,h in hist.items(): files[f'history/{t}.csv']=h.to_csv().encode('utf-8-sig')
st.download_button('結果・日足・BOX履歴 ZIP保存',pack(files),f'darvas100_{region}_{expected.date()}.zip',mime='application/zip')
