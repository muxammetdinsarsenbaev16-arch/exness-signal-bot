"""LONDON: London ochilishida Osiyo diapazoni yuqorisini kuchli impuls bilan yorish. TP = RR asosida (engine hisoblaydi)."""
from ._common import ema, hour_of, day_of, wide_sl

KEY = "london"
NAME = "LONDON"
ORDER = 40
DEFAULT_ON = True
DESC = "LONDON: London ochilishida Osiyo diapazonini impuls bilan yorish"


def detect_buy(cs, a, p):
    last = cs[-1]
    day, hr = day_of(last), hour_of(last)
    if not 7 <= hr < 12:
        return None
    asia = [c for c in cs if day_of(c) == day and hour_of(c) < 7]
    if len(asia) < 16:
        return None
    ah, al = max(c["high"] for c in asia), min(c["low"] for c in asia)
    w = ah - al
    if w < 1.5 * a or w > 6 * a:
        return None  # diapazon juda tor yoki juda keng
    after = [c for c in cs if day_of(c) == day and hour_of(c) >= 7]
    start = max(0, len(after) - 3)  # faqat oxirgi 3 sham ichidagi impuls (kechikkan kirishni kesamiz)
    bc, bi = None, None
    for i in range(start, len(after)):
        c = after[i]
        rng = c["high"] - c["low"]
        if (c["close"] > ah + 0.1 * a and c["close"] - c["open"] >= 1.0 * a
                and rng > 0 and (c["high"] - c["close"]) <= 0.3 * rng):
            bc, bi = c, i
            break
    if bc is None:
        return None
    if any(x["close"] > ah + 0.1 * a for x in after[:bi]):
        return None  # birinchi yorib o'tish emas
    price = last["close"]
    if price <= ah or price - ah > 1.5 * a:
        return None  # narx diapazonga qaytgan yoki kirish cho'zilib ketgan
    sl = wide_sl(price, ah - 0.5 * a, a, p)
    closes = [c["close"] for c in cs]
    reasons = ["LONDON: Osiyo diapazoni yuqorisi impuls bilan yorildi (impuls ≥1 ATR)",
               "LONDON: impuls sham yuqorida yopildi"]
    if w <= 3 * a:
        reasons.append("LONDON: Osiyo diapazoni siqilgan (≤3 ATR)")
    if bc["close"] - bc["open"] >= 1.5 * a:
        reasons.append("LONDON: juda kuchli impuls shami (≥1.5 ATR)")
    if hr < 10:
        reasons.append("LONDON: killzone (07-10 UTC)")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("LONDON: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": sl, "tp": None, "rr_target": float(p.get("min_rr", 2.0)) + 0.05, "reasons": reasons}
