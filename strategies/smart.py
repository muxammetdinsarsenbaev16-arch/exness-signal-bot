"""SMART: BOS hosil qilgan, hali buzilmagan order block (talab zonasi) ga birinchi retest. SL = blok ortida."""
from ._common import ema, wide_sl

KEY = "smart"
NAME = "SMART"
ORDER = 50
DEFAULT_ON = True
DESC = "SMART: order block + BOS, buzilmagan zonaga birinchi retest"


def detect_buy(cs, a, p):
    N = len(cs)
    last = cs[-1]
    if N < 30:
        return None
    pick = None
    for i in range(N - 8, max(12, N - 46), -1):
        c = cs[i]
        if c["close"] >= c["open"]:
            continue  # order block - bearish sham
        if cs[i + 1]["close"] <= cs[i + 1]["open"]:
            continue  # impuls bullish shamdan boshlanishi kerak
        top = max(x["close"] for x in cs[i + 1:i + 4])
        if top - c["high"] < 1.2 * a:
            continue
        if top <= max(x["high"] for x in cs[max(0, i - 10):i]):
            continue  # BOS yo'q
        zlow, zhigh = c["low"], c["open"]
        after = cs[i + 4:-1]
        if any(x["close"] < zlow for x in after) or any(x["low"] <= zhigh for x in after):
            continue  # zona buzilgan yoki allaqachon ishlatilgan (birinchi retest emas)
        mid = (zlow + zhigh) / 2
        if last["low"] <= zhigh and last["close"] > mid and last["close"] > last["open"]:
            pick = (i, zlow, zhigh, top - c["high"])
            break
    if not pick:
        return None
    i, zlow, zhigh, disp = pick
    price = last["close"]
    tp = max(x["high"] for x in cs[i + 1:])
    if tp <= price:
        return None
    closes = [c["close"] for c in cs]
    rng = last["high"] - last["low"]
    reasons = ["SMART: order block (talab zonasi) + BOS", "SMART: zonaga birinchi qaytish (retest)",
               "SMART: tasdiq shami zona o'rtasidan yuqorida yopildi"]
    if last["close"] > zhigh:
        reasons.append("SMART: sham zona tepasida yopildi")
    if disp >= 2 * a:
        reasons.append("SMART: impuls juda kuchli (≥2 ATR)")
    if rng > 0 and (min(last["open"], last["close"]) - last["low"]) >= 0.5 * rng:
        reasons.append("SMART: uzun pastki soya (rad etilish)")
    lo40, hi40 = min(c["low"] for c in cs[-40:]), max(c["high"] for c in cs[-40:])
    if price < (lo40 + hi40) / 2:
        reasons.append("SMART: discount zonasida")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("SMART: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": wide_sl(price, zlow - 0.15 * a, a, p), "tp": tp, "reasons": reasons}
