"""CLOUD: Ichimoku bulutidan yuqorida, Tenkan/Kijun kesishuvi yoki bulutdan yangi chiqish. (Sukut bo'yicha o'chiq.)"""
from ._common import wide_sl

KEY = "cloud"
NAME = "CLOUD"
ORDER = 80
DEFAULT_ON = False
DESC = "CLOUD: Ichimoku bulutidan chiqish + Tenkan/Kijun"


def _ichi(cs, i):
    t = (max(c["high"] for c in cs[i - 8:i + 1]) + min(c["low"] for c in cs[i - 8:i + 1])) / 2
    k = (max(c["high"] for c in cs[i - 25:i + 1]) + min(c["low"] for c in cs[i - 25:i + 1])) / 2
    return t, k


def detect_buy(cs, a, p):
    N = len(cs)
    if N < 80:
        return None
    last = cs[-1]
    price = last["close"]
    j = N - 27
    tj, kj = _ichi(cs, j)
    span_a = (tj + kj) / 2
    span_b = (max(c["high"] for c in cs[j - 51:j + 1]) + min(c["low"] for c in cs[j - 51:j + 1])) / 2
    top = max(span_a, span_b)
    if price <= top:
        return None
    tk, kj_now = _ichi(cs, N - 1)
    cross = False
    for i in range(N - 3, N):
        t1, k1 = _ichi(cs, i - 1)
        t2, k2 = _ichi(cs, i)
        if t1 <= k1 and t2 > k2:
            cross = True
    fresh = any(cs[i]["close"] <= top for i in range(N - 4, N - 1))
    if not (cross or fresh):
        return None
    sl = wide_sl(price, min(kj_now, top) - 0.2 * a, a, p)
    if sl >= price:
        return None
    reasons = ["CLOUD: narx Ichimoku bulutidan yuqorida"]
    if cross:
        reasons.append("CLOUD: Tenkan/Kijun yuqoriga kesishdi")
    if fresh:
        reasons.append("CLOUD: bulutdan yangi chiqish")
    if span_a > span_b:
        reasons.append("CLOUD: bulut yashil (SpanA > SpanB)")
    if tk > kj_now:
        reasons.append("CLOUD: Tenkan Kijun ustida")
    if price > cs[N - 27]["close"]:
        reasons.append("CLOUD: Chikou (narx 26 sham oldingidan yuqori)")
    return {"name": NAME, "sl": sl, "tp": None, "rr_target": float(p.get("min_rr", 2.0)) + 0.05, "reasons": reasons}
