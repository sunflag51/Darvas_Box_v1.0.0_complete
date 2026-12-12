"""Price acquisition with explicit validation and bounded fallback. Inject yf for offline tests."""
from datetime import timedelta
import re
import pandas as pd
from engine import clean


def extract(raw, ticker, single=False):
    if raw is None or raw.empty:
        raise ValueError('配信元から価格データが返りませんでした')
    if isinstance(raw.columns, pd.MultiIndex):
        for level in range(raw.columns.nlevels):
            if ticker in raw.columns.get_level_values(level):
                x=raw.xs(ticker, axis=1, level=level)
                if isinstance(x.columns,pd.MultiIndex):
                    raise ValueError('未対応の価格列構造')
                return x
        raise ValueError(f'{ticker} の価格列なし')
    if not single:
        raise ValueError('複数銘柄取得なのに銘柄識別列なし')
    return raw


def validate(raw,ticker,start,end,expected,sessions,single=False):
    d=clean(extract(raw,ticker,single))
    d=d.loc[(d.index>=pd.Timestamp(start)) & (d.index<pd.Timestamp(end))]
    if d.empty: raise ValueError('指定期間の有効OHLCVなし')
    if d.index[-1]!=expected:
        raise ValueError(f'最新確定日不一致：期待 {expected.date()} / 取得 {d.index[-1].date()}')
    if len(d)<64: raise ValueError(f'有効日足不足：{len(d)}本（最低64本）')
    required=sessions[sessions<=expected][-64:]
    missing=required.difference(d.index)
    if len(required)<64 or len(missing):
        raise ValueError(f'直近64取引日の欠損：{len(missing)}日（'+', '.join(str(x.date()) for x in missing[-5:])+')')
    if (d.Close.pct_change().tail(63).abs()>.4).any():
        raise ValueError('直近64日内に40%超の価格急変（分割等を要確認）')
    return d


def individual(yf,ticker,start,end,expected,sessions,log):
    opts=dict(start=str(start),end=str(end),interval='1d',auto_adjust=True,timeout=15)
    attempts=[('個別history・修復あり',lambda: yf.Ticker(ticker).history(**opts,repair=True,raise_errors=True,actions=False)),
              ('個別history・修復なし',lambda: yf.Ticker(ticker).history(**opts,repair=False,raise_errors=True,actions=False)),
              ('単独download・修復なし',lambda: yf.download(ticker,**opts,repair=False,threads=False,progress=False,group_by='ticker',ignore_tz=True,multi_level_index=False))]
    for method,call in attempts:
        try:
            d=validate(call(),ticker,start,end,expected,sessions,True)
            log.append(dict(ticker=ticker,方法=method,結果='成功',詳細=f'{len(d)}本 / {d.index[-1].date()}'))
            return d
        except Exception as e:
            log.append(dict(ticker=ticker,方法=method,結果='失敗',詳細=f'{type(e).__name__}: {e}'))
            # Avoid hammering an explicit provider rate limit.
            if 'ratelimit' in type(e).__name__.lower() or 'too many requests' in str(e).lower() or '429' in str(e): break
    return None



def failure_guidance(log, ticker, expected, sessions):
    """Report actionable evidence; never accept stale data as current."""
    rows=[r for r in log if r.get('ticker')==ticker and r.get('結果')=='失敗']
    messages=[str(r.get('詳細','')) for r in rows]
    dependency=any('ModuleNotFoundError' in m and ('sklearn' in m or 'scikit-learn' in m) for m in messages)
    dates=[]
    for m in messages:
        match=re.search(r'最新確定日不一致：期待 (\d{4}-\d{2}-\d{2}) / 取得 (\d{4}-\d{2}-\d{2})',m)
        if match and match.group(1)==str(pd.Timestamp(expected).date()):
            d=pd.Timestamp(match.group(2))
            if d<expected and d in sessions: dates.append(d)
    return {'sklearn_missing':dependency,'last_observed':max(dates).date().isoformat() if dates else None}


def limited(message):
    text=str(message).lower()
    return 'ratelimit' in text or 'too many requests' in text or '429' in text


def acquire(yf,benchmark,sectors,tickers,start,end,expected,sessions,stock_retries=8,progress=None,individual_only=False,existing=None):
    """Market -> all requested sectors -> stocks. Never substitute stale prices.

    Existing is an optional same-run, same-settings set for manual retry.
    Validate each reused frame again. Every requested ticker has a result/reason.
    """
    data={}; fail={}; log=[]
    sectorlist=list(dict.fromkeys(t for t in sectors if t!=benchmark))
    stocklist=list(dict.fromkeys(t for t in tickers if t!=benchmark and t not in sectorlist))
    requested=[benchmark,*sectorlist,*stocklist]
    def notify(msg):
        if progress: progress(msg)
    def record(t,method,result,detail):
        log.append(dict(ticker=t,方法=method,結果=result,詳細=detail))
        if result=='失敗': fail[t]=detail
        else: fail.pop(t,None)
    for t in requested:
        if existing is not None and t in existing:
            try:
                d=validate(existing[t],t,start,end,expected,sessions,True)
                data[t]=d; record(t,'同一分析の再検査済みデータ','成功',f'{len(d)}本 / {d.index[-1].date()}')
            except Exception as e:
                record(t,'保存データ再検査','失敗',f'{type(e).__name__}: {e}')
    def one(t):
        notify(f'{t} を個別取得中')
        d=individual(yf,t,start,end,expected,sessions,log)
        if d is not None: data[t]=d; fail.pop(t,None); return True
        fail[t]=log[-1]['詳細']; return False
    def stop_remaining(reason):
        for t in requested:
            if t not in data and t not in fail: record(t,'取得見送り','失敗',reason)
        return data,fail,log
    if benchmark not in data and not one(benchmark):
        return stop_remaining('市場ETF取得失敗のため未実施')
    opts=dict(start=str(start),end=str(end),interval='1d',auto_adjust=True,repair=False,progress=False,threads=False,group_by='ticker',ignore_tz=True,timeout=15)
    def batch(group):
        notify(f'一括取得中：{", ".join(group)}')
        try: raw=yf.download(group,**opts)
        except Exception as e:
            for t in group: record(t,'一括取得・修復なし','失敗',f'{type(e).__name__}: {e}')
            return not limited(e)
        for t in group:
            try:
                d=validate(raw,t,start,end,expected,sessions,len(group)==1); data[t]=d
                record(t,'一括取得・修復なし','成功',f'{len(d)}本 / {d.index[-1].date()}')
            except Exception as e:
                record(t,'一括取得・修復なし','失敗',f'{type(e).__name__}: {e}')
        return True
    for group,limit in [(sectorlist,None),(stocklist,max(0,stock_retries))]:
        pending=[t for t in group if t not in data]
        if not individual_only:
            for i in range(0,len(pending),8):
                if not batch(pending[i:i+8]): return stop_remaining('配信元の取得制限のため未取得')
        missing=[t for t in pending if t not in data]
        retries=missing if individual_only or limit is None else missing[:limit]
        for t in retries:
            if not one(t) and limited(fail[t]): return stop_remaining('配信元の取得制限のため未取得')
        for t in missing[len(retries):]:
            record(t,'個別再取得見送り','失敗','個別株再取得上限：'+fail.get(t,'取得不足'))
    return data,fail,log
