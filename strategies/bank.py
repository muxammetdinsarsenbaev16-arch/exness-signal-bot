"""BANK: Osiyo diapazoni stop-hunt (sweep) va diapazon ichiga qaytib yopilish. TP = diapazon yuqorisi."""
from ._common import ema, kz_hour, hour_of, day_of, wide_sl

KEY = "bank"
NAME = "BANK"
ORDER = 20
DEFAULT_ON = True
DESC = "BANK: Osiyo diapazoni stop-hunt va diapazon ichiga qaytib yopilish"


def detect_buy(cs, a, p):
    last = cs[-1]
    day, hr = day_of(last), hour_of(last)
    if not 7 <= hr < 17:  # faol vaqt: London + New York
        return None
    asia = [c for c in cs if day_of(c) == day and hour_of(c) < 7]
    if len(asia) < 16:
        return None
    al, ah = min(c["low"] for c in asia), max(c["high"] for c in asia)
    if ah - al < 0.5 * a or ah - al > 8 * a:
        return None
    after = [c for c in cs if day_of(c) == day and hour_of(c) >= 7]
    if len(after) < 2 or max(c["high"] for c in after) > ah:
        return None  # diapazon allaqachon yuqoriga yorilgan, vaziyat noaniq
    recent = after[-8:]
    sweeps = [c for c in recent if c["low"] < al]
    if not sweeps:
        return None
    price = last["close"]
    if price <= al or price >= (al + ah) / 2:
        return None  # diapazon ichiga qaytib yopilmagan yoki kirish juda kech
    sweep_low = min(c["low"] for c in recent)
    depth = al - sweep_low
    if depth < 0.15 * a or depth > 2.5 * a:
        return None  # sweep juda sayoz yoki haqiqiy breakout
    sc = min(sweeps, key=lambda c: c["low"])
    rng = sc["high"] - sc["low"]
    lw = min(sc["open"], sc["close"]) - sc["low"]
    closes = [c["close"] for c in cs]
    reasons = ["Bank: Osiyo diapazoni pastki likvidligi olindi va narx diapazon ichiga qaytib yopildi (stop-hunt)"]
    if rng > 0 and lw >= 0.5 * rng:
        reasons.append("Bank: manipulyatsiya shamida uzun pastki soya")
    if depth >= 0.3 * a:
        reasons.append("Bank: sweep chuqurligi ≥0.3 ATR")
    if last["close"] > last["open"] and last["close"] - last["open"] >= 0.5 * a:
        reasons.append("Bank: kuchli bullish qaytish shami")
    if kz_hour(hr):
        reasons.append("Bank: killzone vaqtida")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("Bank: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": wide_sl(price, sweep_low - 0.15 * a, a, p), "tp": ah, "reasons": reasons}
