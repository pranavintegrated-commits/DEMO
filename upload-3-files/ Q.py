"""
CRT Candle Box (1H) - LIVE Tkinter App (Gujarati)
Symbol: XAU/USD (OANDA v20 API)

Install (pip):
    pip install pandas numpy tzdata

OANDA API token:
    App ma Settings -> "OANDA API TOKEN" box ma token nakho ane Save karo.
    Token oanda_key.txt ma save thay chhe (aa file ni bajuma).
    Practice (demo) ke live - banne token aapoaap olkhay chhe. Daily credit limit nathi.

NAVU (Alert):
    Chart page par mouse ni RIGHT-CLICK karo -> menu ma thi
      "Price Alert" ke "Time Alert" select karo.
    Alert hit thay tyare: popup + avaj + Telegram message (Bot Token/Chat ID bharya hoy to).
    Alert LOG chart ni niche dekhay chhe. Alert crt_alerts.json ma save thay chhe.

NAVU (Full Screen):
    Chart page ma "⛶ Full Screen (F11)" button dabavo -> chart akhi screen par.
    Full screen ma alert LOG chhupayelo hoy chhe; "🔔 Log" nano button dabavo to
    TradingView jevo SIDE panel ma log dekhay. Bahar nikalva: Esc / F11 / Exit button.

Run:
    python crt_box_live.py
"""

import html as htmlmod
import json
import math
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ = ZoneInfo("Asia/Kolkata")
# Box timeframe: nam -> (interval, ek candle no samay)
TF_BOX = {"1H": ("1h", timedelta(hours=1)),
          "15m": ("15m", timedelta(minutes=15)),
          "5m": ("5m", timedelta(minutes=5))}
# Trading sessions: (key, nam, timezone, khule (local hour), bandh (local hour)) - DST aapoaap
SESSIONS = [("syd", "Sydney", "Australia/Sydney", 7, 16),
            ("asia", "Asia (Tokyo)", "Asia/Tokyo", 9, 18),
            ("lon", "London", "Europe/London", 8, 17),
            ("ny", "New York", "America/New_York", 8, 17)]
TG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crt_telegram.json")
AL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crt_alerts.json")
FONT = ("Nirmala UI", 10)          # Gujarati mate Windows font
FONT_B = ("Nirmala UI", 10, "bold")
FONT_BIG = ("Nirmala UI", 13, "bold")

# ---- Theme colors (clean WHITE / light trading dashboard look) ----
BG = "#f1f4f9"
BAR = "#ffffff"
CARD = "#ffffff"
CARD2 = "#eef2f7"
BORDER = "#d8dee8"
TEXT = "#1b2430"
MUTED = "#6b7788"
ACCENT = "#2962ff"
GREEN = "#089981"
RED = "#f23645"
STRIPE = "#f6f8fc"
BTN_OFF = "#e3e8f0"      # inactive button background
BTN_TXT = "#1b2430"      # inactive button text
ALERT_COL = "#ff9800"    # chart par alert line no rang


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# OANDA v20 API - bahar ni library nathi joti, fakt urllib
# Practice token hoy to api-fxpractice, live token hoy to api-fxtrade - aapoaap shodhe chhe
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OA_PRACTICE = "https://api-fxpractice.oanda.com"
OA_LIVE = "https://api-fxtrade.oanda.com"
TD_KEY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "oanda_key.txt")
TD_USAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "oanda_usage.json")
TD_DAILY_LIMIT = 1000000   # OANDA ma daily credit limit nathi (fakt count batavva mate)
TD_PRICE_TTL = 2           # live price darek 2 sec e navi request
# interval -> (OANDA granularity, ek candle na minute, cache ketla sec chale)
TD_GRAN = {"1m": ("M1", 1, 5), "5m": ("M5", 5, 10), "15m": ("M15", 15, 15), "1h": ("H1", 60, 20)}
# juna Yahoo / Twelve Data symbol aave to pan XAU/USD j vapray
TD_SYMS = {"GC=F": "XAU/USD", "XAUUSD": "XAU/USD", "XAUUSD=X": "XAU/USD", "XAU_USD": "XAU/USD"}

_td_lock = threading.Lock()
_td_cache = {}             # (symbol, granularity, need) -> (samay, DataFrame)
_oa_state = {"host": None, "acc": None, "last": 0.0}
ALIGN_MIN = 0              # 1H candle kyathi shuru: 0 = UTC hour (IST ma :30), 30 = IST hour (:00)


def td_key() -> str:
    """pehla oanda_key.txt file, pachi OANDA_TOKEN environment variable"""
    key = ""
    try:
        with open(TD_KEY_FILE, encoding="utf-8") as f:
            key = f.read().strip()
    except Exception:
        key = ""
    if not key:
        key = os.environ.get("OANDA_TOKEN", "").strip()
    key = key.strip().strip("'\"")
    if not key:
        raise RuntimeError("OANDA token nathi malyo: Settings ma API Token bharine Save karo")
    return key


def td_save_key(key: str):
    """Settings ma thi token file ma save kare (navo token hoy to host/account fari shodhay)"""
    with open(TD_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key.strip())
    _oa_state["host"] = None
    _oa_state["acc"] = None


def td_usage() -> int:
    """aaje (UTC divas) ketli request mokli"""
    day = datetime.utcnow().strftime("%Y-%m-%d")
    try:
        with open(TD_USAGE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return int(d["used"]) if d.get("day") == day else 0
    except Exception:
        return 0


def td_count():
    day = datetime.utcnow().strftime("%Y-%m-%d")
    try:
        with open(TD_USAGE_FILE, "w", encoding="utf-8") as f:
            json.dump({"day": day, "used": td_usage() + 1}, f)
    except Exception:
        pass


def _oa_request(host: str, path: str, params: dict, token: str) -> dict:
    url = f"{host}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=",")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                               "Accept-Datetime-Format": "RFC3339"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def td_get(path: str, params: dict = None) -> dict:
    """ek OANDA request: practice/live aapoaap shodhe, error spasht Gujarati ma aape"""
    token = td_key()
    hints = {400: "Request ખોટી છે (symbol XAU_USD joiye)", 401: "Token ખોટો છે (ke expire / revoke thayo)",
             403: "Aa token ne permission nathi", 404: "Symbol ke account malyo nahi",
             429: "Request limit puri, thodi var rah"}
    with _td_lock:
        wait = 0.12 - (time.time() - _oa_state["last"])
        if wait > 0:
            time.sleep(wait)
        _oa_state["last"] = time.time()
        td_count()
        hosts = [_oa_state["host"]] if _oa_state["host"] else [OA_PRACTICE, OA_LIVE]
        for h in hosts:
            try:
                data = _oa_request(h, path, params or {}, token)
                _oa_state["host"] = h
                return data
            except urllib.error.HTTPError as e:
                try:
                    body = json.loads(e.read().decode("utf-8", "ignore"))
                except Exception:
                    body = {}
                msg = body.get("errorMessage", "") if isinstance(body, dict) else ""
                if e.code in (401, 403) and h != hosts[-1]:
                    continue                      # practice ma na chalyo to live try karo
                raise RuntimeError(f"OANDA ભૂલ {e.code}: {hints.get(e.code, '')} {msg}".strip()) from None
            except urllib.error.URLError as e:
                raise RuntimeError(f"OANDA sathe connect na thayu (internet check karo): {e.reason}") from None
        raise RuntimeError("OANDA ભૂલ: token practice ke live koi ma chalyo nahi")


def oa_account() -> str:
    """pehlo account ID aapoaap lave (live price endpoint ne account ID joiye)"""
    if _oa_state["acc"]:
        return _oa_state["acc"]
    d = td_get("/v3/accounts")
    accs = d.get("accounts") or []
    if not accs:
        raise RuntimeError("OANDA account malyo nahi")
    _oa_state["acc"] = accs[0]["id"]
    return _oa_state["acc"]


def td_download(symbol, period="7d", interval="1h", progress=False, auto_adjust=False, _raw=False):
    """yf.download jevu j: Open/High/Low/Close DataFrame (UTC time index) return kare.
    Chalti (forming) candle pan aave chhe. Cache: same candle ma fari request jati nathi."""
    sym = str(symbol).strip().upper()
    sym = TD_SYMS.get(sym, sym.replace("_", "/"))
    inst = sym.replace("/", "_")                    # OANDA: XAU_USD
    now = time.time()

    if period == "1d":                              # fakt live price (nanu request)
        ck = (sym, "price")
        hit = _td_cache.get(ck)
        if hit and now - hit[0] < TD_PRICE_TTL:
            return hit[1].copy()
        try:
            d = td_get(f"/v3/accounts/{oa_account()}/pricing", {"instruments": inst})
            pr = d["prices"][0]
            p = (float(pr["bids"][0]["price"]) + float(pr["asks"][0]["price"])) / 2.0
        except Exception:                           # bajar bandh / pricing na malyu: chhellu 5-sec candle
            d = td_get(f"/v3/instruments/{inst}/candles", {"count": 1, "granularity": "S5", "price": "M"})
            p = float(d["candles"][-1]["mid"]["c"])
        df = pd.DataFrame([[p, p, p, p]], columns=["Open", "High", "Low", "Close"],
                          index=pd.to_datetime([datetime.utcfromtimestamp(now)], utc=True))
        _td_cache[ck] = (now, df)
        return df.copy()

    gran, minutes, ttl = TD_GRAN[interval]
    days = int(period[:-2]) * 30 if period.endswith("mo") else int(period[:-1])
    # 1H / 15m candle 5m data mathi pote banavo (ALIGN_MIN pramane IST :00 ke :30 shuru)
    if interval in ("1h", "15m") and not _raw:
        raw = td_download(sym, period="7d", interval="5m")
        if raw is None or raw.empty:
            return pd.DataFrame()
        rule = "60min" if interval == "1h" else "15min"
        off = f"{ALIGN_MIN}min" if interval == "1h" else "0min"
        recent = raw.resample(rule, offset=off, label="left", closed="left").agg(
            {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
        if days <= 7 or recent.empty or (interval == "1h" and ALIGN_MIN != 0):
            return recent
        old = td_download(sym, period=period, interval=interval, _raw=True)   # lamba history mate
        if old is None or old.empty:
            return recent
        return pd.concat([old[old.index < recent.index[0]], recent])
    need = min(5000, int(days * 1440 / minutes * 5 / 7) + 5)    # OANDA ek request ma max 5000 candle
    ck = (sym, gran, need)
    hit = _td_cache.get(ck)
    iv = minutes * 60
    if hit and now - hit[0] < ttl and int(hit[0] // iv) == int(now // iv):   # navi candle bani to navo data
        return hit[1].copy()
    data = td_get(f"/v3/instruments/{inst}/candles", {"count": need, "granularity": gran, "price": "M"})
    idx, rows = [], []
    for c in data.get("candles") or []:
        m = c.get("mid")
        if not m:
            continue
        idx.append(c["time"][:19])
        rows.append([float(m["o"]), float(m["h"]), float(m["l"]), float(m["c"])])
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"],
                      index=pd.to_datetime(idx).tz_localize("UTC")).sort_index()
    _td_cache[ck] = (now, df)
    return df.copy()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# DATA + CRT LOGIC
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def fetch_closed_candles(symbol: str, tf: str = "1H") -> pd.DataFrame:
    """OANDA ne request mokline 1H/15m/5m candle lave, fakt close thayeli candle rakhe"""
    interval, delta = TF_BOX[tf]
    df = td_download(symbol, period="7d", interval=interval, progress=False, auto_adjust=False)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "High", "Low", "Close"]].dropna()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    df.index = df.index.tz_convert(TZ)
    now = datetime.now(TZ)
    return df[df.index + delta <= now]


def in_window(ts, cfg) -> bool:
    if not cfg["use_window"]:
        return True
    cur = ts.hour * 60 + ts.minute
    s = cfg["start_h"] * 60 + cfg["start_m"]
    e = cfg["end_h"] * 60 + cfg["end_m"]
    if s <= e:
        return s <= cur < e
    return cur >= s or cur < e


def detect_crt(c1, c2, c1_time, cfg):
    o1, h1, l1, cl1 = c1["Open"], c1["High"], c1["Low"], c1["Close"]
    h2, l2 = c2["High"], c2["Low"]

    bull_sweep = l1 < l2 and cl1 > l2 and (not cfg["strict"] or cl1 < h2)
    bear_sweep = h1 > h2 and cl1 < h2 and (not cfg["strict"] or cl1 > l2)
    outside = (
        cfg["ignore_outside"] and h1 > h2 and l1 < l2
        and not (cfg["allow_outside_close"] and (cl1 > h2 or cl1 < l2))
    )
    bull = bull_sweep and (not bear_sweep or cl1 >= o1) and not outside
    bear = bear_sweep and (not bull_sweep or cl1 < o1) and not outside

    if not in_window(c1_time, cfg):
        return None
    if bull and cfg["show_bull"]:
        return "bull"
    if bear and cfg["show_bear"]:
        return "bear"
    return None


def find_boxes(df: pd.DataFrame, cfg: dict) -> list:
    """badhi candle par CRT shodhe (junu pan, aaj nu count barabar aave e mate)"""
    boxes = []
    for i in range(1, len(df)):
        c1, c2 = df.iloc[i], df.iloc[i - 1]
        t1, t2 = df.index[i], df.index[i - 1]
        kind = detect_crt(c1, c2, t1, cfg)
        if kind is None:
            continue
        if cfg["box_source"] == "CRT Candle":
            bh, bl, bstart = c1["High"], c1["Low"], t1
        else:
            bh, bl, bstart = c2["High"], c2["Low"], t2
        boxes.append({
            "key": t1.isoformat(),
            "kind": kind,
            "time": t1,
            "high": float(bh),
            "low": float(bl),
            "mid": float((bh + bl) / 2),
            "bstart": bstart,
            "bend": bstart + TF_BOX[cfg["tf"]][1] * (1 + cfg["extend"]),
        })
    return boxes


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# APP
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("CRT Candle Box (1H) - Live Scanner")
        root.geometry("1360x860")

        self.q = queue.Queue()
        self.running = False
        self.busy = False
        self.first_scan = True
        self.scan_count = 0
        self.next_scan = None
        self.seen = set()
        self.boxes = []          # badha box (junu + navu)

        self.chart_tf = "1H"
        self.chart_busy = False
        self.chart_next = None
        self.last_scan_df = None
        self.chart_pts = []
        self.chart_df = None     # chart resize par pachu doravva mate
        self.chart_tfd = "1H"

        # --- live price + candle close retry ---
        self.price_busy = False
        self.price_next = None
        self.prev_price = None
        self.retry = 0

        # --- TradingView jevu Chart page ---
        self.cv_df = None
        self.cv_tf = "15m"
        self.cv_busy = False
        self.cv_next = None
        self.cv_n = 80            # ketli candle dekhay (zoom)
        self.cv_right = None      # jamni bajunu candle index (pan)
        self.cv_tool = "cursor"   # cursor / hline / trend
        self.cv_draws = []
        self.cv_pending = None
        self.cv_drag = None
        self.cv_geo = None
        self.cv_yr = None         # manual price range [lo, hi]; None = auto-fit
        self.cv_full = False      # chart full screen
        self.cv_logshow = True    # alert log dekhay chhe ke nahi (normal ma chart ni niche, full screen ma side ma)
        self.cv_log_norm = True   # normal screen ni pasand (full screen mathi pachha avta restore)
        self.load_draws()

        # --- chart Alerts (right-click thi) ---
        self.al_list = []
        self.al_next_id = 1
        self.load_alerts()

        self.pages = {}
        self.nav_btns = {}
        self.cur_page = "dash"
        self.hist_skip = False

        self.apply_theme()
        self.build_ui()
        self.set_tf("1H")
        self.show_page("dash")
        self.tick()
        self.poll_queue()

    # ---------- THEME / LAYOUT (fakt dekhav, function nathi badlya) ----------
    def apply_theme(self):
        r = self.root
        r.configure(bg=BG)
        r.minsize(1280, 700)
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=CARD, foreground=TEXT, fieldbackground=CARD2, bordercolor=BORDER,
                     lightcolor=CARD, darkcolor=CARD, troughcolor=CARD2, focuscolor=CARD, font=FONT)
        st.configure("TFrame", background=CARD)
        st.configure("TLabel", background=CARD, foreground=TEXT)
        st.configure("Muted.TLabel", foreground=MUTED, font=("Nirmala UI", 9))
        st.configure("Sect.TLabel", foreground=ACCENT, font=("Nirmala UI", 9, "bold"))
        st.configure("TCheckbutton", background=CARD, foreground=TEXT, indicatorbackground="white",
                     indicatorforeground="white", upperbordercolor="#9aa6b8", lowerbordercolor="#9aa6b8")
        st.map("TCheckbutton", background=[("active", CARD)], foreground=[("active", TEXT)],
               indicatorbackground=[("selected", ACCENT), ("!selected", "white")],
               indicatorforeground=[("selected", "white"), ("!selected", "white")],
               upperbordercolor=[("selected", ACCENT), ("!selected", "#9aa6b8")],
               lowerbordercolor=[("selected", ACCENT), ("!selected", "#9aa6b8")],
               indicatorcolor=[("selected", ACCENT), ("!selected", "white")])
        st.configure("TEntry", fieldbackground=CARD2, foreground=TEXT, insertcolor=TEXT, padding=4)
        st.configure("TSpinbox", fieldbackground=CARD2, foreground=TEXT, arrowcolor=TEXT,
                     insertcolor=TEXT, padding=3)
        st.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT,
                     arrowcolor=TEXT, padding=3)
        st.map("TCombobox", fieldbackground=[("readonly", CARD2)], foreground=[("readonly", TEXT)],
               selectbackground=[("readonly", CARD2)], selectforeground=[("readonly", TEXT)])
        r.option_add("*TCombobox*Listbox.background", CARD2)
        r.option_add("*TCombobox*Listbox.foreground", TEXT)
        r.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        r.option_add("*TCombobox*Listbox.selectForeground", "white")
        st.configure("TButton", background=CARD2, foreground=TEXT, bordercolor=BORDER,
                     padding=(12, 6), relief="flat")
        st.map("TButton", background=[("active", BORDER)])
        st.configure("Accent.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT,
                     padding=(16, 7), font=FONT_B)
        st.map("Accent.TButton", background=[("active", "#4a7bff")])
        st.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                     rowheight=28, borderwidth=0, bordercolor=CARD)
        st.map("Treeview", background=[("selected", "#cfe0ff")], foreground=[("selected", TEXT)])
        st.configure("Treeview.Heading", background=CARD2, foreground=MUTED,
                     font=("Nirmala UI", 9, "bold"), relief="flat", padding=6)
        st.map("Treeview.Heading", background=[("active", CARD2)])
        st.configure("Vertical.TScrollbar", background=CARD2, troughcolor=CARD, bordercolor=CARD,
                     arrowcolor=MUTED)

    def card(self, parent, title=None):
        """web page jevu 'card' (outer, inner) return kare"""
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        if title:
            tk.Label(outer, text=title, font=("Nirmala UI", 9, "bold"), bg=CARD, fg=MUTED,
                     anchor="w").pack(fill="x", padx=12, pady=(10, 2))
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=12, pady=(2, 10))
        return outer, inner

    def stat_tile(self, parent, label, var, color=TEXT, big=False, stripe=None):
        """dashboard no nano KPI tile (upar rang ni patti, label, moti value)"""
        o = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        tk.Frame(o, bg=stripe or CARD, height=3).pack(fill="x")
        tk.Label(o, text=label, font=("Nirmala UI", 9), bg=CARD, fg=MUTED,
                 anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        tk.Label(o, textvariable=var, font=("Segoe UI", 24 if big else 11, "bold"), bg=CARD, fg=color,
                 anchor="w").pack(fill="x", padx=12, pady=(0, 10))
        return o

    # ---------- scrollable page ----------
    def scroll_page(self, parent):
        """(outer, inner) return kare. widgets 'inner' ma mukvana; jagya ochhi pade to vertical scrollbar aapoaap kam kare"""
        if not hasattr(self, "scroll_cvs"):
            self.scroll_cvs = {}
            self.root.bind_all("<MouseWheel>", self.on_page_wheel)
            self.root.bind_all("<Button-4>", self.on_page_wheel)
            self.root.bind_all("<Button-5>", self.on_page_wheel)
        outer = tk.Frame(parent, bg=BG)
        outer.grid(row=0, column=0, sticky="nsew")
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0, bd=0, yscrollincrement=20)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=BG)
        win = cv.create_window(0, 0, window=inner, anchor="nw")

        def fit(_e=None):
            w, h = cv.winfo_width(), cv.winfo_height()
            hh = max(h, inner.winfo_reqheight())
            cv.itemconfigure(win, width=w, height=hh)
            cv.configure(scrollregion=(0, 0, w, hh))

        cv.bind("<Configure>", fit)
        inner.bind("<Configure>", fit)
        self.scroll_cvs[outer] = cv
        return outer, inner

    def on_page_wheel(self, ev):
        """mouse wheel: jya pointer hoy te page scroll thay (Treeview / Log ni potani scroll hoy to tema tem j)"""
        try:
            w = self.root.winfo_containing(ev.x_root, ev.y_root)
        except Exception:
            return
        if w is None or w.winfo_class() in ("Treeview", "Text", "Listbox", "TCombobox"):
            return
        p = w
        while p is not None:
            cv = self.scroll_cvs.get(p)
            if cv is not None:
                if cv.yview() == (0.0, 1.0):      # scroll ni jarur nathi
                    return
                if getattr(ev, "num", 0) == 4:
                    d = -1
                elif getattr(ev, "num", 0) == 5:
                    d = 1
                else:
                    d = -1 if ev.delta > 0 else 1
                cv.yview_scroll(d * 3, "units")
                return
            p = p.master

    # ---------- top bar nav ----------
    def nav_item(self, parent, key, text):
        f = tk.Frame(parent, bg=BAR)
        f.pack(side="left", fill="y", padx=2)
        ul = tk.Frame(f, bg=BAR, height=3)
        ul.pack(side="bottom", fill="x")
        lb = tk.Label(f, text=text, font=FONT_B, bg=BAR, fg=MUTED, padx=12, cursor="hand2")
        lb.pack(fill="both", expand=True)
        for w in (f, lb):
            w.bind("<Button-1>", lambda e, k=key: self.show_page(k))
        lb.bind("<Enter>", lambda e, k=key: self.cur_page != k and lb.configure(fg=TEXT))
        lb.bind("<Leave>", lambda e, k=key: self.cur_page != k and lb.configure(fg=MUTED))
        self.nav_btns[key] = (lb, ul)

    def show_page(self, name):
        self.cur_page = name
        self.pages[name].tkraise()
        for k, (lb, ul) in self.nav_btns.items():
            if k == name:
                lb.configure(fg=ACCENT)
                ul.configure(bg=ACCENT)
            else:
                lb.configure(fg=MUTED)
                ul.configure(bg=BAR)
        if name == "chart":
            self.cv_on_show()

    def form_helpers(self, st):
        """settings card mate lab_row / check helpers"""
        st.columnconfigure(1, weight=1)
        rw = [0]

        def nxt():
            rw[0] += 1
            return rw[0] - 1

        def lab_row(text, widget_factory):
            i = nxt()
            ttk.Label(st, text=text, font=FONT).grid(row=i, column=0, sticky="w", padx=(0, 8), pady=3)
            w = widget_factory()
            w.grid(row=i, column=1, sticky="ew", pady=3)
            return w

        def check(text, var):
            ttk.Checkbutton(st, text=text, variable=var).grid(row=nxt(), column=0, columnspan=2,
                                                              sticky="w", pady=2)

        return nxt, lab_row, check

    # ---------- UI ----------
    def build_ui(self):
        r = self.root
        r.columnconfigure(0, weight=1)
        r.rowconfigure(1, weight=1)

        # ================= TOP MAIN BAR =================
        bar = tk.Frame(r, bg=BAR, highlightbackground=BORDER, highlightthickness=1)
        bar.grid(row=0, column=0, sticky="ew")
        self.bar_frame = bar
        top = tk.Frame(bar, bg=BAR)          # 1st row: brand + tabs + buttons
        top.pack(fill="x")

        brand = tk.Frame(top, bg=BAR)
        brand.pack(side="left", padx=(18, 26), pady=10)
        tk.Label(brand, text="◧", font=("Segoe UI", 22, "bold"), bg=BAR, fg=ACCENT).pack(side="left")
        tbox = tk.Frame(brand, bg=BAR)
        tbox.pack(side="left", padx=(8, 0))
        tk.Label(tbox, text="CRT Candle Box Scanner", font=("Segoe UI", 13, "bold"), bg=BAR, fg=TEXT).pack(anchor="w")
        tk.Label(tbox, text="XAUUSD · CRT Liquidity Sweep Detector", font=("Segoe UI", 8), bg=BAR, fg=MUTED).pack(anchor="w")

        # --- nav tabs ---
        nav = tk.Frame(top, bg=BAR)
        nav.pack(side="left", fill="y")
        self.nav_item(nav, "dash", "📊  Dashboard")
        self.nav_item(nav, "chart", "📈  Chart")
        self.nav_item(nav, "settings", "⚙  Settings")
        self.nav_item(nav, "telegram", "✈  Telegram")

        # --- right side controls (1st row): Telegram / Scan / Start ---
        nav_r = tk.Frame(top, bg=BAR)
        nav_r.pack(side="right", padx=16, pady=10)

        # --- 2nd row (status strip): LIVE PRICE, IST CLOCK, NEXT SCAN, STATUS ---
        tk.Frame(bar, bg=BORDER, height=1).pack(fill="x")
        strip = tk.Frame(bar, bg=BAR)
        strip.pack(fill="x", padx=18, pady=6)

        def sep():
            tk.Frame(strip, bg=BORDER, width=1).pack(side="left", fill="y", padx=18, pady=2)

        self.v_clock = tk.StringVar(value="--:--:--")
        self.v_price = tk.StringVar(value="----")
        pb = tk.Frame(strip, bg=BAR)
        pb.pack(side="left")
        tk.Label(pb, text="XAUUSD LIVE", font=("Segoe UI", 8, "bold"), bg=BAR, fg=MUTED).pack(anchor="w")
        self.price_lbl = tk.Label(pb, textvariable=self.v_price, font=("Segoe UI", 18, "bold"),
                                  bg=BAR, fg=TEXT, width=9, anchor="w")
        self.price_lbl.pack(anchor="w")
        sep()
        cb = tk.Frame(strip, bg=BAR)
        cb.pack(side="left")
        tk.Label(cb, text="IST TIME", font=("Segoe UI", 8, "bold"), bg=BAR, fg=MUTED).pack(anchor="w")
        tk.Label(cb, textvariable=self.v_clock, font=("Segoe UI", 18, "bold"),
                 bg=BAR, fg=ACCENT, width=9, anchor="w").pack(anchor="w")
        sep()
        self.v_next = tk.StringVar(value="-")
        nb = tk.Frame(strip, bg=BAR)
        nb.pack(side="left")
        tk.Label(nb, text="આગળનો સ્કેન", font=("Nirmala UI", 8), bg=BAR, fg=MUTED).pack(anchor="w")
        tk.Label(nb, textvariable=self.v_next, font=("Nirmala UI", 13, "bold"), bg=BAR, fg=TEXT,
                 width=13, anchor="w").pack(anchor="w")

        self.v_status = tk.StringVar(value="બંધ છે")
        self.pill = tk.Label(strip, textvariable=self.v_status, font=FONT_B, bg="#8a2f2f", fg="white",
                             padx=14, pady=5, width=18)
        self.pill.pack(side="right")

        def _pill(*a):
            t = self.v_status.get()
            if "ચાલુ" in t:
                c = "#1b7f6b"
            elif "માંગી" in t:
                c = "#b7791f"
            else:
                c = "#8a2f2f"
            self.pill.configure(bg=c)
        self.v_status.trace_add("write", _pill)

        # --- 3rd row: SESSIONS + 1H candle close ---
        tk.Frame(bar, bg=BORDER, height=1).pack(fill="x")
        sess = tk.Frame(bar, bg=STRIPE)
        sess.pack(fill="x")
        tk.Label(sess, text="SESSIONS (IST)", font=("Segoe UI", 8, "bold"), bg=STRIPE, fg=MUTED).pack(
            side="left", padx=(18, 8), pady=6)
        self.sess_lbls = {}
        self.sess_cache = {}
        for key, name, _tz, _o, _c in SESSIONS:
            lb = tk.Label(sess, text=name, font=("Nirmala UI", 9, "bold"), bg=BTN_OFF, fg=MUTED,
                          padx=10, pady=3)
            lb.pack(side="left", padx=3, pady=5)
            self.sess_lbls[key] = lb

        # (upar no junu Time/Price ALERT box kadhi nakhyo: have alert Chart page ma right-click thi set thay chhe)
        self.v_alstat = tk.StringVar(value="")

        self.v_close = tk.StringVar(value="")
        tk.Label(sess, textvariable=self.v_close, font=("Nirmala UI", 9, "bold"), bg=STRIPE, fg=TEXT).pack(
            side="right", padx=18)

        self.tg_btn = tk.Button(nav_r, text="✈ Telegram OFF", relief="flat", fg=BTN_TXT, bg=BTN_OFF,
                                activeforeground="white", activebackground="#2481cc", bd=0, padx=12, pady=6,
                                font=FONT_B, cursor="hand2", command=self.tg_toggle)
        self.tg_btn.pack(side="left", padx=4)

        ttk.Button(nav_r, text="હમણાં સ્કેન કરો", command=self.scan_now).pack(side="left", padx=4)
        self.btn = ttk.Button(nav_r, text="▶ શરૂ કરો", style="Accent.TButton", command=self.toggle)
        self.btn.pack(side="left", padx=4)

        # ================= FOOTER STATUS BAR =================
        foot = tk.Frame(r, bg=BAR, highlightbackground=BORDER, highlightthickness=1)
        foot.grid(row=2, column=0, sticky="ew")
        self.foot_frame = foot
        self.v_tgstat = tk.StringVar(value="")
        tk.Label(foot, text="✈", font=("Segoe UI", 9), bg=BAR, fg=MUTED).pack(side="left", padx=(14, 4), pady=4)
        tk.Label(foot, textvariable=self.v_tgstat, font=("Nirmala UI", 9), bg=BAR, fg=MUTED,
                 anchor="w").pack(side="left")
        tk.Label(foot, text="OANDA · XAU/USD · IST", font=("Segoe UI", 8), bg=BAR,
                 fg=MUTED).pack(side="right", padx=14)

        # ================= SETTINGS VARIABLES =================
        self.s_symbol = tk.StringVar(value="XAU/USD")
        self.s_interval = tk.IntVar(value=60)
        self.s_bull = tk.BooleanVar(value=True)
        self.s_bear = tk.BooleanVar(value=True)
        self.s_strict = tk.BooleanVar(value=False)
        self.s_ignore = tk.BooleanVar(value=True)
        self.s_allow = tk.BooleanVar(value=True)
        self.s_usewin = tk.BooleanVar(value=False)
        self.s_sh = tk.IntVar(value=18)
        self.s_sm = tk.IntVar(value=0)
        self.s_eh = tk.IntVar(value=8)
        self.s_em = tk.IntVar(value=0)
        self.s_source = tk.StringVar(value="Range Candle (previous)")
        self.s_extend = tk.IntVar(value=1)
        # --- alag SCAN SCHEDULE: 1H candle close na pehla/pachi X minute j request, Start-End samay vache ---
        self.s_sch_on = tk.BooleanVar(value=True)
        self.s_sch_mode = tk.StringVar(value=self.SCH_MODES[0])
        self.s_sch_before = tk.IntVar(value=15)
        self.s_sch_after = tk.IntVar(value=15)
        self.s_sch_sh = tk.IntVar(value=6)
        self.s_sch_sm = tk.IntVar(value=0)
        self.s_sch_eh = tk.IntVar(value=23)
        self.s_sch_em = tk.IntVar(value=59)
        self.s_tfbox = tk.StringVar(value="1H")      # Box timeframe: 1H / 15m / 5m
        self.s_align = tk.StringVar(value="UTC hour (IST ma :30)")   # 1H candle kyathi shuru
        self.s_popup = tk.BooleanVar(value=True)     # navo box par popup + avaj
        self.s_tg = tk.BooleanVar(value=False)
        self.s_tgtoken = tk.StringVar(value="")
        self.s_tgchat = tk.StringVar(value="")
        self.s_tghist = tk.BooleanVar(value=False)
        self.s_tgrange = tk.StringVar(value="આજના")
        self.s_tglive = tk.BooleanVar(value=True)
        self.s_tgaltoken = tk.StringVar(value="")    # ALERT group: alag bot token (khali = upar no j)
        self.s_tgalchat = tk.StringVar(value="")     # ALERT group: Chat ID
        self.load_tg()
        for v in (self.s_tg, self.s_tgtoken, self.s_tgchat, self.s_tghist, self.s_tgrange, self.s_tglive,
                  self.s_tgaltoken, self.s_tgalchat):
            v.trace_add("write", lambda *a: self.save_tg())
        self.s_tg.trace_add("write", lambda *a: self.refresh_tg_btn())
        self.refresh_tg_btn()

        # ================= CONTENT (pages) =================
        content = tk.Frame(r, bg=BG)
        content.grid(row=1, column=0, sticky="nsew", padx=14, pady=12)
        self.content_frame = content
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)

        # ---------------- PAGE 1: DASHBOARD ----------------
        dash_outer, main = self.scroll_page(content)
        self.pages["dash"] = dash_outer
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=3)
        main.rowconfigure(2, weight=3)
        main.rowconfigure(3, weight=2)

        # ---------- KPI STRIP ----------
        self.v_total = tk.StringVar(value="0")
        self.v_bull = tk.StringVar(value="0")
        self.v_bear = tk.StringVar(value="0")
        self.v_scans = tk.StringVar(value="0")
        self.v_last = tk.StringVar(value="-")
        self.v_candles = tk.StringVar(value="-")
        self.v_lastcandle = tk.StringVar(value="-")

        kpi = tk.Frame(main, bg=BG)
        kpi.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        tiles = [
            ("આજના કુલ Box", self.v_total, TEXT, True, ACCENT),
            ("🟢 Bull", self.v_bull, GREEN, True, GREEN),
            ("🔴 Bear", self.v_bear, RED, True, RED),
            ("કુલ સ્કેન / Request", self.v_scans, TEXT, False, None),
            ("છેલ્લો સ્કેન", self.v_last, TEXT, False, None),
            ("આગળનો સ્કેન", self.v_next, TEXT, False, None),
            ("મળેલ કેન્ડલ", self.v_candles, TEXT, False, None),
            ("છેલ્લી બંધ કેન્ડલ", self.v_lastcandle, TEXT, False, None),
        ]
        for i, (lab, var, col, big, stripe) in enumerate(tiles):
            kpi.columnconfigure(i, weight=1, uniform="k")
            t = self.stat_tile(kpi, lab, var, col, big, stripe)
            t.grid(row=0, column=i, sticky="nsew", padx=(0, 8 if i < len(tiles) - 1 else 0))

        # ---------- CHART + LATEST BOX ----------
        mid = tk.Frame(main, bg=BG)
        mid.grid(row=1, column=0, sticky="nsew")
        mid.columnconfigure(0, weight=3)
        mid.columnconfigure(1, weight=1, minsize=270)
        mid.rowconfigure(0, weight=1)

        chart_out, chart_in = self.card(mid, "XAUUSD CHART")
        chart_out.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        bar_tf = tk.Frame(chart_in, bg=CARD)
        bar_tf.pack(fill="x")
        self.tf_btns = {}
        for tf in ("1m", "5m", "1H"):
            btn = tk.Button(bar_tf, text=tf, width=4, relief="flat", fg=BTN_TXT, bg=BTN_OFF,
                            activeforeground="white", activebackground="#2962ff", bd=0,
                            font=("Nirmala UI", 9, "bold"), cursor="hand2",
                            command=lambda t=tf: self.set_tf(t))
            btn.pack(side="left", padx=(0, 4), pady=(0, 6))
            self.tf_btns[tf] = btn
        # --- BOX TIMEFRAME selector (jema CRT box shodhay) ---
        self.box_tf_btns = {}
        for tfb in ("5m", "15m", "1H"):
            bb = tk.Button(bar_tf, text=tfb, width=4, relief="flat", bd=0, fg=BTN_TXT, bg=BTN_OFF,
                           activeforeground="white", activebackground=ACCENT,
                           font=("Nirmala UI", 9, "bold"), cursor="hand2",
                           command=lambda t=tfb: self.s_tfbox.set(t))
            bb.pack(side="right", padx=(4, 0), pady=(0, 6))
            self.box_tf_btns[tfb] = bb
        tk.Label(bar_tf, text="BOX TF", font=("Nirmala UI", 8, "bold"), bg=CARD, fg=MUTED).pack(
            side="right", padx=(0, 6), pady=(0, 6))
        self.chart = tk.Canvas(chart_in, width=640, height=210, bg="#ffffff", highlightthickness=0)
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Motion>", self.chart_hover)
        self.chart.bind("<Leave>", lambda e: self.chart.delete("hover"))
        self.chart.bind("<Configure>", lambda e: self.draw_chart(self.chart_df, self.chart_tfd))

        # aa card ma chhello box dekhay; pachi je add karvu hoy te self.header_extra ma add kari shako
        extra_out, self.header_extra = self.card(mid, "છેલ્લો BOX · LATEST SIGNAL")
        extra_out.grid(row=0, column=1, sticky="nsew")
        self.v_lb_type = tk.StringVar(value="— હજી box નથી")
        self.lb_type_lbl = tk.Label(self.header_extra, textvariable=self.v_lb_type,
                                    font=("Segoe UI", 16, "bold"), bg=CARD, fg=MUTED, anchor="w")
        self.lb_type_lbl.pack(fill="x", pady=(2, 8))
        self.lb_vars = {}
        for key, lab in (("time", "CRT કેન્ડલ સમય"), ("high", "Box High"), ("low", "Box Low"),
                         ("mid", "Mid 50%"), ("box", "Box સમય"), ("no", "આજનો નંબર")):
            row = tk.Frame(self.header_extra, bg=CARD)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=lab, font=("Nirmala UI", 9), bg=CARD, fg=MUTED).pack(side="left")
            var = tk.StringVar(value="-")
            self.lb_vars[key] = var
            tk.Label(row, textvariable=var, font=("Nirmala UI", 10, "bold"), bg=CARD, fg=TEXT).pack(side="right")
        # trading illustration (candles + sweep) - fakt shobha
        self.art_cv = tk.Canvas(self.header_extra, height=96, bg=CARD, highlightthickness=0)
        self.art_cv.pack(side="bottom", fill="x", pady=(10, 0))
        self.art_cv.bind("<Configure>", lambda e: self.draw_art(self.art_cv))

        # ---------- BOX TABLE ----------
        to, ti = self.card(main, "બનેલા BOX (નવા ઉપર)")
        to.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        cols = ("no", "time", "type", "high", "low", "mid", "box")
        heads = ("આજનો નંબર", "CRT કેન્ડલ સમય", "પ્રકાર", "Box High", "Box Low", "Mid 50%", "Box સમય")
        widths = (100, 150, 100, 110, 110, 110, 190)
        self.tree = ttk.Treeview(ti, columns=cols, show="headings", height=5)
        for c, h, wd in zip(cols, heads, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=wd, anchor="center")
        self.tree.tag_configure("odd", background=STRIPE)
        self.tree.tag_configure("even", background=CARD)
        self.tree.tag_configure("bull", foreground=GREEN)
        self.tree.tag_configure("bear", foreground=RED)
        tsb = ttk.Scrollbar(ti, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tsb.pack(side="right", fill="y")

        # ---------- LOG ----------
        lo, li = self.card(main, "સ્કેન LOG (ક્યારે Request મોકલી, કેટલી કેન્ડલ મળી)")
        lo.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
        self.log_box = ScrolledText(li, height=5, font=("Consolas", 9), state="disabled", bg="#f7f9fc",
                                    fg="#33414f", insertbackground="#33414f", relief="flat", bd=0)
        self.log_box.pack(fill="both", expand=True)

        # ---------------- PAGE 2: SETTINGS ----------------
        set_outer, pg_set = self.scroll_page(content)
        self.pages["settings"] = set_outer
        pg_set.columnconfigure(0, weight=1, uniform="s")
        pg_set.columnconfigure(1, weight=1, uniform="s")

        o1, st1 = self.card(pg_set, "સ્કેન")
        o1.grid(row=0, column=0, sticky="new", padx=(0, 10), pady=(0, 10))
        nxt, lab_row, check = self.form_helpers(st1)
        lab_row("Box Timeframe", lambda: ttk.Combobox(st1, textvariable=self.s_tfbox, width=10, state="readonly",
                                                      values=["1H", "15m", "5m"]))
        lab_row("Symbol", lambda: ttk.Entry(st1, textvariable=self.s_symbol, width=14))
        lab_row("દર કેટલા સેકન્ડે સ્કેન", lambda: ttk.Spinbox(st1, from_=15, to=900, textvariable=self.s_interval, width=8))
        lab_row("Box ક્યાંથી", lambda: ttk.Combobox(st1, textvariable=self.s_source, width=20, state="readonly",
                                                    values=["Range Candle (previous)", "CRT Candle"]))
        lab_row("Box આગળ (કેન્ડલ)", lambda: ttk.Spinbox(st1, from_=0, to=50, textvariable=self.s_extend, width=8))
        lab_row("1H candle start", lambda: ttk.Combobox(st1, textvariable=self.s_align, width=22, state="readonly",
                                                        values=["UTC hour (IST ma :30)", "IST hour (:00)"]))
        check("નવા box પર Popup + અવાજ", self.s_popup)
        ttk.Label(st1, text="(Settings બદલ્યા પછી 'હમણાં સ્કેન કરો' દબાવો)", style="Muted.TLabel",
                  wraplength=420).grid(row=nxt(), column=0, columnspan=2, sticky="w", pady=(10, 0))

        o2, st2 = self.card(pg_set, "CRT RULES")
        o2.grid(row=0, column=1, sticky="new", pady=(0, 10))
        nxt, lab_row, check = self.form_helpers(st2)
        check("Bullish (low sweep)", self.s_bull)
        check("Bearish (high sweep)", self.s_bear)
        check("Close પૂરેપૂરો અંદર જ જોઈએ", self.s_strict)
        check("બંને બાજુ તોડતી કેન્ડલ ignore", self.s_ignore)
        check("પણ બહાર close હોય તો રાખો", self.s_allow)

        o3, st3 = self.card(pg_set, "TIME WINDOW")
        o3.grid(row=1, column=0, sticky="new", padx=(0, 10))
        nxt, lab_row, check = self.form_helpers(st3)
        check("Time Window વાપરો", self.s_usewin)

        def hm(v1, v2, hmax=23):
            f = ttk.Frame(st3)
            ttk.Spinbox(f, from_=0, to=hmax, textvariable=v1, width=4).pack(side="left")
            ttk.Label(f, text=" : ").pack(side="left")
            ttk.Spinbox(f, from_=0, to=59, textvariable=v2, width=4).pack(side="left")
            return f
        lab_row("Start (H:M)", lambda: hm(self.s_sh, self.s_sm))
        lab_row("End (H:M)", lambda: hm(self.s_eh, self.s_em))

        # ---- alag card: SCAN SCHEDULE ----
        o5, st5 = self.card(pg_set, "SCAN SCHEDULE (ખાસ સમય) · અલગ")
        o5.grid(row=1, column=1, sticky="new")
        nxt, lab_row, check = self.form_helpers(st5)
        check("આ Schedule વાપરો", self.s_sch_on)
        lab_row("Schedule પ્રકાર", lambda: ttk.Combobox(st5, textvariable=self.s_sch_mode, width=34, state="readonly",
                                                      values=self.SCH_MODES))
        lab_row("1H close પહેલા (મિનિટ)", lambda: ttk.Spinbox(st5, from_=0, to=120, textvariable=self.s_sch_before, width=8))
        lab_row("1H close પછી (મિનિટ)", lambda: ttk.Spinbox(st5, from_=0, to=120, textvariable=self.s_sch_after, width=8))

        def hm5(v1, v2):
            f = ttk.Frame(st5)
            ttk.Spinbox(f, from_=0, to=23, textvariable=v1, width=4).pack(side="left")
            ttk.Label(f, text=" : ").pack(side="left")
            ttk.Spinbox(f, from_=0, to=59, textvariable=v2, width=4).pack(side="left")
            return f
        lab_row("Start સમય (H:M)", lambda: hm5(self.s_sch_sh, self.s_sch_sm))
        lab_row("End સમય (H:M)", lambda: hm5(self.s_sch_eh, self.s_sch_em))
        ttk.Label(st5, text="દા.ત. 1H candle 14:30 એ બંધ થાય અને 15-15 મિનિટ હોય → 14:15 થી 14:45 સુધી જ Request જશે "
                            "(અંદર 'દર કેટલા સેકન્ડે સ્કેન' પ્રમાણે). બાકીના સમયે Request નહીં જાય. "
                            "Start/End = 24 કલાકમાં ક્યારથી ક્યાં સુધી સ્કેન કરવું (Start = End હોય તો આખા 24 કલાક). "
                            "બીજો પ્રકાર: 'ફક્ત Start–End' = ફક્ત આ સમય વચ્ચે આખો સમય સ્કેન. "
                            "Schedule ન જોઈએ તો 'આ Schedule વાપરો' નો tick કાઢી નાખો.",
                  style="Muted.TLabel", wraplength=420).grid(row=nxt(), column=0, columnspan=2, sticky="w", pady=(8, 0))

        # ---- card: OANDA API TOKEN ----
        o6, st6 = self.card(pg_set, "OANDA API TOKEN")
        o6.grid(row=2, column=0, columnspan=2, sticky="new", pady=(10, 0))
        nxt, lab_row, check = self.form_helpers(st6)
        self.s_tdkey = tk.StringVar(value=self.td_key_safe())
        self.s_tdshow = tk.BooleanVar(value=False)
        self.v_tdkeystat = tk.StringVar(value="✅ Token save chhe" if self.s_tdkey.get() else "⚠ Token nathi bharyo")
        self.td_entry = lab_row("API Token", lambda: ttk.Entry(st6, textvariable=self.s_tdkey, width=64, show="*"))
        ttk.Checkbutton(st6, text="Token batavo", variable=self.s_tdshow,
                        command=lambda: self.td_entry.configure(show="" if self.s_tdshow.get() else "*")
                        ).grid(row=nxt(), column=0, columnspan=2, sticky="w", pady=2)
        ttk.Button(st6, text="💾 Token Save karo", command=self.save_td_key).grid(
            row=nxt(), column=0, columnspan=2, sticky="ew", pady=(6, 2))
        tk.Label(st6, textvariable=self.v_tdkeystat, font=FONT_B, bg=CARD, fg=MUTED,
                 anchor="w").grid(row=nxt(), column=0, columnspan=2, sticky="w", pady=(4, 0))

        # ---------------- PAGE 3: TELEGRAM ----------------
        tg_outer, pg_tg = self.scroll_page(content)
        self.pages["telegram"] = tg_outer
        pg_tg.columnconfigure(0, weight=1)

        o4, st4 = self.card(pg_tg, "TELEGRAM")
        o4.grid(row=0, column=0, sticky="nw")
        nxt, lab_row, check = self.form_helpers(st4)
        self.live_lbl = tk.Label(st4, text="", font=FONT_B, bg=CARD, anchor="w", justify="left", wraplength=440)
        self.live_lbl.grid(row=nxt(), column=0, columnspan=2, sticky="ew", pady=(0, 8))
        check("Telegram પર મોકલો", self.s_tg)
        lab_row("Bot Token", lambda: ttk.Entry(st4, textvariable=self.s_tgtoken, width=40, show="*"))
        lab_row("Chat ID", lambda: ttk.Entry(st4, textvariable=self.s_tgchat, width=40))
        ttk.Button(st4, text="Test Message", command=self.tg_test).grid(row=nxt(), column=0, columnspan=2,
                                                                       sticky="ew", pady=(6, 2))
        ttk.Button(st4, text="Live Box Test (sample box મોકલો)", command=self.tg_live_test).grid(
            row=nxt(), column=0, columnspan=2, sticky="ew", pady=(2, 2))
        check("નવા Live box (trade) મોકલો", self.s_tglive)
        check("જોડાય ત્યારે History મોકલો", self.s_tghist)
        lab_row("History", lambda: ttk.Combobox(st4, textvariable=self.s_tgrange, width=14, state="readonly",
                                                values=["આજના", "છેલ્લા 7 દિવસ"]))
        ttk.Button(st4, text="History મોકલો", command=self.tg_send_history).grid(row=nxt(), column=0, columnspan=2,
                                                                               sticky="ew", pady=(4, 2))

        # ---- NAVU: alag ALERT group (fakt alert na message) ----
        o7, st7 = self.card(pg_tg, "TELEGRAM · ALERT GROUP (ફક્ત Alert ના message)")
        o7.grid(row=1, column=0, sticky="nw", pady=(10, 0))
        nxt, lab_row, check = self.form_helpers(st7)
        self.v_tgalstat = tk.StringVar(value="")
        ttk.Label(st7, text="આ group માં ફક્ત Chart ના ALERT જશે. CRT Box ના message ઉપરના જૂના group માં જ જશે. "
                            "Alert Bot Token ખાલી રાખો તો ઉપરનો જ Bot વપરાશે (Bot ને નવા group માં add કરો). "
                            "Alert Chat ID ખાલી હોય તો Alert પણ જૂના group માં જશે.",
                  style="Muted.TLabel", wraplength=440).grid(row=nxt(), column=0, columnspan=2, sticky="w", pady=(0, 6))
        lab_row("Alert Bot Token", lambda: ttk.Entry(st7, textvariable=self.s_tgaltoken, width=40, show="*"))
        lab_row("Alert Group Chat ID", lambda: ttk.Entry(st7, textvariable=self.s_tgalchat, width=40))
        ttk.Button(st7, text="Alert Test Message", command=self.tg_alert_test).grid(
            row=nxt(), column=0, columnspan=2, sticky="ew", pady=(6, 2))
        tk.Label(st7, textvariable=self.v_tgalstat, font=FONT_B, bg=CARD, fg=MUTED,
                 anchor="w").grid(row=nxt(), column=0, columnspan=2, sticky="w")

        self.build_chart_page(content)

        # Box timeframe badlay tyare badhu naveser
        self.tf_btns["1H"].configure(text=f"▣ {self.s_tfbox.get()}", width=7)
        self.refresh_boxtf_btns()
        self.s_tfbox.trace_add("write", lambda *a: self.on_tf_change())
        self.s_align.trace_add("write", lambda *a: self.on_align_change())
        for v in (self.s_interval, self.s_sch_on, self.s_sch_mode, self.s_sch_before, self.s_sch_after,
                  self.s_sch_sh, self.s_sch_sm, self.s_sch_eh, self.s_sch_em):
            v.trace_add("write", lambda *a: self.on_timing_change())
        for v in (self.s_tg, self.s_tgtoken, self.s_tgchat, self.s_tglive):
            v.trace_add("write", lambda *a: self.refresh_live_status())
        self.refresh_live_status()

    # ---------- OANDA API token (Settings) ----------
    def td_key_safe(self):
        try:
            return td_key()
        except Exception:
            return ""

    def save_td_key(self):
        key = self.s_tdkey.get().strip()
        if not key:
            self.v_tdkeystat.set("⚠ Token khali chhe")
            return
        try:
            td_save_key(key)
            _td_cache.clear()          # junu cache saaf, navo token thi data aave
            self.price_next = None     # live price tarat navo token thi mangavo
            self.v_tdkeystat.set(f"✅ Token save thai gayo ({datetime.now(TZ):%H:%M:%S})")
            self.log("✅ OANDA API Token save thayo")
        except Exception as e:
            self.v_tdkeystat.set(f"❌ Save na thayo: {e}")

    def refresh_live_status(self):
        """Telegram page upar spasht dekhay ke navo box Telegram par jashe ke nahi (ane kem nahi)"""
        tok = bool(self.s_tgtoken.get().strip())
        chat = bool(self.s_tgchat.get().strip())
        if not (tok and chat):
            msg, col = "⚠ નવો box Telegram પર નહીં જાય: Bot Token / Chat ID ભરો", RED
        elif not self.s_tg.get():
            msg, col = ("⚠ નવો box Telegram પર નહીં જાય: Telegram બટન OFF છે. "
                        "ઉપર 'Telegram OFF' દબાવો અથવા 'Test Message' દબાવો (તે આપોઆપ ON કરશે)"), RED
        elif not self.s_tglive.get():
            msg, col = "⚠ નવો box નહીં જાય: 'નવા Live box (trade) મોકલો' નો tick બંધ છે", RED
        else:
            msg, col = "✅ નવો CRT box બને ત્યારે Telegram પર આપોઆપ જશે", GREEN
        self.live_lbl.configure(text=msg, fg=col)

    def on_align_change(self):
        """1H candle start badlo tyare candle navesar bane ane box reset thay"""
        global ALIGN_MIN
        ALIGN_MIN = 30 if self.s_align.get().startswith("IST") else 0
        self.log(f"1H candle start badlyo: {self.s_align.get()}")
        self.on_tf_change()

    # ---------- Box timeframe ----------
    def refresh_boxtf_btns(self):
        cur = self.s_tfbox.get()
        for k, b in self.box_tf_btns.items():
            b.configure(bg=ACCENT if k == cur else BTN_OFF, fg="white" if k == cur else BTN_TXT)

    def on_tf_change(self):
        """1H / 15m / 5m badlo tyare junu box mix na thay e mate badhu reset karine naveser scan"""
        tf = self.s_tfbox.get()
        if tf not in TF_BOX:
            return
        self.tf_btns["1H"].configure(text=f"▣ {tf}", width=7)
        self.refresh_boxtf_btns()
        self.boxes = []
        self.seen = set()
        self.first_scan = True
        self.hist_skip = True          # timeframe badalta Telegram par History na jay
        self.last_scan_df = None
        self.retry = 0
        self.tree.delete(*self.tree.get_children())
        for v in (self.v_total, self.v_bull, self.v_bear):
            v.set("0")
        self.v_lb_type.set("— હજી box નથી")
        self.lb_type_lbl.configure(fg=MUTED)
        for v in self.lb_vars.values():
            v.set("-")
        self.v_candles.set("-")
        self.v_lastcandle.set("-")
        if self.chart_tf == "1H":
            self.draw_chart(None, "1H")
        self.log(f"Box Timeframe બદલ્યો: {tf} (નવેસરથી સ્કેન)")
        if self.running:
            self.next_scan = datetime.now(TZ)

    # ---------- trading illustration (candles + liquidity sweep) ----------
    ART = [(48, 52, 46, 51), (51, 53, 49, 50), (50, 51, 45, 46), (46, 49, 43, 48), (48, 53, 47, 52),
           (52, 56, 51, 55), (55, 57, 52, 53), (53, 54, 49, 50), (50, 52, 44, 51), (51, 57, 50, 56),
           (56, 60, 55, 59), (59, 61, 56, 57), (57, 63, 56, 62), (62, 66, 61, 65)]

    def draw_art(self, c, faint=False):
        c.delete("art")
        W = c.winfo_width() if c.winfo_width() > 60 else int(c["width"])
        H = c.winfo_height() if c.winfo_height() > 40 else int(c["height"])
        vals = [v for k in self.ART for v in k]
        hi, lo = max(vals), min(vals)
        n = len(self.ART)
        step = W / (n + 1)
        bw = max(3, step * 0.5)
        up, dn = ("#bfe6df", "#f9c4c9") if faint else (GREEN, RED)

        def y(v):
            return 8 + (hi - v) / (hi - lo) * (H - 16)

        pts = []
        for i, (o, h, l, cl) in enumerate(self.ART):
            x = step * (i + 1)
            col = up if cl >= o else dn
            c.create_line(x, y(h), x, y(l), fill=col, tags="art")
            y1, y2 = y(o), y(cl)
            c.create_rectangle(x - bw / 2, min(y1, y2), x + bw / 2, max(y1, y2) + 1,
                               fill=col, outline=col, tags="art")
            pts += [x, y(cl)]
        c.create_line(*pts, fill="#c9d6ff" if faint else ACCENT, width=2, smooth=True,
                      dash=(4, 3), tags="art")

    # ---------- mini chart (TradingView jevo) ----------
    # period, interval, auto refresh (sec), ketli candle batavvi
    TF_CFG = {"1m": ("2d", "1m", 60, 70), "5m": ("5d", "5m", 180, 70)}

    def set_tf(self, tf):
        """1m / 5m / 1H button dabavo tyare"""
        self.chart_tf = tf
        self.chart_next = None
        for k, btn in self.tf_btns.items():
            btn.configure(bg=ACCENT if k == tf else BTN_OFF, fg="white" if k == tf else BTN_TXT)
        if tf == "1H":
            self.draw_chart(self.last_scan_df, "1H")   # extra request nathi
        elif not self.chart_busy:
            self.start_chart_fetch()

    def start_chart_fetch(self):
        tf = self.chart_tf
        if tf not in self.TF_CFG:
            return
        self.chart_busy = True
        symbol = self.s_symbol.get().strip() or "XAU/USD"
        self.log(f"Chart Request: {symbol} {tf}")
        threading.Thread(target=self.chart_worker, args=(symbol, tf), daemon=True).start()

    def chart_worker(self, symbol, tf):
        period, interval, _, n = self.TF_CFG[tf]
        try:
            df = td_download(symbol, period=period, interval=interval, progress=False, auto_adjust=False)
            if df is None or df.empty:
                self.q.put({"chart": True, "ok": False, "tf": tf, "error": "ડેટા ખાલી મળ્યો"})
                return
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df[["Open", "High", "Low", "Close"]].dropna()
            if df.index.tz is None:
                df.index = df.index.tz_localize("UTC")
            df.index = df.index.tz_convert(TZ)
            self.q.put({"chart": True, "ok": True, "tf": tf, "df": df.tail(n)})
        except Exception as e:
            self.q.put({"chart": True, "ok": False, "tf": tf, "error": str(e)})

    def handle_chart(self, res):
        self.chart_busy = False
        tf = res["tf"]
        if tf != self.chart_tf:              # vachche button badlayo hoy
            self.chart_next = None
            if self.chart_tf != "1H":
                self.start_chart_fetch()
            return
        self.chart_next = datetime.now(TZ) + timedelta(seconds=self.TF_CFG[tf][2])
        if not res["ok"]:
            self.log(f"Chart ભૂલ ({tf}): {res['error']}")
            return
        self.draw_chart(res["df"], tf)

    def draw_chart(self, df, tf="1H"):
        c = self.chart
        self.chart_df, self.chart_tfd = df, tf
        c.delete("all")
        self.chart_pts = []
        if df is None or len(df) == 0:
            self.draw_art(c, faint=True)
            c.create_text(10, 10, text="સ્કેન શરૂ કરો એટલે chart દેખાશે", anchor="nw",
                          fill=MUTED, font=FONT_B)
            return
        W = c.winfo_width() if c.winfo_width() > 60 else int(c["width"])
        H = c.winfo_height() if c.winfo_height() > 60 else int(c["height"])
        pad_l, pad_r, pad_t, pad_b = 6, 58, 18, 16
        hi, lo = float(df["High"].max()), float(df["Low"].min())
        pr = (hi - lo) or 1.0
        hi, lo = hi + pr * 0.05, lo - pr * 0.05
        rng = hi - lo
        n = len(df)
        step = (W - pad_l - pad_r) / n
        bw = max(1.5, step * 0.7)
        UP, DOWN, GRID, TXT = GREEN, RED, "#e6e9ef", "#6b7788"

        def y(p):
            return pad_t + (hi - float(p)) / rng * (H - pad_t - pad_b)

        # grid + price scale
        for k in range(5):
            pv = lo + rng * k / 4
            yy = y(pv)
            c.create_line(pad_l, yy, W - pad_r, yy, fill=GRID)
            c.create_text(W - pad_r + 4, yy, text=f"{pv:.2f}", anchor="w", fill=TXT, font=("Consolas", 8))
        # time scale
        fmt = "%d %H:%M" if tf == "1H" else "%H:%M"
        for k in range(0, n, max(1, n // 6)):
            x = pad_l + step * k + step / 2
            c.create_line(x, pad_t, x, H - pad_b, fill=GRID)
            c.create_text(x, H - pad_b + 2, text=df.index[k].strftime(fmt), anchor="n", fill=TXT, font=("Consolas", 8))

        # candles
        for i in range(n):
            row = df.iloc[i]
            x = pad_l + step * i + step / 2
            col = UP if row["Close"] >= row["Open"] else DOWN
            c.create_line(x, y(row["High"]), x, y(row["Low"]), fill=col)
            y1, y2 = y(row["Open"]), y(row["Close"])
            if abs(y1 - y2) < 1:
                y2 = y1 + 1
            c.create_rectangle(x - bw / 2, min(y1, y2), x + bw / 2, max(y1, y2), fill=col, outline=col)
            self.chart_pts.append((x, df.index[i], float(row["Open"]), float(row["High"]),
                                   float(row["Low"]), float(row["Close"])))

        # last price tag
        last = float(df["Close"].iloc[-1])
        lcol = UP if last >= float(df["Open"].iloc[-1]) else DOWN
        ly = y(last)
        c.create_line(pad_l, ly, W - pad_r, ly, fill=lcol, dash=(3, 3))
        c.create_rectangle(W - pad_r + 1, ly - 7, W - 2, ly + 7, fill=lcol, outline=lcol)
        c.create_text(W - pad_r + 4, ly, text=f"{last:.2f}", anchor="w", fill="white", font=("Consolas", 8, "bold"))

        lab = self.s_tfbox.get() if tf == "1H" else tf      # "1H" = scan (box) timeframe chart
        c.create_text(6, 2, text=f"{self.s_symbol.get()} · {lab}", anchor="nw", fill=TEXT, font=("Consolas", 9, "bold"))

    def chart_hover(self, ev):
        """mouse upar lai jao to e candle no OHLC dekhay (TradingView jevu)"""
        c = self.chart
        c.delete("hover")
        pts = getattr(self, "chart_pts", [])
        if not pts:
            return
        x, t, o, h, l, cl = min(pts, key=lambda q: abs(q[0] - ev.x))
        H = c.winfo_height()
        col = GREEN if cl >= o else RED
        c.create_line(x, 18, x, H - 16, fill="#787b86", dash=(2, 2), tags="hover")
        c.create_text(120, 2, text=f"{t:%H:%M}  O{o:.2f} H{h:.2f} L{l:.2f} C{cl:.2f}",
                      anchor="nw", fill=col, font=("Consolas", 8), tags="hover")

    # ---------- Telegram ----------
    def load_tg(self):
        try:
            with open(TG_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self.s_tg.set(bool(d.get("on", False)))
            self.s_tgtoken.set(d.get("token", ""))
            self.s_tgchat.set(d.get("chat", ""))
            self.s_tghist.set(bool(d.get("hist", False)))
            self.s_tgrange.set(d.get("range", "આજના"))
            self.s_tglive.set(bool(d.get("live", True)))
            self.s_tgaltoken.set(d.get("al_token", ""))
            self.s_tgalchat.set(d.get("al_chat", ""))
        except Exception:
            pass

    def save_tg(self):
        try:
            with open(TG_FILE, "w", encoding="utf-8") as f:
                json.dump({"on": self.s_tg.get(), "token": self.s_tgtoken.get().strip(),
                           "chat": self.s_tgchat.get().strip(),
                           "hist": self.s_tghist.get(), "range": self.s_tgrange.get(),
                           "live": self.s_tglive.get(),
                           "al_token": self.s_tgaltoken.get().strip(),
                           "al_chat": self.s_tgalchat.get().strip()}, f)
        except Exception:
            pass

    def tg_send(self, text, enable=False, token=None, chat=None):
        """text = ek message (str) ke ghana message (list). alag thread ma moklay.
        enable=True hoy ane message jay to Telegram automatic ON thay jay (live box mate)"""
        token = (token or self.s_tgtoken.get()).strip()
        chat = (chat or self.s_tgchat.get()).strip()
        if not token or not chat:
            self.log("Telegram: Bot Token ane Chat ID bharo")
            return
        texts = [text] if isinstance(text, str) else list(text)

        def post(t, use_html=True):
            fields = {"chat_id": chat, "text": t}
            if use_html:
                fields["parse_mode"] = "HTML"
            data = urllib.parse.urlencode(fields).encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
            with urllib.request.urlopen(req, timeout=15):
                pass

        hints = {400: "Chat ID ખોટો છે (ke bot ne pehla /start nathi karyu)", 401: "Bot Token ખોટો છે",
                 403: "Bot ne block karyo che ke group ma add nathi", 404: "Bot Token ખોટો છે"}

        def run():
            try:
                for i, t in enumerate(texts):
                    if i:
                        time.sleep(1.2)   # Telegram ni speed limit
                    try:
                        post(t)
                    except urllib.error.HTTPError as e:
                        try:
                            body = e.read().decode("utf-8", "ignore")
                        except Exception:
                            body = ""
                        if e.code == 400 and "parse" in body.lower():
                            # HTML ma bhul hoy to plain text ma moklo (message khovay nahi)
                            post(htmlmod.unescape(re.sub(r"<[^>]+>", "", t)), use_html=False)
                        else:
                            hint = hints.get(e.code, "")
                            self.q.put({"tglog": f"❌ Telegram ભૂલ {e.code}: {hint} {body[:120]}".strip()})
                            return
                self.q.put({"tglog": f"✅ Telegram message ગયો ({len(texts)})", "enable_tg": enable})
            except Exception as e:
                self.q.put({"tglog": f"❌ Telegram ભૂલ: {e}"})

        threading.Thread(target=run, daemon=True).start()

    def tg_send_alert(self, text):
        """ALERT na message fakt ALERT group ma jay. Alert Chat ID khali hoy to main group ma (junu vartan)"""
        token = self.s_tgaltoken.get().strip() or self.s_tgtoken.get().strip()
        chat = self.s_tgalchat.get().strip() or self.s_tgchat.get().strip()
        self.tg_send(text, token=token, chat=chat)

    def tg_alert_test(self):
        if not self.s_tgalchat.get().strip():
            self.log("Alert Group: Alert Group Chat ID bharo")
            self.v_tgalstat.set("⚠ Alert Group Chat ID bharo")
            return
        self.tg_send_alert("✅ <b>CRT Alert Group</b>\nઆ group માં ફક્ત ALERT ના message આવશે.")

    def tg_history_texts(self) -> list:
        rng = self.s_tgrange.get()
        today = datetime.now(TZ).date()
        bl = sorted(self.boxes, key=lambda b: b["time"])
        if rng == "આજના":
            bl = [b for b in bl if b["time"].date() == today]
        if not bl:
            return [f"📜 <b>CRT History</b> | {self.s_symbol.get()} | {self.s_tfbox.get()}\n{rng}: કોઈ box મળ્યો નથી"]
        bull = sum(1 for b in bl if b["kind"] == "bull")
        head = (f"📜 <b>CRT History</b> | {self.s_symbol.get()} | {self.s_tfbox.get()}\n"
                f"{rng}: કુલ <b>{len(bl)}</b> box (🟢 {bull} / 🔴 {len(bl) - bull})\n"
                f"<i>H = Box High (ઉપરની સીમા), L = Box Low (નીચેની સીમા), Mid = વચ્ચેનો 50% ભાવ</i>\n")
        lines, cur = [], None
        for b in bl:
            d = b["time"].date()
            if d != cur:
                cur = d
                lines.append(f"\n<b>{d:%d-%b-%Y}</b>")
            e = "🟢" if b["kind"] == "bull" else "🔴"
            lines.append(f"{e} {b['time']:%H:%M}  H {b['high']:.2f}  L {b['low']:.2f}  Mid {b['mid']:.2f}")
        texts, chunk = [], head
        for ln in lines:
            if len(chunk) + len(ln) + 1 > 3500:
                texts.append(chunk)
                chunk = ""
            chunk += ln + "\n"
        texts.append(chunk)
        return texts

    def tg_send_history(self):
        if not self.boxes:
            self.log("History: હજી box નો ડેટા નથી, પહેલા સ્કેન શરૂ કરો")
            return
        texts = self.tg_history_texts()
        self.log(f"Telegram History મોકલું છું ({len(texts)} message)")
        self.tg_send(texts)

    def refresh_tg_btn(self):
        on = self.s_tg.get()
        self.tg_btn.configure(text="✈ Telegram ON" if on else "✈ Telegram OFF",
                              bg="#2481cc" if on else BTN_OFF, fg="white" if on else BTN_TXT)

    def tg_toggle(self):
        """top bar no Telegram button: ON/OFF. ON karta j connect message (ane History tick hoy to History) jay"""
        if self.s_tg.get():
            self.s_tg.set(False)
            self.v_tgstat.set("Telegram બંધ કર્યું")
            self.log("Telegram બંધ કર્યું")
            return
        if not self.s_tgtoken.get().strip() or not self.s_tgchat.get().strip():
            self.v_tgstat.set("Settings ma Token/Chat ID bharo")
            self.log("Telegram: પહેલા Settings માં Bot Token અને Chat ID ભરો")
            return
        self.s_tg.set(True)
        self.log("Telegram ચાલુ કર્યું")
        msgs = ["✅ <b>CRT Box Scanner</b>\nTelegram જોડાઈ ગયું. નવા box અહીં આવશે."]
        if self.s_tghist.get() and self.boxes:
            msgs += self.tg_history_texts()
        self.tg_send(msgs)

    def tg_test(self):
        self.tg_send("✅ <b>CRT Box Scanner</b>\nTelegram connection બરાબર ચાલે છે.", enable=True)

    def tg_live_test(self):
        """live box jevo j message (sample data sathe) moklo: connection + format badhu check thay"""
        t = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
        delta = TF_BOX[self.s_tfbox.get()][1]
        try:
            ext = int(self.s_extend.get())
        except Exception:
            ext = 1
        bs = t - delta
        b = {"kind": "bull", "time": t, "high": 2650.50, "low": 2641.20, "mid": 2645.85,
             "bstart": bs, "bend": bs + delta * (1 + ext)}
        self.tg_send("🧪 <b>TEST (sample box)</b>\n" + self.tg_box_text(b), enable=True)

    def tg_box_text(self, b) -> str:
        total = sum(1 for x in self.boxes if x["time"].date() == b["time"].date())
        is_bull = b["kind"] == "bull"
        name = "CRT Bull 🟢" if is_bull else "CRT Bear 🔴"
        if is_bull:
            meaning = ("CRT કેન્ડલે પાછલી કેન્ડલનો <b>Low sweep</b> કર્યો અને પછી તેની ઉપર close થઈ. "
                       "એટલે નીચેની liquidity લેવાઈ ગઈ અને ભાવ ઉપર તરફ (Bullish) પાછો ફર્યો.")
        else:
            meaning = ("CRT કેન્ડલે પાછલી કેન્ડલનો <b>High sweep</b> કર્યો અને પછી તેની નીચે close થઈ. "
                       "એટલે ઉપરની liquidity લેવાઈ ગઈ અને ભાવ નીચે તરફ (Bearish) પાછો ફર્યો.")
        return (
            f"<b>{name}</b> | {self.s_symbol.get()} | {self.s_tfbox.get()}\n"
            f"CRT કેન્ડલ: {b['time']:%d-%b %H:%M} IST\n"
            f"<i>{meaning}</i>\n\n"
            f"📈 Box High: <b>{b['high']:.2f}</b>\n"
            f"   ↳ Box નો સૌથી ઊંચો ભાવ (ઉપરની સીમા / resistance)\n\n"
            f"📉 Box Low: <b>{b['low']:.2f}</b>\n"
            f"   ↳ Box નો સૌથી નીચો ભાવ (નીચેની સીમા / support)\n\n"
            f"➗ Mid (50%): <b>{b['mid']:.2f}</b>\n"
            f"   ↳ High અને Low ની બરાબર વચ્ચેનો ભાવ (equilibrium)\n\n"
            f"🕒 Box સમય: {b['bstart']:%H:%M} → {b['bend']:%H:%M}\n"
            f"   ↳ આટલા સમય સુધી Box ચાર્ટ પર માન્ય ગણાય\n\n"
            f"આજનો box નંબર: <b>{total}</b>\n"
            f"ℹ️ આ rule-આધારિત signal છે, નાણાકીય સલાહ નથી."
        )

    # ================= TRADING VIEW CHART PAGE =================
    # period, interval, ek candle na sec
    CV_TF = {"1m": ("5d", "1m", 60), "5m": ("30d", "5m", 300),
             "15m": ("30d", "15m", 900), "1H": ("6mo", "1h", 3600)}
    DRAW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crt_drawings.json")
    CV_MARGIN = 5          # jamni bajuye khali candle jagya
    CV_HINTS = {
        "cursor": "ચાર્ટ ખેંચો = ઉપર-નીચે (Price) + ડાબે-જમણે (Date) · Wheel = Date scroll · Ctrl+Wheel = Zoom · "
                  "Shift+Wheel = Price ઉપર/નીચે · Price axis ખેંચો = Price zoom · Right-click = Alert",
        "hline": "Horizontal Line: ચાર્ટ પર જ્યાં line જોઈએ ત્યાં click કરો (Esc = cancel)",
        "trend": "Trend Line: પહેલા click = શરૂઆત, બીજા click = અંત (Esc = cancel)",
    }

    def load_draws(self):
        try:
            with open(self.DRAW_FILE, encoding="utf-8") as f:
                self.cv_draws = list(json.load(f))
        except Exception:
            self.cv_draws = []

    def save_draws(self):
        try:
            with open(self.DRAW_FILE, "w", encoding="utf-8") as f:
                json.dump(self.cv_draws, f)
        except Exception:
            pass

    def build_chart_page(self, content):
        pg = tk.Frame(content, bg=BG)
        pg.grid(row=0, column=0, sticky="nsew")
        self.pages["chart"] = pg
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(0, weight=1)
        out, inn = self.card(pg)
        out.grid(row=0, column=0, sticky="nsew")

        def mk(parent, text, cmd, **kw):
            return tk.Button(parent, text=text, relief="flat", bd=0, fg=BTN_TXT, bg=BTN_OFF,
                             activeforeground="white", activebackground=ACCENT,
                             font=("Nirmala UI", 9, "bold"), cursor="hand2", command=cmd, **kw)

        # ---- top toolbar: timeframe + zoom ----
        tb = tk.Frame(inn, bg=CARD)
        tb.pack(fill="x", pady=(0, 4))
        tk.Label(tb, text="XAUUSD", font=("Segoe UI", 11, "bold"), bg=CARD, fg=TEXT).pack(side="left", padx=(0, 10))
        self.cv_tf_btns = {}
        for tf in ("1m", "5m", "15m", "1H"):
            b = mk(tb, tf, lambda t=tf: self.cv_set_tf(t), width=4, pady=3)
            b.pack(side="left", padx=(0, 4))
            self.cv_tf_btns[tf] = b
        tk.Frame(tb, bg=BORDER, width=1).pack(side="left", fill="y", padx=10, pady=2)
        for text, cmd in (("+  Zoom In", lambda: self.cv_zoom(0.8)),
                          ("−  Zoom Out", lambda: self.cv_zoom(1.25)),
                          ("◀", lambda: self.cv_pan(-0.25)),
                          ("▶", lambda: self.cv_pan(0.25)),
                          ("▲", lambda: self.cv_pany(0.25)),
                          ("▼", lambda: self.cv_pany(-0.25)),
                          ("⇅ Auto", self.cv_yauto),
                          ("⟲ Reset", self.cv_reset),
                          ("⏭ Live", self.cv_golive)):
            mk(tb, text, cmd, padx=10, pady=3).pack(side="left", padx=(0, 4))
        self.cv_showbox = tk.BooleanVar(value=True)
        ttk.Checkbutton(tb, text="CRT Box બતાવો", variable=self.cv_showbox,
                        command=self.cv_draw).pack(side="right", padx=4)
        self.cv_fsbtn = mk(tb, "⛶ Full Screen (F11)", self.cv_toggle_full, padx=10, pady=3)
        self.cv_fsbtn.pack(side="right", padx=4)
        # nanu Log button: alert log batavo / chhupavo (chhupavo to chart akhu page bharI de)
        self.cv_logbtn = mk(tb, "🔔 Log", self.cv_toggle_log, padx=10, pady=3)
        self.cv_logbtn.pack(side="right", padx=4)
        self.cv_logbtn.configure(bg=ACCENT, fg="white")

        self.cv_hint = tk.StringVar(value=self.CV_HINTS["cursor"])
        tk.Label(inn, textvariable=self.cv_hint, font=("Nirmala UI", 9), bg=CARD, fg=MUTED,
                 anchor="w").pack(fill="x", pady=(0, 6))

        # ---- NAVU: ALERT LOG panel (chart ni niche) ----
        self.build_alert_panel(inn, mk)

        # ---- body: left drawing tools + canvas ----
        body = tk.Frame(inn, bg=CARD)
        body.pack(fill="both", expand=True)
        self.cv_body = body
        left = tk.Frame(body, bg=CARD)
        left.pack(side="left", fill="y", padx=(0, 8))
        self.cv_tool_btns = {}
        for key, text in (("cursor", "✛  Cursor"), ("hline", "━  Horizontal Line"),
                          ("trend", "╱  Trend Line")):
            b = mk(left, text, lambda k=key: self.cv_set_tool(k), width=17, anchor="w", padx=8, pady=7)
            b.pack(fill="x", pady=2)
            self.cv_tool_btns[key] = b
        tk.Frame(left, bg=BORDER, height=1).pack(fill="x", pady=8)
        mk(left, "↶  Undo", self.cv_undo, width=17, anchor="w", padx=8, pady=7).pack(fill="x", pady=2)
        mk(left, "🗑  Clear All", self.cv_clear, width=17, anchor="w", padx=8, pady=7).pack(fill="x", pady=2)

        self.cv = tk.Canvas(body, bg="#ffffff", highlightthickness=1, highlightbackground=BORDER)
        self.cv.pack(side="left", fill="both", expand=True)
        c = self.cv
        c.bind("<Configure>", lambda e: self.cv_draw())
        c.bind("<Motion>", self.cv_move)
        c.bind("<Leave>", lambda e: (c.delete("hover"), c.delete("prev")))
        c.bind("<Enter>", lambda e: c.focus_set())
        c.bind("<ButtonPress-1>", self.cv_press)
        c.bind("<B1-Motion>", self.cv_dragmove)
        c.bind("<ButtonRelease-1>", lambda e: setattr(self, "cv_drag", None))
        c.bind("<Button-3>", self.cv_rclick)
        c.bind("<MouseWheel>", self.cv_wheel)
        c.bind("<Button-4>", self.cv_wheel)
        c.bind("<Button-5>", self.cv_wheel)
        c.bind("<Escape>", lambda e: self.cv_set_tool("cursor"))
        self.cv_style()
        self.al_refresh()
        self.root.bind("<F11>", lambda e: self.cv_toggle_full())
        self.root.bind("<Escape>", lambda e: self.cv_toggle_full(False) if self.cv_full else None)

    def cv_style(self):
        for k, b in self.cv_tf_btns.items():
            on = k == self.cv_tf
            b.configure(bg=ACCENT if on else BTN_OFF, fg="white" if on else BTN_TXT)
        for k, b in self.cv_tool_btns.items():
            on = k == self.cv_tool
            b.configure(bg=ACCENT if on else BTN_OFF, fg="white" if on else BTN_TXT)
        self.cv.configure(cursor="arrow" if self.cv_tool == "cursor" else "crosshair")
        self.cv_hint.set(self.CV_HINTS[self.cv_tool])

    def cv_set_tool(self, name):
        self.cv_tool = name
        self.cv_pending = None
        self.cv.delete("prev")
        self.cv_style()

    def cv_set_tf(self, tf):
        self.cv_tf = tf
        self.cv_df = None
        self.cv_right = None
        self.cv_yr = None
        self.cv_next = None
        self.cv_style()
        self.cv_draw()
        self.cv_fetch()

    def cv_on_show(self):
        if self.cv_df is None:
            self.cv_fetch()
        self.root.after(30, self.cv_draw)

    # ---------- chart data ----------
    def cv_fetch(self):
        if self.cv_busy:
            return
        self.cv_busy = True
        symbol = self.s_symbol.get().strip() or "XAU/USD"
        threading.Thread(target=self.cv_worker, args=(symbol, self.cv_tf), daemon=True).start()

    def cv_worker(self, symbol, tf):
        period, interval, _ = self.CV_TF[tf]
        try:
            df = td_download(symbol, period=period, interval=interval, progress=False, auto_adjust=False)
            if df is None or df.empty:
                self.q.put({"cv": True, "ok": False, "tf": tf, "error": "ડેટા ખાલી મળ્યો"})
                return
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df[["Open", "High", "Low", "Close"]].dropna()
            if df.index.tz is None:
                df.index = df.index.tz_localize("UTC")
            df.index = df.index.tz_convert(TZ)
            self.q.put({"cv": True, "ok": True, "tf": tf, "df": df})
        except Exception as e:
            self.q.put({"cv": True, "ok": False, "tf": tf, "error": str(e)})

    def cv_handle(self, res):
        self.cv_busy = False
        if res["tf"] != self.cv_tf:          # vachche timeframe badlayo hoy
            self.cv_next = None
            return
        self.cv_next = datetime.now(TZ) + timedelta(seconds=20)
        if not res["ok"]:
            self.log(f"Chart ભૂલ ({res['tf']}): {res['error']}")
            return
        old_n = len(self.cv_df) if self.cv_df is not None else 0
        live = self.cv_right is not None and abs(self.cv_right - (old_n + self.CV_MARGIN)) < 0.5
        self.cv_df = res["df"]
        df = self.cv_df
        self.cv_ts = np.array([t.timestamp() for t in df.index], dtype=float)
        self.cv_o = df["Open"].to_numpy(dtype=float)
        self.cv_h = df["High"].to_numpy(dtype=float)
        self.cv_l = df["Low"].to_numpy(dtype=float)
        self.cv_c = df["Close"].to_numpy(dtype=float)
        if self.cv_right is None:
            self.cv_n = min(80, len(df))
            self.cv_right = len(df) + self.CV_MARGIN
        elif live:
            self.cv_right = len(df) + self.CV_MARGIN
        self.cv_clamp()
        self.cv_draw()

    # ---------- time <-> candle index ----------
    def cv_t2i(self, t):
        ts = self.cv_ts
        iv = self.CV_TF[self.cv_tf][2]
        n = len(ts)
        if t <= ts[0]:
            return (t - ts[0]) / iv
        if t >= ts[-1]:
            return n - 1 + (t - ts[-1]) / iv
        return float(np.interp(t, ts, np.arange(n)))

    def cv_i2t(self, i):
        ts = self.cv_ts
        iv = self.CV_TF[self.cv_tf][2]
        n = len(ts)
        if i <= 0:
            return float(ts[0] + i * iv)
        if i >= n - 1:
            return float(ts[-1] + (i - (n - 1)) * iv)
        return float(np.interp(i, np.arange(n), ts))

    # ---------- screen <-> data ----------
    def cv_i2x(self, i):
        g = self.cv_geo
        return g["pad_l"] + (i + 0.5 - g["left"]) * g["step"]

    def cv_x2i(self, x):
        g = self.cv_geo
        return (x - g["pad_l"]) / g["step"] + g["left"] - 0.5

    def cv_p2y(self, p):
        g = self.cv_geo
        return g["pad_t"] + (g["hi"] - p) / g["rng"] * g["ph"]

    def cv_y2p(self, y):
        g = self.cv_geo
        return g["hi"] - (y - g["pad_t"]) / g["ph"] * g["rng"]

    # ---------- zoom / pan ----------
    def cv_clamp(self):
        N = len(self.cv_df) if self.cv_df is not None else 0
        self.cv_n = max(10, min(800, self.cv_n))
        if self.cv_right is None:
            return
        self.cv_right = max(min(10, N), min(self.cv_right, N + self.cv_n * 0.6 + 1))

    def cv_zoom(self, factor, x=None):
        g = self.cv_geo
        if not g or self.cv_df is None:
            return
        pw = g["W"] - g["pad_l"] - g["pad_r"]
        if x is None:
            x = g["pad_l"] + pw / 2
        frac = min(1.0, max(0.0, (x - g["pad_l"]) / pw))
        n0 = self.cv_n
        n1 = max(10, min(800, n0 * factor))
        i_at = self.cv_right - n0 + frac * n0
        self.cv_n = n1
        self.cv_right = i_at + (1 - frac) * n1
        self.cv_clamp()
        self.cv_draw()

    def cv_pan(self, frac):
        if self.cv_df is None:
            return
        self.cv_right += frac * self.cv_n
        self.cv_clamp()
        self.cv_draw()

    def cv_reset(self):
        if self.cv_df is None:
            return
        self.cv_n = min(80, len(self.cv_df))
        self.cv_right = len(self.cv_df) + self.CV_MARGIN
        self.cv_yr = None
        self.cv_clamp()
        self.cv_draw()

    def cv_golive(self):
        if self.cv_df is None:
            return
        self.cv_yr = None
        self.cv_right = len(self.cv_df) + self.CV_MARGIN
        self.cv_clamp()
        self.cv_draw()

    def cv_pany(self, frac):
        """Price ne ઉપર (frac>0) / નીચે (frac<0) ખસેડો"""
        g = self.cv_geo
        if not g or self.cv_df is None:
            return
        sh = frac * g["rng"]
        self.cv_yr = [g["lo"] + sh, g["hi"] + sh]
        self.cv_draw()

    def cv_yauto(self):
        """Price auto-fit pachu chalu"""
        self.cv_yr = None
        self.cv_draw()

    def cv_wheel(self, ev):
        """Wheel = Date scroll (junu/navu) · Ctrl+Wheel = Zoom · Shift+Wheel = Price ઉપર/નીચે"""
        if self.cv_df is None or not self.cv_geo:
            return
        up = getattr(ev, "delta", 0) > 0 or getattr(ev, "num", 0) == 4
        state = getattr(ev, "state", 0)
        if state & 0x4:                               # Ctrl
            self.cv_zoom(0.8 if up else 1.25, ev.x)
        elif state & 0x1:                             # Shift
            self.cv_pany(0.1 if up else -0.1)
        else:                                         # Date scroll
            self.cv_pan(-0.12 if up else 0.12)

    # ---------- drawing tools ----------
    def cv_undo(self):
        if self.cv_draws:
            self.cv_draws.pop()
            self.save_draws()
            self.cv_draw()

    def cv_clear(self):
        if self.cv_draws:
            self.cv_draws = []
            self.save_draws()
            self.cv_draw()

    def cv_finish_draw(self):
        self.save_draws()
        self.cv_set_tool("cursor")
        self.cv_draw()

    def cv_inside(self, x, y):
        g = self.cv_geo
        return g["pad_l"] <= x <= g["W"] - g["pad_r"] and g["pad_t"] <= y <= g["H"] - g["pad_b"]

    def cv_press(self, ev):
        if not self.cv_geo or self.cv_df is None:
            return
        self.cv.focus_set()
        if self.cv_tool == "cursor":
            g = self.cv_geo
            if ev.x > g["W"] - g["pad_r"] and g["pad_t"] <= ev.y <= g["H"] - g["pad_b"]:
                self.cv_drag = ("yz", ev.y, g["lo"], g["hi"])          # price axis: price zoom
            else:
                self.cv_drag = ("pan", ev.x, ev.y, self.cv_right, g["lo"], g["hi"], g["ph"], False)
            return
        if not self.cv_inside(ev.x, ev.y):
            return
        p = self.cv_y2p(ev.y)
        if self.cv_tool == "hline":
            self.cv_draws.append({"type": "h", "price": round(p, 2)})
            self.cv_finish_draw()
        elif self.cv_tool == "trend":
            pt = (self.cv_i2t(self.cv_x2i(ev.x)), p)
            if self.cv_pending is None:
                self.cv_pending = pt
                self.cv_hint.set("Trend Line: હવે બીજા point પર click કરો (Esc = cancel)")
            else:
                t1, p1 = self.cv_pending
                self.cv_draws.append({"type": "t", "t1": t1, "p1": p1, "t2": pt[0], "p2": pt[1]})
                self.cv_finish_draw()

    def cv_dragmove(self, ev):
        if not self.cv_drag or not self.cv_geo:
            return
        d = self.cv_drag
        if d[0] == "yz":                               # price axis drag = price zoom
            _, y0, lo0, hi0 = d
            mid, r0 = (lo0 + hi0) / 2, hi0 - lo0
            r1 = max(r0 * math.exp((ev.y - y0) / 150.0), 0.01)
            self.cv_yr = [mid - r1 / 2, mid + r1 / 2]
            self.cv_draw()
            return
        _, x0, y0, r0, lo0, hi0, ph0, moved = d
        self.cv_right = r0 - (ev.x - x0) / self.cv_geo["step"]
        if moved or abs(ev.y - y0) > 6 or self.cv_yr is not None:
            if not moved:
                self.cv_drag = ("pan", x0, y0, r0, lo0, hi0, ph0, True)
            dp = (ev.y - y0) / ph0 * (hi0 - lo0)      # chart niche kheencho -> price view upar
            self.cv_yr = [lo0 + dp, hi0 + dp]
        self.cv_clamp()
        self.cv_draw()

    @staticmethod
    def cv_seg_dist(px, py, x1, y1, x2, y2):
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        if L == 0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    def cv_rclick(self, ev):
        """right-click: menu -> Price Alert / Time Alert / nazdik ni line ke alert delete"""
        if not self.cv_geo or self.cv_df is None:
            return
        # nazdik ni drawing line shodho
        best, bi = 1e9, None
        for k, d in enumerate(self.cv_draws):
            if d["type"] == "h":
                dist = abs(ev.y - self.cv_p2y(d["price"]))
            else:
                x1, y1 = self.cv_i2x(self.cv_t2i(d["t1"])), self.cv_p2y(d["p1"])
                x2, y2 = self.cv_i2x(self.cv_t2i(d["t2"])), self.cv_p2y(d["p2"])
                dist = self.cv_seg_dist(ev.x, ev.y, x1, y1, x2, y2)
            if dist < best:
                best, bi = dist, k
        # nazdik no alert shodho
        abest, aid = 1e9, None
        for a in self.al_list:
            if a["status"] != "active":
                continue
            if a["kind"] == "price":
                dist = abs(ev.y - self.cv_p2y(a["price"]))
            else:
                dist = abs(ev.x - self.cv_i2x(self.cv_t2i(a["ts"])))
            if dist < abest:
                abest, aid = dist, a["id"]

        inside = self.cv_inside(ev.x, ev.y)
        p = self.cv_y2p(ev.y)
        menu = tk.Menu(self.root, tearoff=0, font=FONT, bg="white", fg=TEXT,
                       activebackground=ACCENT, activeforeground="white")
        if inside:
            menu.add_command(label=f"🔔  Price Alert મૂકો: {p:.2f}",
                             command=lambda pp=round(p, 2): self.al_add_price(pp))
            try:
                ts = self.cv_i2t(self.cv_x2i(ev.x))
                if ts > time.time() + 5:
                    tdt = datetime.fromtimestamp(ts, TZ).replace(second=0, microsecond=0)
                    menu.add_command(label=f"⏰  Time Alert મૂકો: {tdt:%d %b %H:%M}",
                                     command=lambda t=tdt.timestamp(): self.al_add_time(t))
            except Exception:
                pass
        if aid is not None and abest <= 10:
            menu.add_command(label="🔕  નજીકનો Alert delete", command=lambda i=aid: self.al_delete([i]))
        if bi is not None and best <= 10:
            def _del(k=bi):
                if 0 <= k < len(self.cv_draws):
                    self.cv_draws.pop(k)
                    self.save_draws()
                    self.cv_draw()
            menu.add_command(label="🗑  નજીકની line delete", command=_del)
        if menu.index("end") is None:
            return
        try:
            menu.tk_popup(ev.x_root, ev.y_root)
        finally:
            menu.grab_release()

    # ---------- crosshair ----------
    def cv_move(self, ev):
        c = self.cv
        c.delete("hover")
        c.delete("prev")
        g = self.cv_geo
        if not g or self.cv_df is None or not self.cv_inside(ev.x, ev.y):
            return
        x, y = ev.x, ev.y
        W, H, pad_l, pad_r, pad_t, pad_b = g["W"], g["H"], g["pad_l"], g["pad_r"], g["pad_t"], g["pad_b"]
        i = self.cv_x2i(x)
        p = self.cv_y2p(y)
        c.create_line(x, pad_t, x, H - pad_b, fill="#787b86", dash=(2, 2), tags="hover")
        c.create_line(pad_l, y, W - pad_r, y, fill="#787b86", dash=(2, 2), tags="hover")
        c.create_rectangle(W - pad_r + 1, y - 8, W - 1, y + 8, fill="#131722", outline="", tags="hover")
        c.create_text(W - pad_r + 4, y, text=f"{p:.2f}", anchor="w", fill="white",
                      font=("Consolas", 8, "bold"), tags="hover")
        N = len(self.cv_df)
        k = int(round(i))
        if 0 <= k < N:
            col = GREEN if self.cv_c[k] >= self.cv_o[k] else RED
            c.create_rectangle(170, 1, W - pad_r, pad_t - 1, fill="#ffffff", outline="", tags="hover")
            c.create_text(172, 4, anchor="nw", fill=col, font=("Consolas", 9), tags="hover",
                          text=f"O{self.cv_o[k]:.2f} H{self.cv_h[k]:.2f} L{self.cv_l[k]:.2f} C{self.cv_c[k]:.2f}")
            tt = self.cv_df.index[k].strftime("%d %b %H:%M")
            c.create_rectangle(x - 48, H - pad_b + 1, x + 48, H - 1, fill="#131722", outline="", tags="hover")
            c.create_text(x, H - pad_b + 3, text=tt, anchor="n", fill="white",
                          font=("Consolas", 8, "bold"), tags="hover")
        if self.cv_tool == "hline":
            c.create_line(pad_l, y, W - pad_r, y, fill=ACCENT, width=2, dash=(4, 3), tags="prev")
        elif self.cv_tool == "trend" and self.cv_pending:
            t1, p1 = self.cv_pending
            c.create_line(self.cv_i2x(self.cv_t2i(t1)), self.cv_p2y(p1), x, y,
                          fill=ACCENT, width=2, dash=(4, 3), tags="prev")

    # ---------- main draw ----------
    def cv_draw(self):
        c = self.cv
        c.delete("all")
        self.cv_geo = None
        self.cv_last = None
        W, H = c.winfo_width(), c.winfo_height()
        if W < 100 or H < 100:
            return
        df = self.cv_df
        if df is None or len(df) == 0 or self.cv_right is None:
            c.create_text(14, 12, text="Chart load થઈ રહ્યો છે...", anchor="nw", fill=MUTED, font=FONT_B)
            return
        N = len(df)
        pad_l, pad_r, pad_t, pad_b = 6, 64, 24, 20
        n = self.cv_n
        left = self.cv_right - n
        step = (W - pad_l - pad_r) / n
        i0 = max(0, int(math.floor(left)))
        i1 = min(N, int(math.ceil(self.cv_right)))
        if i1 <= i0:
            return
        hi = float(self.cv_h[i0:i1].max())
        lo = float(self.cv_l[i0:i1].min())
        pr = (hi - lo) or 1.0
        hi, lo = hi + pr * 0.08, lo - pr * 0.08
        if self.cv_yr is not None:                    # manual price range (drag / shift+wheel)
            lo, hi = self.cv_yr
        rng = hi - lo
        ph = H - pad_t - pad_b
        self.cv_geo = {"W": W, "H": H, "pad_l": pad_l, "pad_r": pad_r, "pad_t": pad_t, "pad_b": pad_b,
                       "left": left, "step": step, "hi": hi, "lo": lo, "rng": rng, "ph": ph}

        def X(i):
            return pad_l + (i + 0.5 - left) * step

        def Y(p):
            return pad_t + (hi - p) / rng * ph

        GRID = "#eceff4"
        TXT = "#6b7788"
        # grid
        for k in range(6):
            yy = Y(lo + rng * k / 5)
            c.create_line(pad_l, yy, W - pad_r, yy, fill=GRID)
        st = max(1, int(n / 7))
        tlabels = []
        for i in range(i0 + (-i0 % st), i1, st):
            x = X(i)
            c.create_line(x, pad_t, x, H - pad_b, fill=GRID)
            tlabels.append((x, df.index[i].strftime("%d %b %H:%M")))

        # CRT boxes
        if self.cv_showbox.get():
            for b in self.boxes:
                try:
                    x1 = X(self.cv_t2i(b["bstart"].timestamp()) - 0.5)
                    x2 = X(self.cv_t2i(b["bend"].timestamp()) - 0.5)
                except Exception:
                    continue
                x1, x2 = max(pad_l, x1), min(W - pad_r, x2)
                if x2 <= x1:
                    continue
                ya = min(max(Y(b["high"]), pad_t), H - pad_b)
                yb = min(max(Y(b["low"]), pad_t), H - pad_b)
                bull = b["kind"] == "bull"
                col = GREEN if bull else RED
                c.create_rectangle(x1, ya, x2, yb, fill="#e3f5f1" if bull else "#fde8ea", outline=col)
                ym = Y(b["mid"])
                if pad_t <= ym <= H - pad_b:
                    c.create_line(x1, ym, x2, ym, fill=col, dash=(3, 3))

        # candles
        bw = max(1.0, step * 0.7)
        for i in range(i0, i1):
            x = X(i)
            o, h, l, cl = self.cv_o[i], self.cv_h[i], self.cv_l[i], self.cv_c[i]
            col = GREEN if cl >= o else RED
            c.create_line(x, Y(h), x, Y(l), fill=col)
            y1, y2 = Y(o), Y(cl)
            if abs(y1 - y2) < 1:
                y2 = y1 + 1
            c.create_rectangle(x - bw / 2, min(y1, y2), x + bw / 2, max(y1, y2), fill=col, outline=col)

        # user drawings
        DR = ACCENT
        hl = []
        for d in self.cv_draws:
            if d["type"] == "h":
                yy = Y(d["price"])
                c.create_line(pad_l, yy, W - pad_r, yy, fill=DR, width=2)
                hl.append((yy, d["price"]))
            else:
                x1, y1 = X(self.cv_t2i(d["t1"])), Y(d["p1"])
                x2, y2 = X(self.cv_t2i(d["t2"])), Y(d["p2"])
                c.create_line(x1, y1, x2, y2, fill=DR, width=2)
                for xx, yy in ((x1, y1), (x2, y2)):
                    c.create_oval(xx - 3.5, yy - 3.5, xx + 3.5, yy + 3.5, fill="white", outline=DR, width=2)

        # NAVU: active alerts (orange dashed line)
        al_lbls = []
        for a in self.al_list:
            if a["status"] != "active":
                continue
            if a["kind"] == "price":
                yy = Y(a["price"])
                c.create_line(pad_l, yy, W - pad_r, yy, fill=ALERT_COL, width=2, dash=(6, 3))
                al_lbls.append((yy, a["price"]))
            else:
                try:
                    xx = X(self.cv_t2i(a["ts"]))
                except Exception:
                    continue
                if pad_l <= xx <= W - pad_r:
                    c.create_line(xx, pad_t, xx, H - pad_b, fill=ALERT_COL, width=2, dash=(6, 3))
                    c.create_text(xx + 3, pad_t + 2, anchor="nw", fill=ALERT_COL, font=("Consolas", 8, "bold"),
                                  text=f"⏰ {datetime.fromtimestamp(a['ts'], TZ):%H:%M}")

        # axis cover (drawing bahar na jay)
        c.create_rectangle(W - pad_r, 0, W + 2, H, fill="#ffffff", outline="")
        c.create_rectangle(0, H - pad_b, W, H, fill="#ffffff", outline="")
        c.create_rectangle(0, 0, W, pad_t, fill="#ffffff", outline="")
        c.create_line(W - pad_r, pad_t, W - pad_r, H - pad_b, fill=BORDER)
        c.create_line(pad_l, H - pad_b, W - pad_r, H - pad_b, fill=BORDER)
        for k in range(6):
            pv = lo + rng * k / 5
            c.create_text(W - pad_r + 5, Y(pv), text=f"{pv:.2f}", anchor="w", fill=TXT, font=("Consolas", 8))
        for x, txt in tlabels:
            if pad_l + 20 < x < W - pad_r - 20:
                c.create_text(x, H - pad_b + 3, text=txt, anchor="n", fill=TXT, font=("Consolas", 8))
        for yy, pv in hl:
            if pad_t <= yy <= H - pad_b:
                c.create_rectangle(W - pad_r + 1, yy - 8, W - 1, yy + 8, fill=DR, outline="")
                c.create_text(W - pad_r + 4, yy, text=f"{pv:.2f}", anchor="w", fill="white",
                              font=("Consolas", 8, "bold"))
        for yy, pv in al_lbls:
            if pad_t <= yy <= H - pad_b:
                c.create_rectangle(W - pad_r + 1, yy - 8, W - 1, yy + 8, fill=ALERT_COL, outline="")
                c.create_text(W - pad_r + 4, yy, text=f"{pv:.2f}", anchor="w", fill="white",
                              font=("Consolas", 8, "bold"))
        last = float(self.cv_c[-1])
        lcol = GREEN if last >= float(self.cv_o[-1]) else RED
        ly = Y(last)
        self.cv_last = (ly, lcol)
        if pad_t <= ly <= H - pad_b:
            c.create_line(pad_l, ly, W - pad_r, ly, fill=lcol, dash=(3, 3))
            c.create_rectangle(W - pad_r + 1, ly - 8, W - 1, ly + 8, fill=lcol, outline="")
            c.create_text(W - pad_r + 4, ly, text=f"{last:.2f}", anchor="w", fill="white",
                          font=("Consolas", 8, "bold"))
        c.create_text(8, 4, text=f"{self.s_symbol.get()} · {self.cv_tf}", anchor="nw", fill=TEXT,
                      font=("Consolas", 10, "bold"))
        c.create_text(172, 4, anchor="nw", fill=lcol, font=("Consolas", 9),
                      text=f"O{self.cv_o[-1]:.2f} H{self.cv_h[-1]:.2f} L{self.cv_l[-1]:.2f} C{last:.2f}")
        self.cv_update_clock(datetime.now(TZ))

    # ---------- chart par live TIME ----------
    def cv_update_clock(self, now):
        """Chart page: niche jamni bajuye IST time + last price niche candle close countdown (TradingView jevu)"""
        c = self.cv
        c.delete("clock")
        g = getattr(self, "cv_geo", None)
        if not g:
            return
        W, H, pad_r, pad_b, pad_t = g["W"], g["H"], g["pad_r"], g["pad_b"], g["pad_t"]
        c.create_text(W - pad_r / 2, H - pad_b / 2, text=f"{now:%H:%M:%S}", fill=ACCENT,
                      font=("Consolas", 9, "bold"), tags="clock")
        last = getattr(self, "cv_last", None)
        if last:
            ly, lcol = last
            sec = self.CV_TF[self.cv_tf][2]
            left = (int(now.timestamp() // sec) + 1) * sec - now.timestamp()
            if pad_t <= ly <= H - pad_b - 24:
                c.create_rectangle(W - pad_r + 1, ly + 9, W - 1, ly + 23, fill=lcol, outline="", tags="clock")
                c.create_text(W - pad_r + 4, ly + 16, text=self.mmss(left), anchor="w", fill="white",
                              font=("Consolas", 8, "bold"), tags="clock")

    def dash_update_clock(self, now):
        """Dashboard chart ma upar jamni bajuye IST time"""
        c = self.chart
        c.delete("clock")
        W = c.winfo_width()
        if W > 100:
            c.create_text(W - 6, 2, anchor="ne", text=f"{now:%H:%M:%S} IST", fill=ACCENT,
                          font=("Consolas", 9, "bold"), tags="clock")

    # ---------- LIVE PRICE ----------
    def start_price_fetch(self):
        self.price_busy = True
        symbol = self.s_symbol.get().strip() or "XAU/USD"
        threading.Thread(target=self.price_worker, args=(symbol,), daemon=True).start()

    def price_worker(self, symbol):
        try:
            df = td_download(symbol, period="1d", interval="1m", progress=False, auto_adjust=False)
            if df is None or df.empty:
                raise RuntimeError("Live price: ડેટા ખાલી મળ્યો")
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            p = float(df["Close"].dropna().iloc[-1])
            self.q.put({"price": True, "ok": True, "p": p})
        except Exception as e:
            self.q.put({"price": True, "ok": False, "error": str(e)})

    def handle_price(self, res):
        self.price_busy = False
        self.price_next = datetime.now(TZ) + timedelta(seconds=10)
        if not res["ok"]:
            err = res.get("error", "અજાણી ભૂલ")
            if err != getattr(self, "price_last_err", None):     # same ભૂલ વારંવાર log ma na aave
                self.price_last_err = err
                self.log(f"❌ Live Price ભૂલ: {err}")
            return
        if getattr(self, "price_last_err", None):
            self.price_last_err = None
            self.log("✅ Live Price ફરી ચાલુ થયો")
        p = res["p"]
        col = TEXT
        if self.prev_price is not None:
            col = GREEN if p >= self.prev_price else RED
        self.prev_price = p
        self.v_price.set(f"{p:.2f}")
        self.price_lbl.configure(fg=col)
        self.al_check_price(p)

    # ---------- SCAN TIMING (settings) ----------
    @staticmethod
    def fmt_left(left):
        t = max(0, int(left))
        return f"{t // 60}:{t % 60:02d} મિનિટ" if t >= 60 else f"{t} સેકન્ડ"

    def on_timing_change(self):
        """Settings ma seconds / Schedule badlo tyare next scan time tarat navo gothavo"""
        if self.running and not self.busy:
            self.next_scan = self.next_close_time()
            self.log("Scan timing / Schedule બદલ્યું: આગળનો સ્કેન સમય નવો ગોઠવ્યો")

    # ---------- CANDLE CLOSE TIME ----------
    CLOSE_DELAY = 5   # candle close thaya pachi data aapva mate 5 sec ni rah

    def base_next_time(self):
        """Settings ni 'દર કેટલા સેકન્ડે સ્કેન' pramane next scan"""
        try:
            sec = max(15, int(self.s_interval.get()))
        except Exception:
            sec = 60
        return datetime.now(TZ) + timedelta(seconds=sec)

    # ---------- alag SCAN SCHEDULE ----------
    SCH_MODES = ["1H close ની આજુબાજુ (પહેલા + પછી)", "ફક્ત Start–End વચ્ચે (આખો સમય)"]

    def sched_cfg(self):
        """Special schedule. Band hoy ke bhul hoy to None"""
        try:
            if not self.s_sch_on.get():
                return None
            return {"zone": self.s_sch_mode.get().startswith("1H"),
                    "before": max(0, int(self.s_sch_before.get())),
                    "after": max(0, int(self.s_sch_after.get())),
                    "sh": int(self.s_sch_sh.get()), "sm": int(self.s_sch_sm.get()),
                    "eh": int(self.s_sch_eh.get()), "em": int(self.s_sch_em.get())}
        except Exception:
            return None

    @staticmethod
    def sched_allowed(dt, cfg) -> bool:
        """aa samaye request moklay ke nahi: Start-End vache + (zone mode ma) 1H close na pehla/pachi"""
        cur = dt.hour * 60 + dt.minute
        s = cfg["sh"] * 60 + cfg["sm"]
        e = cfg["eh"] * 60 + cfg["em"]
        if s != e:                                   # Start = End hoy to aakho divas
            ok = (s <= cur <= e) if s < e else (cur >= s or cur <= e)
            if not ok:
                return False
        if cfg["zone"]:
            ts = dt.timestamp()
            off = ALIGN_MIN * 60                      # 1H candle close (ALIGN_MIN pramane)
            k = math.floor((ts - off) / 3600)
            for kk in (k, k + 1):
                c = kk * 3600 + off
                if c - cfg["before"] * 60 <= ts <= c + cfg["after"] * 60:
                    return True
            return False
        return True

    def sched_paused_until(self, now=None):
        """schedule ni bahar hoy to next scan kyare (nahitar None)"""
        cfg = self.sched_cfg()
        if not cfg:
            return None
        now = now or datetime.now(TZ)
        try:
            if not self.sched_allowed(now, cfg) and self.next_scan and self.next_scan > now:
                return self.next_scan
        except Exception:
            pass
        return None

    def next_close_time(self):
        """Scan Timing + alag Schedule banne gani ne next scan time"""
        base = self.base_next_time()
        cfg = self.sched_cfg()
        if not cfg:
            return base
        try:
            if self.sched_allowed(base, cfg):
                return base
            t = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
            for _ in range(4320):                    # 72 kalak sudhi shodho
                if self.sched_allowed(t, cfg):
                    return t
                t += timedelta(minutes=1)
        except Exception:
            pass
        return base

    # ================= CHART ALERTS (right-click thi) =================
    def load_alerts(self):
        try:
            with open(AL_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self.al_list = [a for a in d if isinstance(a, dict) and "id" in a and "kind" in a]
            self.al_next_id = max([a["id"] for a in self.al_list] + [0]) + 1
        except Exception:
            self.al_list = []
            self.al_next_id = 1

    def save_alerts(self):
        try:
            with open(AL_FILE, "w", encoding="utf-8") as f:
                json.dump(self.al_list, f, ensure_ascii=False)
        except Exception:
            pass

    AL_COLS = ("id", "set", "kind", "target", "status", "hit")
    AL_W_BOTTOM = {"id": 40, "set": 130, "kind": 90, "target": 140, "status": 110, "hit": 220}
    AL_W_SIDE = {"id": 30, "kind": 70, "target": 105, "status": 75, "hit": 150}

    def build_alert_panel(self, inn, mk):
        """Alert log panel: normal ma chart ni NICHE, full screen ma (Log button thi) SIDE ma"""
        pan = tk.Frame(inn, bg=CARD)
        pan.pack(side="bottom", fill="x", pady=(8, 0))
        self.al_panel = pan
        hd = tk.Frame(pan, bg=CARD)
        hd.pack(fill="x", pady=(0, 4))
        self.al_hd = hd
        tk.Label(hd, text="🔔 ALERT LOG", font=("Nirmala UI", 9, "bold"), bg=CARD, fg=MUTED).pack(side="left")
        tk.Label(hd, textvariable=self.v_alstat, font=("Nirmala UI", 9, "bold"), bg=CARD, fg=ACCENT).pack(
            side="left", padx=10)
        bf = tk.Frame(pan, bg=CARD)
        self.al_bf = bf
        mk(bf, "🗑 Delete", self.al_delete_selected, padx=8, pady=2).pack(side="left", padx=(0, 4))
        mk(bf, "🧹 Hit saaf", self.al_clear_hit, padx=8, pady=2).pack(side="left")
        bf.pack(in_=hd, side="right")

        wrap = tk.Frame(pan, bg=CARD)
        wrap.pack(fill="x")
        self.al_wrap = wrap
        heads = ("#", "મૂક્યો", "પ્રકાર", "Target", "સ્થિતિ", "Hit સમય / ભાવ")
        self.al_tree = ttk.Treeview(wrap, columns=self.AL_COLS, show="headings", height=4)
        for c_, h_ in zip(self.AL_COLS, heads):
            self.al_tree.heading(c_, text=h_)
            self.al_tree.column(c_, width=self.AL_W_BOTTOM[c_], anchor="center")
        self.al_tree.tag_configure("active", foreground=ACCENT)
        self.al_tree.tag_configure("hit", foreground=MUTED)
        self.al_sb = ttk.Scrollbar(wrap, orient="vertical", command=self.al_tree.yview)
        self.al_tree.configure(yscrollcommand=self.al_sb.set)
        self.al_tree.pack(side="left", fill="x", expand=True)
        self.al_sb.pack(side="right", fill="y")

    def al_layout(self, side):
        """side=True: chart ni jamni bajuye (full screen) · side=False: chart ni niche (normal)"""
        pan, wrap, tree, sb, bf, hd = (self.al_panel, self.al_wrap, self.al_tree, self.al_sb,
                                       self.al_bf, self.al_hd)
        for w in (pan, wrap, tree, sb, bf):
            w.pack_forget()
        if side:
            tree.configure(height=20, displaycolumns=("id", "kind", "target", "status", "hit"))
            for k, v in self.AL_W_SIDE.items():
                tree.column(k, width=v)
            pan.pack(side="right", fill="y", padx=(8, 0), before=self.cv_body)
            bf.pack(in_=pan, side="top", anchor="w", pady=(0, 4))
            wrap.pack(fill="both", expand=True)
            sb.pack(side="right", fill="y")
            tree.pack(side="left", fill="both", expand=True)
        else:
            tree.configure(height=4, displaycolumns="#all")
            for k, v in self.AL_W_BOTTOM.items():
                tree.column(k, width=v)
            pan.pack(side="bottom", fill="x", pady=(8, 0), before=self.cv_body)
            bf.pack(in_=hd, side="right")
            wrap.pack(fill="x")
            sb.pack(side="right", fill="y")
            tree.pack(side="left", fill="x", expand=True)

    # ---------- FULL SCREEN ----------
    def cv_log_style(self):
        self.cv_logbtn.configure(bg=ACCENT if self.cv_logshow else BTN_OFF,
                                 fg="white" if self.cv_logshow else BTN_TXT)

    def cv_toggle_full(self, force=None):
        """Chart full screen ON/OFF (button / F11 / Esc)"""
        if force is None and self.cur_page != "chart":
            return
        on = (not self.cv_full) if force is None else bool(force)
        if on == self.cv_full:
            return
        self.cv_full = on
        r = self.root
        if on:
            self.cv_log_norm = self.cv_logshow       # normal ni pasand yaad rakho
            self.cv_logshow = False                  # full screen ma log chhupavo (Log button thi side ma aave)
            r.attributes("-fullscreen", True)
            self.bar_frame.grid_remove()
            self.foot_frame.grid_remove()
            self.content_frame.grid_configure(padx=0, pady=0)
            self.cv_fsbtn.configure(text="🗗 Exit Full Screen")
            self.al_panel.pack_forget()
        else:
            r.attributes("-fullscreen", False)
            self.bar_frame.grid()
            self.foot_frame.grid()
            self.content_frame.grid_configure(padx=14, pady=12)
            self.cv_fsbtn.configure(text="⛶ Full Screen (F11)")
            self.cv_logshow = self.cv_log_norm
            if self.cv_logshow:
                self.al_layout(False)                # normal ma log chart ni niche
            else:
                self.al_panel.pack_forget()
        self.cv_log_style()
        r.after(80, self.cv_draw)

    def cv_toggle_log(self):
        """Log button: alert log batavo / chhupavo. Chhupavo to chart pura page ma dekhay.
        (normal ma chart ni niche, full screen ma jamni bajuye side panel)"""
        self.cv_logshow = not self.cv_logshow
        if self.cv_logshow:
            self.al_layout(self.cv_full)
        else:
            self.al_panel.pack_forget()
        if not self.cv_full:
            self.cv_log_norm = self.cv_logshow
        self.cv_log_style()
        self.root.after(80, self.cv_draw)

    def al_refresh(self):
        tree = getattr(self, "al_tree", None)
        if tree is None:
            return
        tree.delete(*tree.get_children())
        for a in reversed(self.al_list):
            tgt = f"{a['price']:.2f}" if a["kind"] == "price" else \
                f"{datetime.fromtimestamp(a['ts'], TZ):%d %b %H:%M}"
            if a["kind"] == "price":
                tgt += " ↑" if a.get("dir", 1) == 1 else " ↓"
            tree.insert("", "end", iid=str(a["id"]), tags=(a["status"],), values=(
                a["id"], a.get("created", ""), "🔔 Price" if a["kind"] == "price" else "⏰ Time", tgt,
                "⏳ ચાલુ" if a["status"] == "active" else "✅ Hit", a.get("hit", "")))
        act = sum(1 for a in self.al_list if a["status"] == "active")
        self.v_alstat.set(f"ચાલુ alerts: {act}")

    def al_after_change(self):
        self.save_alerts()
        self.al_refresh()
        if self.cv_df is not None:
            self.cv_draw()

    def al_add_price(self, price):
        cur = self.prev_price
        if cur is None and self.cv_df is not None and len(self.cv_df):
            cur = float(self.cv_c[-1])
        d = 1 if (cur is None or price >= cur) else -1
        a = {"id": self.al_next_id, "kind": "price", "price": float(price), "dir": d,
             "created": f"{datetime.now(TZ):%d %b %H:%M:%S}", "status": "active", "hit": ""}
        self.al_next_id += 1
        self.al_list.append(a)
        self.log(f"🔔 Price Alert set: {price:.2f} ({'ઉપર' if d == 1 else 'નીચે'} જાય ત્યારે)")
        self.al_after_change()

    def al_add_time(self, ts):
        a = {"id": self.al_next_id, "kind": "time", "ts": float(ts),
             "created": f"{datetime.now(TZ):%d %b %H:%M:%S}", "status": "active", "hit": ""}
        self.al_next_id += 1
        self.al_list.append(a)
        self.log(f"⏰ Time Alert set: {datetime.fromtimestamp(ts, TZ):%d %b %H:%M}")
        self.al_after_change()

    def al_delete(self, ids):
        ids = set(int(i) for i in ids)
        self.al_list = [a for a in self.al_list if a["id"] not in ids]
        self.al_after_change()

    def al_delete_selected(self):
        sel = self.al_tree.selection()
        if sel:
            self.al_delete(sel)

    def al_clear_hit(self):
        self.al_list = [a for a in self.al_list if a["status"] == "active"]
        self.al_after_change()

    def al_check_time(self, now):
        ts = now.timestamp()
        for a in list(self.al_list):
            if a["kind"] == "time" and a["status"] == "active" and ts >= a["ts"]:
                self.al_fire(a, f"Time {datetime.fromtimestamp(a['ts'], TZ):%d %b %H:%M} થઈ ગયો",
                             f"{now:%d %b %H:%M:%S}")

    def al_check_price(self, p):
        for a in list(self.al_list):
            if a["kind"] != "price" or a["status"] != "active":
                continue
            if (a.get("dir", 1) == 1 and p >= a["price"]) or (a.get("dir", 1) == -1 and p <= a["price"]):
                self.al_fire(a, f"Price {a['price']:.2f} આવી ગયો (હમણાં: {p:.2f})",
                             f"{datetime.now(TZ):%d %b %H:%M:%S} @ {p:.2f}")

    def al_fire(self, a, msg, hit_txt=""):
        a["status"] = "hit"
        a["hit"] = hit_txt
        self.al_after_change()
        if not self.cv_logshow:
            self.cv_logbtn.configure(bg=ALERT_COL, fg="white")   # log chhupayelo chhe: button orange
        self.v_alstat.set("🔔 " + msg)
        self.log("🔔 ALERT: " + msg)
        # Telegram par pan message
        try:
            self.tg_send_alert(f"🔔 <b>ALERT</b> | {self.s_symbol.get()}\n{htmlmod.escape(msg)}\n"
                         f"🕒 {datetime.now(TZ):%d-%b %H:%M:%S} IST")
        except Exception as e:
            self.log(f"Alert Telegram ભૂલ: {e}")
        try:
            self.root.bell()
            try:
                import winsound
                winsound.Beep(1500, 500)
            except Exception:
                pass
            win = tk.Toplevel(self.root)
            win.title("⏰ ALERT")
            win.configure(bg=CARD)
            win.attributes("-topmost", True)
            tk.Label(win, text="⏰ ALERT", font=FONT_BIG, fg=ACCENT, bg=CARD).pack(padx=30, pady=(15, 5))
            tk.Label(win, text=msg, font=FONT_B, bg=CARD, fg=TEXT).pack(padx=30, pady=5)
            ttk.Button(win, text="OK", command=win.destroy).pack(pady=12)
        except Exception as e:
            self.log(f"Alert popup ભૂલ: {e}")

    # ---------- HEADER: sessions + candle close ----------
    @staticmethod
    def mmss(sec):
        t = max(0, int(sec))
        return f"{t // 60}:{t % 60:02d}"

    def update_header_extra(self, now):
        for key, name, tzname, oh, ch in SESSIONS:
            lb = self.sess_lbls.get(key)
            if lb is None:
                continue
            try:
                loc = now.astimezone(ZoneInfo(tzname))
                o = loc.replace(hour=oh, minute=0, second=0, microsecond=0)
                cl = loc.replace(hour=ch, minute=0, second=0, microsecond=0)
                is_open = loc.weekday() < 5 and o <= loc < cl
                txt = (f"● {name}  " if is_open else f"○ {name}  ") + \
                      f"{o.astimezone(TZ):%H:%M}–{cl.astimezone(TZ):%H:%M}"
            except Exception:
                continue
            state = (txt, is_open)
            if self.sess_cache.get(key) != state:
                self.sess_cache[key] = state
                lb.configure(text=txt, bg="#1b7f6b" if is_open else BTN_OFF,
                             fg="white" if is_open else MUTED)
        ts = now.timestamp()

        def nxt(sec):
            return datetime.fromtimestamp((int(ts // sec) + 1) * sec, TZ)
        a, b = nxt(3600), nxt(900)
        self.v_close.set(f"1H candle બંધ: {a:%H:%M} ({self.mmss((a - now).total_seconds())})"
                         f"   ·   15M: {b:%H:%M} ({self.mmss((b - now).total_seconds())})")
        self.al_check_time(now)

    # ---------- helpers ----------
    def log(self, text: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{datetime.now(TZ):%H:%M:%S}] {text}\n")
        lines = int(self.log_box.index("end-1c").split(".")[0])
        if lines > 500:
            self.log_box.delete("1.0", "100.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def get_cfg(self) -> dict:
        """main thread ma j settings vanchi lo (thread safe)"""
        return {
            "symbol": self.s_symbol.get().strip() or "XAU/USD",
            "show_bull": self.s_bull.get(), "show_bear": self.s_bear.get(),
            "strict": self.s_strict.get(), "ignore_outside": self.s_ignore.get(),
            "allow_outside_close": self.s_allow.get(),
            "use_window": self.s_usewin.get(),
            "start_h": self.s_sh.get(), "start_m": self.s_sm.get(),
            "end_h": self.s_eh.get(), "end_m": self.s_em.get(),
            "box_source": self.s_source.get(), "extend": self.s_extend.get(),
            "tf": self.s_tfbox.get(),
        }

    # ---------- control ----------
    def toggle(self):
        if self.running:
            self.running = False
            self.btn.configure(text="▶ શરૂ કરો")
            self.v_status.set("બંધ છે")
            self.v_next.set("-")
            self.log("બંધ કર્યું")
        else:
            self.running = True
            self.btn.configure(text="■ બંધ કરો")
            self.v_status.set("ચાલુ છે")
            self.log("શરૂ કર્યું")
            self.next_scan = datetime.now(TZ)

    def scan_now(self):
        if not self.running:
            self.toggle()
        self.next_scan = datetime.now(TZ)

    def tick(self):
        """દર 1 સેકન્ડે: clock + price, countdown બતાવો અને સમય થાય તો સ્કેન શરૂ કરો"""
        now = datetime.now(TZ)
        self.v_clock.set(f"{now:%H:%M:%S}")
        self.update_header_extra(now)
        if self.cur_page == "chart":
            self.cv_update_clock(now)
        elif self.cur_page == "dash":
            self.dash_update_clock(now)
        if not self.price_busy and (self.price_next is None or now >= self.price_next):
            self.start_price_fetch()

        if self.running and self.next_scan:
            left = (self.next_scan - datetime.now(TZ)).total_seconds()
            if left <= 0 and not self.busy:
                self.start_scan()
            else:
                pu = None if self.busy else self.sched_paused_until(now)
                if self.busy:
                    txt = "સ્કેન ચાલુ..."
                elif pu:
                    txt = f"⏸ {pu:%H:%M} સુધી"
                else:
                    txt = self.fmt_left(left)
                self.v_next.set(txt)
        if self.running and self.chart_tf in self.TF_CFG and not self.chart_busy:
            if self.chart_next is None or datetime.now(TZ) >= self.chart_next:
                self.start_chart_fetch()
        if self.cur_page == "chart" and not self.cv_busy:
            if self.cv_next is None or datetime.now(TZ) >= self.cv_next:
                self.cv_fetch()
        self.root.after(1000, self.tick)

    def start_scan(self):
        self.busy = True
        self.scan_count += 1
        n = self.scan_count
        cfg = self.get_cfg()
        self.v_scans.set(str(n))
        self.v_status.set("ડેટા માંગી રહ્યું છે...")
        self.log(f"Request #{n}: {cfg['symbol']} {cfg['tf']} ડેટા માંગ્યો (આજની કુલ OANDA request: {td_usage()})")
        threading.Thread(target=self.worker, args=(cfg, n), daemon=True).start()

    def worker(self, cfg, n):
        try:
            df = fetch_closed_candles(cfg["symbol"], cfg["tf"])
            if df.empty:
                self.q.put({"ok": False, "error": "ડેટા ખાલી મળ્યો", "n": n})
                return
            boxes = find_boxes(df, cfg)
            self.q.put({"ok": True, "n": n, "count": len(df), "last": df.index[-1], "boxes": boxes, "df": df.tail(48), "tf": cfg["tf"]})
        except Exception as e:
            self.q.put({"ok": False, "error": str(e), "n": n})

    # ---------- result handling ----------
    def poll_queue(self):
        try:
            while True:
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(300, self.poll_queue)

    def handle(self, res):
        if res.get("price"):
            self.handle_price(res)
            return
        if res.get("cv"):
            self.cv_handle(res)
            return
        if "tglog" in res:
            if res.get("enable_tg") and not self.s_tg.get():
                self.s_tg.set(True)
                self.log("✅ Telegram automatic ચાલુ (ON) કર્યું: હવે નવો CRT box આપોઆપ જશે")
            self.log(res["tglog"])
            self.v_tgstat.set(f"{datetime.now(TZ):%H:%M}  {res['tglog']}"[:80])
            return
        if res.get("chart"):
            self.handle_chart(res)
            return
        self.busy = False
        self.next_scan = self.next_close_time()
        self.v_last.set(f"{datetime.now(TZ):%H:%M:%S}")
        self.v_status.set("ચાલુ છે" if self.running else "બંધ છે")

        if not res["ok"]:
            self.next_scan = datetime.now(TZ) + timedelta(seconds=30)   # bhul aave to 30 sec ma fari try
            self.log(f"Request #{res['n']} ભૂલ: {res['error']}")
            return

        if res.get("tf") != self.s_tfbox.get():     # vachche timeframe badlayo hoy
            self.log(f"Request #{res['n']}: junu timeframe ({res.get('tf')}) no result chhodyo")
            self.next_scan = datetime.now(TZ)
            return

        self.v_candles.set(str(res["count"]))
        self.v_lastcandle.set(f"{res['last']:%d-%b %H:%M} IST")
        self.last_scan_df = res.get("df")
        if self.chart_tf == "1H":
            self.draw_chart(self.last_scan_df, "1H")
        self.log(f"Request #{res['n']} સફળ: {res['count']} કેન્ડલ મળી, છેલ્લી બંધ કેન્ડલ {res['last']:%d-%b %H:%M}")

        new_live = []
        for b in res["boxes"]:
            if b["key"] in self.seen:
                continue
            self.seen.add(b["key"])
            self.boxes.append(b)
            if not self.first_scan:
                new_live.append(b)

        if self.first_scan:
            today = datetime.now(TZ).date()
            n_today = sum(1 for b in self.boxes if b["time"].date() == today)
            self.log(f"પહેલો સ્કેન: છેલ્લા 7 દિવસના {len(self.boxes)} box મળ્યા, આજના {n_today}")
            self.first_scan = False
            if self.s_tg.get() and self.s_tghist.get() and not self.hist_skip:
                self.tg_send_history()
            self.hist_skip = False

        self.refresh_table()
        if new_live:
            # 1) pehla Telegram par automatic (badha navi box ek j batch ma, speed-limit mate)
            if self.s_tg.get() and self.s_tglive.get():
                self.log(f"✈ {len(new_live)} navo box Telegram par automatic moklu chhu")
                self.tg_send([self.tg_box_text(b) for b in new_live])
            elif not self.s_tg.get():
                self.log("ℹ Telegram પર નથી મોકલ્યું: 'Telegram પર મોકલો' નો tick બંધ છે")
            else:
                self.log("ℹ Telegram પર નથી મોકલ્યું: 'નવા Live box (trade) મોકલો' નો tick બંધ છે")
            # 2) pachhi app ma notification (popup + avaj)
            for b in new_live:
                self.log(f"🔔 નવો box [{self.s_tfbox.get()}]: {b['kind'].upper()} High {b['high']:.2f} Low {b['low']:.2f}")
                if self.s_popup.get():
                    self.popup(b)

    def refresh_table(self):
        self.boxes.sort(key=lambda b: b["time"])
        per_day = {}
        rows = []
        for b in self.boxes:
            d = b["time"].date()
            per_day[d] = per_day.get(d, 0) + 1
            rows.append((per_day[d], b))

        self.tree.delete(*self.tree.get_children())
        for idx, (no, b) in enumerate(reversed(rows)):
            self.tree.insert("", "end", tags=(b["kind"], "odd" if idx % 2 else "even"), values=(
                f"{b['time']:%d-%b} #{no}",
                f"{b['time']:%d-%b %H:%M}",
                "🟢 Bull" if b["kind"] == "bull" else "🔴 Bear",
                f"{b['high']:.2f}", f"{b['low']:.2f}", f"{b['mid']:.2f}",
                f"{b['bstart']:%H:%M} → {b['bend']:%H:%M}",
            ))

        # chhello box (Latest Signal card)
        if rows:
            no, lb = rows[-1]
            is_bull = lb["kind"] == "bull"
            self.v_lb_type.set("🟢 CRT Bull" if is_bull else "🔴 CRT Bear")
            self.lb_type_lbl.configure(fg=GREEN if is_bull else RED)
            self.lb_vars["time"].set(f"{lb['time']:%d-%b %H:%M}")
            self.lb_vars["high"].set(f"{lb['high']:.2f}")
            self.lb_vars["low"].set(f"{lb['low']:.2f}")
            self.lb_vars["mid"].set(f"{lb['mid']:.2f}")
            self.lb_vars["box"].set(f"{lb['bstart']:%H:%M} → {lb['bend']:%H:%M}")
            self.lb_vars["no"].set(f"#{no}")

        today = datetime.now(TZ).date()
        bull = sum(1 for b in self.boxes if b["time"].date() == today and b["kind"] == "bull")
        bear = sum(1 for b in self.boxes if b["time"].date() == today and b["kind"] == "bear")
        self.v_bull.set(str(bull))
        self.v_bear.set(str(bear))
        self.v_total.set(str(bull + bear))

    def popup(self, b):
        try:
            self.root.bell()
            try:
                import winsound
                winsound.Beep(1200, 400)
            except Exception:
                pass
            win = tk.Toplevel(self.root)
            win.title("નવો CRT Box બન્યો!")
            win.configure(bg=CARD)
            win.attributes("-topmost", True)
            col = "green" if b["kind"] == "bull" else "red"
            name = "CRT Bull 🟢" if b["kind"] == "bull" else "CRT Bear 🔴"
            today = datetime.now(TZ).date()
            total = sum(1 for x in self.boxes if x["time"].date() == today)
            tk.Label(win, text=name, font=FONT_BIG, fg=col, bg=CARD).pack(padx=30, pady=(15, 5))
            info = (
                f"CRT કેન્ડલ: {b['time']:%d-%b %H:%M} IST\n\n"
                f"Box High: {b['high']:.2f}\n"
                f"Box Low: {b['low']:.2f}\n"
                f"Mid (50%): {b['mid']:.2f}\n"
                f"Box સમય: {b['bstart']:%H:%M} → {b['bend']:%H:%M}\n\n"
                f"આજનો box નંબર: {total}"
            )
            tk.Label(win, text=info, font=FONT, justify="left", bg=CARD, fg=TEXT).pack(padx=30, pady=5)
            ok = self.s_tg.get() and self.s_tglive.get()
            tk.Label(win, text=("✈ Telegram પર આપોઆપ મોકલાયું" if ok else
                                "⚠ Telegram પર નથી મોકલ્યું: Telegram બટન OFF છે / Live tick બંધ છે"),
                     font=FONT_B, bg=CARD, fg=GREEN if ok else RED, wraplength=320).pack(padx=30, pady=(0, 5))
            ttk.Button(win, text="OK", command=win.destroy).pack(pady=12)
        except Exception as e:
            self.log(f"Popup ભૂલ: {e}")


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
