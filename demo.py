"""可重現的假行情，所有股票名稱都是示範名稱。"""
import datetime as dt
import random

def generate():
    rng=random.Random(2771)
    end=dt.date(2026,12,24)
    dates=[]
    day=end
    while len(dates)<790:
        if day.weekday()<5:dates.append(day.isoformat())
        day-=dt.timedelta(days=1)
    dates.reverse()
    # 指數為約三年（只用平日做假日期），股票180日、法人60日
    def bars(calendar,start,drift,vol,phase=0):
        out=[];c=start
        for i,date in enumerate(calendar):
            o=c*(1+rng.uniform(-.012,.012))
            c=max(3,o*(1+drift+rng.uniform(-.035,.035)))
            h=max(o,c)*(1+rng.uniform(.001,.022));l=min(o,c)*(1-rng.uniform(.001,.022))
            out.append([date,round(o,2),round(h,2),round(l,2),round(c,2),int(rng.uniform(.5,1.5)*vol) if vol else None])
        return out
    ds=dates[-180:];fs=ds[-60:];stocks=[]
    groups=["半導體業","紡織纖維","電腦及周邊設備業","電子零組件業","航運業","生技醫療業","金融保險","鋼鐵工業","食品工業","光電業"]
    for i in range(30):
        market="上市" if i%2==0 else "上櫃"
        code=str(9101+i)
        s=bars(ds,20+i*7,[.003,-.002,.0005][i%3],4000+i*300)
        stocks.append({"code":code,"name":f"示範{groups[i//3].replace('業','')}{chr(65+i%3)}","market":market,"industry":groups[i//3],"bars":s,"flow":[[d]+[rng.randrange(-2200,2500) for j in range(3)] for d in fs]})
    return {"version":1,"demo":True,"latest":ds[-1],"generated":"示範資料","dates":ds,"flowDates":fs,
            "stocks":stocks,"indices":{"加權":bars(dates,17000,.0008,None),"櫃買":bars(dates,180,.0008,None),"台指近":bars(dates,18000,.0008,80000)},"failures":[],"quoteOK":{"上市":ds,"上櫃":ds},"flowOK":{"上市":fs,"上櫃":fs},"minAvgVolume":500}
