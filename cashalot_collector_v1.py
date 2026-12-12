#!/usr/bin/env python3
"""
Збирач курсів з Telegram-каналу CASHALOT (t.me/obminco) + побудова графіків.
Тільки стандартна бібліотека Python 3.8+, нічого встановлювати не треба.

Використання:
    python cashalot_collector_v1.py collect   # зчитати канал і дописати нові курси в CSV
    python cashalot_collector_v1.py plot      # зібрати cashalot_chart.html з CSV

Файли (cashalot_rates.csv, cashalot_chart.html) лежать поруч зі скриптом,
тому запуск з cron / Планувальника завдань працює з будь-якої папки.
"""
import csv
import html
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://t.me/s/obminco"
BASE = Path(__file__).resolve().parent
CSV_PATH = BASE / "cashalot_rates.csv"
HTML_PATH = BASE / "cashalot_chart.html"
FIELDS = ["post_id", "post_time", "collected_at", "pair", "marker", "bid", "ask"]

MARKERS = {"\u2b1c": "white", "\U0001f7e6": "blue"}  # білий / синій квадрат
MARK = r"([\u2b1c\U0001f7e6])?"

RE_PAIR = re.compile(r"\b([A-Z]{3})-([A-Z]{3})\s+([\d.,]+)\s*/\s*([\d.,]+)\s*" + MARK)
RE_USDT = re.compile(r"Ваш USDT:\s*з нас\s*([\d.,]+)\s*%\s*" + MARK)
RE_USD = re.compile(r"Ваш USD\s*" + MARK + r"\s*:\s*з вас\s*([\d.,]+)\s*%")
RE_GOLD = re.compile(r"золото\s*\(\s*([\d.,]+)\s*\$")


def num(s):
    return float(s.replace(",", "."))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def clean_text(fragment):
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return html.unescape(fragment)


def parse_text(text):
    """Повертає список (pair, marker, bid, ask) з тексту одного поста."""
    out = []
    for m in RE_PAIR.finditer(text):
        out.append((f"{m.group(1)}-{m.group(2)}", MARKERS.get(m.group(5), ""),
                    num(m.group(3)), num(m.group(4))))
    for m in RE_USDT.finditer(text):
        out.append(("FEE_USDT_z_nas_pct", MARKERS.get(m.group(2), ""), num(m.group(1)), ""))
    for m in RE_USD.finditer(text):
        out.append(("FEE_USD_z_vas_pct", MARKERS.get(m.group(1), ""), num(m.group(2)), ""))
    m = RE_GOLD.search(text)
    if m:
        out.append(("GOLD_USD_per_g", "", num(m.group(1)), ""))
    return out


def parse_page(page):
    posts = []
    for block in re.split(r'<div class="tgme_widget_message_wrap', page)[1:]:
        pid = re.search(r'data-post="[^"]+/(\d+)"', block)
        tm = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        tx = re.search(r'<div class="tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        if not (pid and tx):
            continue
        rows = parse_text(clean_text(tx.group(1)))
        if rows:
            posts.append((int(pid.group(1)), tm.group(1) if tm else "", rows))
    return posts


def load_rows():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def collect():
    posts = parse_page(fetch(URL))
    if not posts:
        print("Не знайшов жодного поста з курсами (можливо, змінилась верстка).")
        return 1
    existing = load_rows()
    last = {}
    for r in existing:  # останнє збережене значення для кожного (пост, пара, маркер)
        last[(r["post_id"], r["pair"], r["marker"])] = (r["bid"], r["ask"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_rows = []
    for pid, ptime, rows in posts:
        for pair, marker, bid, ask in rows:
            val = (str(bid), str(ask))
            if last.get((str(pid), pair, marker)) == val:
                continue
            new_rows.append({"post_id": pid, "post_time": ptime, "collected_at": now,
                             "pair": pair, "marker": marker, "bid": bid, "ask": ask})
    write_header = not CSV_PATH.exists()
    with CSV_PATH.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if write_header:
            w.writeheader()
        w.writerows(new_rows)
    print(f"Постів на сторінці: {len(posts)}, нових/змінених записів: {len(new_rows)}")
    return 0


TEMPLATE = """<!doctype html>
<html lang="uk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CASHALOT: курси</title>
<style>
body{font-family:system-ui,sans-serif;margin:16px;max-width:900px}
button{margin:0 6px 6px 0;padding:6px 10px;border:1px solid #bbb;background:#fff;border-radius:6px;cursor:pointer}
button.on{background:#257de0;color:#fff;border-color:#257de0}
.box{position:relative;height:420px}
</style></head><body>
<h2>CASHALOT: динаміка курсів</h2>
<div id="btns"></div>
<div class="box"><canvas id="c"></canvas></div>
<p id="note" style="color:#666;font-size:13px"></p>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<script>
const DATA = __DATA__;
let chart = null;
function show(key){
  document.querySelectorAll('#btns button').forEach(b=>b.classList.toggle('on', b.dataset.k===key));
  const s = DATA[key];
  const ds = [{label:'bid / значення', data:s.bid, borderColor:'#257de0', backgroundColor:'#257de0', tension:.2}];
  if (s.ask.some(v=>v!==null)) ds.push({label:'ask', data:s.ask, borderColor:'#f47230', backgroundColor:'#f47230', borderDash:[6,4], tension:.2});
  if (chart) chart.destroy();
  chart = new Chart(document.getElementById('c'), {type:'line', data:{labels:s.t, datasets:ds},
    options:{responsive:true, maintainAspectRatio:false, interaction:{mode:'index', intersect:false}}});
  document.getElementById('note').textContent = 'Точок: ' + s.t.length;
}
Object.keys(DATA).forEach(k=>{const b=document.createElement('button');b.textContent=k;b.dataset.k=k;b.onclick=()=>show(k);document.getElementById('btns').appendChild(b);});
const first = Object.keys(DATA)[0]; if (first) show(first);
</script></body></html>
"""


def plot():
    rows = load_rows()
    if not rows:
        print("CSV порожній, спочатку запустіть: collect")
        return 1
    series = {}
    for r in rows:  # для кожного поста беремо останнє збережене значення
        key = r["pair"] + (f" ({r['marker']})" if r["marker"] else "")
        series.setdefault(key, {})[(r["post_time"] or r["collected_at"], r["post_id"])] = r
    data = {}
    for key, pts in sorted(series.items()):
        ordered = sorted(pts.items())
        data[key] = {
            "t": [k[0][:16].replace("T", " ") for k, _ in ordered],
            "bid": [float(v["bid"]) if v["bid"] != "" else None for _, v in ordered],
            "ask": [float(v["ask"]) if v["ask"] != "" else None for _, v in ordered],
        }
    HTML_PATH.write_text(TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)),
                         encoding="utf-8")
    print(f"Збережено: {HTML_PATH}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "collect":
        sys.exit(collect())
    if cmd == "plot":
        sys.exit(plot())
    print(__doc__)
    sys.exit(2)
