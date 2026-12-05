"""ssf_market.py — 股期看盤：標的清單、報價、日 K、分 K、指標（5 日平均振幅、47 日新高、相對大盤）

資料來源：
- 標的清單：期交所「股票期貨、選擇權商品代碼」網頁（每天快取一次）
- 盤中報價：群益 API（你自己的帳號；一次最多訂 100 檔，所以全部標的分批輪流訂閱，打開的那一檔一直即時）；
  群益還沒連上時才用期交所／證交所 MIS（公開，延遲數秒）
- 日 K：用你自己的群益帳號抓（kline.py，存本機快取）；加權指數日 K 用 Yahoo Finance
- 分 K：群益（前幾個交易日；收盤後含今天）＋ 公開來源（今天）
只看盤，沒有任何下單功能。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import kline

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

FUT_SESSION = 1      # 股期日 K 只抓日盤（跟現股、盤中報價同一個基準；群益預設的全盤含夜盤）
N_HIGH = 47          # 47 日新高：今天最高 > 前 46 個交易日的最高價
UA = {"User-Agent": "Mozilla/5.0"}
CTX = ssl.create_default_context()
CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT   # 證交所／期交所憑證在 Python 3.13 要關嚴格模式（仍驗憑證鏈）
MONTH_CODE = "ABCDEFGHIJKL"
_lock = threading.RLock()


# ---------------------------------------------------------------- HTTP
def http(url, data=None, headers=None, timeout=20) -> str:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    last = None
    for _ in range(2):
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "replace")
        except Exception as e:   # noqa: BLE001
            last = e
            time.sleep(1)
    raise last   # type: ignore[misc]


def jget(url, **kw):
    return json.loads(http(url, **kw))


def jpost(url, obj, timeout=20):
    return json.loads(http(url, json.dumps(obj).encode(), {"Content-Type": "application/json"}, timeout))


def num(v):
    try:
        f = float(str(v).replace(",", ""))
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def today_s() -> str:
    return dt.date.today().strftime("%Y-%m-%d")


def market_open(now=None) -> bool:
    now = now or dt.datetime.now()
    return now.weekday() < 5 and dt.time(8, 30) <= now.time() <= dt.time(13, 50)


def night_session(now=None) -> bool:
    """期貨夜盤時段：週一～週五 15:00 到隔天 05:00（週五夜盤到週六 05:00）。"""
    now = now or dt.datetime.now()
    t, wd = now.time(), now.weekday()
    return (wd < 5 and t >= dt.time(15, 0)) or (1 <= wd <= 5 and t < dt.time(5, 0))


def night_set() -> set:
    """有夜盤的股期契約（期交所商品表的「夜盤」欄）。"""
    return {r["fut"] for r in (_univ["rows"] or []) if r.get("night")}


def night_quote(fut: str) -> dict | None:
    """這個股期在夜盤時段的群益報價（5 分鐘內有更新才算）。"""
    with CAP_LOCK:
        q = CAP["night"].get(fut)
    return q if q and time.time() - q.get("at", 0) < 300 else None


# ---------------------------------------------------------------- 股期清單
_univ = {"date": "", "rows": [], "fail_at": 0.0}
_univ_lock = threading.Lock()


def load_universe(force=False) -> list:
    """期交所「股票期貨、選擇權商品代碼」表 → 每個股期契約一筆。
    記憶體快取；一天抓一次；抓失敗用舊的，而且 10 分鐘內不再重抓（避免網路斷了整頁卡住）。"""
    if _univ["rows"] and _univ["date"] == today_s() and not force:
        return _univ["rows"]
    with _univ_lock:
        if _univ["rows"] and _univ["date"] == today_s() and not force:
            return _univ["rows"]
        cache = DATA / "universe.json"
        old = None
        if cache.exists():
            try:
                old = json.loads(cache.read_text("utf-8"))
            except ValueError:
                old = None
        if old and not force and old.get("date") == today_s():
            _univ.update(date=old["date"], rows=old["rows"])
            return old["rows"]
        if old and not force and time.time() - _univ["fail_at"] < 600:
            return old["rows"]
        try:
            rows = _fetch_universe()
            _univ.update(date=today_s(), rows=rows, fail_at=0.0)
            return rows
        except Exception:   # noqa: BLE001
            _univ["fail_at"] = time.time()
            if old:
                _univ["rows"] = old["rows"]          # 日期不更新：10 分鐘後會再試
                return old["rows"]
            raise OSError("期交所股期清單抓不到，而且本機沒有舊的清單")


def _fetch_universe() -> list:
    cache = DATA / "universe.json"
    import html as _html
    if True:   # 保留原本的縮排結構
        h = http("https://www.taifex.com.tw/cht/2/stockLists", timeout=30)
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
            c = [_html.unescape(re.sub("<[^>]+>", "", x)).strip()
                 for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            if len(c) < 14 or not re.fullmatch(r"[A-Z0-9]{2}", c[0]) or "股票期貨" not in c[4]:
                continue
            unit = int(c[11].replace(",", "") or 0)
            etf = bool(c[9] or c[10])
            rows.append({"prefix": c[0], "fut": c[0] + "F", "sid": c[2], "name": c[3], "mult": unit,
                         "small": unit in (100, 1000), "etf": etf,
                         "market": "tse" if (c[7] or c[9]) else "otc", "night": c[13] not in ("", "-")})
        if len(rows) < 100:
            raise ValueError(f"只解析到 {len(rows)} 筆，網頁格式可能改了")
        DATA.mkdir(exist_ok=True)
        cache.write_text(json.dumps({"date": today_s(), "rows": rows}, ensure_ascii=False), "utf-8")
        return rows


def contract(fut: str) -> dict | None:
    return next((r for r in load_universe() if r["fut"] == fut), None)


def by_stock() -> dict:
    """{現股代號: [契約...]}（標準型排前面）"""
    out: dict = {}
    for r in load_universe():
        out.setdefault(r["sid"], []).append(r)
    for v in out.values():
        v.sort(key=lambda r: r["small"])
    return out


def std_fut(fut: str) -> str:
    """小型契約沒有自己的連續日 K 習慣用法，用同標的的標準型（價格相同）。"""
    c = contract(fut)
    if c and c["small"]:
        for x in by_stock().get(c["sid"], []):
            if not x["small"]:
                return x["fut"]
    return fut


# ---------------------------------------------------------------- 盤中報價（公開來源）
_q = {"fut": (0.0, {}, {}), "stk": (0.0, {}), "src": "", "err": ""}


def _third_wed(y, m):
    d = dt.date(y, m, 15)
    return d + dt.timedelta(days=(2 - d.weekday()) % 7)


def _taifex_quotes():
    """期交所 MIS：一次回全部股期（各月份）與現貨。→ ({期貨代碼3碼: 近月報價}, {現股代號: 現貨報價})"""
    rows = []
    for kind in ("4", "5", "8", "9"):     # 個股、ETF、小型個股、小型 ETF 期貨
        body = {"MarketType": "0", "SymbolType": "F", "KindID": kind, "CID": "", "ExpireMonth": "",
                "RowSize": "全部", "PageNo": "", "SortColumn": "", "AscDesc": "A"}
        try:
            rows += jpost("https://mis.taifex.com.tw/futures/api/getQuoteList", body, 15)["RtData"]["QuoteList"]
        except Exception:   # noqa: BLE001
            if kind == "4":
                raise
    today = dt.date.today()
    futs, spot = {}, {}
    for x in rows:
        sym = x.get("SymbolID", "")
        q = {"last": num(x.get("CLastPrice")), "ref": num(x.get("CRefPrice")), "open": num(x.get("COpenPrice")),
             "high": num(x.get("CHighPrice")), "low": num(x.get("CLowPrice")),
             "date": x.get("CDate") or "", "time": x.get("CTime") or "", "src": "期交所公開（延遲）"}
        if sym.endswith("-S"):
            spot.setdefault(x.get("SpotID", ""), q)
            continue
        m = re.fullmatch(r"([A-Z]{3})([A-L])(\d)-F", sym)
        if not m:
            continue
        y = 2020 + int(m.group(3))
        y += 10 if y < today.year - 1 else 0
        mon = MONTH_CODE.index(m.group(2)) + 1
        exp = _third_wed(y, mon)
        if exp < today:
            continue
        q.update(sym=sym, ym=f"{y}{mon:02d}", expiry=exp.isoformat(), vol=num(x.get("CTotalVolume")) or 0,
                 bid=num(x.get("CBestBidPrice")) or num(x.get("CBidPrice1")),
                 ask=num(x.get("CBestAskPrice")) or num(x.get("CAskPrice1")))
        if m.group(1) not in futs or exp < dt.date.fromisoformat(futs[m.group(1)]["expiry"]):
            futs[m.group(1)] = q
    return futs, spot


def _twse_quotes(stocks: list) -> dict:
    """證交所 MIS 現股報價（含成交量，單位：張）。stocks = [(代號, 'tse'|'otc')]；加權指數用 ('t00','tse')。"""
    out = {}
    for i in range(0, len(stocks), 50):
        ch = "|".join(f"{m}_{s}.tw" for s, m in stocks[i:i + 50])
        try:
            r = jget("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?json=1&delay=0&ex_ch="
                     + urllib.parse.quote(ch, safe="|_."), timeout=15)
        except Exception:   # noqa: BLE001
            continue
        for x in r.get("msgArray", []):
            out[x.get("c")] = {"last": num(x.get("z")), "ref": num(x.get("y")), "open": num(x.get("o")),
                               "high": num(x.get("h")), "low": num(x.get("l")), "vol": num(x.get("v")) or 0,
                               "date": x.get("d") or "", "time": (x.get("t") or "").replace(":", ""), "src": "證交所公開（延遲）"}
        time.sleep(0.2)
    return out


_refreshing = threading.Event()
_qlock = threading.Lock()


# ---------------------------------------------------------------- 盤中報價（群益 API，app.py 主執行緒輪流訂閱後寫進來）
CAP = {"fut": {}, "stk": {}, "night": {}, "at": 0.0, "cycle": 0.0}   # night：有夜盤的股期在夜盤時段的群益報價
CAP_LOCK = threading.Lock()
FOCUS = {"codes": [], "at": 0.0}       # 股期看盤目前打開的那一檔（群益代碼），優先即時


def near_month(today: dt.date | None = None) -> tuple[int, int, dt.date]:
    """股期近月：本月第三個星期三（含）以前是本月，之後是下個月。"""
    today = today or dt.date.today()
    y, m = today.year, today.month
    if today > _third_wed(y, m):
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return y, m, _third_wed(y, m)


def cap_put(kind: str, key: str, q: dict) -> None:
    with CAP_LOCK:
        CAP[kind][key] = q


def capital_quotes():
    """群益報價（最近 90 秒內有在更新才算數）→ (股期, 現股, 來源) 或 None。"""
    with CAP_LOCK:
        if time.time() - CAP["at"] > 90 or not (CAP["fut"] or CAP["stk"]):
            return None
        cyc = CAP["cycle"]
        src = "群益 API（你自己的帳號" + (f"；全部標的約 {cyc:.0f} 秒輪一圈、打開的那一檔即時" if cyc else "") + "）"
        return dict(CAP["fut"]), dict(CAP["stk"]), src


def quotes(force=False):
    """→ (股期近月報價, 現股報價, 來源說明)。
    群益連上時用群益報價；群益還沒連上、或群益這段時間沒有的（例如夜盤時段才打開，股期沒有日盤報價），才用期交所／證交所 MIS 補。"""
    g = capital_quotes()
    if g:
        futs, stks, src = g
        if len(futs) >= len(load_universe()) * 0.9 and stks:
            return futs, stks, src
        mf, ms, _ = _mis_quotes(force)          # 群益缺的才補
        if mf and len(futs) < len(mf) * 0.9:
            src += "；股期日盤報價用期交所 MIS 補（群益在夜盤時段只有夜盤價）"
        return {**mf, **futs}, {**ms, **stks}, src
    return _mis_quotes(force)


def _mis_quotes(force=False):
    """→ (股期近月報價, 現股報價, 來源說明)。有快取就先回快取、背景更新（盤中 5 秒、盤後 120 秒）。"""
    ttl = 5 if market_open() else 120
    stale = time.time() - _q["fut"][0] > ttl
    if force or (not _q["fut"][1] and time.time() - _q["fut"][0] > 60):   # 完全沒有快取才等（失敗後 60 秒內不再同步等）
        _refresh(force=True)
    elif stale and not _refreshing.is_set():
        _refreshing.set()
        threading.Thread(target=_refresh, daemon=True, name="quotes").start()
    return _q["fut"][1], _q["stk"][1], _q["src"] + (f"｜{_q['err']}" if _q["err"] else "")


def _refresh(force=False):
    try:
        _refresh_inner(force)
    finally:
        _refreshing.clear()


def _refresh_inner(force=False):
    with _qlock:
        ttl = 5 if market_open() else 120
        now = time.time()
        if force or now - _q["fut"][0] > ttl:
            try:
                f, spot = _taifex_quotes()
                _q["fut"] = (now, f, spot)
                _q["src"], _q["err"] = "期交所／證交所 MIS（延遲數秒）", ""
            except Exception as e:   # noqa: BLE001
                _q["err"] = f"股期報價抓取失敗：{e}"
                _q["fut"] = (now, _q["fut"][1], _q["fut"][2])
        if force or now - _q["stk"][0] > max(ttl, 10):
            stocks = sorted({(r["sid"], r["market"]) for r in load_universe()}) + [("t00", "tse"), ("o00", "otc")]
            s = _twse_quotes(stocks)
            spot = _q["fut"][2]
            for sid, v in spot.items():      # 證交所沒回的、或成交價欄是「-」的，用期交所現貨欄補
                if sid not in s and v.get("last"):
                    s[sid] = dict(v, vol=0)
                elif sid in s and v.get("last") and v.get("date") == s[sid].get("date"):
                    for k in ("last", "high", "low", "open"):
                        if not s[sid].get(k):
                            s[sid][k] = v[k]
            _q["stk"] = (now, s or _q["stk"][1])


def is_today(q: dict | None) -> bool:
    return bool(q) and q.get("date") == dt.date.today().strftime("%Y%m%d") and bool(q.get("last") or q.get("high"))


# ---------------------------------------------------------------- 日 K
def daily_stock(sid: str) -> list:
    """現股日 K（群益，未還原權息）。"""
    try:
        return kline.daily(sid)
    except kline.KlineError:
        return kline.cached_daily(sid)


def daily_fut(fut: str) -> list:
    """股期近月連續日 K（群益代碼 XXF00，未還原、換月有價差）。小型用同標的標準型。"""
    code = std_fut(fut) + "00"
    try:
        return kline.daily(code, session=FUT_SESSION)
    except kline.KlineError:
        return kline.cached_daily(code, FUT_SESSION)


_idx = {"day": "", "bars": []}


def daily_index() -> list:
    """加權指數日 K（Yahoo Finance ^TWII，一天抓一次）。"""
    with _lock:
        if _idx["day"] == today_s() and _idx["bars"]:
            return _idx["bars"]
        try:
            r = jget("https://query2.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=1d&range=2y")["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            out = []
            for i, t in enumerate(r.get("timestamp") or []):
                o, h, l, c = (q[k][i] for k in ("open", "high", "low", "close"))
                if None in (o, h, l, c):
                    continue
                d = dt.datetime.fromtimestamp(t + 8 * 3600, dt.timezone.utc).strftime("%Y-%m-%d")
                out.append({"date": d, "o": o, "h": h, "l": l, "c": c, "v": 0.0})
            if out:
                _idx.update(day=today_s(), bars=out)
        except Exception:   # noqa: BLE001
            pass
        return _idx["bars"]


def with_today(bars: list, q: dict | None) -> tuple[list, bool]:
    """有今天的盤中報價就補上（或取代）今天那一根。→ (bars, 今天是否有盤中資料)"""
    if not is_today(q):
        return bars, False
    d = today_s()
    last = q.get("last") or q.get("ref")
    bar = {"date": d, "o": q.get("open") or last, "h": q.get("high") or last, "l": q.get("low") or last,
           "c": last, "v": q.get("vol") or 0}
    return [b for b in bars if b["date"] < d] + [bar], True


# ---------------------------------------------------------------- 指標
def adjust_splits(bars: list) -> list:
    """開盤相對前一日收盤跳超過 ±12%（超出 10% 漲跌幅）視為分割／減資等股本變動，
    把之前的價格乘上 開盤/前收（近似還原）。只用在指標計算，圖上畫原始價格。"""
    out = [dict(b) for b in bars]
    for i in range(len(out) - 1, 0, -1):
        prev, cur = out[i - 1]["c"], out[i]["o"]
        if prev and cur and abs(cur / prev - 1) > 0.12:
            f = cur / prev
            for b in out[:i]:
                for k in ("o", "h", "l", "c"):
                    b[k] *= f
    return out


def stats(bars: list, live: bool) -> dict:
    """當日高低、5 日平均振幅、47 日新高。"""
    if len(bars) < 2:
        return {}
    bars = adjust_splits(bars[:-1]) + [bars[-1]] if live else adjust_splits(bars)
    cur = bars[-1]
    done = bars[:-1] if live else bars
    amp_p, amp_v = [], []
    for i in range(max(1, len(done) - 5), len(done)):
        pc = done[i - 1]["c"]
        amp_v.append(done[i]["h"] - done[i]["l"])
        if pc:
            amp_p.append((done[i]["h"] - done[i]["l"]) / pc * 100)
    prev = bars[:-1][-(N_HIGH - 1):]
    top = max(prev, key=lambda b: b["h"]) if prev else None
    avg_pts = sum(amp_v) / len(amp_v) if amp_v else None
    # 今天（盤中）或最後一天的振幅 vs 前 5 日平均振幅：已經走了平均的幾 %、還差多少、對應的價位
    if live:
        pc = bars[-2]["c"] if len(bars) > 1 else None
        avg_pts = sum(amp_v) / len(amp_v) if amp_v else None
    else:                         # 收盤後：拿最後一天跟它之前 5 天比
        pc = bars[-2]["c"] if len(bars) > 1 else None
        pv = []
        for i in range(max(1, len(bars) - 6), len(bars) - 1):
            pv.append(bars[i]["h"] - bars[i]["l"])
        avg_pts = sum(pv) / len(pv) if pv else None
    t_pts = cur["h"] - cur["l"]
    amp_today = {}
    if avg_pts:
        left = avg_pts - t_pts
        amp_today = {"today_pts": round(t_pts, 2), "today_pct": round(t_pts / pc * 100, 2) if pc else None,
                     "avg_pts": round(avg_pts, 2), "avg_pct": round(avg_pts / pc * 100, 2) if pc else None,
                     "used": round(t_pts / avg_pts * 100, 1), "left_pts": round(left, 2),
                     "left_pct": round(left / pc * 100, 2) if pc else None,
                     "up_at": round(cur["l"] + avg_pts, 2), "down_at": round(cur["h"] - avg_pts, 2)}
    return {
        "amp_today": amp_today,
        "date": cur["date"], "high": cur["h"], "low": cur["l"],
        "amp5": round(sum(amp_p) / len(amp_p), 2) if amp_p else None,
        "amp5_pts": round(sum(amp_v) / len(amp_v), 2) if amp_v else None,
        "hi46": top["h"] if top else None, "hi46_date": top["date"] if top else None,
        "newhigh": bool(top and len(prev) >= N_HIGH - 1 and cur["h"] > top["h"] + 1e-9),
        "enough": len(prev) >= N_HIGH - 1,
    }


_base_cache: dict = {}


def base_for(kind: str, key: str) -> list:
    """清單頁用：每檔已收盤的日 K（只留最後 60 根）。只讀本機快取，不連群益（按「更新全部日 K」才會抓）。"""
    code = key if kind == "stock" else std_fut(key) + "00"
    ses = 0 if kind == "stock" else FUT_SESSION
    p = kline._path("day", code, ses)
    try:
        mt = p.stat().st_mtime
    except OSError:
        return []
    ck = (code, ses, mt, today_s())
    if ck not in _base_cache:
        if len(_base_cache) > 3000:
            _base_cache.clear()
        _base_cache[ck] = [b for b in kline.cached_daily(code, ses) if b["date"] < today_s()][-60:]
    return _base_cache[ck]


def rel_strength(bars: list, idx: list) -> dict:
    """個股 ÷ 加權指數（起點＝100）＋ 今日／5 日／20 日漲跌幅差（個股 − 大盤，百分點）"""
    im = {b["date"]: b["c"] for b in idx}
    common = [b for b in bars if b["date"] in im]
    if len(common) < 2:
        return {"line": [], "diff": {}}
    base = common[0]["c"] / im[common[0]["date"]]
    line = [{"time": b["date"], "value": round(b["c"] / im[b["date"]] / base * 100, 2)} for b in common]

    def chg(n):
        if len(common) <= n:
            return None
        a, b = common[-1 - n], common[-1]
        s = (b["c"] / a["c"] - 1) * 100
        m = (im[b["date"]] / im[a["date"]] - 1) * 100
        return {"stock": round(s, 2), "index": round(m, 2), "diff": round(s - m, 2)}
    return {"line": line, "diff": {"1": chg(1), "5": chg(5), "20": chg(20)}}


# ---------------------------------------------------------------- 全部日 K 更新（背景）
UPDATE = {"running": False, "done": 0, "total": 0, "failed": 0, "started": "", "finished": "", "msg": ""}


def update_all() -> dict:
    """背景逐檔抓全部標的（現股＋股期標準型）的日 K，清單頁的新高、均振幅才算得出來。"""
    if UPDATE["running"]:
        return UPDATE
    codes = []
    for sid, cons in by_stock().items():
        codes.append((sid, 0))
        std = next((c["fut"] for c in cons if not c["small"]), cons[0]["fut"])
        codes.append((std + "00", FUT_SESSION))
    UPDATE.update(running=True, done=0, total=len(codes), failed=0,
                  started=dt.datetime.now().strftime("%H:%M:%S"), finished="", msg="")

    def run():
        try:
            retry = []
            for code, ses in codes:
                try:
                    kline.daily(code, batch=True, session=ses)
                except kline.KlineError as e:
                    if "還沒連上" in str(e):
                        UPDATE["failed"] += 1
                        UPDATE["msg"] = str(e)
                        return
                    retry.append((code, ses))      # 群益偶爾回 SK_FAIL（一次很多人抓時常見），最後再補抓一次
                UPDATE["done"] += 1
            if retry:
                time.sleep(5)
            bad = []
            for code, ses in retry:
                try:
                    kline.daily(code, batch=True, session=ses)
                except kline.KlineError:
                    bad.append(code)
            UPDATE["failed"] = len(bad)
            UPDATE["msg"] = ("這幾檔群益暫時抓不到，不影響看盤，下次開啟會再補：" + "、".join(bad[:8])
                             + ("…" if len(bad) > 8 else "")) if bad else ""
        finally:
            UPDATE["running"] = False
            UPDATE["finished"] = dt.datetime.now().strftime("%H:%M:%S")
    threading.Thread(target=run, daemon=True, name="update_all").start()
    return UPDATE


def daily_coverage() -> int:
    """本機已有日 K 快取的檔數（現股＋股期）。"""
    try:
        return sum(1 for p in kline.CACHE.glob("D*_*.csv") if not (p.name.startswith("D_") and p.stem.endswith("00")))
    except OSError:
        return 0


# ---------------------------------------------------------------- 分 K
TW_OFFSET = 8 * 3600     # 圖表時間軸用「台灣時間當 UTC」顯示


def _yahoo(sym: str, minutes: int) -> list:
    iv, rng = ("1m", "1d") if minutes == 1 else ("5m", "5d")
    r = jget(f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval={iv}&range={rng}")["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    out = []
    for i, t in enumerate(r.get("timestamp") or []):
        o, h, l, c, v = (q[k][i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, l, c):
            continue
        out.append({"time": t + TW_OFFSET, "o": o, "h": h, "l": l, "c": c, "v": v or 0})
    return out


def _taifex_1m(sym: str) -> list:
    d = jpost("https://mis.taifex.com.tw/futures/api/getChartData1M", {"SymbolID": sym})["RtData"]
    day = (d.get("Quote") or {}).get("CDate") or dt.date.today().strftime("%Y%m%d")
    base = int(dt.datetime.strptime(day, "%Y%m%d").replace(tzinfo=dt.timezone.utc).timestamp())
    out = []
    for t, o, h, l, c, v in d.get("Ticks") or []:
        hh, mm = int(t[:2]), int(t[2:4])
        start = base + (hh * 60 + mm - 1) * 60          # 期交所時間是這一分鐘的結束時間
        out.append({"time": start, "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v or 0)})
    return out


_intra: dict = {}


def _bar_date(b: dict) -> str:
    return dt.datetime.fromtimestamp(b["time"], dt.timezone.utc).strftime("%Y-%m-%d")


def intraday(kind: str, key: str, minutes: int) -> dict:
    """kind: stock / fut / index。→ {bars:[{time,o,h,l,c,v}], src}"""
    ck = (kind, key, minutes)
    ttl = 20 if market_open() else 600
    hit = _intra.get(ck)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    got = []
    if kind != "index":
        code = key if kind == "stock" else std_fut(key) + "00"
        try:
            got = kline.agg(kline.minutes(code), minutes)
        except kline.KlineError:
            got = []
    pub = _public_intraday(kind, key, minutes)
    if got:
        d0 = today_s()
        hist = [b for b in got if _bar_date(b) < d0]
        todays = [b for b in pub["bars"] if _bar_date(b) == d0]
        if any(_bar_date(b) == d0 for b in got):         # 收盤後抓的已含今天
            hist, todays = got, []
        res = {"bars": hist + todays, "src": "群益 API" + (f"（前幾日）＋{pub['src']}（今天）" if todays else "")}
    else:
        res = pub
    _intra[ck] = (time.time(), res)
    return res


def _agg(bars: list, minutes: int) -> list:
    return kline.agg(bars, minutes)


def _with_yahoo_volume(bars: list, ysym: str, minutes: int) -> list:
    """期交所的現貨分 K 沒有成交量 → 用 Yahoo 同一根的量補（Yahoo 延遲約 20 分鐘）。"""
    try:
        vol = {b["time"]: b["v"] for b in _yahoo(ysym, minutes)}
    except Exception:   # noqa: BLE001
        vol = {}
    return [dict(b, v=vol.get(b["time"], 0)) for b in bars]


def _public_intraday(kind: str, key: str, minutes: int) -> dict:
    """公開來源分 K（今天）：股期＝期交所 MIS 近月 1 分 K；現股＝期交所 MIS 現貨 1 分 K（量用 Yahoo 補）；
    加權指數＝期交所「臺指現貨」1 分 K；前幾天用 Yahoo。"""
    try:
        if kind == "fut":
            f, _, _ = quotes()
            q = f.get(key)
            if not q or not q.get("sym"):
                return {"bars": [], "src": "期交所 MIS 沒有這個契約的分 K"}
            return {"bars": _agg(_taifex_1m(q["sym"]), minutes), "src": f"期交所 MIS（{q['sym'][:-2]}）"}
        if kind == "index":
            ysym, tsym = "^TWII", "TXF-S"
        else:
            c = by_stock().get(key, [{}])[0]
            ysym, tsym = key + (".TW" if c.get("market") == "tse" else ".TWO"), (c.get("fut", "") + "-S")
        try:
            today = _agg(_taifex_1m(tsym), minutes)
        except Exception:   # noqa: BLE001
            today = []
        if today:
            if kind == "stock":
                today = _with_yahoo_volume(today, ysym, minutes)
            src = "期交所 MIS 現貨（延遲數秒）"
            if minutes > 1:
                d0 = _bar_date(today[0])
                try:
                    today = [b for b in _yahoo(ysym, minutes) if _bar_date(b) < d0] + today
                except Exception:   # noqa: BLE001
                    pass
            return {"bars": today, "src": src}
        return {"bars": _yahoo(ysym, minutes), "src": "Yahoo Finance（延遲約 20 分鐘）"}
    except Exception as e:   # noqa: BLE001
        return {"bars": [], "src": f"公開分 K 抓取失敗：{e}"}


def rel_intraday(bars: list, idx: list, ref_s: float | None, ref_i: float | None) -> list:
    """分 K 相對大盤：(個股÷參考價)÷(指數÷指數參考價)×100，每天用前一日收盤重新起算。"""
    im = {b["time"]: b["c"] for b in idx}
    by_day: dict = {}
    for b in bars:
        if b["time"] in im:
            by_day.setdefault(_bar_date(b), []).append(b)
    days = sorted(by_day)
    out = []
    prev_s = prev_i = None
    for i, d in enumerate(days):
        rows = by_day[d]
        if i == len(days) - 1 and ref_s and ref_i:
            s0, i0 = ref_s, ref_i
        else:
            s0, i0 = prev_s or rows[0]["c"], prev_i or im[rows[0]["time"]]
        for b in rows:
            out.append({"time": b["time"], "value": round(b["c"] / s0 / (im[b["time"]] / i0) * 100, 3)})
        prev_s, prev_i = rows[-1]["c"], im[rows[-1]["time"]]
    return out
