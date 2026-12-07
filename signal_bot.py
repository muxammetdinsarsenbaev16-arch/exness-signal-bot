import hashlib, hmac, io, json, logging, os, random, re, sys, threading, time, urllib.error, urllib.parse, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from strategies import ALL_KEYS, DESC, DEFAULTS  # noqa: E402
from engine import find_all, outcomes  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

TOKEN = "".join(os.getenv("TELEGRAM_BOT_TOKEN", "").split())
ADMIN_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
# Bozor ma'lumoti: Exness MT5 (VPS dagi Wine + mt5linux rpyc serveri)
MT5_HOST = os.getenv("MT5_HOST", "127.0.0.1").strip() or "127.0.0.1"
try:
    MT5_PORT = int(os.getenv("MT5_PORT", "18812").strip() or "18812")
except ValueError:
    MT5_PORT = 18812

# ---- Auto-Trade (VPS ga signal yuborish) ----
# Railway env: VPS_SIGNAL_URL=http://209.74.85.179:8088/signal   SIGNAL_SECRET=<uzun tasodifiy matn>
VPS_SIGNAL_URL = os.getenv("VPS_SIGNAL_URL", "").strip()
SIGNAL_SECRET = os.getenv("SIGNAL_SECRET", "").strip()
BROKER_SUFFIX = os.getenv("BROKER_SUFFIX", "m").strip()  # Exness: XAUUSD -> XAUUSDm
PIP_SIZE = {"XAUUSD": 0.10, "BTCUSD": 1.0}  # boshqalar: 0.0001. executor.py dagi PIP_SIZE bilan BIR XIL bo'lsin!
DEFAULT_PIP = 0.0001
LOT_MIN, LOT_MAX = 0.01, 100.0  # risk misoli uchun lot chegarasi
RISK_MIN, RISK_MAX = 0.5, 100000.0
DEFAULT_RISK = 5.0
RISK_CHOICES = [1, 2, 5, 10, 20, 50, 100, 200]
# Risk misoli uchun taxminiy kontrakt hajmi (1 lot = ?) va tasodifiy SL oralig'i (pip)
CONTRACT = {"XAUUSD": 100.0, "EURUSD": 100000.0, "GBPUSD": 100000.0, "BTCUSD": 1.0}
EXAMPLE_SL_PIPS = {"XAUUSD": (20, 80), "EURUSD": (8, 30), "GBPUSD": (8, 30), "BTCUSD": (50, 200)}

# Railway: CFG_FILE=/data/bot_config.json (yoki DATA_DIR=/data) bering
_DATA_DIR = os.getenv("DATA_DIR", "").strip()
CFG_FILE = os.getenv("CFG_FILE", "").strip() or (os.path.join(_DATA_DIR, "bot_config.json") if _DATA_DIR else "bot_config.json")
MAIN_PATH = os.path.abspath(__file__)
STRAT_DIR = os.path.join(BASE_DIR, "strategies")
BAK_FILE = MAIN_PATH + ".bak"
PAIRS = ["XAUUSD", "EURUSD", "GBPUSD", "BTCUSD"]
CRYPTO_PAIRS = {"BTCUSD"}  # 24/7 ishlaydi: hafta oxiri ham kuzatiladi
CFG_REF = None  # veb-ilova uchun joriy konfiguratsiya
CUR_UPD = None  # hozir ishlanayotgan Telegram update id
FAIL = {}  # juftlik -> ketma-ket ma'lumot olish xatolari
LAST_TD_ERR = ""
try:
    API_SLEEP = max(0.0, float(os.getenv("API_SLEEP", "0.3")))  # MT5 limitsiz: juftliklar orasida qisqa pauza
except ValueError:
    API_SLEEP = 0.3
SCHEMA = 2

DEFAULT_CFG = {
    "schema": SCHEMA,
    "min_rr": 2.0,
    "max_rr": 4.0,
    "min_confirmations": 3,
    "all_sessions": True,  # True = vaqt oynalari e'tiborsiz (kunlar baribir tekshiriladi)
    "windows": "07-10,12-16",  # UTC soat oraliqlari (all_sessions=False bo'lganda)
    "trade_days": [1, 2, 3, 4, 5],  # 1=Du ... 7=Ya
    "h1_filter": True,
    "check_interval_sec": 300,
    "total_r": 0.0,
    "active_signals": [],
    "closed_results": [],
    "strategies": dict(DEFAULTS),
    "indicators": True,
    "min_stop_atr": 1.0,
    "track_interval_sec": 300,
    "be_frac": 0.5,
    "partial": 0.5,
    "last_sig": {},
    "strat_stats": {},
    "auto_trade": False,  # True = yangi signal VPS ga yuboriladi
    "enabled_pairs": ["XAUUSD", "EURUSD", "GBPUSD", "BTCUSD"],  # skanerlanadigan (yoqilgan) juftliklar
    "risk_usd": 5.0,  # har bir savdo uchun risk ($); lotni executor SL masofasidan hisoblaydi
}

KB = {
    "keyboard": [[{"text": "📈 Natijalar"}, {"text": "📊 Holat"}],
                 [{"text": "🤖 Auto-Trade"}, {"text": "💰 Risk"}], [{"text": "ℹ️ Yordam"}]],
    "resize_keyboard": True,
}


# ---------------- vaqt sozlamalari ----------------
def parse_windows(text):
    """'07-10,12-16' -> [(7,10),(12,16)]. Noto'g'ri bo'lsa None. 22-02 = tundan oshib o'tadi, 00-24 = butun kun."""
    out = []
    for part in str(text).replace(" ", "").split(","):
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", part)
        if not m:
            return None
        s, e = int(m.group(1)), int(m.group(2))
        if not (0 <= s <= 23 and 0 <= e <= 24) or s == e:
            return None
        out.append((s, e))
    return out or None


def fmt_windows(w):
    return ",".join(f"{s:02d}-{e:02d}" for s, e in w)


def parse_days(text):
    """'1-5' yoki '1,2,3,5' yoki '1-5,7' -> [1,2,3,4,5] (1=Du ... 7=Ya)."""
    days = set()
    for part in str(text).replace(" ", "").split(","):
        m = re.fullmatch(r"([1-7])(?:-([1-7]))?", part)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a > b:
            return None
        days.update(range(a, b + 1))
    return sorted(days) or None


def in_windows(cfg, hour):
    w = parse_windows(cfg.get("windows", "")) or parse_windows(DEFAULT_CFG["windows"])
    for s, e in w:
        if (s < e and s <= hour < e) or (s > e and (hour >= s or hour < e)):
            return True
    return False


def can_signal_now(cfg, now=None):
    t = time.gmtime(now if now is not None else time.time())
    if (t.tm_wday + 1) not in (cfg.get("trade_days") or []):
        return False
    return True if cfg.get("all_sessions", True) else in_windows(cfg, t.tm_hour)


def market_open(now=None):
    """Forex/oltin: juma 22:00 UTC dan yakshanba 22:00 UTC gacha yopiq. Shu paytda TP/SL kuzatuvi API kredit sarflamaydi."""
    t = time.gmtime(now if now is not None else time.time())
    wd, h = t.tm_wday, t.tm_hour
    if wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22):
        return False
    return True


# ---------------- konfiguratsiya ----------------
def ensure_dir(path):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)


def norm_pairs(v):
    """Faqat ma'lum juftliklar, PAIRS tartibida. Bo'sh qolsa hammasi yoqiladi (kamida 1 ta)."""
    got = {str(x).upper() for x in v} if isinstance(v, (list, tuple, set)) else set()
    out = [p for p in PAIRS if p in got]
    return out or list(PAIRS)


def enabled_pairs(cfg):
    return norm_pairs((cfg or {}).get("enabled_pairs"))


def find_pair(name):
    n = str(name).strip().upper()
    return next((p for p in PAIRS if n in (p, p + BROKER_SUFFIX.upper())), None)


def set_pair(cfg, pair, on):
    """Juftlikni yoqadi/o'chiradi. Qaytaradi: (ok, matn). Kamida 1 ta juftlik yoqilgan qoladi."""
    en = enabled_pairs(cfg)
    if on:
        if pair not in en:
            en.append(pair)
    else:
        if pair in en and len(en) == 1:
            return False, "Kamida 1 ta juftlik yoqilgan qolishi kerak"
        en = [p for p in en if p != pair]
    cfg["enabled_pairs"] = [p for p in PAIRS if p in en]
    save_cfg(cfg)
    return True, f"{pair}: {'yoqildi' if on else 'o`chirildi'}"


def pairs_text(cfg):
    en = enabled_pairs(cfg)
    lines = [f"{'🟢' if p in en else '🔴'} {p}  ({vps_symbol(p)}) - {'yoqilgan' if p in en else 'o`chirilgan'}" for p in PAIRS]
    return "💱 JUFTLIKLAR\n" + "\n".join(lines) + "\n\nBuyruq: /pair <nom> on|off  (masalan /pair btcusd on)"


def pair_command(cfg, text):
    a = text.split()[1:]
    p = find_pair(a[0]) if a else None
    if len(a) != 2 or not p or a[1].lower() not in ("on", "off"):
        return "Namuna: /pair eurusd off  yoki  /pair btcusd on\nMumkin: " + ", ".join(PAIRS)
    ok, msg = set_pair(cfg, p, a[1].lower() == "on")
    return ("✅ " if ok else "❌ ") + msg + "\n\n" + pairs_text(cfg)


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    cfg["active_signals"], cfg["closed_results"] = [], []
    cfg["last_sig"], cfg["strat_stats"] = {}, {}
    cfg["trade_days"] = list(DEFAULT_CFG["trade_days"])
    cfg["enabled_pairs"] = list(DEFAULT_CFG["enabled_pairs"])
    loaded = False
    if os.path.exists(CFG_FILE):
        try:
            with open(CFG_FILE, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
            loaded = True
        except Exception as e:
            logging.warning("Config read err: %s", e)
    st = dict(DEFAULTS)
    if not (loaded and int(cfg.get("schema", 1)) < SCHEMA):  # eski konfigda strategiyalar bir marta yangi boshlang'ichga qaytariladi
        st.update(cfg.get("strategies") or {})
    cfg["strategies"] = st
    cfg["schema"] = SCHEMA
    cfg["min_rr"] = min(4.0, float(cfg.get("min_rr", 2.0)))
    cfg["max_rr"] = max(min(4.0, float(cfg.get("max_rr", 4.0))), cfg["min_rr"])
    cfg.pop("lot", None)  # eski lot / lots endi ishlatilmaydi
    cfg.pop("lots", None)
    cfg["risk_usd"] = parse_risk(cfg.get("risk_usd")) or DEFAULT_RISK
    cfg["enabled_pairs"] = norm_pairs(cfg.get("enabled_pairs"))
    if not parse_windows(cfg.get("windows", "")):
        cfg["windows"] = DEFAULT_CFG["windows"]
    if not isinstance(cfg.get("trade_days"), list) or not cfg["trade_days"]:
        cfg["trade_days"] = list(DEFAULT_CFG["trade_days"])
    return cfg


def save_cfg(cfg):
    try:
        ensure_dir(CFG_FILE)
        tmp = CFG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CFG_FILE)
    except Exception as e:
        logging.warning("Config save err: %s", e)


def validate_rr(cfg, key, v):
    """min_rr <= max_rr <= 4.0 qoidasini tekshiradi. Qaytaradi: xato matni yoki None."""
    if key == "max_rr":
        if not 1.0 <= v <= 4.0:
            return "Max RR 1.0 - 4.0 oralig'ida bo'lsin"
        if v < float(cfg.get("min_rr", 2.0)):
            return "Max RR min RR dan kichik bo'lmasin"
    if key == "min_rr":
        if not 0.5 <= v <= 4.0:
            return "Min RR 0.5 - 4.0 oralig'ida bo'lsin"
        if v > float(cfg.get("max_rr", 4.0)):
            return "Min RR max RR dan oshmasin"
    return None


def is_admin(cid):
    return bool(ADMIN_ID) and str(cid).strip() == str(ADMIN_ID).strip()


# ---------------- Telegram / HTTP ----------------
def get_json(url):
    url = str(url).strip()
    if not url.startswith(("https://", "http://")):
        logging.warning("Invalid URL")
        return {}
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        # token log'ga tushmasligi uchun URL yozilmaydi
        logging.warning("HTTP err: %s", type(e).__name__)
        return {}


def tg_post(method, payload):
    if not TOKEN:
        return {}
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        logging.warning("TG err (%s): %s", method, type(e).__name__)
        return {}


def send_msg(cid, text, kb=None):
    if not cid:
        return
    p = {"chat_id": str(cid), "text": text}
    if kb:
        p["reply_markup"] = kb
    tg_post("sendMessage", p)


def send_document(cid, filename, data, ctype):
    if not TOKEN:
        return
    b = "----Boundary7MA4YWxkTrZu0gW"
    body = (
        f"--{b}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{cid}\r\n"
        f"--{b}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode("utf-8") + data + f"\r\n--{b}--\r\n".encode("utf-8")
    url = f"https://api.telegram.org/bot{TOKEN}/sendDocument"
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={b}"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=25).read()
    except Exception as e:
        logging.warning("Send doc err: %s", type(e).__name__)


def code_files():
    files = [MAIN_PATH, os.path.join(BASE_DIR, "engine.py"), os.path.join(BASE_DIR, "indicators.py")]
    if os.path.isdir(STRAT_DIR):
        files += [os.path.join(STRAT_DIR, f) for f in sorted(os.listdir(STRAT_DIR)) if f.endswith(".py")]
    return [f for f in files if os.path.exists(f)]


def send_code_file(cid):
    """Barcha kod fayllarini bitta zip qilib yuboradi."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in code_files():
            z.write(f, os.path.relpath(f, BASE_DIR))
    send_document(cid, "mtrade_code.zip", buf.getvalue(), "application/zip")


def download_doc(file_id):
    info = get_json(f"https://api.telegram.org/bot{TOKEN}/getFile?file_id={urllib.parse.quote(file_id)}")
    fp = (info.get("result") or {}).get("file_path")
    if not fp:
        return None
    url = f"https://api.telegram.org/file/bot{TOKEN}/{fp}"
    try:
        with urllib.request.urlopen(url, timeout=25) as r:
            return r.read().decode("utf-8")
    except Exception:
        return None


def route_file(fname, add=False):
    """Yuklangan .py fayl qaysi joyga yoziladi: (yo'l, majburiy matnlar)."""
    fname = os.path.basename(str(fname))
    safe = re.fullmatch(r"[A-Za-z0-9_]+\.py", fname) is not None
    existing = set(os.listdir(STRAT_DIR)) if os.path.isdir(STRAT_DIR) else set()
    if safe and (add or fname in existing):
        need = () if fname.startswith("_") else ("def detect_buy",)
        return os.path.join(STRAT_DIR, fname), need
    if fname in ("engine.py", "indicators.py"):
        return os.path.join(BASE_DIR, fname), ()
    return MAIN_PATH, ("def main", "__main__")


def apply_code(code, cfg, cid, path=None, need=("def main", "__main__")):
    path = path or MAIN_PATH
    c = code.strip()
    if c.startswith("```python"):
        c = c[9:].lstrip("\r\n")
    elif c.startswith("```"):
        c = c[3:].lstrip("\r\n")
    if c.endswith("```"):
        c = c[:-3].rstrip("\r\n")
    if not c.strip():
        send_msg(cid, "❌ Kod bo'sh.", KB)
        return
    try:
        compile(c, path, "exec")
    except SyntaxError as e:
        send_msg(cid, f"❌ Sintaksis xatosi ({e.lineno}-qator): {e.msg}", KB)
        return
    for n in need:
        if n not in c:
            send_msg(cid, f"❌ Kodda '{n}' yo'q. Rad etildi.", KB)
            return
    try:
        ensure_dir(path)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                old = f.read()
            with open(path + ".bak", "w", encoding="utf-8") as f:
                f.write(old)
        with open(path, "w", encoding="utf-8") as f:
            f.write(c)
        save_cfg(cfg)
        send_msg(cid, f"✅ {os.path.relpath(path, BASE_DIR)} yangilandi. Qayta ishga tushmoqda...", KB)
        if CUR_UPD is not None:  # buyruqni Telegramda "o'qildi" deb belgilaymiz, aks holda qayta ishga tushganda yana keladi
            get_json(f"https://api.telegram.org/bot{TOKEN}/getUpdates?offset={CUR_UPD + 1}&timeout=0")
        time.sleep(1)
        os._exit(0)
    except Exception as e:
        send_msg(cid, f"❌ Saqlash xatosi: {e}", KB)


def add_result(cfg, pair, outcome, r_val, strat=""):
    cfg.setdefault("closed_results", []).append(
        {"pair": pair, "outcome": outcome, "r": round(float(r_val), 2), "strat": strat})
    cfg["closed_results"] = cfg["closed_results"][-15:]
    for name in [x for x in str(strat).split("+") if x]:  # birlashgan signal har bir ishtirokchi strategiyaga yoziladi
        st = cfg.setdefault("strat_stats", {}).setdefault(name, {"tp": 0, "sl": 0, "be": 0, "r": 0.0})
        st["tp" if outcome == "TP" else "sl" if outcome == "SL" else "be"] += 1
        st["r"] = round(st["r"] + float(r_val), 2)
    cfg["total_r"] = round(float(cfg.get("total_r", 0.0)) + float(r_val), 2)
    save_cfg(cfg)


_MT5 = None  # mt5linux klienti (qayta ishlatiladi)
_MT5_LOCK = threading.RLock()


def _mt5_reset():
    global _MT5
    if _MT5 is not None:
        try:
            _MT5.shutdown()
        except Exception:
            pass
    _MT5 = None


def _mt5_client():
    """MT5 ga ulanadi (kerak bo'lsa qayta ulanadi). Xatoda Exception tashlaydi."""
    global _MT5
    if _MT5 is None:
        from mt5linux import MetaTrader5  # kechiktirilgan import: kutubxona yo'q bo'lsa ham bot ishga tushadi
        c = MetaTrader5(host=MT5_HOST, port=MT5_PORT)
        if not c.initialize():
            raise RuntimeError(f"MT5 initialize bajarilmadi: {c.last_error()}")
        _MT5 = c
        logging.info("MT5 ga ulandi: %s:%s", MT5_HOST, MT5_PORT)
    return _MT5


def fetch_candles(pair, outputsize=60):
    """15 daqiqalik shamlar (MT5 / Exness), eski -> yangi, vaqt UTC. Xatoda [] va LAST_TD_ERR."""
    global LAST_TD_ERR
    from datetime import datetime, timezone
    sym = vps_symbol(pair)
    with _MT5_LOCK:
        for attempt in (1, 2):
            try:
                mt5 = _mt5_client()
                if not mt5.symbol_select(sym, True):
                    raise RuntimeError(f"{sym} topilmadi / yoqilmadi: {mt5.last_error()}")
                rates = mt5.copy_rates_from_pos(sym, getattr(mt5, "TIMEFRAME_M15", 15), 0, int(outputsize))
                if rates is None or len(rates) == 0:
                    raise RuntimeError(f"{sym}: shamlar kelmadi: {mt5.last_error()}")
                out = []
                for r in rates:
                    try:
                        out.append({
                            "open": float(r["open"]),
                            "high": float(r["high"]),
                            "low": float(r["low"]),
                            "close": float(r["close"]),
                            "dt": datetime.fromtimestamp(int(r["time"]), timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                        })
                    except Exception:
                        continue
                out.sort(key=lambda c: c["dt"])  # eski -> yangi
                if not out:
                    raise RuntimeError(f"{sym}: shamlar o'qilmadi")
                return out
            except Exception as e:
                LAST_TD_ERR = f"MT5 {type(e).__name__}: {e}"[:150]
                logging.warning("MT5 (%s) urinish %d: %s", pair, attempt, e)
                _mt5_reset()  # keyingi urinishda qayta ulanadi
                if attempt == 1:
                    time.sleep(1)
    return []


# ---------------- Auto-Trade: lot va VPS ga yuborish ----------------
def parse_risk(v):
    """'200' / '7,5' / '$200' -> 200.0. Noto'g'ri bo'lsa None."""
    try:
        x = round(float(str(v).strip().lstrip("$").replace(",", ".")), 2)
    except (TypeError, ValueError):
        return None
    return x if RISK_MIN <= x <= RISK_MAX else None


def fmt_usd(x):
    return f"${x:,.2f}".replace(".00", "") if abs(x - round(x)) < 1e-9 else f"${x:,.2f}"


def risk_of(cfg):
    return parse_risk(cfg.get("risk_usd")) or DEFAULT_RISK


def risk_examples(cfg):
    """Har bir juftlik uchun taxminiy misol (har safar boshqa tasodifiy SL masofasi bilan).
    Formula: Lot = Risk($) / [1 lotdagi SL zarari ($)],  1 lotdagi zarar = SL masofasi (narx) x kontrakt hajmi."""
    risk, lines = risk_of(cfg), []
    for p in PAIRS:
        lo, hi = EXAMPLE_SL_PIPS[p]
        pips = float(random.randint(lo, hi))
        dist = pips * pip_size(p)
        loss1 = dist * CONTRACT[p]
        raw = risk / loss1
        lot = round(min(LOT_MAX, max(LOT_MIN, raw)), 2)
        note = ""
        if raw < LOT_MIN:
            note = f" (hisob {raw:.3f} < min, {LOT_MIN} ga yaxlitlandi)"
        elif raw > LOT_MAX:
            note = f" (hisob {raw:.2f} > max, {LOT_MAX:g} ga cheklandi)"
        dtxt = f"${dist:.2f}" if p.startswith("XAU") else f"{dist:.4f}"
        lines.append(f"• {p}: SL {dtxt} ({pips:.0f} pip) → 1 lot zarari {fmt_usd(loss1)} → "
                     f"{fmt_usd(risk)} / {fmt_usd(loss1)} = {lot:.2f} lot{note}")
    return "\n".join(lines)


def vps_symbol(pair):
    """XAUUSD -> XAUUSDm (Exness)."""
    return pair if pair.endswith(BROKER_SUFFIX) else pair + BROKER_SUFFIX


def pip_size(pair):
    return PIP_SIZE.get(pair[:6], DEFAULT_PIP)


def vps_ready():
    return bool(VPS_SIGNAL_URL.startswith(("http://", "https://")) and SIGNAL_SECRET)


def build_order(setup, cfg):
    """Signal -> VPS buyrug'i. SL/TP entry dan pip masofasida (executor haqiqiy narxdan hisoblaydi)."""
    pip = pip_size(setup["pair"])
    sl_pips = round(abs(float(setup["entry"]) - float(setup["sl"])) / pip, 1)
    tp_pips = round(abs(float(setup["tp"]) - float(setup["entry"])) / pip, 1)
    return {
        "id": f"{setup['pair']}-{setup['side']}-{setup.get('opened', '')}",  # dublikatga qarshi kalit
        "action": setup["side"],
        "symbol": vps_symbol(setup["pair"]),
        "risk_usd": risk_of(cfg),  # lotni executor risk va SL masofasidan hisoblaydi
        "sl_pips": sl_pips,
        "tp_pips": tp_pips,
    }


def post_signal(payload):
    """VPS ga POST (3 urinish; receiver 'id' bo'yicha dublikatni rad etadi). Qaytaradi: (ok, matn)."""
    if not vps_ready():
        return False, "VPS_SIGNAL_URL / SIGNAL_SECRET sozlanmagan"
    data = json.dumps(payload).encode("utf-8")
    last = ""
    for i in range(3):
        req = urllib.request.Request(
            VPS_SIGNAL_URL, data=data, method="POST",
            headers={"Content-Type": "application/json", "X-Secret": SIGNAL_SECRET})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return True, r.read().decode("utf-8", "replace")[:120]
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403):  # qayta urinish foydasiz
                break
        except Exception as e:
            last = type(e).__name__
        time.sleep(2 * (i + 1))
    return False, last


def _push_worker(payload):
    ok, info = post_signal(payload)
    if ok:
        logging.info("VPS ga yuborildi: %s", payload["id"])
        send_msg(ADMIN_ID, f"🤖 VPS ga yuborildi: {payload['action']} {payload['symbol']} risk {fmt_usd(payload['risk_usd'])} "
                           f"(SL {payload['sl_pips']} / TP {payload['tp_pips']} pip)")
    else:
        logging.warning("VPS yuborish xatosi: %s", info)
        send_msg(ADMIN_ID, f"❌ VPS ga yuborilmadi ({payload['action']} {payload['symbol']}): {info}")


def push_to_vps(setup, cfg):
    """Auto-Trade ON bo'lsa va signal hali yuborilmagan bo'lsa yuboradi (alohida oqimda, skanerni to'xtatmaydi)."""
    if not cfg.get("auto_trade") or setup.get("sent_vps"):
        return
    setup["sent_vps"] = True  # bitta signal = bitta yuborish
    save_cfg(cfg)
    try:
        payload = build_order(setup, cfg)
    except Exception as e:
        send_msg(ADMIN_ID, f"❌ VPS buyrug'i tuzilmadi: {e}")
        return
    threading.Thread(target=_push_worker, args=(payload,), daemon=True).start()


def trade_text(cfg):
    on = bool(cfg.get("auto_trade"))
    return (
        "🤖 AUTO-TRADE\n"
        f"• Holat: {'🟢 ON' if on else '🔴 OFF'}\n"
        f"• Risk: {fmt_usd(risk_of(cfg))} (har savdo; lotni VPS hisoblaydi)\n"
        f"• VPS: {'sozlangan' if vps_ready() else '⚠️ VPS_SIGNAL_URL / SIGNAL_SECRET yo`q'}\n\n"
        "Buyruq: /risk 200 | /autotrade on|off | /vps_test"
    )


def trade_kb(cfg):
    on = bool(cfg.get("auto_trade"))
    return {"inline_keyboard": [
        [{"text": ("🟢 ON ✔" if on else "ON"), "callback_data": "auto:on"},
         {"text": ("🔴 OFF ✔" if not on else "OFF"), "callback_data": "auto:off"}],
        [{"text": "💰 Riskni o'zgartirish", "callback_data": "riskmenu"}],
    ]}


def send_trade_panel(cid, cfg):
    tg_post("sendMessage", {"chat_id": str(cid), "text": trade_text(cfg), "reply_markup": trade_kb(cfg)})


def risk_text(cfg):
    return (f"💰 RISK: {fmt_usd(risk_of(cfg))} (har bir savdo uchun)\n\n"
            "Taxminiy misollar (SL masofasi har safar tasodifiy):\n" + risk_examples(cfg) +
            "\n\nFormula: Lot = Risk($) / [1 lotdagi SL zarari ($)]. Haqiqiy lotni VPS broker "
            "kontrakt qiymatidan hisoblaydi (min/max/step ga moslab).\n"
            "Buyruq: /risk 200")


def risk_kb(cfg):
    cur = risk_of(cfg)
    btns = [{"text": (f"${x} ✔" if abs(x - cur) < 1e-9 else f"${x}"), "callback_data": f"risk:{x}"}
            for x in RISK_CHOICES]
    rows = [btns[i:i + 4] for i in range(0, len(btns), 4)]
    rows.append([{"text": "🔄 Yangi misol", "callback_data": "riskmenu"}])
    return {"inline_keyboard": rows}


def send_risk_panel(cid, cfg):
    tg_post("sendMessage", {"chat_id": str(cid), "text": risk_text(cfg), "reply_markup": risk_kb(cfg)})


def vps_health():
    """VPS ning /health manziliga GET (ulanishni tekshirish)."""
    if not VPS_SIGNAL_URL.startswith(("http://", "https://")):
        return False, "VPS_SIGNAL_URL sozlanmagan"
    u = urllib.parse.urlsplit(VPS_SIGNAL_URL)
    try:
        with urllib.request.urlopen(f"{u.scheme}://{u.netloc}/health", timeout=8) as r:
            return True, r.read().decode("utf-8", "replace")[:80]
    except Exception as e:
        return False, type(e).__name__


def handle_callback(cfg, cb):
    """Inline tugmalar: auto:on|off, riskmenu (yangi misol), risk:200"""
    uid = (cb.get("from") or {}).get("id")
    msg = cb.get("message") or {}
    cid, mid = (msg.get("chat") or {}).get("id"), msg.get("message_id")
    data = str(cb.get("data", ""))
    ans = {"callback_query_id": cb.get("id")}
    if not is_admin(uid):
        tg_post("answerCallbackQuery", {**ans, "text": "⛔ Faqat admin uchun", "show_alert": True})
        return
    note, view = "", None  # view: (matn, klaviatura)
    if data in ("auto:on", "auto:off"):
        cfg["auto_trade"] = data == "auto:on"
        note = f"Auto-Trade: {'ON' if cfg['auto_trade'] else 'OFF'}"
        view = (trade_text(cfg), trade_kb(cfg))
    elif data == "riskmenu":
        view = (risk_text(cfg), risk_kb(cfg))
    elif data.startswith("risk:") and parse_risk(data[5:]):
        cfg["risk_usd"] = parse_risk(data[5:])
        note = f"Risk: {fmt_usd(cfg['risk_usd'])}"
        view = (risk_text(cfg), risk_kb(cfg))
    if note:
        save_cfg(cfg)
    tg_post("answerCallbackQuery", {**ans, "text": note} if note else ans)
    if view and cid and mid:
        tg_post("editMessageText", {"chat_id": cid, "message_id": mid, "text": view[0], "reply_markup": view[1]})


# ---------------- qo'lda signal (/buy, /sell) ----------------
MANUAL_PAIR = "XAUUSD"
MANUAL_SLTP = {"XAUUSD": (50.0, 100.0), "EURUSD": (20.0, 40.0), "GBPUSD": (20.0, 40.0), "BTCUSD": (100.0, 200.0)}  # standart (SL, TP) pip
MANUAL_MAX_PIPS = 5000.0
MANUAL_USAGE = ("Namuna:\n/buy  yoki  /sell\n/buy 10\n/buy XAUUSDm 10 30 60\n"
                "(symbol, risk $, SL pip, TP pip)")


def parse_manual(text, cfg):
    """Qaytaradi: (payload, None) yoki (None, xato matni)."""
    parts = text.split()
    side = parts[0].lstrip("/").split("@")[0].upper()
    args = parts[1:]
    en = enabled_pairs(cfg)
    pair, risk, sltp = (MANUAL_PAIR if MANUAL_PAIR in en else en[0]), risk_of(cfg), None  # standart juftlik o'chiq bo'lsa - birinchi yoqilgani
    if len(args) == 1:
        risk = parse_risk(args[0])
    elif len(args) == 4:
        sym = args[0].upper()
        pair = find_pair(sym)
        if not pair:
            return None, "Noma'lum symbol. Mumkin: " + ", ".join(vps_symbol(p) for p in PAIRS)
        if pair not in en:
            return None, (f"⚠️ {pair} juftligi o'chirilgan. Yoqish: /pair {pair.lower()} on\n"
                          "Yoqilganlar: " + ", ".join(vps_symbol(p) for p in en))
        risk = parse_risk(args[1])
        try:
            sltp = tuple(float(x.replace(",", ".")) for x in args[2:])
        except ValueError:
            return None, "SL/TP pip son bo'lsin.\n" + MANUAL_USAGE
    elif args:
        return None, MANUAL_USAGE
    if risk is None:
        return None, f"Risk {fmt_usd(RISK_MIN)} - {fmt_usd(RISK_MAX)} oralig'ida bo'lsin"
    sl_pips, tp_pips = sltp or MANUAL_SLTP[pair]
    if not (0.1 <= sl_pips <= MANUAL_MAX_PIPS and 0.1 <= tp_pips <= MANUAL_MAX_PIPS):
        return None, f"SL/TP 0.1 - {MANUAL_MAX_PIPS:g} pip oralig'ida bo'lsin"
    pip = pip_size(pair)
    # build_order faqat masofani ishlatadi, shuning uchun entry = 0 (haqiqiy narxni executor oladi)
    setup = {"pair": pair, "side": side, "entry": 0.0, "sl": sl_pips * pip, "tp": tp_pips * pip,
             "opened": f"manual-{int(time.time() * 1000)}"}
    return build_order(setup, dict(cfg, risk_usd=risk)), None  # saqlangan risk o'zgarmaydi


def _manual_worker(cid, payload):
    ok, info = post_signal(payload)
    desc = (f"{payload['action']} {payload['symbol']} | risk {fmt_usd(payload['risk_usd'])} | "
            f"SL {payload['sl_pips']} / TP {payload['tp_pips']} pip")
    if ok:
        logging.info("Qo'lda signal yuborildi: %s", payload["id"])
        send_msg(cid, f"✅ VPS qabul qildi: {desc}\nJavob: {info}\n(Order ochilganini MT5 / executor logidan tekshiring)", KB)
    else:
        logging.warning("Qo'lda signal xatosi: %s", info)
        send_msg(cid, f"❌ VPS ga yuborilmadi: {desc}\nSabab: {info}", KB)


def manual_signal(cid, text, cfg):
    payload, err = parse_manual(text, cfg)
    if err:
        send_msg(cid, f"❌ {err}", KB)
        return
    if not vps_ready():
        send_msg(cid, "❌ VPS_SIGNAL_URL / SIGNAL_SECRET sozlanmagan", KB)
        return
    send_msg(cid, f"⏳ Yuborilmoqda: {payload['action']} {payload['symbol']}...")
    threading.Thread(target=_manual_worker, args=(cid, payload), daemon=True).start()


# ---------------- signal kuzatuvi ----------------
def be_text(sig):
    lvl = sig.get("be_level")
    if lvl is None:
        return ""
    o = outcomes(sig)
    p, f = float(sig.get("partial", 0.0)), float(sig.get("be_frac", 0.5))
    t = f"🛡 BE zonasi: {lvl} (TP yo'lining {f * 100:.0f}%)"
    if p > 0:
        t += f"\n   Shu yerda {p * 100:.0f}% ni yoping (≈ +{o['partial']:.2f}R), SL → entry"
    else:
        t += "\n   Shu yerda SL ni entry ga o'tkazing"
    return t + f"\n📊 Natija: TP → {o['tp']:+.2f}R | BE → {o['be']:+.2f}R | SL → -1.00R"


def check_signal(sig, candles, default_rr):
    """Signal ochilgandan keyingi BARCHA shamlarni tekshiradi.
    Qaytaradi: (outcome, r) yoki None. Bir shamda SL va TP ikkalasi tegsa, konservativ: SL."""
    side = sig["side"]
    ent, tp = float(sig["entry"]), float(sig["tp"])
    f = float(sig.get("be_frac", 0.5))
    opened = sig.get("opened", "")
    sig.setdefault("sl0", sig["sl"])
    last_idx = len(candles) - 1
    for idx, c in enumerate(candles):
        entry_c = sig.get("entry_dt") is not None and c["dt"] == sig["entry_dt"]
        if c["dt"] < opened or (c["dt"] == opened and not entry_c):
            continue
        # BE o'rnatilgan shamning o'zida eski SL ishlatiladi (qayta tekshiruvda soxta BE bo'lmasligi uchun)
        sl = float(sig["sl0"]) if c["dt"] == sig.get("be_dt") else float(sig["sl"])
        hi, lo = c["high"], c["low"]
        if entry_c:  # kirish shamida faqat signaldan KEYIN hosil bo'lgan yangi ekstremumlarni hisobga olamiz
            hi = hi if hi > float(sig.get("e_hi", 1e18)) else -1e18
            lo = lo if lo < float(sig.get("e_lo", -1e18)) else 1e18
        if side == "BUY":
            sl_hit, tp_hit = lo <= sl, hi >= tp
            half = hi >= ent + (tp - ent) * f
        else:
            sl_hit, tp_hit = hi >= sl, lo <= tp
            half = lo <= ent - (ent - tp) * f
        if sl_hit:
            return ("BE", outcomes(sig)["be"]) if sig.get("be_moved") else ("SL", -1.0)
        if tp_hit:
            return "TP", outcomes(sig)["tp"]
        if half and not sig.get("be_moved"):
            sig["be_moved"], sig["sl"], sig["be_dt"] = True, ent, c["dt"]
            o, p = outcomes(sig), float(sig.get("partial", 0.0))
            txt = f"🛡 BE zonasiga yetdi: {sig['pair']} {side}\nSL ni entry ({ent}) ga o'tkazing."
            if p > 0:
                txt += f"\nPozitsiyaning {p * 100:.0f}% ini yoping (≈ +{o['partial']:.2f}R fiksatsiya)."
            send_msg(ADMIN_ID, txt)
        if idx < last_idx:  # oxirgi sham hali yopilmagan bo'lishi mumkin, uni keyingi skanda qayta tekshiramiz
            sig["opened"] = c["dt"]
    return None


def scan_market(cfg, new_signals=True):
    rem, changed = [], False
    # bozor yopiq: so'rov sarflamaymiz (kripto 24/7 bo'lgani uchun istisno)
    track = [s for s in cfg.get("active_signals", []) if market_open() or s.get("pair") in CRYPTO_PAIRS]
    for sig in track:
        pair = sig.get("pair", "")
        cs = fetch_candles(pair, 100)
        time.sleep(API_SLEEP)
        if not cs:
            rem.append(sig)
            FAIL[pair] = FAIL.get(pair, 0) + 1
            if FAIL[pair] in (3, 36):  # ~15 daqiqa va ~3 soatdan keyin
                send_msg(ADMIN_ID, f"⚠️ {pair} narxi olinmayapti, aktiv signal kuzatilmayapti. Sabab: {LAST_TD_ERR or 'nomalum'}")
            continue
        FAIL[pair] = 0
        before = (sig.get("be_moved"), sig.get("sl"), sig.get("opened"))
        res = check_signal(sig, cs, cfg.get("min_rr", 2.0))
        if res:
            outcome, r = res
            add_result(cfg, pair, outcome, r, "+".join(sig.get("strategies", [])))
            changed = True
            icon = "🎯" if outcome == "TP" else "🛑"
            send_msg(ADMIN_ID, f"{icon} {outcome} YOPILDI: {pair} {sig['side']} ({r:+.2f}R) | Jami: {cfg['total_r']:+.2f}R")
        else:
            rem.append(sig)
            if before != (sig.get("be_moved"), sig.get("sl"), sig.get("opened")):
                changed = True

    if changed:
        done = {id(s) for s in track}
        cfg["active_signals"] = rem + [s for s in cfg.get("active_signals", []) if id(s) not in done]
        save_cfg(cfg)

    if not new_signals:
        return
    if not can_signal_now(cfg):  # kun/soat sozlamalari: so'rov ham yuborilmaydi
        return

    busy = {s.get("pair") for s in cfg.get("active_signals", [])}
    for pair in enabled_pairs(cfg):  # faqat yoqilgan juftliklar
        if pair in busy:
            continue
        cs = fetch_candles(pair, 300)
        ls = cfg.get("last_sig", {}).get(pair)
        if ls and ls in [c["dt"] for c in cs[-8:]]:
            time.sleep(API_SLEEP)
            continue  # yaqinda signal berilgan, takrorlamaymiz
        setup = find_all(pair, cs, cfg)
        if setup:
            cfg.setdefault("active_signals", []).append(setup)
            cfg.setdefault("last_sig", {})[pair] = setup["opened"]
            save_cfg(cfg)
            why = "\n".join(f"✔ {x}" for x in setup["reasons"])
            if cfg.get("h1_filter", True):
                why += "\n⭐ H1 trend bilan bir yo'nalishda (filtr yoqiq)"
            elif cfg.get("indicators", True):
                why += "\n" + ("⭐ Kuchli signal: H1 trend bilan bir yo'nalishda" if setup.get("strong")
                               else "⚠️ H1 trend bilan mos emas")
            send_msg(
                ADMIN_ID,
                f"🚨 YANGI SIGNAL: {setup['pair']} ({setup['side']})\n"
                f"Asos: {' + '.join(setup['strategies'])}\n"
                f"Entry: {setup['entry']} | SL: {setup['sl']} | TP: {setup['tp']} ({setup['rr']}R)\n"
                f"{be_text(setup)}\n"
                f"Tasdiqlar ({setup['confirmations']} ta):\n{why}",
            )
            push_to_vps(setup, cfg)  # Auto-Trade ON bo'lsa VPS ga buyruq
        time.sleep(API_SLEEP)


# ---------------- matnlar ----------------
DAY_NAMES = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]


def days_text(cfg):
    return ",".join(DAY_NAMES[d - 1] for d in sorted(cfg.get("trade_days") or []) if 1 <= d <= 7) or "-"


def iv_text(cfg):
    iv = max(60, int(cfg.get("check_interval_sec", 300)))
    tr = max(60, int(cfg.get("track_interval_sec", 300)))
    n = len(cfg.get("active_signals", []))
    est = 3 * 86400 // iv + (n * 86400 // tr if tr < iv else 0)
    return f"yangi signal har {iv}s | TP/SL kuzatuv har {tr}s | ~{est} so'rov/kun (hozirgi aktivlar bilan)"


def on_names(cfg):
    st = cfg.get("strategies", {})
    names = [k.upper() for k in ALL_KEYS if st.get(k, True)]
    return ", ".join(names) if names else "hech biri (o'chiq)"


def strategies_text(cfg):
    st = cfg.get("strategies", {})
    lines = ["🧠 STRATEGIYALAR"]
    for k in ALL_KEYS:
        lines.append(f"{'✅' if st.get(k, True) else '❌'} {DESC[k]}")
    lines.append("\nYoqish/o'chirish: /strategy <nom> on|off (masalan /strategy cloud off), hammasi: /strategy all on")
    lines.append(f"Min tasdiq (jami): {cfg.get('min_confirmations')} | RR: {cfg.get('min_rr')}–{cfg.get('max_rr')}")
    return "\n".join(lines)


def status_text(cfg):
    m = "Vaqt oynalari o'chiq (24 soat)" if cfg.get("all_sessions", True) else f"Oynalar (UTC): {cfg.get('windows')}"
    return (
        f"📊 Holat\n• Juftliklar: {', '.join(enabled_pairs(cfg))} (o'chirilgan: {', '.join(p for p in PAIRS if p not in enabled_pairs(cfg)) or '-'})\n"
        f"• RR: {cfg.get('min_rr')}R – {cfg.get('max_rr')}R | Tasdiq: {cfg.get('min_confirmations')} ta\n"
        f"• Rejim: {m} | Kunlar: {days_text(cfg)}\n"
        f"• H1 filtr: {'yoqiq (qarshi trend bloklanadi)' if cfg.get('h1_filter', True) else 'o`chiq'}\n"
        f"• Strategiyalar: {on_names(cfg)}\n"
        f"• Min stop: {cfg.get('min_stop_atr', 0)} ATR\n"
        f"• BE: TP yo'lining {float(cfg.get('be_frac', 0.5)) * 100:.0f}% da, {float(cfg.get('partial', 0.5)) * 100:.0f}% yopiladi\n"
        f"• Skan: {iv_text(cfg)}\n"
        f"• Indikator tasdiqlari: {'yoqiq' if cfg.get('indicators', True) else 'o`chiq'}\n"
        f"• Auto-Trade: {'🟢 ON' if cfg.get('auto_trade') else '🔴 OFF'}\n"
        f"• Risk: {fmt_usd(risk_of(cfg))}\n"
        f"• Jami: {cfg.get('total_r', 0.0):+.2f}R | Aktiv: {len(cfg.get('active_signals', []))} ta"
    )


def signals_text(cfg):
    act = cfg.get("active_signals", [])
    if not act:
        return "📭 Aktiv signal yo'q."
    lines = [f"📌 AKTIV SIGNALLAR ({len(act)} ta)"]
    for x in act:
        be = "BE ✅" if x.get("be_moved") else "BE ❌"
        lines.append(
            f"• {x.get('pair')} {x.get('side')} | Entry: {x.get('entry')} | SL: {x.get('sl')} | TP: {x.get('tp')} ({x.get('rr')}R) | {be}\n   BE zona: {x.get('be_level', '-')}\n   Asos: {' + '.join(x.get('strategies', [])) or '-'} ({x.get('confirmations', '?')} tasdiq){' ⭐' if x.get('strong') else ''}"
        )
    return "\n".join(lines)


def strat_stats_text(cfg):
    ss = cfg.get("strat_stats", {})
    if not ss:
        return "\n\n🧠 Strategiyalar bo'yicha: hali yopilgan signal yo'q."
    lines = ["\n\n🧠 Strategiyalar bo'yicha (butun davr)"]
    for name in [k.upper() for k in ALL_KEYS]:
        st = ss.get(name)
        if not st:
            lines.append(f"• {name}: signal yo'q")
            continue
        n = st["tp"] + st["sl"] + st["be"]
        dec = st["tp"] + st["sl"]
        wr = f"{st['tp'] / dec * 100:.0f}%" if dec else "-"
        lines.append(f"• {name}: {n} ta | +{st['tp']} TP | {st['be']} BE | -{st['sl']} SL | {st['r']:+.2f}R | WR {wr}")
    lines.append("(birlashgan signal har bir ishtirokchi strategiyaga yoziladi; WR = TP/(TP+SL))")
    return "\n".join(lines)


def results_text(cfg):
    res = cfg.get("closed_results", [])
    w = sum(1 for x in res if x.get("outcome") == "TP")
    l = sum(1 for x in res if x.get("outcome") == "SL")
    b = sum(1 for x in res if x.get("outcome") == "BE")
    lines = [
        f"📈 NATIJALAR\n• Umumiy R: {cfg.get('total_r', 0.0):+.2f}R\n"
        f"• Aktiv: {len(cfg.get('active_signals', []))} ta\n"
        f"• Oxirgi {len(res)} ta: +{w} TP | {b} BE | -{l} SL"
    ]
    for x in reversed(res[-8:]):
        lines.append(f"• {x['pair']} — {x['outcome']}: {float(x['r']):+.2f}R {x.get('strat', '')}".rstrip())
    return "\n".join(lines) + strat_stats_text(cfg)


# ---------------- veb-ilova ----------------
WEBAPP_HTML = r'''<!doctype html>
<html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<title>MTrade panel</title>
<style>
:root{--bg:var(--tg-theme-bg-color,#0f1115);--tx:var(--tg-theme-text-color,#e8eaed);--hint:var(--tg-theme-hint-color,#8b93a1);--card:var(--tg-theme-secondary-bg-color,#1a1d24);--btn:var(--tg-theme-button-color,#3b82f6);--btx:var(--tg-theme-button-text-color,#fff);--g:#22c55e;--r:#ef4444}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.4 system-ui,sans-serif;padding:12px 12px 40px}
h1{font-size:18px;margin:4px 0 10px}
.tabs{display:flex;gap:6px;margin-bottom:12px}.tabs button{flex:1;padding:9px;border:0;border-radius:10px;background:var(--card);color:var(--hint);font-size:14px}
.tabs button.on{background:var(--btn);color:var(--btx)}
.card{background:var(--card);border-radius:12px;padding:12px;margin-bottom:10px}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 0}
.hint{color:var(--hint);font-size:13px}.buy{color:var(--g);font-weight:600}.sell{color:var(--r);font-weight:600}
.pos{color:var(--g)}.neg{color:var(--r)}
input[type=number]{width:90px;padding:7px;border-radius:8px;border:1px solid #555;background:var(--bg);color:var(--tx);text-align:right}
input[type=text]{width:140px;padding:7px;border-radius:8px;border:1px solid #555;background:var(--bg);color:var(--tx);text-align:right}
.days{display:flex;justify-content:space-between;padding:6px 0}.days label{display:flex;flex-direction:column;align-items:center;gap:4px;font-size:13px;color:var(--hint)}
.sw{position:relative;width:46px;height:26px;flex:none}.sw input{opacity:0;width:0;height:0}
.sw span{position:absolute;inset:0;background:#555;border-radius:26px;transition:.2s}
.sw span:before{content:"";position:absolute;height:20px;width:20px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.2s}
.sw input:checked+span{background:var(--g)}.sw input:checked+span:before{transform:translateX(20px)}
.btn{width:100%;padding:11px;border:0;border-radius:10px;background:var(--btn);color:var(--btx);font-size:15px}
.btn.red{background:var(--r)}table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:6px 4px;text-align:right}td:first-child,th:first-child{text-align:left}th{color:var(--hint);font-weight:500}
.err{color:var(--r)}
</style></head><body>
<div id="app"><p class="hint">Yuklanmoqda...</p></div>
<script>
const tg=window.Telegram&&window.Telegram.WebApp; if(tg){tg.ready();tg.expand();}
const H={"X-Init-Data":tg?tg.initData:"","Content-Type":"application/json"};
let S=null,tab="home";
const app=()=>document.getElementById("app");
const esc=t=>String(t).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]||"&quot;"));
const sg=n=>(n>0?"+":"")+Number(n).toFixed(2);
async function load(){
  try{
    const r=await fetch("/api/state",{headers:H});
    if(r.status===401){app().innerHTML="<p class=err>Ruxsat yo'q. Panelni faqat admin, Telegram ichidan ocha oladi.</p>";return;}
    S=await r.json();render();
  }catch(e){app().innerHTML="<p class=err>Ulanish xatosi. Qayta urinib ko'ring.</p>";}
}
async function post(path,body){
  const r=await fetch(path,{method:"POST",headers:H,body:JSON.stringify(body||{})});
  const j=await r.json().catch(()=>({}));
  if(!r.ok&&tg&&tg.showAlert)tg.showAlert(j.msg||"Xato");
  await load();
}
const setv=(k,v)=>post("/api/set",{key:k,value:v});
function clearSig(){ if(confirm("Barcha aktiv signallar tozalansinmi?"))post("/api/clear_signals"); }
function sigCard(x){
  const side=x.side==="BUY"?"buy":"sell";
  return `<div class="card"><div class="row"><b>${esc(x.pair)} <span class="${side}">${esc(x.side)}</span>${x.strong?" ⭐":""}</b><span class="hint">${x.be_moved?"BE ✅":"BE ❌"}</span></div>
  <div class="row"><span class="hint">Entry</span><b>${esc(x.entry)}</b></div>
  <div class="row"><span class="hint">SL</span><b class="neg">${esc(x.sl)}</b></div>
  <div class="row"><span class="hint">TP</span><b class="pos">${esc(x.tp)}</b></div>
  ${x.be_level?`<div class="row"><span class="hint">BE zona</span><b>${esc(x.be_level)}</b></div>`:""}
  <div class="hint">${esc((x.strategies||[]).join(" + "))} | ${esc(x.confirmations||"?")} tasdiq | ${esc(x.rr)}R</div></div>`;
}
function home(){
  let h=`<div class="card"><div class="row"><span class="hint">Jami natija</span><b class="${S.total_r>=0?"pos":"neg"}">${sg(S.total_r)}R</b></div>
  <div class="row"><span class="hint">Aktiv signallar</span><b>${S.active.length}</b></div>
  <div class="row"><span class="hint">Yoqilgan strategiyalar</span><b>${S.all_keys.filter(k=>S.strategies[k]).length}/${S.all_keys.length}</b></div>
  <div class="row"><span class="hint">Yoqilgan juftliklar</span><b>${S.enabled_pairs.join(", ")}</b></div></div>`;
  h+=S.active.length?S.active.map(sigCard).join(""):"<p class=hint>Aktiv signal yo'q.</p>";
  if(S.active.length)h+="<button class='btn red' onclick='clearSig()'>Aktiv signallarni tozalash</button>";
  return h;
}
function results(){
  const ss=S.strat_stats;let rows="";
  S.all_keys.forEach(k=>{const n=k.toUpperCase(),t=ss[n];
    if(!t){rows+=`<tr><td>${n}</td><td colspan="3" class="hint">signal yo'q</td></tr>`;return;}
    const dec=t.tp+t.sl,wr=dec?Math.round(t.tp/dec*100)+"%":"-";
    rows+=`<tr><td>${n}</td><td>${t.tp}/${t.be}/${t.sl}</td><td class="${t.r>=0?"pos":"neg"}">${sg(t.r)}R</td><td>${wr}</td></tr>`;});
  let h=`<div class="card"><b>Strategiyalar bo'yicha</b><table><tr><th></th><th>TP/BE/SL</th><th>R</th><th>WR</th></tr>${rows}</table>
  <div class="hint" style="margin-top:6px">WR = TP/(TP+SL). Birlashgan signal har ishtirokchiga yoziladi.</div></div>`;
  h+="<div class=card><b>Oxirgi natijalar</b>";
  h+=S.results.length?S.results.slice().reverse().map(x=>`<div class="row"><span>${esc(x.pair)} <span class="hint">${esc(x.strat||"")}</span></span><b class="${x.r>0?"pos":x.r<0?"neg":""}">${esc(x.outcome)} ${sg(x.r)}R</b></div>`).join(""):"<p class=hint>Hali yo'q.</p>";
  return h+"</div>";
}
const sw=(on,fn)=>`<label class="sw"><input type="checkbox" ${on?"checked":""} onchange="${fn}"><span></span></label>`;
const num=(k,step)=>`<input type="number" step="${step}" value="${S.settings[k]}" onchange="setv('${k}',this.value)">`;
const DN=["Du","Se","Ch","Pa","Ju","Sh","Ya"];
function settings(){
  let h="<div class=card><b>Strategiyalar</b>";
  S.all_keys.forEach(k=>{h+=`<div class="row"><span>${esc(S.desc[k])}</span>${sw(S.strategies[k],`setv('strat:${k}',this.checked)`)}</div>`;});
  h+="</div><div class=card><b>Juftliklar</b>";
  S.pairs.forEach(p=>{h+=`<div class="row"><span>${esc(p)}</span>${sw(S.enabled_pairs.includes(p),`setv('pair:${p}',this.checked)`)}</div>`;});
  h+="<div class=hint>Kamida 1 ta juftlik yoqilgan qoladi. O'chirilgan juftlik skanerlanmaydi.</div>";
  h+="</div><div class=card><b>Umumiy</b>";
  h+=`<div class="row"><span>Indikator tasdiqlari</span>${sw(S.settings.indicators,"setv('indicators',this.checked)")}</div>`;
  h+=`<div class="row"><span>H1 trend filtri (qarshi trend bloklanadi)</span>${sw(S.settings.h1_filter,"setv('h1_filter',this.checked)")}</div>`;
  h+=`<div class="row"><span>Min tasdiq (jami)</span>${num("min_confirmations",1)}</div>`;
  h+=`<div class="row"><span>Min RR</span>${num("min_rr",0.1)}</div>`;
  h+=`<div class="row"><span>Max RR (≤ 4.0)</span>${num("max_rr",0.1)}</div>`;
  h+=`<div class="row"><span>Min stop (ATR)</span>${num("min_stop_atr",0.1)}</div>`;
  h+=`<div class="row"><span>BE zonasi (TP yo'li ulushi)</span>${num("be_frac",0.1)}</div>`;
  h+=`<div class="row"><span>BE da yopiladigan ulush</span>${num("partial",0.1)}</div>`;
  h+=`<div class="row"><span>Yangi signal oralig'i (s)</span>${num("check_interval_sec",30)}</div>`;
  h+=`<div class="row"><span>TP/SL kuzatuv oralig'i (s)</span>${num("track_interval_sec",30)}</div>`;
  h+=`<div class="hint">${esc(S.est)}</div></div>`;
  h+="<div class=card><b>Vaqt</b>";
  h+=`<div class="row"><span>Soat oynalari yoqilsin (o'chiq = 24 soat)</span>${sw(!S.settings.all_sessions,"setv('all_sessions',!this.checked)")}</div>`;
  h+=`<div class="row"><span>Oynalar (UTC, masalan 07-10,12-16)</span><input type="text" value="${esc(S.settings.windows)}" onchange="setv('windows',this.value)"></div>`;
  h+=`<div class="hint">Signal beriladigan kunlar (UTC):</div><div class="days">${DN.map((n,i)=>`<label><input type="checkbox" ${(S.settings.trade_days||[]).includes(i+1)?"checked":""} onchange="setv('day:${i+1}',this.checked)">${n}</label>`).join("")}</div></div>`;
  return h;
}
function render(){
  const act=document.activeElement;
  if(act&&act.tagName==="INPUT"&&(act.type==="number"||act.type==="text"))return;
  const body=tab==="home"?home():tab==="res"?results():settings();
  app().innerHTML=`<h1>📡 MTrade</h1><div class="tabs">
  <button class="${tab==="home"?"on":""}" onclick="tab='home';render()">Holat</button>
  <button class="${tab==="res"?"on":""}" onclick="tab='res';render()">Natijalar</button>
  <button class="${tab==="set"?"on":""}" onclick="tab='set';render()">Sozlamalar</button></div>${body}`;
}
load();setInterval(load,30000);
</script></body></html>'''


def verify_init(init_data):
    """Telegram Web App initData imzosini tekshiradi. Qaytaradi: foydalanuvchi id yoki None."""
    try:
        d = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        h = d.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        secret = hmac.new(b"WebAppData", TOKEN.encode("utf-8"), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
        if not h or not hmac.compare_digest(calc, h):
            return None
        if time.time() - int(d.get("auth_date", "0")) > 86400:
            return None
        return json.loads(d.get("user", "{}")).get("id")
    except Exception:
        return None


def web_state():
    cfg = CFG_REF or {}
    for _ in range(3):
        try:
            return json.loads(json.dumps({
                "settings": {k: cfg.get(k) for k in ("min_rr", "max_rr", "min_confirmations", "min_stop_atr",
                                                     "check_interval_sec", "track_interval_sec", "indicators",
                                                     "all_sessions", "be_frac", "partial", "h1_filter",
                                                     "windows", "trade_days")},
                "pairs": PAIRS,
                "enabled_pairs": enabled_pairs(cfg),
                "strategies": cfg.get("strategies", {}),
                "all_keys": ALL_KEYS,
                "desc": DESC,
                "active": [{k: x.get(k) for k in ("pair", "side", "entry", "sl", "tp", "rr", "strategies",
                                                  "confirmations", "be_moved", "strong", "be_level")}
                           for x in cfg.get("active_signals", [])],
                "results": cfg.get("closed_results", []),
                "strat_stats": cfg.get("strat_stats", {}),
                "total_r": cfg.get("total_r", 0.0),
                "est": iv_text(cfg),
            }))
        except Exception:
            time.sleep(0.05)
    return {}


def web_set(key, value):
    cfg = CFG_REF
    nums = {"min_rr": (0.5, 4.0, float), "max_rr": (1.0, 4.0, float), "min_stop_atr": (0.0, 5.0, float),
            "min_confirmations": (1, 20, int),
            "check_interval_sec": (60, 3600, int), "track_interval_sec": (60, 3600, int),
            "be_frac": (0.2, 0.9, float), "partial": (0.0, 0.9, float)}
    try:
        if key in nums:
            lo, hi, tp = nums[key]
            v = tp(float(value))
            if not lo <= v <= hi:
                return False, f"Qiymat {lo}-{hi} oralig'ida bo'lsin"
            err = validate_rr(cfg, key, v)
            if err:
                return False, err
            cfg[key] = round(v, 2) if tp is float else v
        elif key in ("indicators", "all_sessions", "h1_filter"):
            cfg[key] = bool(value)
        elif key == "windows":
            w = parse_windows(value)
            if not w:
                return False, "Format: 07-10,12-16 (UTC soat)"
            cfg[key] = fmt_windows(w)
        elif isinstance(key, str) and key.startswith("day:") and key[4:] in list("1234567"):
            d = int(key[4:])
            days = set(cfg.get("trade_days") or [])
            days.add(d) if value else days.discard(d)
            cfg["trade_days"] = sorted(days)
        elif isinstance(key, str) and key.startswith("pair:") and key[5:] in PAIRS:
            ok, msg = set_pair(cfg, key[5:], bool(value))
            if not ok:
                return False, msg
        elif isinstance(key, str) and key.startswith("strat:") and key[6:] in ALL_KEYS:
            cfg.setdefault("strategies", {})[key[6:]] = bool(value)
        else:
            return False, "Noma'lum sozlama"
    except (TypeError, ValueError):
        return False, "Noto'g'ri qiymat"
    save_cfg(cfg)
    return True, "ok"


class WebHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _admin(self):
        uid = verify_init(self.headers.get("X-Init-Data", ""))
        return uid is not None and is_admin(uid)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(200, WEBAPP_HTML, "text/html")
        if path == "/health":
            return self._send(200, "ok", "text/plain")
        if path == "/api/state":
            if not self._admin():
                return self._json(401, {"error": "auth"})
            return self._json(200, web_state())
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._admin():
            return self._json(401, {"ok": False, "msg": "Ruxsat yo'q"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
        except Exception:
            return self._json(400, {"ok": False, "msg": "Noto'g'ri so'rov"})
        path = self.path.split("?")[0]
        if path == "/api/set":
            ok, msg = web_set(data.get("key"), data.get("value"))
            return self._json(200 if ok else 400, {"ok": ok, "msg": msg})
        if path == "/api/clear_signals":
            CFG_REF["active_signals"] = []
            save_cfg(CFG_REF)
            return self._json(200, {"ok": True})
        self._json(404, {"ok": False})


def web_url():
    u = os.getenv("WEBAPP_URL", "").strip()
    if not u and os.getenv("RAILWAY_PUBLIC_DOMAIN"):
        u = "https://" + os.getenv("RAILWAY_PUBLIC_DOMAIN").strip()
    return u


def start_web():
    port = os.getenv("PORT", "").strip()
    if not port.isdigit():
        logging.info("PORT yo'q, veb-ilova o'chiq")
        return
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", int(port)), WebHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        logging.info("Veb-ilova serveri ishga tushdi, port %s", port)
    except Exception as e:
        logging.warning("Veb-ilova ishga tushmadi: %s", e)
        return
    url = web_url()
    if url and ADMIN_ID:
        tg_post("setChatMenuButton", {"chat_id": ADMIN_ID, "menu_button": {
            "type": "web_app", "text": "📱 Panel", "web_app": {"url": url}}})


def send_app_button(cid):
    url = web_url()
    if not url:
        send_msg(cid, "Veb-ilova manzili yo'q. Railway: Settings → Networking → Generate Domain, so'ng botni qayta ishga tushiring.", KB)
        return
    tg_post("sendMessage", {"chat_id": str(cid), "text": "📱 Boshqaruv paneli",
                            "reply_markup": {"inline_keyboard": [[{"text": "Ochish", "web_app": {"url": url}}]]}})


def read_self():
    with open(MAIN_PATH, "r", encoding="utf-8") as f:
        return f.read()


# ---------------- Telegram buyruqlari ----------------
def handle_updates(cfg, last_id):
    global CUR_UPD
    q = {"timeout": 1, "allowed_updates": json.dumps(["message", "callback_query"])}
    if last_id is not None:
        q["offset"] = last_id + 1
    data = get_json(f"https://api.telegram.org/bot{TOKEN}/getUpdates?" + urllib.parse.urlencode(q))
    if not data.get("ok"):
        return last_id
    for item in data.get("result", []):
        if isinstance(item.get("update_id"), int):
            last_id = item["update_id"]
            CUR_UPD = last_id
        if item.get("callback_query"):
            try:
                handle_callback(cfg, item["callback_query"])
            except Exception as e:
                logging.warning("Callback err: %s", e)
            continue
        msg = item.get("message") or {}
        text = (msg.get("text") or msg.get("caption") or "").strip()
        doc = msg.get("document") or {}
        cid = str((msg.get("chat") or {}).get("id", "")).strip()
        if not cid:
            continue
        low = text.lower()
        admin = is_admin(cid)
        is_py_doc = bool(doc.get("file_id")) and str(doc.get("file_name", "")).lower().endswith(".py")

        cmd = low.split()[0].split("@")[0] if low else ""

        if cmd in ("/buy", "/sell"):
            if admin and not doc:
                manual_signal(cid, text, cfg)
            elif not admin:
                send_msg(cid, "⛔ Faqat admin uchun.", KB)
        elif low.startswith("/start"):
            send_msg(cid, "Assalomu alaykum! MTrade botiga xush kelibsiz.\nMenyudan bo'lim tanlang:", KB)
        elif low.startswith("/results") or (not low.startswith("/") and "natijalar" in low):
            send_msg(cid, results_text(cfg), KB)
        elif low.startswith("/status") or (not low.startswith("/") and "holat" in low):
            send_msg(cid, status_text(cfg), KB)
        elif low.startswith("/help") or (not low.startswith("/") and "yordam" in low):
            send_msg(cid, "ℹ️ Yordam\n• 📈 Natijalar (/results)\n• 📊 Holat (/status)", KB)
        elif low.startswith("/app") and admin:
            send_app_button(cid)
        elif (low.startswith("/risk") or (not low.startswith("/") and low.strip() in ("💰 risk", "risk"))) and admin:
            parts = text.split()
            if low.startswith("/risk") and len(parts) >= 2:
                v = parse_risk(parts[1])
                if v is None:
                    send_msg(cid, f"❌ Risk {fmt_usd(RISK_MIN)} - {fmt_usd(RISK_MAX)} oralig'ida bo'lsin. Namuna: /risk 200", KB)
                else:
                    cfg["risk_usd"] = v
                    save_cfg(cfg)
                    send_msg(cid, f"✅ Risk: {fmt_usd(v)} (keyingi signallar uchun)\n\nTaxminiy misollar:\n{risk_examples(cfg)}", KB)
            else:
                send_risk_panel(cid, cfg)
        elif (low.startswith("/autotrade") or low.startswith("/auto") or
              (not low.startswith("/") and "auto-trade" in low)) and admin:
            parts = low.split()
            if low.startswith("/auto") and len(parts) == 2 and parts[1] in ("on", "off"):
                cfg["auto_trade"] = parts[1] == "on"
                save_cfg(cfg)
                send_msg(cid, trade_text(cfg), KB)
            else:
                send_trade_panel(cid, cfg)
        elif cmd == "/pairs" and admin:
            send_msg(cid, pairs_text(cfg), KB)
        elif cmd == "/pair" and admin:
            send_msg(cid, pair_command(cfg, text), KB)
        elif low.startswith("/vps_test") and admin:
            ok, info = vps_health()
            send_msg(cid, f"{'✅ VPS javob berdi' if ok else '❌ VPS ulanmadi'}: {info}", KB)
        elif low.startswith("/admin"):
            if not admin:
                send_msg(cid, "⛔ Faqat admin uchun.", KB)
            else:
                send_msg(
                    cid,
                    f"🛠 ADMIN PANEL\n\n{status_text(cfg)}\n\nBuyruqlar:\n/set_rr 2.0 (min RR)\n/set_maxrr 4.0 (max RR ≤ 4)\n/app (veb-panel)\n/risk 200 (savdo riski, $)\n/autotrade on|off\n/pairs (juftliklar holati)\n/pair btcusd on|off (juftlikni yoqish/o`chirish)\n/vps_test\n/buy | /sell [risk] yoki <symbol risk sl_pip tp_pip>\n/set_conf 3\n/set_be 0.5\n/set_partial 0.5\n/set_interval 300\n/set_track 120\n/set_minstop 1.0\n/h1 on|off (H1 trend filtri)\n/set_hours 07-10,12-16 (UTC oynalar)\n/set_days 1-5 (1=Du ... 7=Ya)\n/ind on|off\n/strategies\n/strategy <nom|all> on|off\n/sessions all | killzone\n/signals\n/clear_signals\n/reset_r\n/get_code (zip)\n/set_code <kod> (yoki .py fayl; strategiya fayli nomi bilan yuborilsa o'sha fayl almashadi)\n/add_strategy (yangi strategiya .py faylini caption bilan yuboring)\n/add_func <kod>\n/replace\neski\n---\nyangi\n/rollback [fayl_nomi]",
                    KB,
                )
        elif low.startswith("/get_code") and admin:
            send_code_file(cid)
        elif low.startswith("/set_rr") and admin:
            try:
                v = round(float(text.split(maxsplit=1)[1].replace(",", ".")), 2)
                err = validate_rr(cfg, "min_rr", v)
                if err:
                    send_msg(cid, f"❌ {err}", KB)
                else:
                    cfg["min_rr"] = v
                    save_cfg(cfg)
                    send_msg(cid, f"✅ Min RR: {cfg['min_rr']}R", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_rr 2.0", KB)
        elif low.startswith("/set_maxrr") and admin:
            try:
                v = round(float(text.split(maxsplit=1)[1].replace(",", ".")), 2)
                err = validate_rr(cfg, "max_rr", v)
                if err:
                    send_msg(cid, f"❌ {err}", KB)
                else:
                    cfg["max_rr"] = v
                    save_cfg(cfg)
                    send_msg(cid, f"✅ Max RR: {cfg['max_rr']}R (faqat YANGI signallar uchun)", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_maxrr 4.0 (1.0 - 4.0)", KB)
        elif low.startswith("/set_conf") and admin:
            try:
                cfg["min_confirmations"] = int(text.split(maxsplit=1)[1])
                save_cfg(cfg)
                send_msg(cid, f"✅ Min tasdiq: {cfg['min_confirmations']}", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_conf 3", KB)
        elif low.startswith("/set_hours") and admin:
            w = parse_windows(text.split(maxsplit=1)[1]) if len(text.split()) > 1 else None
            if w:
                cfg["windows"], cfg["all_sessions"] = fmt_windows(w), False
                save_cfg(cfg)
                send_msg(cid, f"✅ Vaqt oynalari (UTC): {cfg['windows']} — yoqildi", KB)
            else:
                send_msg(cid, "Namuna: /set_hours 07-10,12-16 (UTC). 22-02 = tundan oshib o'tadi. 24 soat uchun: /sessions all", KB)
        elif low.startswith("/set_days") and admin:
            d = parse_days(text.split(maxsplit=1)[1]) if len(text.split()) > 1 else None
            if d:
                cfg["trade_days"] = d
                save_cfg(cfg)
                send_msg(cid, f"✅ Kunlar: {days_text(cfg)}", KB)
            else:
                send_msg(cid, "Namuna: /set_days 1-5 yoki /set_days 1,2,3,5 (1=Du ... 7=Ya)", KB)
        elif low.startswith("/h1") and admin:
            parts = low.split()
            if len(parts) == 2 and parts[1] in ("on", "off"):
                cfg["h1_filter"] = (parts[1] == "on")
                save_cfg(cfg)
                send_msg(cid, f"✅ H1 trend filtri: {parts[1]}", KB)
            else:
                send_msg(cid, "Namuna: /h1 on yoki /h1 off", KB)
        elif low.startswith("/sessions") and admin:
            m = text.split(maxsplit=1)[1].strip().lower() if len(text.split()) > 1 else ""
            if m in ("all", "killzone"):
                cfg["all_sessions"] = (m == "all")
                save_cfg(cfg)
                send_msg(cid, f"✅ Rejim: {'24 soat' if m == 'all' else 'oynalar ' + str(cfg.get('windows'))}", KB)
            else:
                send_msg(cid, "Namuna: /sessions all yoki /sessions killzone (oynalar: /set_hours)", KB)
        elif (low.startswith("/set_interval") or low.startswith("/set_track")) and admin:
            key = "check_interval_sec" if low.startswith("/set_interval") else "track_interval_sec"
            try:
                cfg[key] = max(60, int(text.split(maxsplit=1)[1]))
                save_cfg(cfg)
                send_msg(cid, f"✅ {key}: {cfg[key]}s\n{iv_text(cfg)}", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_interval 300 (yangi signal) yoki /set_track 120 (TP/SL kuzatuv). Eng kami 60 s.", KB)
        elif (low.startswith("/set_be") or low.startswith("/set_partial")) and admin:
            key, lo_, hi_ = ("be_frac", 0.2, 0.9) if low.startswith("/set_be") else ("partial", 0.0, 0.9)
            try:
                v = float(text.split(maxsplit=1)[1].replace(",", "."))
                v = v / 100 if v > 1 else v
                if not lo_ <= v <= hi_:
                    raise ValueError
                cfg[key] = round(v, 2)
                save_cfg(cfg)
                send_msg(cid, f"✅ {key}: {cfg[key]} (faqat YANGI signallar uchun)", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_be 0.5 (BE zonasi TP yo'lining yarmida) | /set_partial 0.5 (BE da 50% yopiladi, 0 = yopilmaydi)", KB)
        elif low.startswith("/set_minstop") and admin:
            try:
                cfg["min_stop_atr"] = max(0.0, round(float(text.split(maxsplit=1)[1].replace(",", ".")), 2))
                save_cfg(cfg)
                send_msg(cid, f"✅ Min stop: {cfg['min_stop_atr']} ATR (0 = o'chiq)", KB)
            except Exception:
                send_msg(cid, "Namuna: /set_minstop 1.0", KB)
        elif low.startswith("/ind") and admin:
            parts = low.split()
            if len(parts) == 2 and parts[1] in ("on", "off"):
                cfg["indicators"] = (parts[1] == "on")
                save_cfg(cfg)
                send_msg(cid, f"✅ Indikator tasdiqlari: {parts[1]}", KB)
            else:
                send_msg(cid, "Namuna: /ind on yoki /ind off", KB)
        elif low.startswith("/strategies") and admin:
            send_msg(cid, strategies_text(cfg), KB)
        elif low.startswith("/strategy") and admin:
            parts = low.split()
            if len(parts) == 3 and parts[1] in ALL_KEYS + ["all"] and parts[2] in ("on", "off"):
                keys = ALL_KEYS if parts[1] == "all" else [parts[1]]
                for k in keys:
                    cfg.setdefault("strategies", {})[k] = (parts[2] == "on")
                save_cfg(cfg)
                send_msg(cid, strategies_text(cfg), KB)
            else:
                send_msg(cid, "Namuna: /strategy snr on | /strategy cloud off | /strategy all on", KB)
        elif low.startswith("/signals") and admin:
            send_msg(cid, signals_text(cfg), KB)
        elif low.startswith("/clear_signals") and admin:
            n = len(cfg.get("active_signals", []))
            cfg["active_signals"] = []
            save_cfg(cfg)
            send_msg(cid, f"✅ {n} ta aktiv signal tozalandi.", KB)
        elif low.startswith("/reset_r") and admin:
            cfg["total_r"], cfg["closed_results"], cfg["strat_stats"] = 0.0, [], {}
            save_cfg(cfg)
            send_msg(cid, "✅ R va natijalar tozalandi.", KB)
        elif (low.startswith("/set_code") or low.startswith("/update_code") or low.startswith("/add_strategy") or is_py_doc) and admin:
            if is_py_doc:
                code = download_doc(doc["file_id"])
                path, need = route_file(doc.get("file_name", ""), add=low.startswith("/add_strategy"))
                apply_code(code or "", cfg, cid, path, need)
            elif low.startswith("/add_strategy"):
                send_msg(cid, "Yangi strategiya .py faylini yuboring va caption'ga /add_strategy yozing.", KB)
            else:
                cut = len("/update_code") if low.startswith("/update_code") else len("/set_code")
                apply_code(text[cut:] or "", cfg, cid)
        elif low.startswith("/add_func") and admin:
            extra = text[len("/add_func"):].strip()
            apply_code(read_self().rstrip() + "\n\n\n" + extra + "\n", cfg, cid)
        elif low.startswith("/replace") and admin:
            body = text[len("/replace"):].lstrip("\r\n")
            if "\n---\n" not in body:
                send_msg(cid, "Namuna:\n/replace\neski\n---\nyangi", KB)
            else:
                o, n = body.split("\n---\n", 1)
                cur = read_self()
                if o not in cur:
                    send_msg(cid, "❌ Eski matn topilmadi (faqat signal_bot.py ichida ishlaydi).", KB)
                else:
                    apply_code(cur.replace(o, n, 1), cfg, cid)
        elif low.startswith("/rollback") and admin:
            parts = text.split()
            if len(parts) > 1:
                path, need = route_file(parts[1] if parts[1].endswith(".py") else parts[1] + ".py")
            else:
                path, need = MAIN_PATH, ("def main", "__main__")
            bak = path + ".bak"
            if os.path.exists(bak):
                with open(bak, "r", encoding="utf-8") as f:
                    apply_code(f.read(), cfg, cid, path, need)
            else:
                send_msg(cid, "❌ Zaxira fayl topilmadi.", KB)
        elif text and admin:
            send_msg(cid, "Buyruq tushunilmadi. /admin yoki /help", KB)
    return last_id


def main():
    global CFG_REF
    cfg = load_cfg()
    save_cfg(cfg)
    CFG_REF = cfg
    start_web()
    logging.info("CFG check | TOKEN_len=%d | ADMIN_set=%s | MT5=%s:%s | strategiyalar=%s", len(TOKEN), bool(ADMIN_ID), MT5_HOST, MT5_PORT, ",".join(ALL_KEYS))
    send_msg(
        ADMIN_ID,
        f"📡 EXNESS SIGNAL BOT ISHGA TUSHDI\nJuftliklar: {', '.join(enabled_pairs(cfg))} | RR: {cfg['min_rr']}–{cfg['max_rr']}R | Tasdiq: {cfg['min_confirmations']}\nStrategiyalar: {on_names(cfg)}\nAktiv signallar: {len(cfg.get('active_signals', []))}\nAuto-Trade: {'ON' if cfg.get('auto_trade') else 'OFF'} | Risk: {fmt_usd(risk_of(cfg))}\nAdmin: /admin",
        KB,
    )
    # ishga tushganda eski (navbatda turgan) xabarlarni o'tkazib yuboramiz
    last_id, last_scan, last_track = None, 0.0, 0.0
    d = get_json(f"https://api.telegram.org/bot{TOKEN}/getUpdates?offset=-1&timeout=0")
    res = d.get("result") or []
    if res and isinstance(res[-1].get("update_id"), int):
        last_id = res[-1]["update_id"]
    while True:
        try:
            last_id = handle_updates(cfg, last_id)
            now = time.time()
            if now - last_scan >= int(cfg.get("check_interval_sec", 300)):
                last_scan = last_track = now
                scan_market(cfg)
            elif cfg.get("active_signals") and now - last_track >= int(cfg.get("track_interval_sec", 300)):
                last_track = now
                scan_market(cfg, new_signals=False)  # faqat aktiv signallarni (TP/SL) tekshirish
        except Exception as e:
            logging.warning("Loop err: %s", e)
        time.sleep(2)


if __name__ == "__main__":
    main()
