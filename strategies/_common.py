"""Strategiyalar uchun umumiy yordamchi funksiyalar (strategiya mantig'i yo'q)."""


def ema(closes, n):
    # oddiy MA bilan boshlanadigan EMA (boshlang'ich qiymat aniqroq)
    if not closes:
        return 0.0
    k = 2.0 / (n + 1)
    seed = closes[:n] if len(closes) >= n else closes
    v = sum(seed) / len(seed)
    for p in closes[len(seed):]:
        v = p * k + v * (1 - k)
    return v


def atr(candles, n=14):
    trs = [
        max(
            candles[i]["high"] - candles[i]["low"],
            abs(candles[i]["high"] - candles[i - 1]["close"]),
            abs(candles[i]["low"] - candles[i - 1]["close"]),
        )
        for i in range(1, len(candles))
    ]
    r = trs[-n:] if len(trs) >= n else trs
    return sum(r) / len(r) if r else 0.0


def mirror(cs):
    """Narx oynasi: BUY mantig'i oynalangan shamlarda SELL beradi."""
    return [{"open": -c["open"], "high": -c["low"], "low": -c["high"], "close": -c["close"], "dt": c["dt"]} for c in cs]


def swings(cs, n=2):
    highs, lows = [], []
    for i in range(n, len(cs) - n):
        h, l = cs[i]["high"], cs[i]["low"]
        if all(h > cs[j]["high"] for j in range(i - n, i)) and all(h >= cs[j]["high"] for j in range(i + 1, i + n + 1)):
            highs.append((i, h))
        if all(l < cs[j]["low"] for j in range(i - n, i)) and all(l <= cs[j]["low"] for j in range(i + 1, i + n + 1)):
            lows.append((i, l))
    return highs, lows


def kz_hour(h):
    return 7 <= h < 10 or 12 <= h < 16  # UTC: London / New York


def hour_of(c):
    return int(c["dt"][11:13])


def day_of(c):
    return c["dt"][:10]


def lower_wick(c):
    return min(c["open"], c["close"]) - c["low"]


def wide_sl(price, sl, a, p):
    """SL masofasi kamida min_stop_atr * ATR bo'lsin (BUY yo'nalishida, oynalangan narxda)."""
    ms = float(p.get("min_stop_atr", 0) or 0) * a
    if ms > 0 and price - sl < ms:
        return price - ms
    return sl
