"""ICT: sweep -> MSS -> FVG ketma-ketligi, FVG ga qaytishda tasdiq shami. SL = sweep ortida (>= min_stop_atr)."""
from ._common import ema, swings, kz_hour, hour_of, wide_sl

KEY = "ict"
NAME = "ICT"
ORDER = 30
DEFAULT_ON = True
DESC = "ICT: sweep → MSS → FVG ketma-ketligi + tasdiq shami"


def detect_buy(cs, a, p):
    N = len(cs)
    if N < 40:
        return None
    min_rr = float(p.get("min_rr", 2.0))
    highs, lows = swings(cs, 2)
    last = cs[-1]
    price = last["close"]
    found = None
    for (j, L) in reversed(lows):
        if N - 1 - j < 4:
            continue
        k = next((x for x in range(j + 1, N) if cs[x]["low"] < L), None)  # 1) sweep
        if k is None or k < N - 16:
            continue
        sh = max(cs[x]["high"] for x in range(j, k + 1))
        mss = next((x for x in range(k + 1, N) if cs[x]["close"] > sh), None)  # 2) MSS
        if mss is None:
            continue
        fvg = None
        for m in range(min(mss, N - 3), k, -1):  # 3) FVG (displacement shu yerda hosil bo'ladi)
            if cs[m - 1]["high"] < cs[m + 1]["low"]:
                fvg = (cs[m - 1]["high"], cs[m + 1]["low"], m)
                break
        if not fvg:
            continue
        fb, ft, m = fvg
        if any(cs[x]["close"] < fb for x in range(m + 2, N - 1)):
            continue  # FVG buzilgan
        if not (last["low"] <= ft and last["close"] > fb):
            continue
        if not (last["close"] > last["open"] and last["close"] >= fb + 0.5 * (ft - fb)):
            continue  # FVG ga qaytishda tasdiq shami yo'q
        found = (k, mss, fb, ft, m)
        break
    if not found:
        return None
    k, mss, fb, ft, m = found
    sweep_low = min(cs[x]["low"] for x in range(k, N))
    sl = wide_sl(price, sweep_low - 0.15 * a, a, p)
    risk = price - sl
    if risk <= 0:
        return None
    cands = sorted(h for (i, h) in highs if h > price and i > N - 80)
    tp = next((h for h in cands if h - price >= min_rr * risk), None)
    if tp is None:
        return None
    closes = [c["close"] for c in cs]
    reasons = ["ICT: likvidlik olindi (sweep)", "ICT: market structure shift (MSS)", "ICT: FVG ga qaytish",
               "ICT: tasdiq shami (FVG o'rtasidan yuqorida yopildi)"]
    if any(abs(cs[x]["close"] - cs[x]["open"]) >= 1.2 * a for x in range(k, mss + 1)):
        reasons.append("ICT: displacement (kuchli impuls)")
    if kz_hour(hour_of(last)):
        reasons.append("ICT: killzone vaqtida")
    lo40, hi40 = min(c["low"] for c in cs[-40:]), max(c["high"] for c in cs[-40:])
    if price < (lo40 + hi40) / 2:
        reasons.append("ICT: discount zonasida (BUY uchun qulay)")
    sc = cs[k]
    if sc["high"] - sc["low"] > 0 and (min(sc["open"], sc["close"]) - sc["low"]) >= 0.5 * (sc["high"] - sc["low"]):
        reasons.append("ICT: sweep shamida uzun soya")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("ICT: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": sl, "tp": tp, "reasons": reasons}
