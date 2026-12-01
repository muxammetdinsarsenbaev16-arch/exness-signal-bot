"""LEVEL: kechagi kun pasti (PDL) dan bullish qaytish. TP = PDH. (Sozlamada sukut bo'yicha o'chiq.)"""
from ._common import kz_hour, hour_of, day_of, wide_sl

KEY = "level"
NAME = "LEVEL"
ORDER = 70
DEFAULT_ON = False
DESC = "LEVEL: kechagi kun high/low (PDH/PDL) dan qaytish"


def _prev_levels(cs):
    day = day_of(cs[-1])
    days = sorted({day_of(c) for c in cs if day_of(c) < day})
    if not days:
        return None
    pc = [c for c in cs if day_of(c) == days[-1]]
    if len(pc) < 40:
        return None
    return max(c["high"] for c in pc), min(c["low"] for c in pc)


def detect_buy(cs, a, p):
    lv = _prev_levels(cs)
    if not lv:
        return None
    pdh, pdl = lv
    last, prev = cs[-1], cs[-2]
    price = last["close"]
    if pdh - pdl < 2 * a or pdh <= price:
        return None
    if not (last["low"] <= pdl + 0.1 * a and price > pdl and price > last["open"]):
        return None
    if prev["close"] < pdl - 0.5 * a:
        return None
    rng = last["high"] - last["low"]
    reasons = ["LEVEL: kechagi kun pasti (PDL) dan qaytish"]
    if last["low"] < pdl:
        reasons.append("LEVEL: PDL ostidagi stoplar olinib qaytdi (sweep)")
    if rng > 0 and (min(last["open"], last["close"]) - last["low"]) >= 0.5 * rng:
        reasons.append("LEVEL: uzun pastki soya")
    if price - last["open"] >= 0.5 * a:
        reasons.append("LEVEL: kuchli bullish sham")
    if kz_hour(hour_of(last)):
        reasons.append("LEVEL: killzone vaqtida")
    sl = wide_sl(price, min(last["low"], pdl) - 0.25 * a, a, p)
    return {"name": NAME, "sl": sl, "tp": pdh, "reasons": reasons}
