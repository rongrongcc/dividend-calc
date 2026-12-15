#!/usr/bin/env python3
"""每個工作天由 GitHub Actions 執行：抓 MoneyDJ 基金資料和玉山銀行即期匯率（抓不到時改用市場匯率加台銀價差估計），更新 data.json。

- 只用 Python 標準函式庫，不用另外安裝套件。
- 某一檔或匯率抓失敗時，保留 data.json 原本的值，不會清掉。
- 只有資料真的有變動，才更新該項目的 updatedAt。App 用這個時間和你手動修改的時間比較，較新的優先。
"""
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
FUNDS = ROOT / "funds.json"
UA = "Mozilla/5.0 (compatible; dividend-calc-updater/1.0)"
MDJ = "https://www.moneydj.com/funddj"
DATE_RE = re.compile(r"^\d{4}/\d{2}/\d{2}$")


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url, encoding):
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-TW"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode(encoding, errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise last


class Tables(HTMLParser):
    """把 HTML 裡的表格讀成 [ {cls, rows:[[cell text,...],...]} ]，支援巢狀表格。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.stack.append({"cls": a.get("class") or "", "rows": [], "cell": None})
        elif not self.stack:
            return
        elif tag == "tr":
            self.stack[-1]["rows"].append([])
        elif tag in ("td", "th"):
            t = self.stack[-1]
            if not t["rows"]:
                t["rows"].append([])
            t["cell"] = []
        elif tag == "br" and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(" ")

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack[-1]
        if tag in ("td", "th") and t["cell"] is not None:
            t["rows"][-1].append(re.sub(r"\s+", " ", "".join(t["cell"])).strip())
            t["cell"] = None
        elif tag == "table":
            self.stack.pop()
            if t["cell"] is not None and t["rows"]:
                t["rows"][-1].append("".join(t["cell"]).strip())
            self.tables.append({"cls": t["cls"], "rows": [r for r in t["rows"] if r]})

    def handle_data(self, data):
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(data)


def tables(html):
    p = Tables()
    p.feed(html)
    return [t for t in p.tables if "t01" in t["cls"].split()]


def num(s):
    s = (s or "").replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def perf(code, src):
    """績效表：淨值、淨值日期、年化標準差、近一年含息報酬（單筆申購原幣）。"""
    page = "yp012000" if src == "on" else "yp012001"
    ts = tables(fetch(f"{MDJ}/yp/{page}.djhtm?a={code}", "big5"))
    out = {}
    for t in ts:
        rows = t["rows"]
        head = rows[0] if rows else []
        if len(rows) >= 2 and head and head[0].startswith("淨值日期"):
            v = rows[1]
            if DATE_RE.match(v[0]):
                out["navDate"] = v[0]
            nav = num(v[1]) if len(v) > 1 else None
            if nav and nav > 0:
                out["nav"] = nav
            for i, h in enumerate(head):
                if "標準差" in h.replace(" ", "") and i < len(v):
                    vol = num(v[i])
                    if vol is not None and vol >= 0:
                        out["vol"] = vol
        if any(r and r[0].startswith("單筆申購(原幣)") for r in rows):
            hdr = next((r for r in rows if "一年" in r), None)
            row = next(r for r in rows if r and r[0].startswith("單筆申購(原幣)"))
            if hdr:
                i = hdr.index("一年")
                if i < len(row):
                    tr = num(row[i])
                    if tr is not None:
                        out["tr"] = tr
    if "navDate" in out:
        if "vol" in out:
            out["volDate"] = out["navDate"]
        if "tr" in out:
            out["trDate"] = out["navDate"]
    return out


def dividend(code, src):
    """配息紀錄：最近一次每單位配息、除息日、發放日。"""
    url = f"{MDJ}/yp/funddividend.djhtm?a={code}" if src == "on" else f"{MDJ}/yp/wb05.djhtm?a={code}"
    ts = tables(fetch(url, "big5"))
    for t in ts:
        rows = t["rows"]
        if not rows or "除息日" not in rows[0]:
            continue
        h = rows[0]
        ix = {k: next((i for i, x in enumerate(h) if x.startswith(k)), None) for k in ("除息日", "發放日", "每單位")}
        for r in rows[1:]:
            if len(r) < len(h) - 1 or ix["每單位"] is None:
                continue
            div = num(r[ix["每單位"]])
            if div is None:
                continue
            out = {"div": div}
            d = r[ix["除息日"]] if ix["除息日"] is not None else ""
            if DATE_RE.match(d):
                out["divDate"] = d
            p = r[ix["發放日"]] if ix["發放日"] is not None else ""
            if DATE_RE.match(p):
                out["payDate"] = p
                out["payEst"] = False
            return out
    return {}


# 台銀網站會擋雲端主機，所以改用國際市場匯率（中價），再加減台銀平常的即期買賣價差估算。
# 價差比例取自 2026/12/15 台銀即期牌價：(賣出 − 買入) ÷ 2 ÷ 中價
FX_API = "https://open.er-api.com/v6/latest/USD"
HALF_SPREAD = {"USD": 0.0015, "ZAR": 0.0212, "AUD": 0.0047}


def market_fx():
    """國際市場匯率換算成新台幣，加上台銀即期價差，估計台銀即期買入、賣出價。"""
    d = json.loads(fetch(FX_API, "utf-8"))
    if d.get("result") != "success":
        raise RuntimeError(f"匯率來源回傳 {d.get('result')}")
    r = d["rates"]
    twd = float(r["TWD"])
    out = {}
    for c, b, s in (("USD", "usdBuy", "usdSell"), ("ZAR", "zarBuy", "zarSell"), ("AUD", "audBuy", "audSell")):
        if c == "USD":
            mid = twd
        elif c in r and r[c]:
            mid = twd / float(r[c])
        else:
            continue
        h = HALF_SPREAD[c]
        digits = 3 if c == "ZAR" else 2
        out[b] = round(mid * (1 - h), digits + 1)
        out[s] = round(mid * (1 + h), digits + 1)
    t = d.get("time_last_update_unix")
    when = datetime.fromtimestamp(int(t) + 8 * 3600, timezone.utc).strftime("%Y/%m/%d") if t else ""
    out["source"] = f"估計：市場匯率 {when}＋台銀價差"
    return out


ESUN = "https://www.esunbank.com/zh-tw/personal/deposit/rate/forex/foreign-exchange-rates"
SPEC_RE = re.compile(
    r'"name"\s*:\s*"[^"]*即期匯率\s*銀行(買入|賣出)"[^{}]*?"currency"\s*:\s*"([A-Z]{3})"[^{}]*?'
    r'"currentExchangeRate"\s*:\s*\{[^{}]*?"price"\s*:\s*"([\d.]+)"[^{}]*?"validFrom"\s*:\s*"([^"]+)"'
)


def esun_fx():
    """玉山銀行即期匯率：網頁裡的標準格式資料（schema.org ExchangeRateSpecification）。"""
    html = fetch(ESUN, "utf-8")
    rates, when = {}, ""
    for side, cur, price, valid in SPEC_RE.findall(html):
        v = num(price)
        if v and v > 0:
            rates.setdefault(cur, {})["buy" if side == "買入" else "sell"] = v
            when = when or valid
    if not all(k in rates.get("USD", {}) for k in ("buy", "sell")):
        raise RuntimeError("玉山網頁裡找不到美元即期匯率")
    out = {}
    for c, b, s in (("USD", "usdBuy", "usdSell"), ("ZAR", "zarBuy", "zarSell"), ("AUD", "audBuy", "audSell")):
        r = rates.get(c, {})
        if "buy" in r and "sell" in r:
            out[b], out[s] = r["buy"], r["sell"]
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})", when)
    out["source"] = f"玉山即期 {m.group(1)}/{m.group(2)}/{m.group(3)} {m.group(4)}" if m else "玉山即期"
    return out


def changed(old, new, ignore=("updatedAt", "source")):
    return any(old.get(k) != v for k, v in new.items() if k not in ignore)


def main():
    data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
    data.setdefault("funds", {})
    data["funds"] = data["funds"] or {}
    fund_list = json.loads(FUNDS.read_text(encoding="utf-8"))["funds"]
    stamp = now_iso()
    errors, any_change = [], False

    try:
        try:
            fx = esun_fx()
        except Exception as e:  # noqa: BLE001
            errors.append(f"玉山匯率：{e}（改用市場匯率估計）")
            fx = market_fx()
        old = data.get("fx") or {}
        if changed(old, fx):
            fx["updatedAt"] = stamp
            data["fx"] = fx
            any_change = True
        print("匯率", fx)
    except Exception as e:  # noqa: BLE001
        errors.append(f"匯率：{e}")

    for f in fund_list:
        fid, code, src = f["id"], f.get("code", ""), f.get("src", "off")
        if not code:
            continue
        new = {"code": code}
        try:
            new.update(perf(code, src))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{fid} 績效：{e}")
        time.sleep(1)
        try:
            new.update(dividend(code, src))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{fid} 配息：{e}")
        time.sleep(1)
        if len(new) == 1:
            errors.append(f"{fid}（{code}）沒有抓到任何資料")
            continue
        old = data["funds"].get(fid) or {}
        merged = {**{k: v for k, v in old.items() if k != "updatedAt"}, **new}
        if changed(old, merged) or "updatedAt" not in old:
            merged["updatedAt"] = stamp
            data["funds"][fid] = merged
            any_change = True
        print(fid, new)

    data["checkedAt"] = stamp
    if any_change:
        data["updatedAt"] = stamp
    data["errors"] = errors
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for e in errors:
        print("警告：", e, file=sys.stderr)
    # 全部失敗才讓 Actions 顯示紅燈，部分失敗只記錄在 data.json 的 errors
    if errors and not any_change and len(errors) >= len(fund_list):
        sys.exit(1)


if __name__ == "__main__":
    main()
