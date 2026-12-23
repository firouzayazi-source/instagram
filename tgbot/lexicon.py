"""کلمه‌ی واقعی فارسی است یا نه؟ (۲ دی ۱۴۰۵)

بی این فهرست، غلط‌گیر هر کلمه‌ی ناآشنایی را «غلط تایپی» می‌دید: «ندارم» ← «دارم»، «نخورده» ← «خورده»،
«ساله» ← «سالمه»، «بیکارم» ← «بیارم»؛ و تطبیق تقریبی «ایراد» را «ایرپاد» می‌خواند. کلمه‌ی واقعی دست نمی‌خورد
و فقط با خودش (یا هم‌معنی تعریف‌شده‌اش) جور می‌شود. داده: words.txt (مجوز MIT، بالای همان فایل)."""
import os
import re
from functools import lru_cache


def _load():
    out, cur = {}, None
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "words.txt"), encoding="utf-8") as f:
        for ln in f:
            if ln[0] == "#":
                continue
            if ln[0] == "[":
                cur = out.setdefault(ln.strip()[1:-1], set())
            else:
                cur.update(ln.split())
    return {k: frozenset(v) for k, v in out.items()}


_D = _load()
WORDS, PAST, PRESENT = _D["words"], _D["past"], _D["present"]
_CLITIC = r"(?:م|ت|ش|شو|شون|تون|مون|و)?$"
_PAST_TAIL = re.compile(r"(?:م|ی|ید|ین|یم|ن|ند|ه|هم|های)?" + _CLITIC)
_PRES_TAIL = re.compile(r"(?:م|ی|ه|د|ید|ین|یم|ن|ند)?" + _CLITIC)
_YOU = re.compile(r"(?:ید|ین|ی)$")
# کلمه‌های روزمره‌ای که در داده‌ی کتابخانه نیستند
WORDS |= frozenset("شارژ موتور بارون خونه مغازه دوچرخه پراید پژو سمند تیبا کنکور لپتاپ ویندوز ادیت ریلز استوری فالوور "
                   "کنید کنین کنن کنم کنه کنی چیکار بیاین بیام بیاد بیا نیا نیاد میام میاد میاین ساله ماهه روزه".split())
# اسم‌های سه‌حرفی پرکاربرد با پسوند («پولشو»، «خطم»، «قابش»)؛ قاعده‌ی عمومی پایین فقط اسم‌های چهارحرفی به بالا را می‌گیرد
WORDS |= frozenset(n + s for n in "پول خط قاب رنگ جنس کار وقت شهر سود چک وام کد".split()
                   for s in ("م", "ش", "ت", "مو", "شو", "تو", "مون", "شون", "تون", "ها", "ی"))


@lru_cache(maxsize=50000)
def is_verb(w):
    """شکل صرف‌شده‌ی یک فعل رایج («نمیخرم»، «میدینش»، «بگیرمش»، «برمیداشتی»)."""
    for p in {m for m in ("برنمی", "برمی", "درنمی", "درمی", "نمی", "می", "نی", "بی", "ن", "ب", "") if w.startswith(m)}:
        rest = w[len(p):]
        for i in range(1, len(rest) + 1):
            root = rest[:i]
            if (root in PAST and _PAST_TAIL.match(rest, i)) or (p and root in PRESENT and _PRES_TAIL.match(rest, i)):
                return True
    return False


@lru_cache(maxsize=50000)
def known(w):
    """کلمه‌ی واقعی: خودش، فعل صرف‌شده، یا اسم بلند با پسوند ملکی و جمع («تکلیفم»، «سؤالاتم»)."""
    if w in WORDS or is_verb(w):
        return True
    m = _NOUN.match(w)
    return bool(m) and m.group(1) in WORDS


_NOUN = re.compile(r"^(.{4,}?)(?:ها|ا)?(?:م|ت|ش|مون|تون|شون|و|ی)?$")


@lru_cache(maxsize=50000)
def you(w):
    """شکل واحد دوم‌شخص: «میخری»، «میخرین» و «میخرید» یک سؤال‌اند؛ غیر از فعل: ""."""
    return _YOU.sub("ید", w) if _YOU.search(w) and w.startswith(("می", "نمی")) and is_verb(w) else ""
