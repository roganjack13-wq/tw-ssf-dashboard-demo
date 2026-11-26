"""ssf_events.py — 個股新聞與財經行事曆（除權息、股東會、處置、停券），只用公開來源

行事曆每一筆：{date:'YYYY-MM-DD', end:'YYYY-MM-DD'|None, type, title, detail, src}
type：ex＝除權息、meeting＝股東會、disposal＝處置、margin＝停券（融券回補）、news＝新聞
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
import urllib.parse
from pathlib import Path

import ssf_market as market
from ssf_market import http, jget

DATA = Path(__file__).resolve().parent / "data"
_cache: dict = {}


def _roc(s: str) -> str | None:
    """'115/12/10'、'1151210'、'115年12月10日' → '2026-12-10'"""
    s = (s or "").strip()
    m = re.match(r"(\d{2,3})\D?(\d{1,2})\D?(\d{1,2})", s) if not re.fullmatch(r"\d{7}", s) else \
        re.match(r"(\d{3})(\d{2})(\d{2})", s)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def _cached(key: str, ttl: float, fn):
    """記憶體＋磁碟快取；抓失敗就用舊的。"""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    disk = DATA / f"cache_{key}.json"
    if not hit and disk.exists():
        try:
            d = json.loads(disk.read_text("utf-8"))
            hit = (d["ts"], d["v"])
            _cache[key] = hit
            if time.time() - hit[0] < ttl:
                return hit[1]
        except (ValueError, KeyError):
            hit = None
    try:
        v = fn()
    except Exception:   # noqa: BLE001
        return hit[1] if hit else []
    _cache[key] = (time.time(), v)
    DATA.mkdir(exist_ok=True)
    disk.write_text(json.dumps({"ts": time.time(), "v": v}, ensure_ascii=False), "utf-8")
    return v


# ---------------------------------------------------------------- 全市場清單（6 小時更新一次）
def _ex_upcoming():
    out = []
    try:
        r = jget("https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json")
        for x in r.get("data", []):
            d = _roc(x[0])
            if d:
                out.append({"sid": x[1].strip(), "date": d, "type": "ex", "title": x[3].strip() or "除權息",
                            "detail": "證交所除權除息預告", "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        r = jget("https://www.tpex.org.tw/web/stock/exright/preAnnounce/prepost_result.php?l=zh-tw&o=json")
        for x in (r["tables"][0]["data"] if r.get("tables") else []):
            d = _roc(x[0])
            if d:
                out.append({"sid": x[1].strip(), "date": d, "type": "ex", "title": x[3].strip() or "除權息",
                            "detail": "櫃買中心除權除息預告", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out


def _meetings():
    out = []
    try:
        for x in jget("https://openapi.twse.com.tw/v1/opendata/t187ap38_L"):
            d = _roc(x.get("股東常(臨時)會日期-日期", ""))
            stop = _roc(x.get("停止過戶起訖日期-起", ""))
            if d:
                kind = x.get("股東常(臨時)會日期-常或臨時", "").strip()
                out.append({"sid": x.get("公司代號", "").strip(), "date": d, "type": "meeting",
                            "title": f"股東{kind or '會'}", "detail": f"停止過戶起日 {stop}" if stop else "", "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        for x in jget("https://www.tpex.org.tw/openapi/v1/t187ap41_O"):
            d = _roc(x.get("開會日期", ""))
            if d:
                out.append({"sid": x.get("公司代號", "").strip(), "date": d, "type": "meeting",
                            "title": f"股東{x.get('股東常(臨時)會', '').strip() or '會'}", "detail": "", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out


def _disposal():
    out = []
    try:
        for x in jget("https://openapi.twse.com.tw/v1/announcement/punish"):
            p = re.findall(r"(\d{3})/(\d{2})/(\d{2})", x.get("DispositionPeriod", ""))
            if len(p) == 2:
                a, b = (_roc("/".join(t)) for t in p)
                out.append({"sid": x.get("Code", "").strip(), "date": a, "end": b, "type": "disposal",
                            "title": "處置中", "detail": (x.get("DispositionMeasures") or "")[:80], "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        for x in jget("https://www.tpex.org.tw/openapi/v1/tpex_disposal_information"):
            p = re.findall(r"\d{7}", x.get("DispositionPeriod", ""))
            if len(p) == 2:
                out.append({"sid": x.get("SecuritiesCompanyCode", "").strip(), "date": _roc(p[0]), "end": _roc(p[1]),
                            "type": "disposal", "title": "處置中", "detail": (x.get("DisposalCondition") or "")[:80],
                            "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out


def _margin():
    out = []
    today = dt.date.today()
    try:
        r = jget("https://www.twse.com.tw/rwd/zh/marginTrading/BFI84U?response=json")
        for x in r.get("data", []):
            d = _roc(x[2])
            if d:
                out.append({"sid": x[0].strip(), "date": d, "type": "margin", "title": "融券最後回補",
                            "detail": f"原因：{x[4].strip()}", "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        f = lambda d: f"{d.year - 1911}/{d.month:02d}/{d.day:02d}"
        u = ("https://www.tpex.org.tw/web/stock/margin_trading/term/term_result.php?l=zh-tw&o=json"
             f"&sd={urllib.parse.quote(f(today - dt.timedelta(days=14)))}&ed={urllib.parse.quote(f(today + dt.timedelta(days=90)))}")
        r = jget(u)
        for x in (r["tables"][0]["data"] if r.get("tables") else []):
            d = _roc(x[2])
            if d:
                out.append({"sid": x[0].strip(), "date": d, "type": "margin", "title": "融券最後回補",
                            "detail": f"原因：{x[4].strip()}", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out



# ---------------------------------------------------------------- 過去兩年的歷史（一天更新一次）
HIST_DAYS = 730
EX_NAME = {"息": "除息", "權": "除權", "權息": "除權息"}


def _span():
    a, b = dt.date.today() - dt.timedelta(days=HIST_DAYS), dt.date.today()
    return a, b


def _clean(s) -> str:
    return re.sub(r"\(.*?\)|<[^>]+>", "", str(s or "")).strip()


def _ex_hist():
    """已經除權息的紀錄：證交所 TWT49U、櫃買中心 exDailyQ。"""
    a, b = _span()
    out = []
    try:
        r = jget(f"https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={a:%Y%m%d}&endDate={b:%Y%m%d}&response=json", timeout=60)
        for x in r.get("data", []):
            d = _roc(x[0])
            if d:
                out.append({"sid": x[1].strip(), "date": d, "type": "ex", "title": EX_NAME.get(x[6].strip(), x[6].strip() or "除權息"),
                            "detail": f"權值＋息值 {x[5]}；除權息前收盤 {x[3]}、參考價 {x[4]}", "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        r = jget(f"https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate={a:%Y/%m/%d}&endDate={b:%Y/%m/%d}&response=json", timeout=60)
        for x in (r["tables"][0]["data"] if r.get("tables") else []):
            d = _roc(x[0])
            if d:
                out.append({"sid": x[1].strip(), "date": d, "type": "ex", "title": x[8].strip() or "除權息",
                            "detail": f"權值＋息值 {x[7]}；除權息前收盤 {x[3]}、參考價 {x[4]}", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out


def _disposal_hist():
    """處置紀錄（含正在處置的）：證交所 punish、櫃買中心 disposal。"""
    a, b = _span()
    out = []
    try:
        r = jget(f"https://www.twse.com.tw/rwd/zh/announcement/punish?startDate={a:%Y%m%d}&endDate={b:%Y%m%d}"
                 "&querytype=3&response=json", timeout=60)
        for x in r.get("data", []):
            p = re.findall(r"(\d{3})/(\d{2})/(\d{2})", str(x[6]))
            if len(p) == 2:
                s, e = (_roc("/".join(t)) for t in p)
                out.append({"sid": str(x[2]).strip(), "date": s, "end": e, "type": "disposal",
                            "title": _clean(x[7]) or "處置", "detail": f"原因：{_clean(x[5])}", "src": "證交所"})
    except Exception:   # noqa: BLE001
        pass
    try:
        r = jget(f"https://www.tpex.org.tw/www/zh-tw/bulletin/disposal?startDate={a:%Y/%m/%d}&endDate={b:%Y/%m/%d}"
                 "&response=json", timeout=60)
        for x in (r["tables"][0]["data"] if r.get("tables") else []):
            p = re.findall(r"(\d{3})/(\d{2})/(\d{2})", str(x[5]))
            if len(p) == 2:
                s, e = (_roc("/".join(t)) for t in p)
                out.append({"sid": str(x[2]).strip(), "date": s, "end": e, "type": "disposal",
                            "title": _clean(x[7]) or "處置", "detail": f"原因：{_clean(x[6])}", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    return out


def _margin_hist():
    """停券（融券最後回補）：櫃買中心有兩年歷史；證交所只有預告表，所以每天抓到的存起來，紀錄從開始使用那天累積。"""
    a, b = _span()
    out = []
    try:
        r = jget(f"https://www.tpex.org.tw/www/zh-tw/margin/term?startDate={a:%Y/%m/%d}"
                 f"&endDate={b + dt.timedelta(days=90):%Y/%m/%d}&response=json", timeout=60)
        for x in (r["tables"][0]["data"] if r.get("tables") else []):
            s, e = _roc(x[2]), _roc(x[3])
            if s:
                out.append({"sid": x[0].strip(), "date": s, "end": e, "type": "margin", "title": "停券（融券最後回補）",
                            "detail": f"原因：{x[4].strip()}", "src": "櫃買中心"})
    except Exception:   # noqa: BLE001
        pass
    keep = DATA / "margin_twse_hist.json"
    try:
        old = json.loads(keep.read_text("utf-8"))
    except (OSError, ValueError):
        old = []
    try:
        r = jget("https://www.twse.com.tw/rwd/zh/marginTrading/BFI84U?response=json")
        for x in r.get("data", []):
            s, e = _roc(x[2]), _roc(x[3])
            if s:
                old.append({"sid": x[0].strip(), "date": s, "end": e, "type": "margin", "title": "停券（融券最後回補）",
                            "detail": f"原因：{x[4].strip()}", "src": "證交所"})
        uniq = {(r["sid"], r["date"]): r for r in old}
        old = sorted(uniq.values(), key=lambda r: r["date"])
        DATA.mkdir(exist_ok=True)
        keep.write_text(json.dumps(old, ensure_ascii=False), "utf-8")
    except Exception:   # noqa: BLE001
        pass
    return out + old


def calendar(sid: str) -> list:
    """只回這一檔股票（代號完全相同）的除權息、股東會、處置、停券：過去兩年＋已公告的未來日期。"""
    rows = []
    for key, ttl, fn in (("ex", 6 * 3600, _ex_upcoming), ("meeting", 6 * 3600, _meetings),
                         ("disposal", 6 * 3600, _disposal), ("exhist", 20 * 3600, _ex_hist),
                         ("disphist", 6 * 3600, _disposal_hist), ("marginhist", 6 * 3600, _margin_hist)):
        rows += [dict(r) for r in _cached(key, ttl, fn) if r.get("sid") == sid]
    for r in rows:                      # 證交所只寫「息」「權」→ 寫完整
        if r["type"] == "ex" and r["title"] in EX_NAME:
            r["title"] = EX_NAME[r["title"]]
    rows.sort(key=lambda r: (r["title"] == "處置中", "預告" in (r.get("detail") or "")))   # 同一天重複時留歷史那筆（資料較完整）
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["date"] or "", reverse=True):
        k = (r["date"], r["type"]) if r["type"] in ("ex", "disposal", "margin") else (r["date"], r["type"], r["title"])
        if k not in seen and r["date"]:
            seen.add(k)
            r.pop("sid", None)
            out.append(r)
    return out


# ---------------------------------------------------------------- 新聞
def _cnyes(name: str) -> list:
    d = jget("https://api.cnyes.com/media/api/v1/search?q=" + urllib.parse.quote(name) + "&limit=30")
    out = []
    for x in d.get("items", {}).get("data", []):
        title = html.unescape(re.sub("<[^>]+>", "", x.get("title", "")))
        t = int(x.get("publishAt") or 0)
        out.append({"time": t, "date": dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d"),
                    "hm": dt.datetime.fromtimestamp(t).strftime("%H:%M"), "title": title,
                    "url": f"https://news.cnyes.com/news/id/{x.get('newsId')}", "src": "鉅亨網"})
    return out


def _gnews(q: str) -> list:
    from email.utils import parsedate_to_datetime
    x = http("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:14d")
             + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", x, re.S):
        t = re.search(r"<title>(.*?)</title>", item, re.S)
        link = re.search(r"<link>(.*?)</link>", item, re.S)
        pd_ = re.search(r"<pubDate>(.*?)</pubDate>", item, re.S)
        src = re.search(r"<source[^>]*>(.*?)</source>", item, re.S)
        if not (t and link and pd_):
            continue
        when = parsedate_to_datetime(pd_.group(1)).astimezone()
        out.append({"time": int(when.timestamp()), "date": when.strftime("%Y-%m-%d"), "hm": when.strftime("%H:%M"),
                    "title": html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))).strip(),
                    "url": html.unescape(link.group(1)).strip(),
                    "src": html.unescape(src.group(1)) if src else "Google 新聞"})
    return out


def _cnyes_code(sid: str) -> list:
    """鉅亨用股票代號搜尋（標題常寫成「南亞(1303)」）。"""
    d = jget("https://ess.api.cnyes.com/ess/api/v1/news/keyword?q=" + urllib.parse.quote(sid) + "&limit=30&page=1")
    out = []
    for x in (d.get("data") or {}).get("items", []):
        title = html.unescape(re.sub("<[^>]+>", "", x.get("title", "")))
        t = int(x.get("publishAt") or 0)
        out.append({"time": t, "date": dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d"),
                    "hm": dt.datetime.fromtimestamp(t).strftime("%H:%M"), "title": title,
                    "url": f"https://news.cnyes.com/news/id/{x.get('newsId')}", "src": "鉅亨網"})
    return out


NOT_STOCK = ("東南亞", "南亞洲", "南亞地區", "南亞國家", "文化創意", "創意產業", "創意設計")      # 含股票名稱、但講的不是那家公司的詞


def related(title: str, sid: str, name: str) -> bool:
    """標題真的在講這檔股票才算：有代號，或有名稱、而且不是別家公司名稱的一部分（南亞≠南亞科、東南亞）。"""
    if re.search(r"(?<![\d.])%s(?![\d.])" % re.escape(sid), title):
        return True
    if re.search(r"類股|指數|產業(?!.{0,2}[(（]\d)", title):     # 「文化創意產業指數類股」這類：講的是類股，不是這家公司
        return False
    covers = []          # 標題裡「包住」這個名稱的其他詞的位置
    for w in [n for n in _all_names() if n != name and name in n] + [w for w in NOT_STOCK if name in w]:
        covers += [(m.start(), m.start() + len(w)) for m in re.finditer(re.escape(w), title)]
    for m in re.finditer(re.escape(name), title):
        if not any(a <= m.start() and m.end() <= b for a, b in covers):
            return True
    return False


MARKET_WORDS = ("台股盤後", "台股收盤", "台股盤中", "台股風向球", "加權指數", "大盤", "三大法人", "外資", "投信", "自營商",
                "類股", "概念股", "族群", "排行", "焦點股", "主動式ETF", "盤勢", "晨報", "早報", "美股")


def score(title: str, sid: str, name: str) -> int:
    """新聞跟這檔股票有多相關（越高越相關）；只有 related() 成立的才會算。
    加分：標題有代號、標題開頭就是這家公司（公司公告「台積電:」、「南亞(1303)」）。
    扣分：同一個標題點名很多檔股票、大盤或法人進出的綜合新聞。"""
    s = 1
    if re.search(r"(?<![\d.])%s(?![\d.])" % re.escape(sid), title):
        s += 2
    head = title[:16]
    if name in head or sid in head:
        s += 2
    if re.match(r"\s*(%s|%s)\s*[:：(（]" % (re.escape(name), re.escape(sid)), title):
        s += 2                                   # 公司自己的公告、個股速報
    others = 0
    rest = title.replace(name, " ")
    for n in _all_names():
        if n != name and len(n) >= 2 and n in rest:
            others += 1
            rest = rest.replace(n, " ")
    others += len([c for c in re.findall(r"(?<!\d)\d{4,6}[A-Z]?(?!\d)", title) if c != sid and not c.startswith("20")])
    s -= 1 if others == 1 else 2 if others in (2, 3) else 4 if others >= 4 else 0
    if others >= 1 or not (name in head or sid in head):     # 大盤／法人綜合新聞：主角不是這檔才扣
        s -= min(2, sum(1 for w in MARKET_WORDS if w in title))
    return s


def _all_names() -> list:
    return sorted({r["name"] for r in market.load_universe()}, key=len, reverse=True)


def news(sid: str, name: str) -> list:
    def fetch():
        rows = []
        for fn, arg in ((_cnyes_code, sid), (_cnyes, name)):
            try:
                rows += fn(arg)
            except Exception:   # noqa: BLE001
                pass
        def ok(r):
            if not related(r["title"], sid, name):
                return False
            r["score"] = score(r["title"], sid, name)
            return r["score"] >= 1
        rows = [r for r in rows if ok(r)]
        if len(rows) < 8:
            try:
                rows += [r for r in _gnews(f"{name} {sid}") if ok(r)]
            except Exception:   # noqa: BLE001
                pass
        seen, out = [], []
        for r in sorted(rows, key=lambda r: (-r["time"], -len(r["title"]))):
            k = re.sub(r"\W", "", r["title"])[:24]
            if not any(k.startswith(s) or s.startswith(k) for s in seen):   # 同一則的長短標題算重複
                seen.append(k)
                out.append(r)
        return out[:30]
    return _cached(f"news4_{sid}", 15 * 60, fetch)      # news4：換了篩選規則，不沿用舊快取
