"""台股(上市+上櫃)當沖觀察名單:每週執行一次。僅供研究,不是投資建議。"""
import re, time, datetime as dt
import requests
import pandas as pd

# ===== 可自行調整 =====
MAX_PRICE      = 1000    # 股價上限(元)
MIN_AMPLITUDE  = 3.5     # 近期平均振幅下限(%)
GOOD_AMPLITUDE = 5.0     # 優先振幅(%)
MIN_LOTS       = 2000    # 日均成交量下限(張)
DAYS           = 20      # 回看交易日(熟悉股性)
CHIP_DAYS      = 5       # 法人籌碼天數
TOP_N          = 15
MAX_LOSS       = 2000    # 單筆最多賠(元)
FEE_DISCOUNT   = 1.0     # 手續費折數,6折填0.6
# ======================

BASE = "https://www.twse.com.tw/rwd/zh/"
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"

def get(url, **params):
    for i in range(3):
        try:
            r = S.get(url, params=params, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"抓取失敗 {url}: {err}")

def num(x):
    try: return float(str(x).replace(",", ""))
    except ValueError: return float("nan")

def table(js, *need):
    """在回傳資料中找出含指定欄位的表格"""
    for t in js.get("tables", [js]):
        f = [str(c).strip() for c in t.get("fields", [])]
        if all(n in f for n in need):
            return pd.DataFrame(t["data"], columns=f).loc[:, lambda d: ~d.columns.duplicated()]
    return None

def twse_quotes(day):
    js = get(BASE + "afterTrading/MI_INDEX", date=day, type="ALLBUT0999", response="json")
    d = table(js, "證券代號", "最高價", "最低價", "收盤價")
    if d is None or d.empty: return None
    d = d[d["證券代號"].str.fullmatch(r"[1-9]\d{3}")]
    out = pd.DataFrame({"code": d["證券代號"], "name": d["證券名稱"], "date": day})
    for k, c in {"vol":"成交股數","high":"最高價","low":"最低價","close":"收盤價"}.items():
        out[k] = d[c].map(num)
    sign = d["漲跌(+/-)"].map(lambda s: -1 if "-" in re.sub(r"<[^>]*>", "", str(s)) else 1)
    out["chg"] = d["漲跌價差"].map(num) * sign
    return out

def twse_chips(day):
    js = get(BASE + "fund/T86", date=day, selectType="ALLBUT0999", response="json")
    d = table(js, "證券代號", "三大法人買賣超股數")
    if d is None: raise RuntimeError(f"{day} 法人資料尚未公布,請稍後再跑")
    return pd.DataFrame({"code": d["證券代號"].str.strip(),
                         "inst": d["三大法人買賣超股數"].map(num) / 1000})

def twse_daytrade_list(day):
    """可當沖標的;註記欄有值代表暫停先賣後買"""
    js = get(BASE + "dayTrading/TWTB4U", date=day, selectType="All", response="json")
    d = table(js, "證券代號", "暫停現股賣出後現款買進當沖註記")
    if d is None: raise RuntimeError("抓不到可當沖名單")
    return {r["證券代號"].strip(): ("暫停先賣" if str(r["暫停現股賣出後現款買進當沖註記"]).strip() else "可")
            for _, r in d.iterrows()}

def twse_punished():
    js = get(BASE + "announcement/punish", response="json")
    d = table(js, "證券代號")
    if d is None:
        warn("抓不到上市處置股名單,請自行查詢"); return set()
    return set(d["證券代號"].str.strip())

def twse_industries():
    try:
        js = get("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")
        return {r["公司代號"]: r["產業別"] for r in js}
    except Exception:
        warn("抓不到上市產業別,該部分不計族群分數"); return {}

# ----- 上櫃(櫃買中心) -----
TPEX = "https://www.tpex.org.tw/"
WARNINGS = []

def warn(msg):
    WARNINGS.append(msg); print("警告:", msg)

def slash(day):
    return f"{day[:4]}/{day[4:6]}/{day[6:]}"

def find_table(js, *keys):
    """櫃買欄位名稱常含空白,用關鍵字比對"""
    for t in js.get("tables", []):
        f = [re.sub(r"<[^>]*>|\s", "", str(c)) for c in t.get("fields", [])]
        if t.get("data") and all(any(k in c for c in f) for k in keys):
            return f, t["data"]
    return None, None

def col(fields, key):
    return fields.index(key) if key in fields else next(i for i, c in enumerate(fields) if key in c)

def tpex_quotes(day):
    js = get(TPEX + "www/zh-tw/afterTrading/dailyQuotes", date=slash(day), response="json")
    if str(js.get("date", day)).replace("/", "") != day:
        raise RuntimeError(f"上櫃行情日期不符 {day}")
    f, data = find_table(js, "代號", "最高", "最低", "收盤", "成交股數")
    if f is None: raise RuntimeError(f"抓不到上櫃行情 {day}")
    ix = {k: col(f, v) for k, v in {"code":"代號","name":"名稱","vol":"成交股數","high":"最高",
                                    "low":"最低","close":"收盤","chg":"漲跌"}.items()}
    rows = [{k: r[i] for k, i in ix.items()} for r in data
            if re.fullmatch(r"[1-9]\d{3}", str(r[ix["code"]]).strip())]
    out = pd.DataFrame(rows)
    out["code"] = out["code"].str.strip()
    for k in ("vol", "high", "low", "close", "chg"):
        out[k] = out[k].map(lambda x: num(str(x).strip()))
    out["date"] = day; out["market"] = "上櫃"
    return out

def tpex_chips(day):
    js = get(TPEX + "www/zh-tw/insti/dailyTrade", type="Daily", sect="EW", date=slash(day), response="json")
    f, data = find_table(js, "代號", "合計")
    if f is None: raise RuntimeError(f"抓不到上櫃法人資料 {day}")
    if "三大法人" not in f[-1] and "合計" not in f[-1]:
        raise RuntimeError("上櫃法人欄位格式改變")
    return pd.DataFrame({"code": [str(r[0]).strip() for r in data],
                         "inst": [num(r[-1]) / 1000 for r in data]})

def tpex_daytrade_list(day):
    js = get(TPEX + "www/zh-tw/intraday/list", date=slash(day), code="", response="json")
    f, data = find_table(js, "代號", "暫停")
    if f is None: raise RuntimeError("抓不到上櫃可當沖名單")
    c, m = col(f, "代號"), col(f, "暫停")
    return {str(r[c]).strip(): ("暫停先賣" if str(r[m]).strip() else "可") for r in data}

def tpex_openapi(name, what):
    try:
        return get(TPEX + "openapi/v1/" + name)
    except Exception:
        warn(f"抓不到上櫃{what},請自行查詢"); return []

# ----- 合併上市與上櫃 -----
def quotes(day):
    a = twse_quotes(day)
    if a is None: return None          # 休市
    a["market"] = "上市"
    time.sleep(2)
    return pd.concat([a, tpex_quotes(day)])

def chips(day):
    a = twse_chips(day); time.sleep(2)
    return pd.concat([a, tpex_chips(day)])

def daytrade_list(day):
    return {**twse_daytrade_list(day), **tpex_daytrade_list(day)}

def punished():
    otc = {str(r.get("SecuritiesCompanyCode", "")).strip()
           for r in tpex_openapi("tpex_disposal_information", "處置股名單")} - {""}
    return twse_punished() | otc

def industries():
    otc = {str(r.get("SecuritiesCompanyCode", "")).strip(): str(r.get("SecuritiesIndustryCode", "")).strip()
           for r in tpex_openapi("mopsfin_t187ap03_O", "產業別")}
    return {**twse_industries(), **otc}

def collect(end):
    frames, day = [], end
    for _ in range(DAYS * 3):
        if len(frames) == DAYS: break
        if day.weekday() < 5:
            q = quotes(day.strftime("%Y%m%d"))
            if q is not None:
                frames.append(q); print("已抓", day, f"{len(frames)}/{DAYS}")
            time.sleep(3)          # 避免被證交所封鎖
        day -= dt.timedelta(days=1)
    if len(frames) < DAYS: raise RuntimeError("交易日資料不足")
    return pd.concat(frames)

def screen(hist, chip, allowed, bad, ind):
    h = hist.dropna(subset=["high","low","close"]).sort_values(["code","date"]).copy()
    h["prev"] = h["close"] - h["chg"]
    h["amp"] = (h["high"] - h["low"]) / h["prev"] * 100
    g = h.groupby("code")
    s = g.agg(name=("name","last"), market=("market","last"), date=("date","last"), close=("close","last"),
              high=("high","last"), low=("low","last"), amp=("amp","mean"),
              lots=("vol", lambda v: v.mean()/1000), n=("date","size"))
    last5 = g.tail(5).groupby("code")
    s["ret5"] = (last5["close"].last() / last5["prev"].first() - 1) * 100
    s["res"] = last5["high"].max()
    s["sup"] = last5["low"].min()
    c = chip.groupby("code")["inst"].agg(inst="sum", buy_days=lambda x: (x > 0).sum())
    s = s.join(c).fillna({"inst":0, "buy_days":0})
    s["industry"] = s.index.map(lambda x: ind.get(x, ""))
    # 族群強弱:同產業近5日上漲家數比例(用全部上市股計算)
    breadth = s[s.industry != ""].groupby("industry")["ret5"].apply(lambda x: (x > 0).mean())
    s["breadth"] = s.industry.map(breadth).fillna(0)
    s = s[(s.date == h.date.max()) & (s.n >= DAYS*0.8) & (s.close <= MAX_PRICE)
          & (s.amp >= MIN_AMPLITUDE) & (s.lots >= MIN_LOTS)
          & s.index.isin(list(allowed)) & ~s.index.isin(list(bad))].copy()
    if s.empty: return s
    s["score"] = (s.amp.rank(pct=True)*30 + s.lots.rank(pct=True)*25
                  + (s.buy_days/CHIP_DAYS)*15 + (s.inst > 0)*10 + s.breadth*20
                  + (s.amp >= GOOD_AMPLITUDE)*5)
    s["sell_first"] = s.index.map(allowed)
    # 隔日沖風險:最後一天大漲且量能放大
    lastvol = g["vol"].last()/1000
    s["warn"] = ["急漲放量,開高防賣壓" if (r.close/(r.close - g["chg"].last()[i]) > 1.06
                 and lastvol[i] > r.lots*1.5) else "" for i, r in s.iterrows()]
    return s.sort_values("score", ascending=False).head(TOP_N)

def report(s):
    out = pd.DataFrame({
        "代號": s.index, "名稱": s["name"], "市場": s.market, "分數": s.score.round(1), "收盤": s.close,
        "20日均振幅%": s.amp.round(2), "日均量(張)": s.lots.round(0),
        "5日漲跌%": s.ret5.round(2), "法人5日(張)": s.inst.round(0),
        "法人買超天數": s.buy_days.astype(int), "族群上漲比例%": (s.breadth*100).round(0),
        "昨高": s.high, "昨低": s.low, "5日壓力": s.res, "5日支撐": s.sup,
        "先賣後買": s.sell_first, "提醒": s.warn})
    cost = s.close * (0.001425*FEE_DISCOUNT*2 + 0.0015)
    out["來回成本(元/股)"] = cost.round(3)
    return out.reset_index(drop=True)

def position(entry, stop, target, max_loss=MAX_LOSS):
    """下單前計算張數與風險報酬(未含最低手續費)"""
    cost = entry * (0.001425*FEE_DISCOUNT*2 + 0.0015)
    risk = abs(entry - stop) + cost
    reward = abs(target - entry) - cost
    return {"張數": int(max_loss // (risk*1000)), "風險報酬比": round(reward/risk, 2),
            "建議": "可考慮" if reward > risk else "不划算"}

def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    end = now.date() if now.hour >= 18 else now.date() - dt.timedelta(days=1)
    hist = collect(end)
    days = sorted(hist.date.unique(), reverse=True)
    parts = []
    for d in days[:CHIP_DAYS]:
        parts.append(chips(d)); time.sleep(3)
    s = screen(hist, pd.concat(parts), daytrade_list(days[0]), punished(), industries())
    if s.empty:
        print("本週沒有符合條件的股票,可以空手。"); return
    out = report(s)
    fn = f"當沖觀察名單_{days[0]}.csv"
    out.to_csv(fn, index=False, encoding="utf-8-sig")
    print(f"\n資料日期 {days[0]}"); print(out.to_string(index=False)); print("已存檔:", fn)

if __name__ == "__main__":
    main()
