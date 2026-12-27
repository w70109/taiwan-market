#!/usr/bin/env python3
"""台股盤後資料更新器（只使用 Python 標準函式庫）"""
import argparse
import calendar
import datetime as dt
import json
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

MIN_AVG_VOLUME = 500  # 最近20交易日平均成交量門檻（張）
PRICE_DAYS = 180
FLOW_DAYS = 60
INDEX_YEARS = 3
WAIT = 3
RETRIES = 3
ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
TWSE = "https://www.twse.com.tw"
TPEX = "https://www.tpex.org.tw"
FINMIND = "https://api.finmindtrade.com/api/v4/data"
TAIPEI = dt.timezone(dt.timedelta(hours=8))
INDUSTRIES = dict(zip(
    "01 02 03 04 05 06 08 09 10 11 12 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 35 36 37 38 80".split(),
    "水泥工業 食品工業 塑膠工業 紡織纖維 電機機械 電器電纜 玻璃陶瓷 造紙工業 鋼鐵工業 橡膠工業 汽車工業 建材營造 航運業 觀光餐旅 金融保險 貿易百貨 綜合 其他 化學工業 生技醫療業 油電燃氣業 半導體業 電腦及週邊設備業 光電業 通信網路業 電子零組件業 電子通路業 資訊服務業 其他電子業 文化創意業 農業科技業 綠能環保 數位雲端 運動休閒 居家生活 管理股票".split()))
INDUSTRIES["91"]="臺灣存託憑證"
# 櫃買的部分產業代碼（共同代碼及櫃買特有分類；以文字欄位優先）
OTC_INDUSTRIES = {**INDUSTRIES, "17":"金融業"}

def today():
    return dt.datetime.now(TAIPEI).date()

def date_value(value):
    s = str(value).strip()
    m = re.fullmatch(r"(\d{2,4})[年/.-](\d{1,2})[月/.-](\d{1,2})日?", s)
    if not m:
        m = re.fullmatch(r"(\d{3,4})(\d{2})(\d{2})", s)
    if not m:
        raise ValueError(f"不認得日期：{s}")
    y, mo, d = map(int, m.groups())
    return dt.date(y + 1911 if y < 1911 else y, mo, d)

def fmt(d): return d.isoformat()
def compact(d): return d.strftime("%Y%m%d")
def slash(d): return d.strftime("%Y/%m/%d")
def month_start(d): return d.replace(day=1)
def month_end(d): return d.replace(day=calendar.monthrange(d.year,d.month)[1])
def add_month(d,n):
    y,m=divmod(d.year*12+d.month-1+n,12)
    return dt.date(y,m+1,1)
def years_ago(d,n): return d.replace(year=d.year-n,day=min(d.day,calendar.monthrange(d.year-n,d.month)[1]))
def name(s): return re.sub(r"\s+","",str(s)).replace("（","(").replace("）",")").replace("週邊","周邊")
def num(v):
    try:
        n=float(str(v).strip().replace(",","").replace("＋","+").replace("−","-"))
        return n if math.isfinite(n) else None
    except (ValueError,TypeError): return None
def ordinary(code): return bool(re.fullmatch(r"[1-9][0-9]{3}",str(code).strip()))

def atomic(path, text):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(text,encoding="utf-8")
    os.replace(tmp,path)

def tables(obj):
    if not isinstance(obj,dict): raise ValueError("回傳不是 JSON 表格")
    status=obj.get("stat",obj.get("status"))
    if status is not None and str(status).lower() not in ("ok","200","success","0","true"):
        raise ValueError(f"網站狀態：{status}")
    t=obj.get("tables")
    return t if isinstance(t,list) else [obj]

def col(fields,*choices,optional=False):
    lookup={name(f):i for i,f in enumerate(fields)}
    for c in choices:
        if name(c) in lookup:return lookup[name(c)]
    if optional: return None
    raise ValueError("缺少欄位："+"/".join(choices))

CODE=("證券代號","股票代號","代號","公司代號")
NAME=("證券名稱","股票名稱","名稱","公司簡稱")
OPEN=("開盤價","開盤指數","開盤","開市","開市指數")
HIGH=("最高價","最高指數","最高","最高點")
LOW=("最低價","最低指數","最低","最低點")
CLOSE=("收盤價","收盤指數","收盤","收市","收市指數")
VOL=("成交股數","成交股數(股)","成交量","成交量(股)")

def date_tokens(value):
    try: return [date_value(value)]
    except (ValueError,TypeError): pass
    result=[]
    for s in re.findall(r"(?<!\d)(?:\d{2,4}[年/.-]\d{1,2}[月/.-]\d{1,2}日?|\d{7,8})(?!\d)",str(value)):
        try: result.append(date_value(s))
        except ValueError: pass
    return result

def check_daily(obj,table,requested):
    # 只信回傳明確的日期；日期不符或缺失不快取。
    found=[]
    for item in (obj,table):
        for key in ("date","Date","reportDate","queryDate","title","name","subtitle"):
            if key in item: found.extend(date_tokens(item[key]))
    if not found: raise ValueError("回傳未提供可辨認日期")
    if any(d!=requested for d in found): raise ValueError(f"回傳日期不符：{found}，要求 {requested}")

def row_value(row,i): return row[i] if i is not None and i<len(row) else None

def bar(date,row,indices,volume_factor=1000):
    vs=[num(row_value(row,i)) for i in indices[:4]]
    if any(v is None or v<=0 for v in vs): return None
    o,h,l,c=vs
    if h<max(o,c,l) or l>min(o,c,h):return None
    v=num(row_value(row,indices[4]))
    return [fmt(date),o,h,l,c,round(v/volume_factor,3) if v is not None and v>=0 else None]

def parse_quotes(obj,d,market):
    candidates=tables(obj)
    if market=="上櫃": candidates=candidates[:1]
    for table in candidates:
        f=table.get("fields",[])
        try:
            ci=col(f,*CODE); ni=col(f,*NAME)
            oi,hi,li,cl,vi=col(f,*OPEN),col(f,*HIGH),col(f,*LOW),col(f,*CLOSE),col(f,*VOL)
        except ValueError: continue
        check_daily(obj,table,d)
        result={}
        for row in table.get("data",[]):
            code=str(row_value(row,ci)).strip()
            if not ordinary(code) or str(row_value(row,ni)).strip().upper().endswith("-DR"):continue
            b=bar(d,row,[oi,hi,li,cl,vi])
            if b: result[code]=(str(row_value(row,ni)).strip(),b)
        if result:return result
    raise ValueError("找不到有效每日行情表")

def parse_flow(obj,d,market):
    candidates=tables(obj)
    if market=="上櫃":candidates=candidates[:1]
    for table in candidates:
        f=table.get("fields",[])
        try:
            if market=="上櫃":
                # 固定 2 + 7*3 + 1 欄；來源有重複欄名。
                if len(f)!=24: raise ValueError("櫃買法人欄位不是預期24欄")
                ci,fi,ii,di=0,10,13,22
                fi2=None; di2=None
            else:
                ci=col(f,*CODE)
                fi=col(f,"外陸資買賣超股數(不含外資自營商)","外資及陸資買賣超股數(不含外資自營商)","外資買賣超股數(不含外資自營商)","外資買賣超股數")
                fi2=col(f,"外資自營商買賣超股數",optional=True)
                ii=col(f,"投信買賣超股數")
                di=col(f,"自營商買賣超股數",optional=True)
                di2=None
                if di is None:
                    di=col(f,"自營商買賣超股數(自行買賣)")
                    di2=col(f,"自營商買賣超股數(避險)")
        except ValueError:continue
        check_daily(obj,table,d)
        result={}
        rows=table.get("data",[])
        if not rows:raise ValueError("法人尚未公布或無資料")
        for row in rows:
            code=str(row_value(row,ci)).strip()
            if not ordinary(code):continue
            values=[num(row_value(row,i)) for i in (fi,ii,di)]
            extra=[(0,fi2),(2,di2)]
            for j,k in extra:
                if k is not None:
                    z=num(row_value(row,k))
                    values[j]=values[j]+z if z is not None and values[j] is not None else None
            result[code]=[round(v/1000,3) if v is not None else None for v in values]
        if result:return result
    raise ValueError("找不到有效法人表")

def parse_index(obj,start,end):
    for table in tables(obj):
        f=table.get("fields",[])
        try:
            ti=col(f,"日期","交易日期","年月日")
            indices=[col(f,*x) for x in (OPEN,HIGH,LOW,CLOSE)]+[col(f,*VOL,optional=True)]
        except ValueError:continue
        # 月查詢：每筆日期都需位於所查月份（當月未來日期不接受）。
        result={}
        for row in table.get("data",[]):
            d=date_value(row_value(row,ti))
            if not start<=d<=end:raise ValueError(f"指數回傳日期 {d} 超出查詢月份")
            b=bar(d,row,indices)
            if b:result[b[0]]=b
        if result:return result
    raise ValueError("找不到有效指數開高低收")

def parse_futures(obj,start,end):
    if not isinstance(obj,dict) or str(obj.get("status",200))!="200":
        raise ValueError(f"期貨回傳狀態錯誤：{obj.get('msg','未知') if isinstance(obj,dict) else '未知'}")
    best={}
    for row in obj.get("data",[]):
        d=date_value(row.get("date"))
        if not start<=d<=end:raise ValueError("期貨日期超出查詢期間")
        contract=str(row.get("contract_date",""))
        if row.get("trading_session")!="position" or not re.fullmatch(r"\d{6}",contract) or contract<d.strftime("%Y%m"):continue
        vals=[num(row.get(k)) for k in ("open","max","min","close")]
        if any(v is None or v<=0 for v in vals):continue
        o,h,l,c=vals
        if h<max(o,c,l) or l>min(o,c,h):continue
        v=num(row.get("volume"))
        b=[fmt(d),o,h,l,c,v if v is not None and v>=0 else None] # 期貨成交量：口
        if b[0] not in best or contract<best[b[0]][0]:best[b[0]]=(contract,b)
    if not best:raise ValueError("沒有可用的台指近期貨日盤資料")
    return {k:v[1] for k,v in best.items()}

def parse_industry(obj,market):
    if not isinstance(obj,list):raise ValueError("產業名單格式不符")
    result={}
    for r in obj:
        code=str(r.get("公司代號",r.get("證券代號",r.get("SecuritiesCompanyCode","")))).strip()
        if not ordinary(code):continue
        raw=str(r.get("產業別名稱") or r.get("產業類別") or r.get("產業別") or r.get("SecuritiesIndustryCode") or "").strip()
        if raw.isdigit():
            raw=(OTC_INDUSTRIES if market=="上櫃" else INDUSTRIES).get(raw.zfill(2),"未分類")
        result[code]=raw or "未分類"
    if not result:raise ValueError("產業名單沒有可用股票")
    return result

class Downloader:
    def __init__(self):
        self.failed=[];self.blocked=set();self.count=0;self.last=None
        self.context=ssl.create_default_context()
        if hasattr(ssl,"VERIFY_X509_STRICT"):
            self.context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    def get(self,label,url,key,parse):
        path=RAW/key
        self.count+=1
        print(f"[{self.count}] {label}",end=" ",flush=True)
        if path.exists():
            try:
                val=parse(json.loads(path.read_text(encoding="utf-8")));print("已快取",flush=True);return val
            except Exception as e:print(f"快取無效（{e}），",end="",flush=True)
        host=urlsplit(url).netloc
        if host in self.blocked:
            msg="來源已拒絕連線，本次不再查詢"
            self.failed.append((label,msg));print(msg,flush=True);return None
        reason=""
        for attempt in range(1,RETRIES+1):
            if self.last is not None:time.sleep(max(0,WAIT-(time.monotonic()-self.last)))
            try:
                req=urllib.request.Request(url,headers={"User-Agent":"TaiwanMarketViewer/1.0","Accept":"application/json"})
                token=os.environ.get("FINMIND_TOKEN","")
                if host=="api.finmindtrade.com" and token:req.add_header("Authorization","Bearer "+token)
                with urllib.request.urlopen(req,timeout=25,context=self.context) as response:
                    obj=json.load(response)
                self.last=time.monotonic()
                # JSON 亦可能用 status 回覆明確拒絕，不重試或繞過。
                if isinstance(obj,dict) and str(obj.get("status","")) in ("401","403","429"):
                    self.blocked.add(host)
                    reason=f"網站回覆狀態 {obj['status']}，停止查詢此來源，不繞過限制"
                    break
                val=parse(obj)
                atomic(path,json.dumps(obj,ensure_ascii=False,separators=(",",":")))
                print("成功",flush=True);return val
            except urllib.error.HTTPError as exc:
                self.last=time.monotonic()
                reason=f"HTTP {exc.code}：網站拒絕或暫時無法服務"
                if exc.code in (401,403,429):
                    self.blocked.add(host);reason+="；停止查詢此來源，不繞過限制";break
            except Exception as exc:
                self.last=time.monotonic()
                reason=str(exc)
            print(f"第 {attempt} 次失敗：{reason}",flush=True)
        self.failed.append((label,reason));print("略過，繼續其他來源",flush=True);return None

def merge_series(target,result):
    if result:target.update(result)

def dump_data(data,path=ROOT/"data.js"):
    atomic(path,"window.DATA = "+json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)+";\n")

def build():
    now=today(); since=years_ago(now,INDEX_YEARS)
    print("開始更新：首次下載約30～40分鐘，若網站逾時可能更久。",flush=True)
    d=Downloader(); indices={"加權":{},"櫃買":{},"台指近":{}}
    # 已結束月份固定快取；當月每次按日期刷新，避免把不完整月份永久快取。
    month=month_start(since)
    while month<=now:
        end=min(month_end(month),now)
        suffix=fmt(end)+("_"+dt.datetime.now(TAIPEI).strftime("%H") if end==now else "")
        for m,url in [
            ("加權",f"{TWSE}/rwd/zh/TAIEX/MI_5MINS_HIST?date={compact(month)}&response=json"),
            ("櫃買",f"{TPEX}/www/zh-tw/indexInfo/inx?date={slash(month)}&response=json")]:
            result=d.get(f"{m}指數 {month:%Y-%m}",url,f"index/{m}_{suffix}.json",lambda o,s=month,e=end:parse_index(o,s,e))
            merge_series(indices[m],result)
        month=add_month(month,1)
    # 半年固定區間；最新區間隨日期更新。區間從日曆半年開始以保留快取。
    start=dt.date(since.year,1 if since.month<=6 else 7,1)
    while start<=now:
        end=min(add_month(start,6)-dt.timedelta(days=1),now)
        url=f"{FINMIND}?dataset=TaiwanFuturesDaily&data_id=TX&start_date={start}&end_date={end}"
        merge_series(indices["台指近"],d.get(f"台指近 {start} 至 {end}",url,f"futures/{start}_{end}"+("_"+dt.datetime.now(TAIPEI).strftime("%H") if end==now else "")+".json",lambda o,s=start,e=end:parse_futures(o,s,e)))
        start=add_month(start,6)
    dates=sorted(k for k in indices["加權"] if k>=fmt(since))
    price_dates=dates[-PRICE_DAYS:];flow_dates=dates[-FLOW_DAYS:]
    industry={}
    for market,url in (("上市","https://openapi.twse.com.tw/v1/opendata/t187ap03_L"),("上櫃","https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O")):
        industry[market]=d.get(f"{market}產業別",url,f"industry/{market}_{now:%Y-%m}.json",lambda o,m=market:parse_industry(o,m)) or {}
    stocks={};quote_ok={"上市":[],"上櫃":[]};flow_ok={"上市":[],"上櫃":[]}
    for day in price_dates:
        date=date_value(day)
        for market,url in (
            ("上市",f"{TWSE}/rwd/zh/afterTrading/MI_INDEX?date={compact(date)}&type=ALLBUT0999&response=json"),
            ("上櫃",f"{TPEX}/www/zh-tw/afterTrading/dailyQuotes?date={slash(date)}&response=json")):
            result=d.get(f"{market}行情 {day}",url,f"quotes/{market}_{day}.json",lambda o,dd=date,m=market:parse_quotes(o,dd,m))
            if result is None:continue
            quote_ok[market].append(day)
            for code,(n,b) in result.items():
                s=stocks.setdefault(code,{"code":code,"name":n,"market":market,"industry":"未分類","bars":[],"flow":[]})
                s.update(name=n,market=market,industry=industry[market].get(code,"未分類"))
                s["bars"].append(b)
    latest=price_dates[-1] if price_dates else None
    recent=set(price_dates[-20:])
    # 僅用20個交易日均量篩選；若來源整日缺漏，分母仍20，避免誇大量能。
    stocks={c:s for c,s in stocks.items() if len(recent)==20 and sum((b[5] or 0) for b in s["bars"] if b[0] in recent)/20>=MIN_AVG_VOLUME}
    for day in flow_dates:
        date=date_value(day)
        for market,url in (
            ("上市",f"{TWSE}/rwd/zh/fund/T86?date={compact(date)}&selectType=ALLBUT0999&response=json"),
            ("上櫃",f"{TPEX}/www/zh-tw/insti/dailyTrade?type=Daily&sect=AL&date={slash(date)}&response=json")):
            result=d.get(f"{market}法人 {day}",url,f"flow/{market}_{day}.json",lambda o,dd=date,m=market:parse_flow(o,dd,m))
            if result is not None:flow_ok[market].append(day)
            for code,s in stocks.items():
                if s["market"]==market:
                    s["flow"].append([day]+(result.get(code,[0,0,0]) if result is not None else [None]*3))
    print("\n=== 更新結果 ===",flush=True)
    for label,reason in d.failed: print(f"未成功：{label} — {reason}",flush=True)
    if not dates or not stocks:
        print("沒有足夠有效交易日或個股；保留原有 data.js（不會用空白資料覆寫）。",flush=True)
        return False
    data={"version":1,"demo":False,"generated":dt.datetime.now(TAIPEI).isoformat(timespec="seconds"),"latest":latest,
          "dates":price_dates,"flowDates":flow_dates,"indices":{k:[v[x] for x in sorted(v) if x>=fmt(since)] for k,v in indices.items()},
          "stocks":list(stocks.values()),"quoteOK":quote_ok,"flowOK":flow_ok,
          "failures":[{"source":a,"reason":b[:250]} for a,b in d.failed],"minAvgVolume":MIN_AVG_VOLUME}
    dump_data(data)
    s=stocks.get("2330")
    if s:
        b=s["bars"][-1];f=next((f[1:] for f in s["flow"] if f[0]==b[0]),[None]*3)
        print(f"台積電 2330 {b[0]}：開 {b[1]} 高 {b[2]} 低 {b[3]} 收 {b[4]}；外資／投信／自營商（張）{f}",flush=True)
    else:print("台積電 2330 尚無可核對資料。",flush=True)
    print(f"完成：{len(stocks)} 檔股票，{len(d.failed)} 個查詢未成功。",flush=True)
    return True

if __name__=="__main__":
    p=argparse.ArgumentParser(description="台股盤後資料更新")
    p.add_argument("--demo",action="store_true",help="產生30檔假股票")
    p.add_argument("--test",action="store_true",help="執行模擬回傳解析測試")
    args=p.parse_args()
    if args.test:
        from test_update import run
        run()
    elif args.demo:
        from demo import generate
        dump_data(generate())
    else:raise SystemExit(0 if build() else 1)
