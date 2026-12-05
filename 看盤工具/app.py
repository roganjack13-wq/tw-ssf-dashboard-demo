"""app.py — 群益看盤工具（客戶版）：自選看盤、股期看盤、K 線下載器

    雙擊「2_啟動看盤工具.bat」，或：
    python app.py               # 開網頁 http://127.0.0.1:8795/
    python app.py --no-browser

- 用你自己的群益帳號登入（帳密從 Windows 認證管理員讀，先雙擊「1_輸入帳密.bat」）。
- 只登入一次、只開一條國內報價連線，三個分頁共用。
- 只看盤：程式裡沒有任何下單、改單、刪單功能。
- 群益元件只能在主執行緒呼叫：主執行緒負責群益（登入、訂閱、K 線、保活）；網頁伺服器在背景執行緒。
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import json
import logging
import os
import queue
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))     # skcom_base.py、hints.py

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

import kline  # noqa: E402
import ssf_events  # noqa: E402
import ssf_market as market  # noqa: E402
from hints import dll_path, hint  # noqa: E402

PORT = int(os.environ.get("KANPAN_PORT", "8795"))
TOKEN = secrets.token_urlsafe(18)
DATA = HERE / "data"
LOG = DATA / "app.log"
SSF_WATCH = DATA / "ssf_watchlists.json"
DEFAULT_WATCH = ["TX00", "MTX00", "2330", "2317", "2454"]
CODE_RX = re.compile(r"^[A-Z0-9]{1,12}$")

DATA.mkdir(exist_ok=True)


def _no_quick_edit() -> None:
    """關掉黑色視窗的「快速編輯模式」：不然客戶在視窗裡點一下，整個程式就會停住（報價凍結、網頁沒反應）。"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)                      # STD_INPUT_HANDLE
        mode = ctypes.c_uint()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)   # 拿掉 ENABLE_QUICK_EDIT_MODE，保留 EXTENDED_FLAGS
    except Exception:  # noqa: BLE001
        pass


_no_quick_edit()
from logging.handlers import RotatingFileHandler  # noqa: E402

_console = logging.StreamHandler(sys.stdout)
_console.setLevel(logging.WARNING)                   # 黑色視窗只印重要的；完整紀錄在 data\app.log
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-5s %(message)s",
                    handlers=[RotatingFileHandler(LOG, maxBytes=2_000_000, backupCount=2, encoding="utf-8"), _console])
for noisy in ("skcom", "comtypes"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("kanpan")

STATE: Dict[str, Any] = {"status": "啟動中", "ok": False, "error": "", "rows": [], "time": "",
                         "selected": "", "ticks": 0, "need_login": False, "markets": {}}
STATE_LOCK = threading.Lock()
COMMANDS: "queue.Queue[Dict[str, Any]]" = queue.Queue()
TICK: Dict[str, Any] = {"code": "", "mk": None, "dec": 2, "bars": {}}
IDXT: Dict[str, Any] = {"code": "TSEA", "mk": None, "dec": 2, "bars": {}}     # 加權指數今天的逐筆（相對大盤用）
IDXO: Dict[str, Any] = {"code": "OTCA", "mk": None, "dec": 2, "bars": {}}     # 櫃買指數今天的逐筆（右側「大盤」分頁）
INDICES: Dict[str, Any] = {}        # 群益的加權／櫃買指數報價（主執行緒每秒更新）
TICK_LOCK = threading.Lock()


ASK_HELP = "關掉黑色視窗、重新雙擊「2_啟動看盤工具.bat」；還是不行，把畫面截圖（先遮住身分證字號）傳給你的營業員。"


def err_brief(e: BaseException) -> str:
    """畫面上顯示的錯誤：類型＋出事的檔案與行號，營業員看截圖就知道哪裡壞（不放例外訊息內文，避免帶到帳密）。"""
    name = type(e).__name__
    if isinstance(e, SyntaxError):
        return "%s：%s（%s 第 %s 行）" % (name, str(e.msg or "")[:80], os.path.basename(e.filename or "?"), e.lineno)
    tb = traceback.extract_tb(e.__traceback__)
    return "%s（%s 第 %s 行）" % (name, os.path.basename(tb[-1].filename), tb[-1].lineno) if tb else name


def set_status(msg: str, ok: Optional[bool] = None, error: Optional[str] = None) -> None:
    with STATE_LOCK:
        STATE["status"] = msg
        if ok is not None:
            STATE["ok"] = ok
        if error is not None:
            STATE["error"] = error
    log.info("狀態：%s%s", msg, ("｜" + error) if error else "")
    print("[%s] %s%s" % (time.strftime("%H:%M:%S"), msg, ("：" + error) if error else ""))


# ---------------------------------------------------------------- 股期看盤 API（沿用股期看盤儀表板，拿掉下單）
def r2(x, n=2):
    return None if x is None else round(x, n)


def quote_delay(q) -> str:
    """這筆報價有沒有延遲：不是群益的（交易所公開資料），或群益輪播超過 90 秒沒更新（盤中）。回傳說明，沒延遲回空字串。"""
    if not q:
        return ""
    if q.get("src") != "群益":
        if not market.market_open():    # 日盤收盤後，公開資料就是收盤值，不算延遲（夜盤另外顯示）
            return ""
        src = str(q.get("src") or "")
        open_t = dt.time(9, 0) if ("證交所" in src or "櫃" in src) else dt.time(8, 45)   # 現股 9:00、股期 8:45 開盤
        if dt.datetime.now().time() < open_t:   # 盤前：還沒開始交易，顯示的是前一日收盤
            return ""
        d = str(q.get("date") or "").replace("/", "").replace("-", "")
        if d and d[-8:] != dt.date.today().strftime("%Y%m%d"):   # 資料日期不是今天＝前一日收盤值
            return ""
        return q.get("src") or "交易所公開資料（延遲）"
    if market.market_open() and q.get("time") and q.get("date") == dt.date.today().strftime("%Y%m%d"):
        t = q["time"]
        try:
            age = (dt.datetime.now() - dt.datetime.combine(dt.date.today(), dt.time(int(t[:2]), int(t[2:4]), int(t[4:6])))).total_seconds()
        except ValueError:
            return ""
        if age > 90:
            return "群益報價 %d 秒前（輪播中）" % age
    return ""


def _row(key, c, q, base, extra):
    live = market.is_today(q)
    if live:
        bars, _ = market.with_today(list(base), q)
        st = market.stats(bars, True)
    else:
        st = market.stats(base, False) if base else {}
    if live:
        last, ref = q.get("last"), q.get("ref")
    else:
        last = base[-1]["c"] if base else (q or {}).get("last")
        ref = base[-2]["c"] if len(base) > 1 else (q or {}).get("ref")
    chg = last - ref if last and ref else None
    return {"fut": key, "sid": c["sid"], "name": c["name"], "mult": c["mult"], "etf": c["etf"],
            "last": last, "chg": r2(chg), "pct": r2(chg / ref * 100) if chg is not None and ref else None,
            "vol": (q or {}).get("vol") if live else (base[-1]["v"] if base else None),
            "high": st.get("high"), "low": st.get("low"), "amp5": st.get("amp5"), "amp5_pts": st.get("amp5_pts"),
            "amp_used": (st.get("amp_today") or {}).get("used"), "amp_pct": (st.get("amp_today") or {}).get("today_pct"), "amp_left": (st.get("amp_today") or {}).get("left_pts"),
            "newhigh": st.get("newhigh"), "hi46": st.get("hi46"), "hi46_date": st.get("hi46_date"),
            "has_k": bool(base), "live": live, "date": st.get("date"), "delay": quote_delay(q) if live else "", **extra}


def _night(c: dict, ns: bool) -> dict:
    """夜盤時段：有夜盤的股期附上群益夜盤價；沒有夜盤的標「沒夜盤」。不是夜盤時段回空的。"""
    if not ns:
        return {}
    if not c.get("night"):
        return {"night_tag": "沒夜盤"}
    nq = market.night_quote(c["fut"])
    if not nq:
        return {"night_tag": "夜盤：等群益報價" if kline.ENGINE.ready else "夜盤：要登入群益"}
    return {"night": {"last": nq.get("last"), "high": nq.get("high"), "low": nq.get("low"), "vol": nq.get("vol")}}


def api_list(mode: str) -> dict:
    futs, stks, src = market.quotes()
    rows = []
    if mode == "fut":
        ns = market.night_session()
        for c in market.load_universe():
            q = futs.get(c["fut"])
            rows.append(_row(c["fut"], c, q, market.base_for("fut", c["fut"]),
                             extra={"ym": (q or {}).get("ym", ""), "small": c["small"], **_night(c, ns)}))
    else:
        for sid, cons in market.by_stock().items():
            q = stks.get(sid)
            rows.append(_row(cons[0]["fut"], cons[0], q, market.base_for("stock", sid),
                             extra={"futs": [x["fut"] for x in cons]}))
    return {"mode": mode, "rows": rows, "src": src, "time": dt.datetime.now().strftime("%H:%M:%S"),
            "update": dict(market.UPDATE), "coverage": market.daily_coverage()}


def _focus(c: dict, mode: str) -> str:
    """股期看盤打開了哪一檔 → 主執行緒會把它固定訂閱（一直即時）並收今天的逐筆。回傳逐筆用的群益代碼。"""
    entries = [("fut", c["fut"], c["fut"] + "00"), ("stk", c["sid"], c["sid"])]
    if mode != "fut":
        entries.reverse()
    tick = (market.std_fut(c["fut"]) + "00") if mode == "fut" else c["sid"]
    market.FOCUS.update(entries=entries, tick=tick, at=time.time())
    return tick


def api_detail(fut: str, mode: str) -> dict:
    c = market.contract(fut)
    if not c:
        raise ValueError("找不到這個契約")
    _focus(c, mode)
    futs, stks, src = market.quotes()
    q = futs.get(fut) if mode == "fut" else stks.get(c["sid"])
    bars = market.daily_fut(fut) if mode == "fut" else market.daily_stock(c["sid"])
    bars, live = market.with_today(bars, q)
    st = market.stats(bars, live)
    idx, _ = market.with_today(market.daily_index(), stks.get("t00"))
    rs = market.rel_strength(bars[-120:], idx)
    return {"contract": c, "siblings": market.by_stock().get(c["sid"], []), "quote": q, "fut_quote": futs.get(fut),
            "stock_quote": stks.get(c["sid"]), "index_quote": stks.get("t00"), "stats": st, "live": live,
            "rs_diff": rs["diff"], "src": src, "mode": mode, "delay": quote_delay(q),
            **_night(c, market.night_session())}


def api_bars(fut: str, mode: str, res: str) -> dict:
    c = market.contract(fut)
    if not c:
        raise ValueError("找不到這個契約")
    if res == "D":
        futs, stks, _ = market.quotes()
        q = futs.get(fut) if mode == "fut" else stks.get(c["sid"])
        bars = market.daily_fut(fut) if mode == "fut" else market.daily_stock(c["sid"])
        bars, _ = market.with_today(bars, q)
        idx, _ = market.with_today(market.daily_index(), stks.get("t00"))
        rs = market.rel_strength(bars[-250:], idx)
        src = ("群益股期近月連續日 K（日盤，未還原權息）" if mode == "fut" else "群益日 K（未還原權息）") + "＋今日盤中報價"
        if not bars:
            src = "還沒有日 K：群益報價連上後會自動抓（第一次約幾秒）"
        return {"res": "D", "bars": [dict(b, time=b["date"]) for b in bars[-500:]], "rs": rs["line"], "src": src}
    minutes = 1 if res == "1" else 5
    tick = _focus(c, mode)
    delayed = False
    if kline.ENGINE.ready:      # 群益連上時一律用群益：前幾天的分 K ＋ 今天的逐筆（不用延遲的公開資料）
        r = watch_bars(tick, "1" if minutes == 1 else "5")
        if not _today_minute_bars(tick) and market.market_open():
            r["src"] = "群益分 K（前幾個交易日）；今天的群益逐筆接收中，幾秒後會出現"
        try:
            idx = watch_bars(IDXT["code"], "1" if minutes == 1 else "5")
            idx["src"] = "群益加權指數（前幾日分 K＋今天逐筆）"
        except kline.KlineError:
            idx = {"bars": [], "src": "群益加權指數分 K 暫時抓不到"}
    else:                       # 群益還沒連上：先用公開資料，畫面標「延遲」
        delayed = True
        r = market.intraday("fut" if mode == "fut" else "stock", fut if mode == "fut" else c["sid"], minutes)
        idx = market.intraday("index", "TSE", minutes)
    futs, stks, _ = market.quotes()
    q = futs.get(fut) if mode == "fut" else stks.get(c["sid"])
    iq = stks.get("t00")
    rs = market.rel_intraday(r["bars"], idx["bars"], (q or {}).get("ref") if market.is_today(q) else None,
                             (iq or {}).get("ref") if market.is_today(iq) else None)
    return {"res": res, "bars": r["bars"], "src": r["src"], "rs": rs, "rs_src": idx["src"], "delayed": delayed}


IDX_LIST = (("TSEA", "t00", "加權指數"), ("OTCA", "o00", "櫃買指數"))


def api_indices() -> dict:
    """右側「大盤」分頁：加權、櫃買指數的報價＋今天的 1 分 K 走勢（群益連上時全部用群益）。"""
    _, stks, _ = market.quotes()
    out = []
    for code, mis, name in IDX_LIST:
        g = INDICES.get(code)
        q = dict(g) if g and time.time() - g["at"] < 60 and g.get("last") else stks.get(mis)
        bars, src = [], "群益連上後顯示走勢"
        if kline.ENGINE.ready:
            try:
                r = watch_bars(code, "1")
                bars, src = r["bars"], r["src"]
            except kline.KlineError as e:
                src = str(e)
        last, ref = (q or {}).get("last"), (q or {}).get("ref")
        out.append({"code": code, "name": name, "quote": q, "bars": bars, "src": src,
                    "chg": round(last - ref, 2) if last and ref else None,
                    "pct": round((last - ref) / ref * 100, 2) if last and ref else None})
    return {"indices": out, "time": dt.datetime.now().strftime("%H:%M:%S")}


def load_ssf_watch() -> dict:
    try:
        d = json.loads(SSF_WATCH.read_text("utf-8"))
        if isinstance(d.get("lists"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"lists": [{"name": "自選股", "sids": []}]}


def save_ssf_watch(lists) -> dict:
    if not isinstance(lists, list) or not lists or len(lists) > 50:
        raise ValueError("自選股清單格式不對（至少要有一個清單）")
    valid = set(market.by_stock())
    out, names = [], set()
    for x in lists:
        name = str((x or {}).get("name") or "").strip()[:20]
        if not name or name in names:
            raise ValueError("清單名稱不能空白或重複")
        names.add(name)
        sids = []
        for s in (x.get("sids") or [])[:500]:
            s = str(s).strip().upper()
            if s in valid and s not in sids:
                sids.append(s)
        out.append({"name": name, "sids": sids})
    d = {"lists": out}
    tmp = SSF_WATCH.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, SSF_WATCH)
    return d


# ---------------------------------------------------------------- 自選看盤 API
def watch_state() -> dict:
    with STATE_LOCK:
        d = {k: STATE[k] for k in ("status", "ok", "error", "time", "need_login", "markets")}
    d["pending"] = kline.ENGINE.pending()
    return d


def _today_minute_bars(code: str) -> List[Dict[str, Any]]:
    with TICK_LOCK:
        t = next((x for x in (TICK, IDXT, IDXO) if x["code"] == code), None)
        if t is None:
            return []
        return [dict(t["bars"][k]) for k in sorted(t["bars"])]


def _session_day(t: int) -> str:
    """K 棒屬於哪個交易日：15:00 以後（夜盤）算下一個日曆日；凌晨夜盤本來就是隔天的日期。"""
    g = time.gmtime(t + (9 * 3600 if time.gmtime(t).tm_hour >= 15 else 0))
    return time.strftime("%Y-%m-%d", g)


def watch_bars(code: str, res: str) -> dict:
    if not CODE_RX.match(code):
        raise ValueError("商品代碼不對")
    if res == "D":
        bars = kline.daily(code)
        today = dt.date.today().isoformat()
        with STATE_LOCK:
            row = next((r for r in STATE["rows"] if r["code"] == code), None)
        live = bool(row and row.get("open") and row.get("last") and market.market_open() and dt.date.today().weekday() < 5)
        if live:                       # 盤中：今天那根一律用即時報價（取代快取裡可能是早上的半根）
            bars = [b for b in bars if b["date"] < today] + [
                {"date": today, "o": row["open"], "h": row["high"] or row["last"], "l": row["low"] or row["last"],
                 "c": row["last"], "v": row.get("vol") or 0}]
        return {"res": "D", "bars": [dict(b, time=b["date"]) for b in bars[-500:]],
                "src": "群益日 K（未還原權息）" + ("＋今日盤中報價" if live else "")}
    n = 5 if res == "5" else 1
    try:
        hist = kline.minutes(code)
    except kline.KlineError:
        hist = []
    today_bars = _today_minute_bars(code)
    if today_bars:      # 用時間切（不是日期）：夜盤逐筆的日期是前一天，用日期切會把前一天日盤整段砍掉
        t0 = today_bars[0]["time"]
        hist = [b for b in hist if b["time"] < t0]
    bars = kline.agg(hist + today_bars, n)
    if n == 1 and bars:     # 走勢只畫最後一個交易日（期貨夜盤 15:00 之後算下一個交易日）
        last_day = _session_day(bars[-1]["time"])
        bars = [b for b in bars if _session_day(b["time"]) == last_day]
    src = "群益分 K（前幾個交易日）" + ("＋今天逐筆合成" if today_bars else "（盤中只到上一個交易日；點選後會開始收今天的逐筆）")
    return {"res": res, "bars": bars[-1500:], "src": src}


# ---------------------------------------------------------------- HTTP
PAGES = {"/": "ssf.html", "/ssf": "ssf.html"}
STATIC = {"/static/ssf.js": "ssf.js", "/static/common.css": "common.css", "/static/common.js": "common.js",
          "/vendor/lightweight-charts.js": None}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        return (self.headers.get("Host") or "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, allow_nan=False, default=str))

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden", "text/plain")
        u = urlparse(self.path)
        if u.path in PAGES:
            html = (HERE / "static" / PAGES[u.path]).read_text("utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/ping":
            return self._send(200, "kanpan-ok", "text/plain")
        if u.path == "/vendor/lightweight-charts.js":
            return self._send(200, (HERE / "vendor" / "lightweight-charts.js").read_bytes(), "application/javascript")
        if u.path in STATIC:
            name = STATIC[u.path]
            ctype = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
            return self._send(200, (HERE / "static" / name).read_bytes(), ctype)
        return self._send(404, "not found", "text/plain")

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Token") != TOKEN:
            return self._send(403, '{"error":"forbidden"}')
        path = urlparse(self.path).path
        try:
            n = int(self.headers.get("Content-Length") or 0)
            b = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(b, dict):
                b = {}
        except ValueError:
            b = {}
        mode = "fut" if b.get("mode") == "fut" else "stock"
        fut = str(b.get("fut") or "").upper()[:6]
        try:
            if path == "/api/status":
                return self._json(watch_state())
            if path == "/api/login":                 # 帳密：不記錄、不回傳
                return self._json(submit_login(b))
            if path == "/api/logout":
                return self._json(logout())
            # 股期看盤
            if path == "/api/list":
                return self._json(api_list(mode))
            if path == "/api/detail":
                return self._json(api_detail(fut, mode))
            if path == "/api/bars":
                return self._json(api_bars(fut, mode, str(b.get("res") or "D")))
            if path == "/api/universe":
                return self._json([{k: r[k] for k in ("fut", "sid", "name", "small", "mult", "etf")}
                                   for r in market.load_universe()])
            if path == "/api/watch/get":
                return self._json(load_ssf_watch())
            if path == "/api/watch/save":
                return self._json(save_ssf_watch(b.get("lists")))
            if path == "/api/events":
                c = market.contract(fut)
                if not c:
                    raise ValueError("找不到這個契約")
                return self._json({"news": ssf_events.news(c["sid"], c["name"]), "calendar": ssf_events.calendar(c["sid"])})
            if path == "/api/indices":
                return self._json(api_indices())
            if path == "/api/update_all":
                return self._json(dict(market.update_all()))
        except (ValueError, kline.KlineError) as e:
            return self._json({"error": str(e)}, 400)
        except OSError as e:     # 公開網站（期交所、證交所…）連不上
            log.warning("%s 網路錯誤：%s", path, e)
            return self._json({"error": "公開資料網站暫時連不上（期交所／證交所），稍後會自動再試。"}, 503)
        except Exception as e:   # noqa: BLE001
            log.error("%s 錯誤：\n%s", path, traceback.format_exc())
            return self._json({"error": f"程式錯誤（{type(e).__name__}）。{ASK_HELP}"}, 500)
        return self._send(404, '{"error":"not found"}')


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        log.error("處理請求時出錯：\n%s", traceback.format_exc())


def _running_here() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ping", timeout=2) as r:
            return r.read(32) == b"kanpan-ok"
    except Exception:   # noqa: BLE001
        return False


# ---------------------------------------------------------------- 登入（網頁輸入身分證字號、密碼）
# 帳密只在記憶體裡交給群益元件；勾「記住」才存進這台電腦的 Windows 認證管理員（名稱 skcom）。
# 不寫進記錄檔、不寫進任何檔案、不回傳給網頁。
LOGIN: Dict[str, Any] = {"ev": threading.Event(), "uid": "", "pwd": "", "remember": True}
ID_RX = re.compile(r"^[A-Z][A-Z0-9][0-9]{8}$")
KEYRING_SERVICE = "skcom"


LOGIN_REASON = [
    ((300, 151), "密碼錯誤"),
    ((306,), "身分證字號錯誤"),
    ((307, 152, 9997), "密碼已被鎖定（或錯太多次）"),
    ((600, 602, 603, 604, 1045, 1128, 1036, 1037), "憑證有問題（這台電腦沒有有效憑證）"),
    ((507,), "裝置碼驗證失敗"),
    ((513,), "群益元件版本太舊"),
    ((321,), "連線測試還沒做完"),
    ((2018, 2019, 1074), "API 同意書／下單聲明書還沒簽，或不是網路戶"),
    ((157,), "這個身分證沒有可用的交易帳號"),
    ((5019,), "帳號被限制連線"),
]


def login_reason(code: int) -> str:
    """登入失敗代碼 → 一眼看得懂的原因。1001 只說「失敗」，真正原因在 CapitalLog 的 Center.log，讀出來分類（不顯示原文）。"""
    for codes, title in LOGIN_REASON:
        if code in codes:
            return title
    if code == 1001:
        try:
            logs = sorted((HERE.parent / "CapitalLog").rglob("*Center*.log"), key=lambda p: p.stat().st_mtime)
            tail = logs[-1].read_bytes()[-3000:] if logs else b""
            text = tail.decode("utf-8", "ignore") + tail.decode("cp950", "ignore")
            for words, title in ((("憑證", "Cert"), "憑證有問題（這台電腦沒有有效憑證）"), (("鎖",), "密碼已被鎖定"),
                                 (("密碼",), "密碼錯誤"), (("身分證",), "身分證字號錯誤")):
                if any(w in text for w in words):
                    return title
        except OSError:
            pass
    return "登入失敗"


def submit_login(b: dict) -> dict:
    with STATE_LOCK:
        need = STATE.get("need_login")
    if not need:
        raise ValueError("現在不需要登入（已經登入或正在登入中）")
    uid = str(b.get("id") or "").strip().upper()
    pwd = str(b.get("password") or "")
    if not ID_RX.match(uid):
        raise ValueError("身分證字號格式不對（第一個字是英文字母，共 10 碼）")
    if not pwd or len(pwd) > 64:
        raise ValueError("請輸入密碼")
    LOGIN.update(uid=uid, pwd=pwd, remember=bool(b.get("remember", True)))
    LOGIN["ev"].set()
    return {"ok": True}


def wait_login(s, err: str, title: str = "") -> tuple:
    """主執行緒：等網頁送來帳密（等待時照樣抽群益的訊息）。"""
    LOGIN["ev"].clear()
    with STATE_LOCK:
        STATE["need_login"] = True
    set_status(title or "請登入群益", ok=False, error=err)
    while not LOGIN["ev"].is_set():
        s.pump(0.3)
    with STATE_LOCK:
        STATE["need_login"] = False
    out = (LOGIN["uid"], LOGIN["pwd"])
    remember = LOGIN["remember"]
    LOGIN.update(uid="", pwd="")
    return out, remember


def save_credentials(uid: str, pwd: str) -> None:
    try:
        import keyring
        keyring.set_password(KEYRING_SERVICE, "id", uid)
        keyring.set_password(KEYRING_SERVICE, "password", pwd)
        log.info("已記住帳密（Windows 認證管理員）")
    except Exception as e:   # noqa: BLE001
        log.warning("沒辦法記住帳密：%s", type(e).__name__)


LOGOUT = threading.Event()
RESTART_CODE = 10          # 2_啟動看盤工具.bat 看到這個結束碼就自動重開（回到登入畫面）


class Restart(Exception):
    pass


def logout() -> dict:
    """群益 API 沒有登出功能（結束程式就是登出）：清掉記住的帳密，程式自己重開，回到登入畫面。"""
    forget_credentials()
    LOGOUT.set()
    return {"ok": True}


def forget_credentials() -> dict:
    try:
        import keyring
        for k in ("id", "password"):
            try:
                keyring.delete_password(KEYRING_SERVICE, k)
            except Exception:   # noqa: BLE001
                pass
    except ImportError:
        pass
    return {"ok": True}


# ---------------------------------------------------------------- 主執行緒：群益
INDEX_CODE = "TSEA"       # 群益的加權指數代碼
OTC_INDEX_CODE = "OTCA"   # 群益的櫃買指數代碼


class Rotator:
    """股期看盤的群益報價：群益一次最多訂約 100 檔，所以全部標的分批輪流訂閱（每批停 DWELL 秒），
    換下一批之後群益會保留最後的價格。自選看盤的清單、股期看盤打開的那一檔每一批都帶著，一直即時。
    只在主執行緒呼叫。"""

    LIMIT = 95                  # 留一點空間給逐筆
    DWELL = 2.5

    def __init__(self, s, real_price) -> None:
        self.s, self.rp = s, real_price
        self.fixed: List[str] = []
        self.pool: Optional[list] = None
        self.pool_retry = 0.0
        self.pos = 0
        self.cur: list = []
        self.sub_at = 0.0
        self.sub_str = ""
        self.limit = self.LIMIT
        self.cycle_t0 = 0.0
        self.first_round = True     # 第一次跑完整圈（夜間開啟也抓一次現股今天的收盤）
        self.pool_total = 0
        self.pool_tries = 0
        self.pool_recheck = 0.0

    def fixed_changed(self, watch: List[str]) -> None:
        self.fixed = list(watch)

    def _build_pool(self) -> Optional[list]:
        rows = market._univ["rows"]
        if not rows:
            try:
                rows = market.load_universe()
            except Exception:   # noqa: BLE001
                return None
        pool = [("idx", "t00", INDEX_CODE)] + [("stk", sid, sid) for sid in sorted({r["sid"] for r in rows})]
        pool += [("fut", r["fut"], r["fut"] + "00") for r in rows]
        ok = []
        for e in pool:
            st, rc = self.s.get_stock(e[2])
            if rc == 0 and getattr(st, "bstrStockNo", ""):
                ok.append(e)
        log.info("股期輪流訂閱：%d 檔（群益查不到的 %d 檔略過）", len(ok), len(pool) - len(ok))
        # 剛連上時群益的商品檔可能還沒下載完（現股常常晚幾秒）：查不到太多就 30 秒後再查一次，最多 10 次
        self.pool_total = len(pool)
        if len(ok) < len(pool) * 0.95 and self.pool_tries < 10:
            self.pool_tries += 1
            self.pool_recheck = time.time() + 30
        else:
            self.pool_recheck = 0.0
        return ok

    @staticmethod
    def _windows() -> tuple:
        n = dt.datetime.now()
        wd, t = n.weekday() < 5, n.time()
        stk = wd and dt.time(8, 30) <= t <= dt.time(14, 40)
        fut = wd and dt.time(8, 45) <= t <= dt.time(15, 0)
        return stk, fut

    def _read(self, entries: list) -> None:
        stk_win, fut_win = self._windows()
        n = dt.datetime.now()
        stk_date = n.strftime("%Y%m%d") if n.weekday() < 5 and n.time() >= dt.time(9, 0) else ""
        y, m, exp = market.near_month()
        night = market.night_session() and not fut_win
        nset = market.night_set() if night else set()
        for kind, key, code in entries:
            to_night = False
            if kind == "fut" and not fut_win:           # 夜盤時段群益給的是夜盤價，不寫進日盤報價
                if key not in nset:
                    continue
                to_night = True                         # 有夜盤的股期：另外存成夜盤報價
            st, rc = self.s.get_stock(code)
            if rc != 0 or not getattr(st, "bstrStockNo", ""):
                continue
            d = int(st.sDecimal)
            p = lambda v: self.rp(v, d) if v else None    # noqa: E731
            q = {"last": p(st.nClose), "ref": p(st.nRef), "open": p(st.nOpen), "high": p(st.nHigh),
                 "low": p(st.nLow), "vol": int(st.nTQty), "bid": p(st.nBid), "ask": p(st.nAsk),
                 "time": n.strftime("%H%M%S"), "date": stk_date, "src": "群益"}
            if kind == "fut":
                q.update(date=n.strftime("%Y%m%d"), sym="%s%s%d-F" % (key, market.MONTH_CODE[m - 1], y % 10),
                         ym="%d%02d" % (y, m), expiry=exp.isoformat())
            if to_night:
                q["at"] = time.time()
                market.cap_put("night", key, q)
                continue
            market.cap_put("fut" if kind == "fut" else "stk", key, q)

    def step(self, force: bool = False) -> None:
        now = time.time()
        if self.pool is not None and self.pool_recheck and now >= self.pool_recheck:
            self.pool, self.pos = None, 0          # 重查一次商品
        if self.pool is None and now >= self.pool_retry:
            self.pool = self._build_pool()
            if self.pool is None:
                self.pool_retry = now + 60
        focus = list(market.FOCUS.get("entries") or []) if now - market.FOCUS["at"] < 30 else []
        if not force and now - self.sub_at < self.DWELL:
            return
        self._read(self.cur + focus)
        with market.CAP_LOCK:
            market.CAP["at"] = now
        stk_win, fut_win = self._windows()
        nset = market.night_set() if (market.night_session() and not fut_win) else set()
        pool = [e for e in (self.pool or []) if (e[0] == "fut" and (fut_win or e[1] in nset))
                or (e[0] != "fut" and (stk_win or self.first_round))]
        fixed: List[str] = []
        for c in self.fixed + [e[2] for e in focus]:
            if c not in fixed:
                fixed.append(c)
        room = max(self.limit - len(fixed), 0)
        batch: list = []
        if pool and room:
            if self.pos >= len(pool):
                self.pos = 0
            if self.pos == 0:
                if self.cycle_t0:
                    with market.CAP_LOCK:
                        market.CAP["cycle"] = now - self.cycle_t0
                self.cycle_t0 = now
            batch = pool[self.pos:self.pos + room]
            self.pos += room
            if self.pos >= len(pool) and not (stk_win or fut_win):
                self.first_round = False        # 收盤後跑完一圈就停，只留自選清單
        elif self.first_round and self.pool is not None:
            self.first_round = False
        codes = list(fixed)
        for e in batch:
            if e[2] not in codes:
                codes.append(e[2])
        sub = ",".join(codes)
        self.cur, self.sub_at = batch, now
        if sub and (force or sub != self.sub_str):
            try:
                self.s.subscribe_stocks(sub, page=1)
                self.sub_str = sub
            except Exception as e:   # noqa: BLE001
                if getattr(e, "code", None) in (3006, 3028) and self.limit > 30:
                    self.limit -= 10            # 檔數超過群益上限：減少每批檔數再試
                    log.warning("一次訂 %d 檔超過群益上限，改成 %d 檔", len(sub.split(",")), self.limit)
                    self.sub_str = ""
                    self.cur = []
                    return
                raise


def idle_forever() -> None:
    """登入失敗等情況：網頁照樣開著顯示原因，視窗關掉才結束；按「登出」就重開。"""
    try:
        while True:
            if LOGOUT.wait(1):
                raise Restart()
    except KeyboardInterrupt:
        pass


def run_skcom() -> int:
    from skcom_base import SkcomError, SkcomSession, credentials_from_env, real_price
    from hints import INSTALL_URL

    if not os.path.exists(dll_path()):
        set_status("找不到群益 API 元件", ok=False,
                   error="請照群益官方「安裝群益COM元件流程」：下載群益 API 元件壓縮檔、解壓縮，進「元件」資料夾 → x64 → 執行 SKCOM_x64.exe → 按「是」。"
                         "說明：" + INSTALL_URL + "　裝好後關掉黑色視窗，重新雙擊「2_啟動看盤工具.bat」。")
        idle_forever()
        return 2

    try:
        creds: Optional[tuple] = credentials_from_env()     # 上次勾「記住」存在 Windows 認證管理員的
        saved = True
    except SystemExit:
        creds, saved = None, False

    watch_codes: List[str] = []          # 只留股期看盤：沒有自選看盤的清單
    eng = kline.ENGINE

    def on_tick(market_no, index, ptr, date, hms, ms, bid, ask, close, qty, simulate) -> None:
        if simulate:
            return
        with TICK_LOCK:
            mk = (int(market_no), int(index))
            store = next((x for x in (TICK, IDXT, IDXO) if x["mk"] == mk), None)
            if store is None:
                return
            d, t = str(int(date)), int(hms)
            if len(d) != 8:
                return
            start = calendar.timegm((int(d[:4]), int(d[4:6]), int(d[6:]), t // 10000, t // 100 % 100, 0))
            p = close / (10 ** store["dec"])
            b = store["bars"].get(start)
            if b is None:
                store["bars"][start] = {"time": start, "o": p, "h": p, "l": p, "c": p, "v": float(qty)}
            else:
                b["h"], b["l"], b["c"], b["v"] = max(b["h"], p), min(b["l"], p), p, b["v"] + qty

    # need_order=True 只是為了查「有哪些交易帳號」（證券戶／期貨戶），程式裡沒有任何送單、改單、刪單
    with SkcomSession(dll_path(), log_dir=str(HERE.parent / "CapitalLog"), authority=0,
                      need_order=True, need_quote=True) as s:
        s.on("quote.OnNotifyKLineData", eng.on_data)
        s.on("quote.OnKLineComplete", eng.on_complete)
        s.on("quote.OnNotifyTicksLONG", on_tick)
        s.on("quote.OnNotifyHistoryTicksLONG", on_tick)

        err, title, fails = "", "", 0
        while True:
            if creds is None:                     # 等本人在網頁上輸入身分證字號、密碼
                creds, remember = wait_login(s, err, title)
                saved = False
            set_status("登入群益中…")
            try:
                s.login(creds[0], creds[1])
                break
            except SkcomError as e:
                fails += 1
                title = "登入失敗：%s（代碼 %s）" % (login_reason(e.code), e.code)
                err = hint(e.code)
                log.warning("登入失敗，代碼 %s", e.code)
                creds = None
                if e.code in (307, 9997, 5019) or fails >= 4:   # 密碼鎖住、失敗太多次：不要再讓人一直試
                    set_status(title, ok=False, error=err + "（為了避免密碼被鎖，請先關掉黑色視窗，確認帳密後再開）")
                    idle_forever()
                    return 2
                s.pump(5.0)                          # 太快重試會回 1129
            except Exception as e:   # noqa: BLE001   COM 元件本身出錯
                log.error("登入時元件錯誤：\n%s", traceback.format_exc())
                set_status("登入時群益元件出錯", ok=False, error="%s。%s" % (err_brief(e), ASK_HELP))
                idle_forever()
                return 2
        if not saved and remember:
            save_credentials(creds[0], creds[1])
        creds = None

        # 這個身分證有哪些戶：只留「有沒有證券戶／期貨戶」，帳號、姓名都不留
        acct: Dict[str, Optional[bool]] = {"stock": None, "fut": None}
        try:
            s.init_order()
            kinds = {str(a.get("market", "")).upper()[:2] for a in s.get_accounts(3.0)}
            s.accounts = []
            acct = {"stock": "TS" in kinds, "fut": "TF" in kinds}
            log.info("交易帳號：證券戶 %s、期貨戶 %s", acct["stock"], acct["fut"])
        except Exception as e:   # noqa: BLE001
            log.warning("查交易帳號失敗：%s", type(e).__name__)

        # 網路異常、Solace 掉線也算斷線（skcom_base 只在 3002 時清旗標）
        def on_conn(kind, code) -> None:
            if int(kind) in (3002, 3021, 3022, 3033):
                s.quote_stocks_ready = False
        s.on("quote.OnConnection", on_conn)

        from hints import AGREE_URL as AGREE
        last_quote: Dict[str, float] = {}           # 證券／期貨最後一次收到報價的時間
        products = {"stock": False, "fut": False}    # 群益商品檔有沒有下載到（沒有＝多半是同意書沒簽）

        def on_quote(market_no, index) -> None:
            m = str(market_no).strip()
            last_quote["stock" if m in ("0", "1", "4") else "fut"] = time.time()
        s.on("quote.OnNotifyQuoteLONG", on_quote)

        def connect() -> bool:
            for n in range(3):
                set_status("連線群益報價主機（第 %d 次）…" % (n + 1))
                try:
                    s.enter_quote_monitor()
                except SkcomError as e:
                    set_status("報價連線失敗", ok=False, error="代碼 %s：%s" % (e.code, hint(e.code)))
                    s.pump(5)
                    continue
                if s.wait_quote_ready(40):
                    s.pump(1.0)
                    return True
                kind = s.last_connection_event[1]
                if kind in (3021, 3022, 3030, 3031, 3033):
                    set_status("報價連線失敗（代碼 %s）" % kind, ok=False, error=hint(kind))
                s.try_call("LeaveMonitor", s.quote.SKQuoteLib_LeaveMonitor)
                s.pump(5)
            return False

        if not connect():
            with STATE_LOCK:
                err = STATE["error"] or ("連不上群益報價主機。請先關掉策略王和其他群益看盤程式，" + ASK_HELP)
            set_status("連不上群益報價", ok=False, error=err)
            idle_forever()
            return 2

        rot = Rotator(s, real_price)
        HEARTBEAT = ["TX00", INDEX_CODE, OTC_INDEX_CODE]   # 一直訂著：拿來判斷期貨、證券報價有沒有在動；櫃買指數給「大盤」分頁

        def check_products() -> None:
            for k, code in (("stock", "2330"), ("fut", "TX00")):
                st, rc = s.get_stock(code)
                products[k] = rc == 0 and bool(getattr(st, "bstrStockNo", ""))

        def markets() -> dict:
            if not all(products.values()) and int(time.time()) % 10 == 0:
                check_products()                    # 商品檔可能晚一點才下載完
            now, n = time.time(), dt.datetime.now()
            wd, t = n.weekday() < 5, n.time()
            hours = {"stock": wd and dt.time(9, 0) <= t <= dt.time(13, 30),
                     "fut": (wd and dt.time(8, 45) <= t <= dt.time(13, 45)) or t >= dt.time(15, 0) or t <= dt.time(5, 0)}
            out = {}
            for k in ("stock", "fut"):
                age = now - last_quote[k] if k in last_quote else None
                seen = time.strftime("%H:%M:%S", time.localtime(last_quote[k])) if k in last_quote else ""
                name = "證券" if k == "stock" else "期貨"
                if not s.quote_stocks_ready:
                    out[k] = {"level": "bad", "text": "斷線"}
                elif acct[k] is False:
                    out[k] = {"level": "bad", "short": "沒有%s戶" % name,
                              "text": "這個身分證沒有群益%s戶，群益不提供%s報價" % (name, name)
                              + ("（現股報價改用證交所公開資料，有延遲）" if k == "stock" else "")}
                elif acct[k] and not products[k]:
                    out[k] = {"level": "bad", "short": "API 未開通",
                              "text": "有%s戶，但%s API 還沒開通完成（API 同意書／下單聲明書還沒簽或審核中；簽署：%s）" % (name, name, AGREE)
                              + ("；現股報價改用證交所公開資料，有延遲" if k == "stock" else "")}
                elif not products[k]:
                    out[k] = {"level": "bad", "text": ("沒有證券商品資料：這個帳號可能沒有證券戶，或證券 API 同意書還沒簽（現股報價改用證交所公開資料）"
                                                       if k == "stock" else "沒有期貨商品資料：這個帳號可能沒有期貨戶，或期貨 API 下單聲明書還沒簽")}
                elif age is not None and age < 120:
                    out[k] = {"level": "ok", "text": "正常（%s 收到報價）" % seen}
                elif hours[k]:
                    out[k] = {"level": "warn", "text": "已連線，但盤中超過 2 分鐘沒收到報價" + ("（最後 %s）" % seen if seen else "")}
                else:
                    out[k] = {"level": "idle", "text": "已連線（非交易時段）" + ("，最後報價 %s" % seen if seen else "")}
            return out

        def subscribe() -> None:
            rot.fixed_changed(watch_codes + HEARTBEAT)
            try:
                rot.step(force=True)
            except SkcomError as e:
                log.warning("訂閱失敗：%s", e)
                set_status("報價訂閱失敗（代碼 %s）" % e.code, ok=False, error=hint(e.code))

        def sub_index() -> None:
            """加權指數逐筆（第 1 頁）：分 K 的「相對大盤」用群益的，不用延遲的公開資料。
            櫃買指數逐筆（第 2 頁）：右側「大盤」分頁的走勢圖。"""
            for code, store, page in ((INDEX_CODE, IDXT, 1), (OTC_INDEX_CODE, IDXO, 2)):
                st, rc = s.get_stock(code)
                if rc != 0 or not getattr(st, "bstrStockNo", ""):
                    continue
                with TICK_LOCK:
                    store.update(code=code, mk=(int(st.bstrMarketNo or 0), int(st.nStockIdx)), dec=int(st.sDecimal), bars={})
                try:
                    s.subscribe_ticks(code, page=page)
                except SkcomError as e:
                    log.warning("%s 逐筆訂閱失敗：%s", code, e)

        def read_indices() -> None:
            for code in (INDEX_CODE, OTC_INDEX_CODE):
                st, rc = s.get_stock(code)
                if rc != 0 or not getattr(st, "bstrStockNo", ""):
                    continue
                d = int(st.sDecimal)
                p = lambda v: real_price(v, d) if v else None    # noqa: E731
                INDICES[code] = {"last": p(st.nClose), "ref": p(st.nRef), "open": p(st.nOpen), "high": p(st.nHigh),
                                 "low": p(st.nLow), "vol": int(st.nTQty), "at": time.time(), "src": "群益"}

        def select(code: str) -> None:
            stock, rc = s.get_stock(code)
            if rc != 0 or not getattr(stock, "bstrStockNo", ""):
                with STATE_LOCK:
                    STATE["selected"] = code
                return
            with TICK_LOCK:
                TICK.update(code=code, mk=(int(stock.bstrMarketNo or 0), int(stock.nStockIdx)),
                            dec=int(stock.sDecimal), bars={})
            try:
                s.subscribe_ticks(code, page=0)
            except SkcomError as e:
                log.warning("逐筆訂閱失敗：%s", e)
            with STATE_LOCK:
                STATE["selected"] = code

        def snapshot() -> None:
            rows = []
            for code in watch_codes:
                stock, rc = s.get_stock(code)
                if rc != 0 or not getattr(stock, "bstrStockNo", ""):
                    rows.append({"code": code, "name": "（查不到這個代碼）", "bad": True})
                    continue
                d = int(stock.sDecimal)
                p = lambda v: real_price(v, d) if v else None    # noqa: E731
                last, ref = p(stock.nClose), p(stock.nRef)
                rows.append({"code": code, "name": stock.bstrStockName, "last": last, "ref": ref,
                             "chg": round(last - ref, 4) if last and ref else None,
                             "pct": round((last - ref) / ref * 100, 2) if last and ref else None,
                             "open": p(stock.nOpen), "high": p(stock.nHigh), "low": p(stock.nLow),
                             "bid": p(stock.nBid), "ask": p(stock.nAsk), "vol": int(stock.nTQty),
                             "up": p(stock.nUp), "down": p(stock.nDown)})
            read_indices()
            with TICK_LOCK:
                nt = len(TICK["bars"])
            with STATE_LOCK:
                STATE.update(rows=rows, time=dt.datetime.now().strftime("%H:%M:%S"), ticks=nt, markets=markets())

        eng.ready = True
        check_products()
        set_status("已連線（群益報價）", ok=True, error="")
        subscribe()
        sub_index()
        if watch_codes:
            select(watch_codes[0])
        try:
            market.update_all()          # 每次開啟自動補全部日 K（排在看圖請求後面，不影響使用）
        except Exception:   # noqa: BLE001
            log.warning("自動更新日 K 沒有啟動：%s", traceback.format_exc().splitlines()[-1])

        last_snap = last_ka = 0.0
        lost_at: Optional[float] = None       # 發現斷線的時間
        retry_at = 0.0                        # 下次自己重連的時間
        errors = 0
        try:
          while True:
            try:
                s.pump(0.05)
                if LOGOUT.is_set():
                    raise Restart()
                while not COMMANDS.empty():
                    cmd = COMMANDS.get()
                    if cmd.get("cmd") == "select" and cmd.get("code") != TICK["code"]:
                        select(cmd["code"])
                eng.tick(s)
                now = time.time()
                if now - last_ka >= 15:
                    s._keepalive()
                    last_ka = now
                if not s.quote_stocks_ready:
                    eng.ready = False
                    if lost_at is None:
                        lost_at, retry_at = now, now + 15      # 先給群益 15 秒自己重連
                        set_status("群益報價斷線，重新連線中…", ok=False, error="")
                    elif now >= retry_at:                      # 還沒好：先離線再重新進線，之後每 60 秒再試
                        s.try_call("LeaveMonitor", s.quote.SKQuoteLib_LeaveMonitor)
                        s.pump(2.0)
                        s.try_call("EnterMonitorLONG", s.quote.SKQuoteLib_EnterMonitorLONG)
                        retry_at = now + 60
                        if now - lost_at > 300:
                            set_status("群益報價斷線超過 5 分鐘", ok=False,
                                       error="檢查網路；或關掉策略王等其他群益程式。" + ASK_HELP)
                    with STATE_LOCK:
                        STATE["markets"] = markets()
                    continue
                if lost_at is not None:
                    lost_at = None
                    s.pump(1.0)
                    eng.ready = True
                    check_products()
                    set_status("已連線（群益報價）", ok=True, error="")
                    subscribe()
                    sub_index()
                    code = TICK["code"]
                    with TICK_LOCK:
                        TICK["code"] = ""
                    if code:
                        select(code)
                if now - last_snap >= 1.0:
                    snapshot()
                    last_snap = now
                    ft = market.FOCUS.get("tick") or ""
                    if ft and ft != TICK["code"] and now - market.FOCUS["at"] < 5:
                        select(ft)                               # 股期看盤打開的那一檔：收今天的逐筆
                try:
                    rot.step()
                except SkcomError as e:
                    log.warning("輪流訂閱失敗：%s", e)
                errors = 0
            except (KeyboardInterrupt, Restart):
                raise
            except Exception as e:   # noqa: BLE001   單次出錯不要讓整個報價停掉
                errors += 1
                log.error("主迴圈錯誤（第 %d 次）：\n%s", errors, traceback.format_exc())
                if errors >= 20:
                    set_status("群益元件連續出錯", ok=False, error="%s。%s" % (err_brief(e), ASK_HELP))
                time.sleep(1)
        except KeyboardInterrupt:
            log.info("結束")
    return 0


def main() -> int:
    global PORT
    args = sys.argv[1:]
    if "--port" in args:
        PORT = int(args[args.index("--port") + 1])
    url = f"http://127.0.0.1:{PORT}/"
    browser = "--no-browser" not in args
    if _running_here():
        print(f"看盤工具本來就在執行：{url}")
        if browser:
            webbrowser.open(url)
        return 0
    try:
        srv = Server(("127.0.0.1", PORT), H)
    except OSError as e:
        print(f"埠 {PORT} 被別的程式占用：可能已經開了另一個看盤工具。先關掉其他黑色視窗再試；還是不行就重開機。")
        return 2
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()

    def warmup():
        try:
            market.load_universe()
            market.quotes()
            ssf_events.calendar("2330")      # 先把行事曆的歷史資料抓好（第一次約 20 秒），點開個股時就不用等
        except Exception:   # noqa: BLE001
            log.warning("股期清單暖機失敗（之後會再試）：%s", traceback.format_exc().splitlines()[-1])
    threading.Thread(target=warmup, daemon=True, name="warmup").start()
    print(f"群益看盤工具：{url}（這個視窗要開著，關掉就停止）")
    if browser:
        webbrowser.open(url)
    if "--no-skcom" in args:          # 開發測試用：只開網頁、不登入群益
        set_status("測試模式：沒有連群益", ok=False, error="")
        try:
            idle_forever()
        except Restart:
            return RESTART_CODE
        return 0
    try:
        return run_skcom()
    except Restart:
        set_status("已登出，重新啟動中…", ok=False, error="")
        print("已登出群益，看盤工具重新啟動中…")
        return RESTART_CODE
    except Exception as e:   # noqa: BLE001
        log.error("群益程式錯誤：\n%s", traceback.format_exc())
        set_status("群益元件沒辦法啟動", ok=False, error="%s。%s" % (err_brief(e), ASK_HELP))
        idle_forever()
        return 3
    finally:
        srv.shutdown()
        srv.server_close()


if __name__ == "__main__":
    sys.exit(main())
