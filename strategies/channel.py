"""CHANNEL: 20 shamlik Donchian kanali yuqorisini kuchli sham bilan yorish. (Sukut bo'yicha o'chiq.)"""
from ._common import ema, kz_hour, hour_of, wide_sl

KEY = "channel"
NAME = "CHANNEL"
ORDER = 90
DEFAULT_ON = False
DESC = "CHANNEL: 20 shamlik kanalni yorib o'tish"


def detect_buy(cs, a, p):
    N = len(cs)
    if N < 45:
        return None
    last = cs[-1]
    price = last["close"]
    prior = cs[-21:-1]
    hh, ll = max(c["high"] for c in prior), min(c["low"] for c in prior)
    width = hh - ll
    body = price - last["open"]
    if width < 2.5 * a or price <= hh or body < 0.6 * a or price - hh > 1.5 * a:
        return None
    sl = wide_sl(price, hh - 0.5 * a, a, p)
    if sl >= price:
        return None
    old = cs[-41:-21]
    closes = [c["close"] for c in cs]
    reasons = ["CHANNEL: 20 shamlik kanal yuqorisi yorildi"]
    if width < (max(c["high"] for c in old) - min(c["low"] for c in old)):
        reasons.append("CHANNEL: kanal torayganidan keyin (squeeze)")
    if body >= 1.2 * a:
        reasons.append("CHANNEL: juda kuchli yorib o'tish shami (≥1.2 ATR)")
    if last["high"] > last["low"] and (last["high"] - price) <= 0.25 * (last["high"] - last["low"]):
        reasons.append("CHANNEL: sham yuqorida yopildi")
    if kz_hour(hour_of(last)):
        reasons.append("CHANNEL: killzone vaqtida")
    if ema(closes, 8) > ema(closes, 21):
        reasons.append("CHANNEL: EMA trendi yo'nalishda")
    return {"name": NAME, "sl": sl, "tp": None, "rr_target": float(p.get("min_rr", 2.0)) + 0.05, "reasons": reasons}
