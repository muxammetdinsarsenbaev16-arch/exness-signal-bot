"""GOLDEN: yetarli impulsdan keyin Fibonacci 50-78.6% (OTE) zonasida reaksiya. TP = impuls yuqorisi / 1.272 (max_rr bilan cheklanadi)."""
from ._common import ema, swings, wide_sl

KEY = "golden"
NAME = "GOLDEN"
ORDER = 60
DEFAULT_ON = True
DESC = "GOLDEN: Fibonacci 50–78.6% (OTE) zonasida tasdiq bilan qaytish"


def detect_buy(cs, a, p):
    N = len(cs)
    min_rr = float(p.get("min_rr", 2.0))
    highs, lows = swings(cs, 2)
    if not highs:
        return None
    ih, H = highs[-1]
    if N - 1 - ih < 3 or ih < N - 60:
        return None
    st = max(0, ih - 40)
    seg = cs[st:ih]
    if len(seg) < 5:
        return None
    il = st + min(range(len(seg)), key=lambda x: seg[x]["low"])
    L = cs[il]["low"]
    R = H - L
    if R < 3 * a or il >= ih - 3:
        return None  # impuls yetarli emas
    f50, f618, f786 = H - 0.5 * R, H - 0.618 * R, H - 0.786 * R
    last = cs[-1]
    price = last["close"]
    after = cs[ih + 1:-1]
    if any(x["close"] < f786 for x in after):
        return None
    rng = last["high"] - last["low"]
    if not (last["low"] <= f50 and last["low"] >= f786 - 0.25 * a):
        return None  # OTE zonasida reaksiya yo'q
    if not (last["close"] > last["open"] and last["close"] > f786 and rng > 0
            and (last["close"] - last["low"]) / rng >= 0.6):
        return None  # tasdiq shami yo'q
    sl = wide_sl(price, min(last["low"], f786) - 0.15 * a, a, p)
    risk = price - sl
    if risk <= 0:
        return None
    tp = next((t for t in (H, H + 0.272 * R) if t > price and (t - price) >= min_rr * risk), None)
    if tp is None:
        return None
    closes = [c["close"] for c in cs]
    reasons = [f"GOLDEN: Fibonacci 50–78.6% (OTE) zonasida reaksiya (impuls {R / a:.1f} ATR)",
               "GOLDEN: tasdiq shami (bullish, yuqorida yopildi)"]
    if last["low"] <= f618:
        reasons.append("GOLDEN: 61.8% darajasiga yetdi")
    if not any(x["low"] <= f50 for x in after):
        reasons.append("GOLDEN: zonaga birinchi qaytish")
    if rng > 0 and (min(last["open"], last["close"]) - last["low"]) >= 0.5 * rng:
        reasons.append("GOLDEN: uzun pastki soya (rad etilish)")
    if R >= 5 * a:
        reasons.append("GOLDEN: impuls katta (≥5 ATR)")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("GOLDEN: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": sl, "tp": tp, "reasons": reasons}
