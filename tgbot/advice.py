"""راهنمای آفلاین (۱ دی ۱۴۰۵): پیشنهاد خرید، «ارزش خرید داره؟» و راهنمای مشکل‌های رایج، بی هیچ API و هزینه.

پیشنهادها فقط از گوشی‌های موجود همین لحظه (catalog) و جدول مشخصات رسمی (specs، apple_db) ساخته می‌شوند؛ دلیل هر پیشنهاد
همان عدد جدول است، نه نظر. راهنمای مشکل‌ها کارهای عمومی و بی‌خطر خود آیفون است، نه قول تعمیر یا سیاست فروشگاه.
مشترک بین تلگرام، بله و دایرکت اینستاگرام؛ خروجی متن ساده است.
"""
import re

import apple_db
import brain
import catalog
import specs

# ---------- چه نیازی دارد؟ ----------
_NEEDS = [
    ("camera", re.compile(r"عکاسی|عکس|دوربین|فیلم ?برداری|فیلمبرداری|ولاگ|بلاگر|تولید محتوا|اینستا")),
    ("game", re.compile(r"بازی|گیم|پابجی|کالاف|سریع|قوی ?ترین|پرقدرت")),
    ("battery", re.compile(r"باتری|باطری|شارژ")),
    ("simple", re.compile(r"مادر|پدر|مامان|بابا|ساده|بچه|دانش ?اموز|سالمند|کار اداری|معمولی استفاده")),
]
_NEED_FA = {"camera": "عکاسی و فیلم", "game": "بازی و سرعت", "battery": "شارژدهی", "simple": "استفاده‌ی روزمره", "": "شما"}
_ASK = re.compile(r"بهترین|پیشنهاد|راهنمایی|مشاوره|کدوم|کدام|چی ?بگیرم|چی ?بخرم|بنظر|به ?نظر|نمیدونم چی|کمکم|مناسب|خوبه|خوب باشه|خوب داشته|"
                  r"(?:برای|واسه) (?:مادر|پدر|مامان|بابا|بچه|دانش)|بهتری? دار|گوشی (?:خوب|ساده)|"
                  r"چی (?:میشه|می شه) (?:گرفت|خرید)|(?:مدل|گوشی)\S* (?:می ?خوام|لازم دارم).*(?:بازی|پابجی|کالاف|گیم|عکاسی|فیلم|ولاگ)")
_WORTH = re.compile(r"ارزش (?:خرید|داره|خریدن)|می ?ارزه|بخرمش یا نه|بگیرمش یا نه|هنوز خوبه|هنوز می ?ارزه|بدرد|به درد")


def need(text):
    t = brain.norm(text)
    return next((n for n, rx in _NEEDS if rx.search(t)), "")


def wants_advice(text):
    """پیشنهاد خرید می‌خواهد و مدل معینی نگفته («بهترین گوشی برای عکاسی»، «با ۱۰۰ میلیون چی پیشنهاد میدید؟»)."""
    t = brain.norm(text)
    if not _ASK.search(t) or re.search(r"گوشیم|قسط|اقساط|گارانتی|ارسال|قاب|گلس|شارژر|کابل|رنگ", t):
        return False
    q = catalog.parse(text)
    if q.get("model") or q.get("acc") or (brain.product(text) and not brain.product(text).startswith("آیفون")):
        return False
    return bool(need(text) or "max" in q or re.search(r"پیشنهاد|راهنمایی|مشاوره|چی ?بگیرم|چی ?بخرم|نمیدونم چی|کمکم|بهترین|چی (?:میشه|می شه) (?:گرفت|خرید)", t))


def clear(text):
    """نیاز یا بودجه را گفته؟ (در تلگرام اگر نه، مشاور گام‌به‌گام دکمه‌ای بهتر از فهرست است)"""
    return bool(need(text) or _cap(text))


def _cap(text):
    """سقف بودجه‌ی گفته‌شده به تومان؛ «بودجه‌م ۳۰ تومنه» یعنی ۳۰ میلیون (زبان بازار)."""
    v = catalog.parse(text).get("max")
    if v:
        return int(v)
    m = re.search(r"(?<!\d)(\d{2,3})(?!\d) ?(?:میلیون|تومن|تومان|تومنه)\S*", brain.norm(text))
    return int(m.group(1)) * 1_000_000 if m else 0


def _cheapest_by_model(limit=0):
    low = {}
    for x in catalog.search({"phone": True, "sort": "cheap"}):
        if x.get("price") and x.get("model") in specs.IPHONES and (not limit or x["price"] <= limit):
            low.setdefault(x["model"], x)
    return low


def _rank(n, k):
    r = specs._row(k)
    chip = specs.CHIP_RANK.index(r["chip"]) if r["chip"] in specs.CHIP_RANK else 0
    if n == "camera":
        return ("۴۸" in r["cam"], specs._cams(r["cam"]), r["tele"], r["y"])
    if n == "game":
        return (chip, r["hz"], r["inch"])
    if n == "battery":
        return (r["inch"], r["y"])
    return (r["y"], chip)


def _why(n, k):
    r = specs._row(k)
    if n == "camera":
        return r["cam"] + (f"، تله‌فوتو {specs._tele(r['tele'])}" if r["tele"] and "تله" not in r["cam"] else "")
    if n == "game":
        return f"تراشه‌ی {r['chip']}، صفحه‌ی {specs.fa(r['hz'])} هرتز"
    if n == "battery":
        return f"صفحه‌ی {specs.fa(r['inch'])} اینچ؛ بدنه‌های بزرگ‌تر باتری بزرگ‌تری هم دارند"
    return f"عرضه‌ی {specs.fa(r['y'])}، تراشه‌ی {r['chip']}"


def recommend(text, budget=0):
    """(متن، کالاها) یا ('', [])؛ حداکثر سه مدل موجود، با دلیل از جدول مشخصات."""
    if not catalog.items:
        return "", []
    cap, n = int(_cap(text) or budget or 0), need(text)
    low = _cheapest_by_model(cap)
    if not low:
        every = _cheapest_by_model()
        if not cap or not every:
            return "", []
        x = min(every.values(), key=lambda v: v["price"])
        return (f"با این بودجه الان گوشی موجود نداریم 🙏 ارزان‌ترین گوشی موجود: {catalog.model_name(x['model'])} "
                f"({catalog.fmt_price(x['price'])}).\nخرید اقساطی هم داریم؛ بنویسید «قسطی {catalog.model_name(x['model'])}» تا قسطش رو حساب کنم."), [x]
    keys = sorted(low, key=lambda k: _rank(n, k), reverse=True)
    if n == "simple":                # گران‌ترین لازم نیست: از ارزان‌ترین‌های موجود، تازه‌ترها
        keys = sorted(sorted(low, key=lambda k: low[k]["price"])[:3], key=lambda k: low[k]["price"])
    elif not cap and len(keys) > 3:   # بی بودجه: بهترین، یکی میانه، و اقتصادی‌ترینِ نیمه‌ی بالا
        top = keys[:max(3, len(keys) // 2 + 1)]
        keys = [top[0], top[len(top) // 2], min(top, key=lambda k: low[k]["price"])]
        keys = list(dict.fromkeys(keys))
    items = [low[k] for k in keys[:3]]
    head = f"🎯 پیشنهاد برای {_NEED_FA[n]} از گوشی‌های موجود" + (" با این بودجه" if cap else "") + ":"
    rows = [f"{specs.fa(i)}. {catalog.model_name(k)} — از {catalog.fmt_price(low[k]['price'])}\n   {_why(n, k)}"
            for i, k in enumerate(keys[:3], 1)]
    if n == "battery" and any(x["used"] for x in items):
        rows.append("🔋 برای کارکرده‌ها، درصد سلامت باتری هر گوشی رو هم بپرسید؛ در لیست هست.")
    ask = "" if cap else "\n\nبودجه‌تون حدوداً چقدره؟ دقیق‌تر پیشنهاد می‌دم 🙂"
    ask = ask or ("\n\nبیشتر برای چی می‌خوایدش؟ عکاسی، بازی یا شارژدهی؟" if not n else
                  "\n\nاسم هر کدوم رو بنویسید تا موجودی و جزئیاتش رو بفرستم.")
    return head + "\n" + "\n".join(rows) + ask, items


def wants_worth(text):
    return bool(_WORTH.search(brain.norm(text)))


def worth(text, product=""):
    """«آیفون ۱۱ هنوز ارزش خرید داره؟»: داده‌ای که با آن می‌شود تصمیم گرفت (سن، نرم‌افزار، قیمت امروز، مدل‌های کنارش)."""
    key = next(iter(specs.find_models(text)), None) or specs.key_of(product or "")
    if not key or key not in specs.IPHONES:
        return ""
    r, name = specs._row(key), specs.name_of(key)
    rec = next((x for x in apple_db.find(name) if x.get("category") == "iphone"), None)
    sup = apple_db._support(rec) if rec else ""
    out = [f"📱 {name}، برای تصمیم راحت‌تر:", f"• عرضه‌ی {specs.fa(r['y'])}، تراشه‌ی {r['chip']}، صفحه‌ی {specs.fa(r['hz'])} هرتز", f"• دوربین: {r['cam']}"]
    if sup:
        out.append(f"• به‌روزرسانی iOS: {sup}")
    items = catalog.search({"model": key, "phone": True}) if catalog.items else []
    priced = [x for x in items if x.get("price")]
    out.append(f"• قیمت امروز ما: از {catalog.fmt_price(min(x['price'] for x in priced))}" if priced else "• الان موجود نداریم")
    near = catalog.neighbor_line({"model": key, "phone": True}) if catalog.items else ""
    if near:
        out.append(near.replace("شاید اینا هم به کارتون بیاد", "کنارش این‌ها رو هم ببینید"))
    return "\n".join(out) + f"\n\nبگید بیشتر برای چی می‌خوایدش تا بگم {name} کافیه یا مدل دیگه بهتره 🙂"


# ---------- مشکل‌ها و «چطوری…» ----------
_RESTART = "ری‌استارت اجباری: دکمه‌ی صدای بالا و بعد پایین رو سریع بزنید و رها کنید، بعد دکمه‌ی کنار رو تا آمدن لوگوی اپل نگه دارید (آیفون ۸ به بعد)."
_GUIDES = [
    ("passcode", re.compile(r"(?:رمز|پسورد|پسوورد|قفل)\S*.*(?:یادم ?رفته|یادم ?نیست|فراموش|یادم نمیاد)"), "🔐 رمز صفحه‌ی آیفون یادتون رفته:",
     ["چند بار که رمز اشتباه بخوره، پایین صفحه گزینه‌ی «رمز را فراموش کرده‌اید؟» میاد (iOS 15.2 به بعد)؛ با اپل‌آیدی خودتون گوشی پاک و از نو راه‌اندازی می‌شه.",
      "اگه اون گزینه نیومد، با کامپیوتر و حالت ریکاوری بازیابی می‌شه.", "اطلاعات فقط اگه از قبل بکاپ داشته باشید برمی‌گرده؛ رمز اپل‌آیدی خودتون هم لازمه."]),
    ("water", re.compile(r"(?:اب|آب) ?(?:خورده|خورد|رفته|ریخته|ریخت)|افتاد\S* (?:تو|توی|در) ?(?:اب|دریا|استخر)|خیس شد"), "💧 گوشی خیس شده:",
     ["فعلاً به شارژ نزنید و خاموشش کنید.", "بیرونش رو خشک کنید و پورتش رو رو به پایین بگیرید؛ برنج و سشوار نزنید.",
      "چند ساعت در جای خشک بمونه و هر چه زودتر بررسی بشه."]),
    ("charge", re.compile(r"شارژ (?:نگه )?(?:نمیداره|نمی داره|نمیشه|نمی شه|نمیگیره|نمیره)|زود (?:خالی|تموم|تمام)|(?:باتری|باطری|شارژ)\S* (?:زود|سریع) (?:خالی|تموم|تمام)|شارژش زود"),
     "🔋 برای شارژ و باتری:",
     ["با یک کابل و آداپتور سالم دیگه امتحان کنید و پورت شارژ رو از گرد و غبار تمیز کنید.",
      "تنظیمات ← باتری ← سلامت باتری: زیر ۸۰٪ یعنی وقت تعویض باتریه.", "همون‌جا ببینید کدوم برنامه بیشترین مصرف رو داره؛ iOS رو هم به‌روز کنید."]),
    ("off", re.compile(r"خاموش (?:میشه|شده|شد|می شه)|روشن (?:نمیشه|نمی شه)|ری ?استارت (?:میشه|می شه)|ریست میشه|هنگ|قفل کرده|گیر کرده"), "🔄 برای خاموشی یا هنگ:",
     [_RESTART, "نیم ساعت با شارژر سالم به برق بزنید.", "اگه روشن شد: بکاپ بگیرید و iOS رو به‌روز کنید."]),
    ("heat", re.compile(r"داغ (?:میکنه|میشه|می کنه|کرده)"), "🌡 برای داغ شدن:",
     ["قابش رو بردارید و موقع شارژ باهاش کار نکنید.", "برنامه‌های باز و iOS رو به‌روز کنید؛ چند ساعت بعد از به‌روزرسانی کمی گرم شدن طبیعیه."]),
    ("storage", re.compile(r"حافظه\S*(?: گوشی\S*)? (?:پر|پره|پر شده)(?!\S)|جا نداره"), "💾 برای خالی کردن حافظه:",
     ["تنظیمات ← عمومی ← فضای آیفون: برنامه‌های پرحجم اون‌جا مشخصه.", "عکس و ویدیوهای حذف‌شده رو از «اخیراً حذف‌شده» هم پاک کنید."]),
    ("erase", re.compile(r"(?:ایکلود|اپل ?ایدی|گوشی|اطلاعات)\S*.*(?:پاک کنم|حذف کنم|خارج (?:بشم|شم)|ریست کنم|فلش کنم)|قبل از فروش"), "🧹 پیش از فروش یا معاوضه‌ی گوشی خودتون:",
     ["اول بکاپ بگیرید.", "تنظیمات ← اسم خودتون ← خروج از حساب (رمز اپل‌آیدی لازمه).",
      "تنظیمات ← عمومی ← انتقال یا بازنشانی ← پاک کردن همه‌ی محتوا و تنظیمات."]),
    ("transfer", re.compile(r"(?:انتقال|منتقل).*(?:اطلاعات|مخاطب|عکس|گوشی)|(?:اطلاعات|مخاطب|عکس)\S*.*(?:منتقل|انتقال|ببرم|بیارم).*(?:چطور|چجوری|کنم)"), "📲 انتقال اطلاعات به آیفون تازه:",
     ["هر دو گوشی رو کنار هم روشن بگذارید و روی گوشی تازه «شروع سریع» رو بزنید.", "یا از گوشی قبلی بکاپ آی‌کلود بگیرید و روی گوشی تازه بازیابی کنید."]),
    ("check", re.compile(r"(?:از کجا|چطور|چطوری|چجوری).*(?:بفهمم|بدونم|تشخیص|چک کنم).*(?:اصل|تعمیر|سالم|عوض|فیک|تقلبی)"), "🔍 برای تشخیص اصالت و سلامت:",
     ["تنظیمات ← عمومی ← درباره: مدل، شماره سریال و اگه قطعه‌ای عوض شده باشه «سابقه‌ی قطعات» رو نشون می‌ده.",
      "شماره‌ی IMEI با ‎*#06#‎ باید با جعبه و همون صفحه یکی باشه.", "فیس‌آیدی، دوربین‌ها، بلندگو و سلامت باتری رو همون‌جا امتحان کنید."]),
]


def guide(text, fixed=""):
    """(نام راهنما، متن) یا ('', ''). text پیام خام؛ fixed همان با غلط‌های تایپی تصحیح‌شده («بادم رفته» ← «یادم رفته»)."""
    got = _guide(text)
    return got if got[0] or not fixed else _guide(fixed)


def _guide(text):
    t = brain.norm(text)
    if re.search(r"قیمت|دارید|دارین|چنده", t) or (specs.find_models(text) and re.search(r"میخوام|میخام|میخواستم", t)):
        return "", ""           # خرید می‌خواهد؛ خرابی گوشی قبلی فقط توضیح است
    for name, rx, head, steps in _GUIDES:
        if rx.search(t):
            return name, head + "\n" + "\n".join(f"{specs.fa(i)}. {s}" for i, s in enumerate(steps, 1))
    return "", ""


REPAIR = {"passcode", "water", "charge", "off", "heat"}      # بعد از راهنمایی، همکار هم خبردار شود
HANDOVER = "اگه با این‌ها درست نشد نگران نباشید؛ پیامتون رو به همکارم هم دادم 🙏"
# وقتی موتور چیزی نفهمید: مشتری بداند همین حالا چه بپرسد
HELP_LINE = "تا همکارم جواب بده، این‌ها رو همین الان می‌تونم بگم؛ مثلاً بنویسید: «قیمت ۱۳ پرو»، «با ۸۰ میلیون چی بگیرم»، «قسطی ۱۴»، «فرق ۱۳ با ۱۴»، «آدرس»."
