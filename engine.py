"""Signal mexanizmi: strategiyalarni ishga tushirish, SL/TP me'yorlash (min_stop_atr, max_rr), birlashtirish, filtrlar."""
import logging

from strategies import STRATS
from strategies._common import atr, mirror
from indicators import h1_trend_ok, indicator_confirms

# Strategiya matnlari BUY yo'nalishida yoziladi; SELL signal uchun teskari so'zlarga o'giriladi.
FLIP = [
    ("kechagi kun pasti (PDL)", "kechagi kun yuqorisi (PDH)"),
    ("PDL ostidagi", "PDH ustidagi"),
    ("pastki likvidligi", "yuqori likvidligi"),
    ("uzun pastki soya", "uzun yuqori soya"),
    ("bullish", "bearish"),
    ("zona tepasida yopildi", "zona ostida yopildi"),
    ("zona o'rtasidan yuqorida yopildi", "zona o'rtasidan pastda yopildi"),
    ("FVG o'rtasidan yuqorida yopildi", "FVG o'rtasidan pastda yopildi"),
    ("discount zonasida (BUY uchun qulay)", "premium zonasida (SELL uchun qulay)"),
    ("discount zonasida", "premium zonasida"),
    ("talab zonasi", "taklif zonasi"),
    ("Osiyo diapazoni yuqorisi impuls bilan yorildi", "Osiyo diapazoni pasti impuls bilan pastga yorildi"),
    ("impuls sham yuqorida yopildi", "impuls sham pastda yopildi"),
    ("sham yuqorida yopildi", "sham pastda yopildi"),
    ("bullish, yuqorida yopildi", "bearish, pastda yopildi"),
    ("bulutidan yuqorida", "bulutidan pastda"),
    ("yuqoriga kesishdi", "pastga kesishdi"),
    ("bulut yashil (SpanA > SpanB)", "bulut qizil (SpanA < SpanB)"),
    ("Tenkan Kijun ustida", "Tenkan Kijun ostida"),
    ("26 sham oldingidan yuqori", "26 sham oldingidan pastroq"),
    ("kanal yuqorisi yorildi", "kanal pasti pastga yorildi"),
    ("Fibonacci 50–78.6% (OTE) zonasida", "Fibonacci 50–78.6% (OTE) zonasida"),
]


def flip_text(t):
    for old, new in FLIP:
        t = t.replace(old, new)
    return t


def strat_params(cfg):
    min_rr = float(cfg.get("min_rr", 2.0))
    max_rr = min(4.0, float(cfg.get("max_rr", 4.0)))
    return {"min_rr": min_rr, "max_rr": max(max_rr, min_rr),
            "min_stop_atr": float(cfg.get("min_stop_atr", 1.0) or 0.0)}


def build_setup(pair, side, entry, sl, tp, name, reasons, dt, min_rr):
    dec = 2 if "XAU" in pair else 5
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    if side == "BUY" and not (sl < entry < tp):
        return None
    if side == "SELL" and not (tp < entry < sl):
        return None
    rr = abs(tp - entry) / risk
    if rr + 1e-9 < min_rr:
        return None
    return {"pair": pair, "side": side, "entry": round(entry, dec), "sl": round(sl, dec), "tp": round(tp, dec),
            "rr": round(rr, 2), "strategies": [name], "reasons": list(reasons), "confirmations": len(reasons),
            "be_moved": False, "opened": dt}


def run_both(mod, pair, cs, p):
    """Bitta strategiyani BUY va (oynalangan narxda) SELL uchun ishga tushiradi.
    Majburiy me'yorlar: SL >= min_stop_atr*ATR, TP <= max_rr, RR >= min_rr."""
    out = []
    a = atr(cs, 14)
    if a <= 0:
        return out
    for side, data, sgn in (("BUY", cs, 1), ("SELL", mirror(cs), -1)):
        r = mod.detect_buy(data, a, p)
        if not r:
            continue
        price = data[-1]["close"]
        sl = r["sl"]
        ms = p["min_stop_atr"] * a
        if ms > 0 and price - sl < ms:
            sl = price - ms
        risk = price - sl
        if risk <= 0:
            continue
        tp = r.get("tp")
        if tp is None:
            tp = price + float(r.get("rr_target", p["min_rr"] + 0.05)) * risk
        tp = min(tp, price + p["max_rr"] * risk)
        reasons = r["reasons"] if side == "BUY" else [flip_text(x) for x in r["reasons"]]
        st = build_setup(pair, side, sgn * price, sgn * sl, sgn * tp, r["name"], reasons, cs[-1]["dt"], p["min_rr"])
        if st:
            out.append(st)
    return out


def combine(setups, min_conf):
    """Bir tomondagi barcha strategiyalar tasdiqlari qo'shiladi. Jami tasdiq min_conf dan kam bo'lsa signal yo'q."""
    if not setups:
        return None
    tot = {"BUY": 0, "SELL": 0}
    for st in setups:
        tot[st["side"]] += st["confirmations"]
    if tot["BUY"] == tot["SELL"]:
        return None
    side = "BUY" if tot["BUY"] > tot["SELL"] else "SELL"
    if tot[side] < min_conf:
        return None
    grp = [st for st in setups if st["side"] == side]
    merged = dict(max(grp, key=lambda st: st["confirmations"]))
    merged["strategies"], merged["reasons"] = [], []
    for st in grp:
        merged["strategies"] += [x for x in st["strategies"] if x not in merged["strategies"]]
        merged["reasons"] += st["reasons"]
    merged["confirmations"] = len(merged["reasons"])
    return merged


def find_all(pair, cs, cfg):
    if len(cs) < 40:
        return None
    p = strat_params(cfg)
    enabled = cfg.get("strategies", {})
    setups = []
    for mod in STRATS:
        if enabled.get(mod.KEY, getattr(mod, "DEFAULT_ON", True)):
            try:
                setups += run_both(mod, pair, cs, p)
            except Exception as e:
                logging.warning("Strategy %s err: %s", mod.KEY, e)
    if cfg.get("h1_filter", True):  # qat'iy filtr: H1 ga qarshi setuplar umuman olib tashlanadi
        try:
            setups = [s for s in setups if h1_trend_ok(cs, s["side"])]
        except Exception as e:
            logging.warning("H1 filter err: %s", e)
            return None
    m = combine(setups, 1)
    if not m:
        return None
    m["strong"] = False
    m["entry_dt"], m["e_hi"], m["e_lo"] = cs[-1]["dt"], cs[-1]["high"], cs[-1]["low"]
    f = min(0.9, max(0.2, float(cfg.get("be_frac", 0.5))))
    pt = min(0.9, max(0.0, float(cfg.get("partial", 0.5))))
    m["be_frac"], m["partial"] = f, pt
    m["be_level"] = round(m["entry"] + (m["tp"] - m["entry"]) * f, 2 if "XAU" in pair else 5)
    if cfg.get("indicators", True) or cfg.get("h1_filter", True):
        try:
            extra, m["strong"] = indicator_confirms(cs, m["side"])
            if cfg.get("indicators", True):
                m["reasons"] += extra
        except Exception as e:
            logging.warning("Indicator err: %s", e)
    m["confirmations"] = len(m["reasons"])
    if m["confirmations"] < int(cfg.get("min_confirmations", 3)):
        return None
    return m


def outcomes(sig):
    """R hisob-kitobi (1R = boshlang'ich risk). BE zonasida pozitsiyaning p qismi yopiladi,
    qolgani SL=entry bilan TP gacha ketadi."""
    rr = float(sig.get("rr", 2.0))
    f = float(sig.get("be_frac", 0.5))
    p = float(sig.get("partial", 0.0))
    part = p * f * rr
    return {"tp": round(part + (1 - p) * rr, 2), "be": round(part, 2), "partial": round(part, 2)}
