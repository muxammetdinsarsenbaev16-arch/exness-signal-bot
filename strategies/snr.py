"""SNR: sweep bilan hosil bo'lgan katta soyali sham zonasiga qaytish. TP = HH (struktura), engine max_rr bilan cheklaydi."""
from ._common import ema, swings, lower_wick, wide_sl

KEY = "snr"
NAME = "SNR"
ORDER = 10
DEFAULT_ON = True
DESC = "SNR: sweep bilan mustahkamlangan soyali sham zonasiga qaytish (TP HH/LL, max_rr bilan cheklangan)"


def detect_buy(cs, a, p):
    N = len(cs)
    if N < 40:
        return None
    highs, lows = swings(cs, 2)
    last, prev = cs[-1], cs[-2]
    price = last["close"]
    closes = [c["close"] for c in cs]
    pick = None
    for (i, _l) in reversed(lows):
        if N - 1 - i < 6:
            continue
        idx = max(range(i - 1, i + 2), key=lambda x: lower_wick(cs[x]))
        c = cs[idx]
        wick = lower_wick(c)
        if wick < 0.5 * a:
            continue
        prior = cs[max(0, idx - 12):idx]
        if len(prior) < 5 or c["low"] >= min(x["low"] for x in prior):
            continue  # zona hosil bo'lganda likvidlik olinmagan (sweep yo'q)
        zlow, zhigh = c["low"], min(c["open"], c["close"])
        after = cs[idx + 1:-1]
        if any(x["close"] < zlow for x in after):
            continue  # zona sindirilgan
        if not (last["low"] <= zhigh and prev["low"] > zhigh):
            continue  # hozir zonaga yangi kirilmagan
        rng = last["high"] - last["low"]
        if not (last["close"] > last["open"] and last["close"] > zhigh and rng > 0
                and (last["close"] - last["low"]) / rng >= 0.6):
            continue  # kuchli tasdiq shami yo'q
        touched = sum(1 for x in after if x["low"] <= zhigh)
        pick = (zlow, zhigh, wick, touched)
        break
    if not pick:
        return None
    zlow, zhigh, wick, touched = pick
    above = [h for (i, h) in highs if i > N - 60 and h > price]
    if not above:
        return None
    reasons = [f"SNR: sweep bilan hosil bo'lgan soyali sham zonasi (soya {wick / a:.1f} ATR)",
               "SNR: zona hosil bo'lganda likvidlik olingan (sweep)",
               "SNR: zonadan bullish rad etilish (kuchli tasdiq shami)",
               "SNR: tasdiq shami zona tepasida yopildi"]
    if wick >= 0.8 * a:
        reasons.append("SNR: soya juda katta (≥0.8 ATR)")
    if touched == 0:
        reasons.append("SNR: zona toza (birinchi test)")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("SNR: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": wide_sl(price, zlow - 0.15 * a, a, p), "tp": max(above), "reasons": reasons}
