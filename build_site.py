"""抓資料並產生手機網頁 site/index.html"""
import json, os, datetime as dt
import daytrade_screener as m

# 先用寬鬆條件抓出候選股,網頁上再依你的條件篩選
m.MAX_PRICE, m.MIN_AMPLITUDE, m.MIN_LOTS, m.TOP_N = 5000, 2.0, 1000, 5000

PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>當沖觀察名單</title>
<style>body{font-family:sans-serif;margin:0;padding:16px;background:#111;color:#eee}
label{display:flex;justify-content:space-between;align-items:center;margin:8px 0}
input{width:45%;padding:10px;font-size:16px;background:#222;color:#eee;border:1px solid #555;border-radius:6px}
button{width:100%;padding:12px;font-size:16px;background:#36c;color:#fff;border:0;border-radius:8px}
.c{background:#1c1c1c;border-radius:10px;padding:12px;margin:10px 0}.c b{font-size:18px}
.g{display:grid;grid-template-columns:1fr 1fr;gap:4px;margin-top:8px;font-size:14px}.w{color:#fb4}</style>
<h2>當沖觀察名單(上市+上櫃)</h2><p id="d"></p>
<label>股價上限(最高5000)<input id="p" type="number" inputmode="decimal" value="1000"></label>
<label>振幅下限%(最低2)<input id="a" type="number" inputmode="decimal" value="3.5"></label>
<label>日均量下限張(最低1000)<input id="v" type="number" inputmode="numeric" value="2000"></label>
<button id="go">篩選</button><div id="list"></div>
<h3>張數與風險報酬試算</h3>
<label>進場價<input id="e" type="number" inputmode="decimal"></label>
<label>停損價<input id="s" type="number" inputmode="decimal"></label>
<label>目標價<input id="t" type="number" inputmode="decimal"></label>
<label>最多賠(元)<input id="x" type="number" inputmode="numeric" value="2000"></label>
<label>手續費折數<input id="f" type="number" inputmode="decimal" value="1"></label>
<button id="calc">計算</button><p id="r"></p><p>僅供研究,不是投資建議。</p>
<script>
const DATA=__DATA__, $=i=>document.getElementById(i), n=i=>parseFloat($(i).value);
$('d').textContent='資料日期 '+DATA.date+'(更新於 '+DATA.built+')';
if(DATA.warn.length)$('d').after(el('p','注意:'+DATA.warn.join(';'),'w'));
function el(tag,text,cls){const x=document.createElement(tag);x.textContent=text;if(cls)x.className=cls;return x}
function draw(){const L=$('list');L.textContent='';
 const rows=DATA.rows.filter(r=>r['收盤']<=n('p')&&r['20日均振幅%']>=n('a')&&r['日均量(張)']>=n('v')).slice(0,15);
 if(!rows.length)L.appendChild(el('p','沒有符合條件的股票,可以空手。'));
 rows.forEach(r=>{const c=el('div','','c');c.appendChild(el('b',r['代號']+' '+r['名稱']+'('+r['市場']+')'+'  '+r['收盤']+'元'));const g=el('div','','g');
 for(const k of ['分數','20日均振幅%','日均量(張)','5日漲跌%','法人5日(張)','法人買超天數','族群上漲比例%','先賣後買','昨高','昨低','5日壓力','5日支撐'])g.appendChild(el('span',k+':'+r[k]));
 c.appendChild(g);if(r['提醒'])c.appendChild(el('div',r['提醒'],'w'));L.appendChild(c)})}
$('go').onclick=draw;
$('calc').onclick=()=>{const e=n('e'),s=n('s'),t=n('t'),x=n('x'),f=n('f');
 if(![e,s,t,x,f].every(Number.isFinite)){$('r').textContent='請填完所有欄位';return}
 const cost=e*(0.001425*f*2+0.0015),risk=Math.abs(e-s)+cost,win=Math.abs(t-e)-cost;
 $('r').textContent='張數 '+Math.floor(x/(risk*1000))+',風險報酬比 '+(win/risk).toFixed(2)+','+(win>risk?'可考慮':'不划算')};
draw();
</script></html>"""

def build():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    end = now.date() if now.hour >= 18 else now.date() - dt.timedelta(days=1)
    hist = m.collect(end)
    days = sorted(hist.date.unique(), reverse=True)
    parts = []
    for d in days[:m.CHIP_DAYS]:
        parts.append(m.chips(d)); m.time.sleep(3)
    s = m.screen(hist, m.pd.concat(parts), m.daytrade_list(days[0]), m.punished(), m.industries())
    rows = [] if s.empty else json.loads(m.report(s).to_json(orient="records", force_ascii=False))
    data = json.dumps({"date": days[0], "built": now.strftime("%Y-%m-%d %H:%M"), "rows": rows,
                       "warn": sorted(set(m.WARNINGS))},
                      ensure_ascii=False).replace("<", "\\u003c")
    os.makedirs("site", exist_ok=True)
    with open("site/index.html", "w", encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__", data))
    print("完成", len(rows), "檔候選")

if __name__ == "__main__":
    build()
