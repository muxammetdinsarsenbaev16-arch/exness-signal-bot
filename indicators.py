"""Indikatorlar: MACD, ADX, EMA200 va H1 trend filtri (hammasi BUY yo'nalishida; SELL uchun narx oynalanadi)."""
from strategies._common import ema, mirror

ADX_MIN = 25  # ADX shu qiymatdan yuqori bo'lsa "trend bor"


def ema_series(vals, n):
    k = 2.0 / (n + 1)
    v, out = vals[0], []
    for p in vals:
        v = p * k + v * (1 - k)
        out.append(v)
    return out


def macd_calc(closes):
    e12, e26 = ema_series(closes, 12), ema_series(closes, 26)
    macd = [a - b for a, b in zip(e12, e26)]
    sig = ema_series(macd, 9)
    return macd, sig, [m - x for m, x in zip(macd, sig)]


def adx_calc(cs, n=14):
    if len(cs) < 3 * n:
        return None, 0.0, 0.0
    trs, pdm, mdm = [], [], []
    for i in range(1, len(cs)):
        up, dn = cs[i]["high"] - cs[i - 1]["high"], cs[i - 1]["low"] - cs[i]["low"]
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
        trs.append(max(cs[i]["high"] - cs[i]["low"], abs(cs[i]["high"] - cs[i - 1]["close"]),
                       abs(cs[i]["low"] - cs[i - 1]["close"])))
    s_tr, s_p, s_m = sum(trs[:n]), sum(pdm[:n]), sum(mdm[:n])
    dxs, pdi, mdi = [], 0.0, 0.0
    for i in range(n - 1, len(trs)):
        if i >= n:
            s_tr = s_tr - s_tr / n + trs[i]
            s_p = s_p - s_p / n + pdm[i]
            s_m = s_m - s_m / n + mdm[i]
        pdi = 100 * s_p / s_tr if s_tr else 0.0
        mdi = 100 * s_m / s_tr if s_tr else 0.0
        dxs.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0)
    if len(dxs) < n:
        return None, pdi, mdi
    adx = sum(dxs[:n]) / n
    for d in dxs[n:]:
        adx = (adx * (n - 1) + d) / n
    return adx, pdi, mdi


def h1_trend_ok(cs, side):
    """H1 trend signal yo'nalishiga mosmi (EMA9 > EMA21, H1 yopilishlarida). Ma'lumot yetmasa False."""
    d = cs if side == "BUY" else mirror(cs)
    h1 = {}
    for c in d:
        h1[c["dt"][:13]] = c["close"]  # har soatning oxirgi yopilishi
    h1c = list(h1.values())
    return len(h1c) >= 25 and ema(h1c, 9) > ema(h1c, 21)


def indicator_confirms(cs, side):
    """Indikator tasdiqlari. Qaytaradi: (tasdiqlar ro'yxati, H1 trend mosmi)."""
    d = cs if side == "BUY" else mirror(cs)
    closes = [c["close"] for c in d]
    w = "ustida" if side == "BUY" else "ostida"
    out = []
    if len(closes) >= 200 and closes[-1] > ema(closes, 200):
        out.append(f"Indikator: narx EMA200 {w}")
    macd, sig, hist = macd_calc(closes)
    for i in range(max(1, len(macd) - 6), len(macd)):
        if macd[i - 1] <= sig[i - 1] and macd[i] > sig[i] and macd[i] > 0:
            out.append(f"Indikator: MACD kesishuvi nol {w}")
            break
    if hist[-1] > 0 and hist[-1] > hist[-2]:
        out.append("Indikator: MACD gistogrammasi mos tomonda")
    adx, pdi, mdi = adx_calc(d)
    if adx is not None and adx >= ADX_MIN and pdi > mdi:
        out.append(f"Indikator: ADX {adx:.0f} (trend bor)")
    strong = h1_trend_ok(cs, side)
    if strong:
        out.append("Indikator: yuqori timeframe (H1) trendi mos")
    return out, strong
