"""Daily-bar mechanical Darvas-inspired research. No orders, no future data."""
import numpy as np
import pandas as pd
from engine import indicators, aligned_return, clean

WAIT_TOP='天井確認待ち'; WAIT_BOTTOM='床確認待ち'; READY='BOX成立・突破待ち'; UP='日中天井突破'; FAILED='日中突破・終値は箱内'; DOWN='床割れ'; BOTH='上下突破・順序不明'; FOLLOW='突破後・新BOX待ち'; HIGHER='上位BOX成立・維持'; LOST='突破後・旧床割れ'; UNKNOWN='比較不可'

def walk(d, confirmation=3):
    """Equal extreme resets count (explicit interpretation). Floor starts next day
    after top confirmation. A new box is not used before its confirmation close.
    A confirmed box ends at first strict intraday boundary breach. Keep its
    reference while forming the next box. Ambiguous OHLC is not a fill record.
    """
    phase='top'; top=bottom=None; n=0; top_day=bottom_day=confirmed=None
    previous=None; ref=None; last_break=None; stop=None; seq=0; active_id=None; stack='未比較'; out=[]
    ind=indicators(d); prior_high=d.High.shift().rolling(252,min_periods=252).max()
    for dt,r in d.iterrows():
        h,l,c=map(float,(r.High,r.Low,r.Close)); event=''; status=WAIT_TOP; bt=bb=None; bid=None; bc=None; bh=bl=None; relation='未比較'; risk_hit=False
        if ref is not None and l<ref['bottom']:
            risk_hit=True; ref=None; stop=None
        if phase=='fixed':
            bt,bb,bid,bc,bh,bl,relation=top,bottom,active_id,confirmed,top_day,bottom_day,stack
            above=h>top; below=l<bottom
            if above or below:
                if above and below: status=BOTH; ref=None; stop=None; last_break=None
                elif below: status=DOWN; ref=None; stop=None; last_break=None
                else:
                    status=UP if c>top else FAILED
                    ref=dict(top=top,bottom=bottom); stop=max(bottom,stop) if stop is not None else bottom; last_break=dt
                event=status; previous=(top,bottom); phase='top'; top=h; top_day=dt; bottom=None; bottom_day=None; n=0; confirmed=None
            else: status=HIGHER if stack=='上方' and ref is not None else READY
        elif phase=='top':
            if top is None or h>=top: top=h; top_day=dt; n=0
            else: n+=1
            if n>=confirmation:
                phase='bottom'; bottom=None; n=0; event='天井確定'; status=WAIT_BOTTOM
            else: status=WAIT_TOP
        elif phase=='bottom':
            status=WAIT_BOTTOM
            if h>=top:
                phase='top'; top=h; top_day=dt; bottom=None; bottom_day=None; n=0; status=WAIT_TOP; event='天井候補更新'
            elif bottom is None or l<=bottom: bottom=l; bottom_day=dt; n=0
            else:
                n+=1
                if n>=confirmation and 0<bottom<top:
                    phase='fixed'; confirmed=dt; seq+=1; active_id=seq
                    stack='未比較' if previous is None else '上方' if top>previous[0] and bottom>previous[1] else '下方' if top<previous[0] and bottom<previous[1] else '混在・横ばい'
                    bt,bb,bid,bc,bh,bl,relation=top,bottom,active_id,confirmed,top_day,bottom_day,stack
                    status=READY; event='BOX確定'
                    if ref is not None and top>ref['top'] and bottom>ref['bottom']:
                        ref=dict(top=top,bottom=bottom); stop=max(stop,bottom) if stop is not None else bottom; status=HIGHER; event='上位BOX確定'
        if risk_hit and status not in (BOTH,DOWN):
            status=LOST; event=LOST; ref=None; stop=None; last_break=None
        elif status in (WAIT_TOP,WAIT_BOTTOM) and ref is not None: status=FOLLOW
        # Retain original range during event day, not repaint it after the break.
        out.append(dict(date=dt,Open=r.Open,High=h,Low=l,Close=c,Volume=r.Volume,status=status,event=event,top=bt,bottom=bb,box_id=bid,confirmed=bc,top_day=bh,bottom_day=bl,stack=relation,candidate_top=top if phase!='fixed' else None,candidate_bottom=bottom if phase=='bottom' else None,phase=phase,reference_top=ref['top'] if ref else None,reference_bottom=ref['bottom'] if ref else None,protective_floor=stop,last_break=last_break,close_break=bool(bt is not None and c>bt and status==UP),intraday_break=bool(status in (UP,FAILED,BOTH)),new_high_252=(bool(h>prior_high.loc[dt]) if pd.notna(prior_high.loc[dt]) else None),rvol=ind.RVOL.loc[dt],cmf=ind.CMF.loc[dt],obv20=ind.OBV20.loc[dt]))
    return pd.DataFrame(out).set_index('date')

def checked(d,sessions,expected):
    d=clean(d); expected=pd.Timestamp(expected); req=pd.DatetimeIndex(sessions); req=req[req<=expected]
    if len(req)<504: raise ValueError('取引日カレンダー不足（504日必要）')
    req=req[-504:]
    if d.index[-1]!=expected or len(req.difference(d.index)): raise ValueError('基準日不一致または504日内の欠損')
    d=d.loc[req]
    if d.Close.pct_change().abs().max()>.4: raise ValueError('40%超の価格急変：分割など要確認')
    if (d.Volume<=0).any(): raise ValueError('出来高ゼロ・欠損：要確認')
    return d

def screen(members,data,fail,sessions,expected,benchmark):
    rows=[]; histories={}
    for m in members.to_dict('records'):
        t=m['ticker']; row=dict(m)
        try:
            if t not in data: raise ValueError(fail.get(t,'取得なし'))
            d=checked(data[t],sessions,expected); h=walk(d); histories[t]=h; a=h.iloc[-1].to_dict(); row.update(a)
            row['date']=str(pd.Timestamp(expected).date()); row['rs20_market']=aligned_return(d,data.get(benchmark),20); row['rs20_sector']=aligned_return(d,data.get(m['sector']),20)
            row['gap_to_top_pct']=100*(a['top']/a['Close']-1) if pd.notna(a['top']) else np.nan
            row['box_position_pct']=100*(a['Close']-a['bottom'])/(a['top']-a['bottom']) if pd.notna(a['top']) and pd.notna(a['bottom']) else np.nan
            row['strict_extra']=('終値突破＋RVOL1.5以上' if a['close_break'] and a['rvol']>=1.5 else '未成立')
            row['reason']='価格基本検査済・独立照合なし'
        except Exception as e: row.update(status=UNKNOWN,reason=str(e))
        rows.append(row)
    return pd.DataFrame(rows),histories
