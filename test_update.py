"""離線解析測試：重排欄位、日期驗證、缺值與欄位重複等。"""
import datetime as dt
import update as u

def run():
    d=dt.date(2026,12,24)
    for s in ("115/12/24","20261224","2026/12/24","115年12月24日","1151224"):
        assert u.date_value(s)==d
    f=["收盤價","證券代號","最低價","證券名稱","成交股數","最高價","開盤價"]
    rows=[["100","2330","95","台積電","2,345,678","103","97"],["--","2454","95","缺值","100","103","97"],["100","0050","95","排除","200","103","97"]]
    obj={"date":"20261224","tables":[{"fields":["摘要"],"data":[]},{"fields":f,"data":rows}]}
    q=u.parse_quotes(obj,d,"上市")
    assert q["2330"][1]==["2026-12-24",97,103,95,100,2345.678] and len(q)==1
    assert u.parse_quotes({"date":"115/12/24","tables":[{"fields":f,"data":rows}]},d,"上櫃")==q
    try:u.parse_quotes({**obj,"date":"20261223"},d,"上市")
    except ValueError:pass
    else:raise AssertionError("錯誤日期未拒絕")
    try:u.parse_quotes({"tables":obj["tables"]},d,"上市")
    except ValueError:pass
    else:raise AssertionError("無日期未拒絕")
    f=["投信買賣超股數","證券代號","外資自營商買賣超股數","自營商買賣超股數","外陸資買賣超股數(不含外資自營商)"]
    assert u.parse_flow({"date":"20261224","fields":f,"data":[["-1000","2330","100","3000","900"]]},d,"上市")["2330"]==[1,-1,3]
    f=["代號","名稱"]+["買進股數","賣出股數","買賣超股數"]*7+["合計"]
    row=["2330","台積電"]+[0]*22
    row[10]=2000;row[13]=-3000;row[22]=4000
    assert u.parse_flow({"date":"115/12/24","tables":[{"fields":f,"data":[row]}]},d,"上櫃")["2330"]==[2,-3,4]
    o={"fields":["日期","最低指數","開盤指數","收盤指數","最高指數"],"data":[["115/12/24","100","102","104","108"]]}
    assert u.parse_index(o,d.replace(day=1),d)["2026-12-24"]==["2026-12-24",102,108,100,104,None]
    try:u.parse_index(o,d.replace(day=1),d.replace(day=23))
    except ValueError:pass
    else:raise AssertionError("跨月或超期日期未拒絕")
    base={"date":"2026-12-24","trading_session":"position","open":100,"max":110,"min":90,"close":101,"volume":200}
    assert u.parse_futures({"status":200,"data":[{**base,"contract_date":"202702"},{**base,"contract_date":"202701","close":102},{**base,"contract_date":"202612W4","close":103},{**base,"contract_date":"202612","trading_session":"after_market","close":104}]},d,d)["2026-12-24"][4]==102
    assert u.parse_industry([{"公司代號":"2330","產業別":"24"}],"上市")["2330"]=="半導體業"
    assert u.parse_industry([{"公司代號":"2330","產業別":"999"}],"上市")["2330"]=="未分類"
    assert u.parse_industry([{"SecuritiesCompanyCode":"1240","SecuritiesIndustryCode":"33"}],"上櫃")["1240"]=="農業科技業"
    print("通過：日期、上市／上櫃行情、法人重複欄位、指數、近月期貨、產業、排除ETF、缺值／日期驗證。")

if __name__=="__main__":run()
