"""Strategiyalar registratori.

Yangi strategiya qo'shish: strategies/ papkasiga yangi .py fayl qo'ying. Fayl quyidagilarni e'lon qilsin:
    KEY        - kichik harfli kalit (masalan "snr")
    NAME       - katta harfli nom (KEY.upper())
    DESC       - qisqa tavsif
    ORDER      - tartib (ixtiyoriy)
    DEFAULT_ON - boshlang'ich holat (ixtiyoriy, default True)
    detect_buy(cs, a, p) -> {"name","sl","tp"(yoki None),"rr_target"(ixtiyoriy),"reasons"} | None
Boshqa hech narsani o'zgartirish shart emas: fayl avtomatik topiladi.
Nosoz modul faqat o'zi o'chiriladi (log'ga yoziladi), qolganlari ishlayveradi.
"""
import importlib
import logging
import pkgutil


def _load():
    mods = []
    for m in pkgutil.iter_modules(__path__):
        if m.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{__name__}.{m.name}")
            for attr in ("KEY", "NAME", "DESC", "detect_buy"):
                if not hasattr(mod, attr):
                    raise AttributeError(f"'{attr}' yo'q")
            mods.append(mod)
        except Exception as e:
            logging.warning("Strategiya moduli yuklanmadi (%s): %s", m.name, e)
    mods.sort(key=lambda x: (getattr(x, "ORDER", 100), x.KEY))
    return mods


STRATS = _load()
ALL_KEYS = [m.KEY for m in STRATS]
DESC = {m.KEY: m.DESC for m in STRATS}
DEFAULTS = {m.KEY: bool(getattr(m, "DEFAULT_ON", True)) for m in STRATS}
