"""موقعیت‌های گفتگو و سؤال‌های ادامه‌دار؛ مشترک بین تلگرام، بله و دایرکت اینستاگرام (۱ دی ۱۴۰۵).

موتور فهم (brain.py) هر پیام را تنها می‌بیند. دو جور پیام از دستش در می‌رفت و جواب بی‌ربط می‌گرفت:
- موقعیت: «واریز کردم»، «سفارشم کجاست؟»، «گرونه»، «فردا میام»؛ سؤال درباره‌ی کالا نیستند، کار آدم‌اند.
- ادامه‌ی گفتگو: بعد از «۱۳ پرو دارید؟»، «باتریش چنده؟»، «رنگ دیگه؟»، «قسطی چطور؟»؛ مدل را نمی‌گویند چون گفته‌اند.

اینجا هیچ قیمت یا سیاست تازه‌ای نیست: عددها از فهرست زنده‌ی سایت (catalog) و دانشنامه (apple_db) می‌آیند.
"""
import re

import apple_db
import brain
import catalog
import concepts
import specs

# ---------- موقعیت‌ها ----------
_CITY = ("تهران|کرج|مشهد|اصفهان|شیراز|تبریز|اهواز|قم|کرمان|کرمانشاه|رشت|یزد|اردبیل|بندرعباس|بندر عباس|زاهدان|همدان|ارومیه|"
         "قزوین|سنندج|خرم اباد|گرگان|ساری|بابل|امل|اراک|زنجان|بوشهر|بیرجند|سمنان|یاسوج|ایلام|شهرکرد|بجنورد|سیرجان|کاشان|"
         "دزفول|ابادان|نجف اباد|شاهرود|رفسنجان|بم|کیش|قشم|شهرستان")
_DAY = "امروز|فردا|پس ?فردا|امشب|عصر|غروب|ظهر|صبح|شنبه|جمعه|(?:یک|دو|سه|چهار|پنج) ?شنبه|ساعت ?\\d+"
_SITUATIONS = [
    # (از پیام‌های واقعی، ۱ دی ۱۴۰۵) تعمیر و قطعه‌ی گوشی خود مشتری: جستجوی کالا نیست
    ("repair", re.compile(r"(?:lcd|ال ?سی ?دی|صفحه|شیشه|گلس پشت|درب پشت|باتری|باطری|دوربین|اسپیکر|میکروفون|تاچ)\S*.*(?:شکست|خورد شد|ترک خورد|تعویض ?(?:کنید|کنین|میکنید|میکنین|میخوام|چند|داره|دارید|دارین)|عوض ?(?:کنید|کنین|میکنید|میکنین))|"
                          r"(?<!\S)تعمیر(?:ات)? (?:هم )?(?:دارید|دارین|میکنید|میکنین|انجام|کنید|کنم)|(?:میخوام|هزینه) تعمیر")),
    # رجیستر کردن گوشی خود مشتری («یه ۶ دارم رجیستر نشده، هزینه‌ش چقدره؟»)
    ("myreg", re.compile(r"(?=.*(?:رجیستر|ریجستر|رجستر))(?=.*(?<!\S)دارم(?!\S)).*(?:هزینه|چقدر|میشه|انجام|کنید|کنم)")),
    # نرم‌افزار، حساب و برنامه: آدم باید ببیند
    ("tech", re.compile(r"(?:اپدیت|دانلود|نصب|ابدیت)\S* .*(?:نمیشه|نمیتونم|نمی تونم|نمیکنه|نمیاد|خطا|ارور)|(?:نمیتونم|نمی تونم|نمیشه) .*(?:اپدیت|دانلود|نصب)|(?:دانلود|اپدیت|نصب) نمیشه|"
                        r"جیمیل|gmail|فیلتر ?شکن|وی ?پی ?ان|(?<![a-z])vpn|(?:این|همین) پیام\S* میاد|(?:خطا|ارور)\S* (?:میده|میزنه|میاد|دارم|گرفتم)|اکانت(?!.*اپل)\S* .*(?:فعال|میسازید|میکنید|میکنین)|"
                        r"(?:ios|ای ?(?:او|یو) ?اس)\S*.*(?:پایین|قدیمی)")),
    # دنباله‌ی راهنمایی همکار و مشکل نرم‌افزار (پیام‌های واقعی، ۲ دی ۱۴۰۵)
    ("tech", re.compile(r"(?<!\S)(?:اپدیت|ابدیت)\S*(?!.*(?:میگیره|می گیره|میاد براش|چند سال|تا کی|ساپورت|پشتیبانی)).*(?:انجام|بدم|بدیم|بزنم|کنم|کنیم|اکی|اوکی|خوبه|مشکل|بیاد|اومده)|"
                        r"(?:مراحل|مرحله)\S* .*انجام دادم|انجام دادم.* مرحله|^بار (?:دوم|سوم|بعد) هم|(?:فایند|find my)\S* ?.*(?:خاموش|روشن|خطا)|"
                        r"^(?:دانلود|اپدیت|نصب)$|(?<!\S)فیلترم(?!\S)")),
    ("watch", re.compile(r"(?:ساعت|واچ)\S*.*(?:سری|series) ?\d")),
    ("human", re.compile(r"(?:خودتون|خودت|ادم|یه نفر).*(?:جواب|پاسخ) ?(?:بده|بدید|بدین)|(?:رباط|ربات)\S* .*(?:نمیخوام|نباشه|جواب نده|خودتون)")),
    ("confused", re.compile(r"^(?:من )?(?:متوجه نشدم|متوجه نمیشم|نفهمیدم|نمیفهمم)(?: چی (?:شد|گفتید|گفتی|میگید))?$|^(?:الان |حالا |خب |پس )?(?:چیکار|چکار|چی کار|چه کار) ?(?:باید )?(?:ب?کنم)$|^(?:یعنی چی|چجوری میشه|چطوری میشه)$")),
    # پول داده یا رسید فرستاده: نباید «روش‌های پرداخت» بگیرد
    ("paid", re.compile(r"(?<!\S)(?:واریز (?:کردم|شد|زدم)|پرداخت کردم|کارت به کارت کردم|پول ?(?:رو|و)? ?(?:زدم|ریختم|واریز کردم)|"
                        r"(?:رسید|فیش)(?:ش|شو|و)?(?: (?:واریزی?|پرداخت))? ?(?:رو|و)? ?(?:براتون )?(?:فرستادم|ارسال کردم|میفرستم|بفرستم))(?!\S)")),
    # پیگیری سفارش و بسته
    ("order", re.compile(r"سفارش من (?:چی|کجا|کی)|(?:سفارش|بسته|مرسوله)(?:م|مو|ام|مون|ش)(?!\S)(?=.*(?:کجا|کی|چی ?شد|رسید|نرسید|وضعیت|پیگیری|ارسال|فرستاد))|"
                         r"کد ?(?:رهگیری|پیگیری|مرسوله)|پیگیری سفارش|وضعیت سفارش|گوشیم کی (?:میرسه|ارسال)|"
                         r"(?:سفارش دادم|خریدم|خرید کردم).*(?:کی (?:میرسه|میاد|ارسال|میفرست)|نرسید|نیومد)")),
    ("future", re.compile(r"(?=.*(?:گرون|گران|ارزون|ارزان|میاد پایین|میره بالا))(?=.*(?:دلار|میشه|میشن|خواهد|بره|برود|بیاد|هفته|ماه (?:بعد|دیگه)))"
                          r"(?!.*(?:ارزون|ارزان) ?تر)")),
    # «گرونه»، «چرا انقدر گرونید»، «دیجی‌کالا ارزون‌تره»: اعتراض به قیمت، نه جستجوی گران‌ترین کالا
    ("pricey", re.compile(r"(?<!\S)(?:گرون|گران)(?:(?: ?تر)?(?:ه|ن|ند)?|ید|ین|ی)(?!\S)(?! ?ترین)(?! (?:نباشه|چی|دارید|دارین|میخوام))|"
                          r"(?:دیجی ?کالا|ترب|بازار|جا(?:ی|های)? ?(?:دیگه|دیگر)|بقیه|مغازه ?های? دیگه|سایت ?های? دیگه)\S*.*(?:ارزون|ارزان|کمتر)|"
                          r"قیمت\S*(?: \S+)? (?:بالاس|بالاست|زیاده|خیلی زیاد|نجومی)|"
                          r"(?:ارزون|ارزان) ?تر(?:ه|ن|شو)(?: .*)?(?:دیدم|میدن|میفروشن|هست جا)")),
    ("visit", re.compile(rf"(?:{_DAY}).*(?<!\S)(?:میام|میایم|میرسم|میرسیم|خدمت میرسم|سر میزنم|حضوری بیام)(?!\S)")),
    # «تا کی هستید» با «شما کی هستید» اشتباه می‌شد
    ("hours", re.compile(r"(?<!\S)تا (?:کی|چند|ساعت ?(?:چند|\d+)) (?:باز|هست|تشریف)|(?:شنبه|جمعه)\S* ?(?:ها)? (?:هم )?(?:باز|هست|تعطیل|تا کی|چه ساعت)")),
    ("advise", re.compile(r"(?:بهترین|مناسب|خوب\S*)(?!.*(?:قیمت|چند)).*(?:برای|واسه) ?(?:عکاسی|عکس|فیلم|بازی|گیم|کار|دانشجو|دانش اموز|بچه|مادر|پدر|هدیه|تولید محتوا|اینستا)|"
                          r"(?:برای|واسه) (?:عکاسی|فیلم\S*|بازی|گیم|تولید محتوا)\S* .*(?:بهترین|چی خوبه|کدوم)")),
    ("restock", re.compile(r"کی (?:میاد|میارید|میارین|میرسه|موجود (?:میشه|میکنید|میکنین)|شارژ (?:میشه|میکنید))|"
                           r"(?:دوباره|بازم) (?:میارید|میارین|موجود میشه|میاد)|"
                           r"قرار بود (?:بیار|بذار|بزار)|موجودی (?:نمیزار|نمیذار|نمیگذار)|"
                           r"خبر ?(?:اش|ش|شو|م)? ?(?:بدی|بدید|بدین|کنی|کنید|کنین)(?!\S)")),
    ("decline", re.compile(r"^(?:ن|نه) (?:\S+ ){0,3}(?:دوست ندارم|خوشم نمیاد)$|^(?:نه )?(?:خیلی )?(?:ممنون|مرسی|تشکر|دستتون درد نکنه)?(?: از شما)? ?(?:فعلا )?(?:نمیخوام|نمیخام|منصرف شدم|بیخیال|"
                           r"پشیمون شدم|نیازی نیست|لازم ندارم)(?: ?(?:ممنون|مرسی|فعلا|دیگه))*$")),
    ("ship", re.compile(rf"(?:بفرست|میفرست|ارسال|پست)\S*.*(?<!\S)(?:{_CITY})(?!\S)|(?<!\S)(?:{_CITY})(?!\S).*(?:بفرست|میفرست|ارسال)")),
]
# برای همکار: چرا این پیام به او رسید
REASONS = {"paid": "مشتری می‌گوید پول را پرداخت کرده", "order": "پیگیری سفارش یا مرسوله", "visit": "مشتری می‌خواهد حضوری بیاید",
           "future": "سؤال درباره‌ی آینده‌ی قیمت", "tradein": "مبلغ معاوضه‌ی گوشی مشتری",
           "mydevice": "مشخصات گوشی مشتری برای معاوضه", "repair": "تعمیر یا تعویض قطعه‌ی گوشی مشتری",
           "myreg": "رجیستری گوشی خود مشتری", "tech": "مشکل نرم‌افزار، حساب یا برنامه", "confused": "مشتری جواب ربات را متوجه نشد"}
# فقط سپردن به همکار؛ هیچ قول، قیمت یا سیاستی در این جمله‌ها نیست
LEADS = {"paid": "ممنون 🙏 به همکارم خبر دادم که پرداختتون رو بررسی کنه؛ همین‌جا جوابتون رو می‌ده. اگه رسید دارید همین‌جا بفرستید.",
         "order": "پیامتون رو به همکارم دادم تا وضعیت سفارشتون رو چک کنه و همین‌جا بهتون بگه 📦 "
                  "اگه شماره‌ی سفارش یا اسم ثبت‌شده رو بنویسید سریع‌تر پیدا می‌شه.",
         "visit": "چشم 🙂 به همکارم خبر دادم که تشریف میارید.",
         "future": "درباره‌ی قیمت روزهای آینده نمی‌تونم چیزی بگم 🙏 پیامتون رو به همکارم دادم تا راهنمایی‌تون کنه.",
         "tradein": "این مبلغ به کارشناسی گوشی خودتون بستگی داره 🙏 پیامتون رو به همکارم دادم تا همین‌جا راهنمایی‌تون کنه.",
         "mydevice": "ممنون 🙏 مشخصات گوشی‌تون رو به همکارم دادم تا برای معاوضه همین‌جا راهنمایی‌تون کنه.",
         "repair": "درباره‌ی تعمیر پیامتون رو به همکارم دادم تا دقیق راهنمایی‌تون کنه 🙏 مدل گوشی و مشکلش رو هم بنویسید تا سریع‌تر جواب بگیرید.",
         "myreg": "برای رجیستری گوشی خودتون پیامتون رو به همکارم دادم تا دقیق راهنمایی‌تون کنه 🙏 مدل گوشی رو هم بنویسید.",
         "tech": "پیامتون رو به همکارم دادم تا راهنمایی‌تون کنه 🙏 برای اینکه سریع‌تر حل بشه: مدل گوشی، نسخه‌ی iOS و عکس یا متن خطا رو بفرستید.",
         "confused": "ببخشید که واضح نبود 🙏 به همکارم گفتم خودش همین‌جا براتون توضیح بده."}
HUMAN = frozenset(LEADS)
# موقعیت‌هایی که جوابشان همان نیت آماده‌ی فروشگاه است (متن مال صاحب فروشگاه)
INTENT = {"pricey": "i_discount", "ship": "i_shipping", "restock": "i_notify", "trade": "i_tradein", "hours": "i_hours",
          "advise": "i_advisor", "human": "i_human", "watch": "i_other"}

_MUST_PAY = re.compile(r"(?:چقدر|چقد|چند) ?(?:باید )?(?:بدم|میشه بدم|بزارم|بذارم|بگذارم|اضافه)|مابه ?التفاوت|سر ?ش چند")
_MY_DEVICE = re.compile(r"باتری\S* ?(?:سلامت\S* )?\d{2,3}|ضربه|خط و خش|خش|کارتن|جعبه|باز نشده|تعمیر نشده|سالمه|بدون خط")


def situation(text, trade=False, intent_id=""):
    """نام موقعیت یا ''. trade: پیام‌های قبلی همین مشتری درباره‌ی معاوضه بوده؛ intent_id: نیتی که موتور فهم گفته."""
    t = brain.norm(text)
    if trade and not is_trade(text) and not re.search(r"دارید|دارین|قیمت", t):
        if _MUST_PAY.search(t):
            return "tradein"
        if _MY_DEVICE.search(t):
            return "mydevice"          # «باتریش ۸۰ درصده» مشخصات گوشی خودش است، نه جستجوی کالا
    # «گوشیم ۱۱ هست میخوام با ۱۳ عوض کنم»: معاوضه است حتی اگر «میخوام» موتور را به مشاوره‌ی خرید کشاند
    if is_trade(text) and intent_id in ("", None, "i_advisor", "i_price", "i_stock", "i_condition", "i_order", "i_genuine"):
        return "trade"
    if _my_phone(text, t, intent_id):
        return "mydevice"
    for name, rx in _SITUATIONS:
        if rx.search(t):
            if name == "repair" and re.search(r"شده|نشده|اصل|مدل|قیمت (?:گوشی|ایفون)", t) and not re.search(r"شکست|کنید|کنین|تعمیر", t):
                continue        # «باتریش تعویض شده؟» سلامت کالای ماست، نه تعمیر گوشی مشتری
            if name == "watch" and re.search(r"مشخصات|فرق|چیه", t):
                continue
            if name == "restock" and intent_id == "i_shipping" and concepts.find(t) == "i_shipping":
                continue        # «از شیراز سفارش بدم کی میرسه» رسیدن بسته است، نه موجود شدن کالا
            if name == "ship" and re.search(r"قیمت|لیست|عکس|فیلم", t):
                continue        # «لیست قیمت بفرستید» ارسال کالا نیست
            return name
    return ""


def _my_phone(text, t, intent_id):
    """مشخصات گوشی خود مشتری بی هیچ سؤالی: «گوشیم ایفون x ۶۴ مشکی»، «۱۴ ۱۲۸ هلث ۸۹ … ۱۶ پرومکس ۲۵۶» (معاوضه، نه جستجوی کالا)."""
    if intent_id not in ("", None, "i_price", "i_stock", "i_condition", "i_accessory", "i_products") or \
            re.search(r"شارژر|کابل|هندزفری|دارید|دارین|قیمت|چند|میخوام|میخام|موجود|قسط|رجیستر|ریجستر|گارانتی|قاب|گلس", t):
        return False
    ms = specs.find_models(text)
    detail = re.search(r"هلث|health|سلامت|باتری|گیگ|(?<!\d)(?:64|128|256|512)(?!\d)|خط و خش", t)
    return bool(detail and ((ms and re.match(r"(?:گوشیم|ایفونم|گوشی من|مال من)\b", t)) or (len(ms) >= 2 and re.search(r"هلث|health|سلامت", t))))


def is_custom(it):
    """نیتی که صاحب فروشگاه (یا تأیید مشتری) یاد داده، نه نیت‌های پیش‌فرض: همیشه بر راهنما و پیشنهاد خودکار مقدم است.
    جواب کلی «قیمت» استثناست: جلوی قسط، پیشنهاد و جواب چندسؤالی را نمی‌گیرد."""
    return bool(it) and not str(it.get("id") or "").startswith("i_") and \
        not any(brain.norm(k) == brain.PRICE_KEY for k in it.get("keys") or [])


_HAS_CITY = re.compile(rf"(?<!\S)(?:{_CITY})(?!\S)")


def tailor(answer, text):
    """شهری را که همین حالا گفته دوباره نپرس («برای شیراز ارسال دارید؟»)."""
    if "شهرتون رو بگید" in answer and _HAS_CITY.search(brain.norm(text or "").replace("شهرستان", "")):
        return answer.replace("شهرتون رو بگید تا همکارم هزینه‌ش رو دقیق بگه", "هزینه‌ش رو همکارم دقیق می‌گه")
    return answer


def is_trade(text):
    t = brain.norm(text)
    return bool(catalog.TRADE_RX.search(t)) and not concepts.offtopic(t)      # «موتور هم میخری» معاوضه‌ی گوشی نیست


# «۱۳ نرمال با پرو چه فرقی داره»: طرف دوم همان عدد را دارد (قبلاً «پرو» تنها، تازه‌ترین پرو یعنی ۱۸ پرو فهمیده می‌شد)
_PAIR = re.compile(r"(?<![\d۰-۹])([\d۰-۹]{2})( ?(?:نرمال|معمولی|ساده|پرو ?مکس|پرومکس|پرو|پلاس|مینی))?(\s+(?:با|و|یا)\s+)"
                   r"(?=(?:نرمال|معمولی|ساده|پرو|پلاس|مینی)\S*(?!\s*[\d۰-۹]))")
_PAIR_ASK = re.compile(r"فرق|تفاوت|مقایسه|بهتر|بگیرم|کدوم|کدام")


def expand(text):
    if not text or not _PAIR_ASK.search(text):
        return text
    return _PAIR.sub(lambda m: f"{m.group(1)}{m.group(2) or ''}{m.group(3)}{m.group(1)} ", text)


def with_prev(text, prev):
    """«با ۱۴ پرو چه فرقی داره؟» بعد از «۱۳ پرو»: طرف اول مقایسه، مدل گفتگوست."""
    if not specs.key_of(prev or "") or not re.search(r"فرق|تفاوت|مقایسه|بهتره|یا |نسبت به", brain.norm(text)):
        return text
    ks = specs.find_models(text)
    return f"مقایسه {prev} با {specs.name_of(ks[0])}" if len(ks) == 1 and ks[0] != specs.key_of(prev) and re.match(r"(?:با|یا|نسبت)\b", brain.norm(text)) else text


def parts(text, intents, product=""):
    """پیام چندسؤالی ← [(نوع، بند، نیت یا متن)]؛ نوع: item (نیت)، fact (متن آماده)، inst (کالای قسط). کمتر از دو جواب: [].
    مدلی که در یک بند آمده به بندهای بعدی هم می‌رسد («۱۳ پرو چنده؟ قسطی هم میدید؟»).
    text خام باشد: تصحیح غلط تایپی علامت سؤال را که مرز بندهاست برمی‌دارد."""
    cl = [brain.spell(x, intents) or x for x in brain.clauses(text)]
    if len(cl) < 2:
        return []
    ms = specs.find_models(text)
    if len(ms) >= 2 or (brain.match(text, intents)[0] or {}).get("id") in ("i_compare", "i_notify"):
        return []                   # «بین ۱۲ و ۱۳ کدوم بهتره؟»، «۱۶ و ۱۷ اومد خبرم کنید»: یک سؤال است
    own = ms[0] if ms else None
    prod = specs.name_of(own) if own else product
    out, seen = [], set()
    for c in cl:
        rest = brain.smalltalk(c)[1]
        if not rest:
            continue
        bare = own and own in specs.find_models(c)
        x = installment_item(c, prod)
        fact = "" if x else follow_text(re.sub(r"[\d۰-۹]+(?: ?(?:پرو|مکس|پلاس|مینی))*", " ", c) if bare else c, prod)
        it = None if x or fact else brain.match(rest, intents)[0]
        if it is None and not x and not fact and bare:
            it = next((i for i in intents if i.get("id") == "i_price"), None) or \
                {"id": "i_price", "action": "prices", "answer": "", "button": "💰 لیست قیمت"}
        kind, val = ("inst", x) if x else ("fact", fact) if fact else ("item", it)
        key = kind + (str(it.get("id")) if it else fact[:20] if fact else "")
        if val and key not in seen:
            seen.add(key)
            out.append((kind, c, val))
    return out[:4] if len(out) >= 2 else []


# ---------- ادامه‌ی گفتگو درباره‌ی همان مدل ----------
_INSTALL = re.compile(r"قسط|اقساط|پیش ?پرداخت")
_TERMS = re.compile(r"شرایط|مدارک|ضامن|چک|طلا|سود|درصد|سفته|سرباز|کارمند")
_BATTERY = re.compile(r"باتری|باطری")
_COLOR = re.compile(r"رنگ")
_FACTS = [      # (سؤال مشتری، نام سطر، مقدار از رکورد دانشنامه)
    (r"دوربین|عکاسی|کیفیت عکس|مگاپیکسل", "📸 دوربین پشت", lambda r: apple_db._cam(r.get("rear_cameras"))),
    (r"سلفی|دوربین جلو", "🤳 دوربین جلو", lambda r: apple_db._cam(r.get("front_camera"))),
    (r"ضد ?اب|ضداب", "💧 ضدآب", lambda r: r.get("water") or ""),
    (r"صفحه ?نمایش|صفحه(?:ش|اش)? چند|نمایشگر|اینچ|هرتز", "📐 صفحه", lambda r: apple_db._display(r.get("display"))),
    (r"تراشه|چیپ|پردازنده|سی ?پی ?یو", "⚙️ تراشه", lambda r: r.get("chip") or ""),
    (r"وزن|چند گرم|سنگین", "⚖️ وزن", lambda r: f"{apple_db.fa(r['weight_g'])} گرم" if r.get("weight_g") else ""),
    (r"(?<!\S)ios|ای ?او ?اس|اپدیت|ابدیت", "🛠 نرم‌افزار", lambda r: apple_db._support(r)),
    (r"درگاه|پورت|تایپ ?سی|type ?c|لایتنینگ", "🔌 درگاه", lambda r: r.get("port") or ""),
    (r"چه سالی|سال ساخت|مدل چنده|کی اومده", "📅 سال عرضه", lambda r: apple_db.fa(r["year"]) if r.get("year") else ""),
    (r"سیم ?کارت|دو سیم|esim|ای سیم", "📶 سیم‌کارت", lambda r: r.get("sim") or ""),
]
_FACTS = [(re.compile(rx), name, f) for rx, name, f in _FACTS]


def fact_lines(r, text):
    """فقط همان مشخصه‌ای که پرسیده؛ [] اگر مشخصه‌ی معینی نپرسیده یا داده‌اش نیست."""
    t = brain.norm(text)
    if re.search(r"مشخصات|سخت ?افزار", t):
        return []
    return [f"{name}: {v}" for rx, name, f in _FACTS if rx.search(t) for v in [f(r)] if v]


def own_model(text):
    """مدلی که خود همین پیام گفته (نه مدل گفتگو)."""
    q = catalog.parse(text)
    return q.get("model") or q.get("variant") or q.get("acc") or brain.product(text) or ""


def _stock(key):
    return catalog.search({"model": key, "phone": True}) if catalog.items else []


def installment_item(text, product=""):
    """کالایی که قسطش را پرسیده («قسطی ۱۳ پرو چند»، یا «قسطی چطور؟» درباره‌ی مدل گفتگو)؛ None اگر شرایط کلی پرسیده."""
    t = brain.norm(text)
    if not _INSTALL.search(t) or _TERMS.search(t) or is_trade(text):
        return None
    q = catalog.parse(text, product)
    if not catalog.items or not (q.get("model") or q.get("variant")):
        return None
    q.pop("max", None); q.pop("min", None)
    return next((x for x in catalog.search(q) if x.get("price")), None)


def follow_text(text, product):
    """جواب کوتاه به سؤال ادامه‌دار درباره‌ی مدل گفتگو (متن ساده)، یا ''. فقط وقتی پیام خودش مدلی نگفته."""
    key = specs.key_of(product or "")
    if not key or is_trade(text) or own_model(text) or len(brain.tokens(text)) > 9:
        return ""
    t = brain.norm(text)
    name = specs.name_of(key)
    items = _stock(key)
    if _BATTERY.search(t) and not re.search(r"عوض|تعویض|خراب|\d", t):
        rows = [(x["attrs"].get("سلامت باتری"), x) for x in items if x["attrs"].get("سلامت باتری")]
        if rows:
            return f"🔋 سلامت باتری {name}‌های موجود:\n" + "\n".join(
                "• " + " · ".join(b for b in (catalog.fa(b), x["attrs"].get("حافظه", ""), x["attrs"].get("رنگ", "")) if b)
                for b, x in rows[:4])
        return ""
    if _COLOR.search(t) and not catalog.parse(text).get("color"):
        cols = list(dict.fromkeys(x["attrs"].get("رنگ") for x in items if x["attrs"].get("رنگ")))
        return f"🎨 رنگ‌های موجود {name}: " + "، ".join(cols) if cols else ""
    r = next((r for r in apple_db.find(name) if r.get("category") == "iphone"), None)
    got = fact_lines(r, text) if r else []
    return f"📱 {name}\n" + "\n".join(got) if got else ""


def is_general(text):
    """سؤال درباره‌ی همه‌ی گوشی‌هاست، نه مدل گفتگو: «ارزون‌ترین گوشی چنده»، «لیست قیمت»، «چی دارید»."""
    t = brain.norm(text)
    return bool(re.search(r"همین (?:دو|سه|چند) ?تا.*دار|(?:گرون|گران|ارزون|ارزان) ?ترین(?! ?ش)(?!\S*ش(?!\S))|بهترین|(?<!\S)لیست|چی ?دار(?:ید|ین)|گوشی ?(?:ها|یا)", t))


def about_it(text, product):
    """جواب سؤال ادامه‌دار درباره‌ی مدل گفتگو («دوربینش خوبه؟»)؛ '' اگر از همه‌ی مدل‌ها می‌پرسد («کدوم دوربینش بهتره؟»)."""
    if is_general(text) or re.search(r"کدوم|کدام|پیشنهاد", brain.norm(text)):
        return ""
    return follow_text(text, product)


def follow_query(text, product, intent_id=""):
    """«۲۵۶ ندارید؟»، «مشکیش؟»، «ارزون‌ترینش»: همان جستجو روی مدل گفتگو؛ None اگر ادامه‌ی جستجو نیست."""
    if not specs.key_of(product or "") or is_trade(text) or own_model(text) or is_general(text) or len(brain.tokens(text)) > 7:
        return None
    if intent_id not in ("", None, "i_price", "i_stock", "i_discount", "i_condition"):
        return None
    q = catalog.parse(text)
    if intent_id == "i_discount" and not re.search(r"(?:ارزون|ارزان) ?(?:تر|ترین)ش", brain.norm(text)):
        return None             # «یکم ارزونتر حساب کن» تخفیف است، نه جستجو
    if "max" in q or "min" in q or not any(k in q for k in ("storage", "color", "sort", "new")):
        return None             # بودجه‌ی تازه یعنی همه‌ی مدل‌ها، نه فقط مدل قبلی
    return catalog.parse(text, product)


def hinted_search(text, q, intent_id, have_rx):
    """مدل را خود پیام نگفته و فقط از گفتگو یا پست معلوم است: فقط اگر واقعاً قیمت یا موجودی می‌پرسد جستجوی کالاست.
    بی این، هر پیامی بعد از «۱۳ پرو دارید؟» («مرسی»، «میخوامش») دوباره لیست قیمت می‌گرفت."""
    if is_trade(text):
        return False
    if intent_id not in ("", None, "i_price", "i_stock"):
        return False
    return bool(have_rx.search(brain.norm(text))) or any(k in q for k in ("storage", "color", "sort", "new", "max", "min"))


LONG_WORDS = 22


def is_long(text):
    """پیام بلند و چندبخشی: موتور آفلاین فقط به یک تکه‌اش جواب می‌دهد؛ اگر هوش مصنوعی روشن است بهتر است همان بخواندش."""
    return len(brain.tokens(text)) >= LONG_WORDS


SIMPLE_WORDS = 5
_NEEDS_CORE = re.compile(r"چرا|چطور|چجوری|چگونه|فرق|تفاوت|بهتر|پیشنهاد|راهنما|مشاوره|کدوم|کدام|بنظر|به ?نظر|اگه|اگر|ولی|اما|برای (?:چی|کی)|خوبه|خوبن|چطوره|ارزش")


def instant(text, a, q, trade=False, multi=(), product=""):
    """جواب آماده کافی است؟ (قاعده‌ی مشترک هر سه کانال؛ a: خروجی brain.analyze، q: خروجی catalog.parse، multi: match_all)
    شکایت، پرداخت و احوال‌پرسی همیشه بله (پیگیری سفارش نه: هسته وضعیت سفارش خود مشتری را می‌بیند)؛ خواسته‌ی کوتاه و روشن هم بله؛ بقیه مال هسته‌ی مرکزی."""
    if brain.mood(text) in ("complaint", "wait") or not a["rest"]:
        return True
    it = a["intent"] or {}
    if situation(text, trade, it.get("id")) in (HUMAN - {"order", "future"}) | {"decline", "restock", "hours", "human"}:
        return True
    n = brain.tokens(a["rest"])
    if len(n) > SIMPLE_WORDS or len(multi) >= 2 or _NEEDS_CORE.search(brain.norm(a["rest"])):
        return False
    if product and (follow_text(text, product) or follow_query(text, product, it.get("id")) is not None):
        return True             # «باتریش چنده؟»، «۲۵۶ ندارید؟»: عدد دقیق از فهرست زنده
    if it.get("id") not in ("i_price", "i_stock", "i_accessory") and it:
        return float(a["score"] or 0) >= 1.0
    if q.get("rest"):
        return False
    # «۱۳ پرو چنده»: لیست زنده کامل‌ترین جواب است؛ «چنده؟» تنها باید از گفتگو فهمیده شود
    return bool(q.get("model") or q.get("variant") or q.get("acc")) or is_general(text)


def day_in(text):
    """روزی که مشتری نام برده («جمعه‌ها بازید؟») با شماره‌ی هفته‌ی شمسی، یا None. فردا و امروز را خود کانال حساب می‌کند."""
    t = brain.norm(text)
    for k, rx in (("1", r"یک ?شنبه"), ("2", r"دو ?شنبه"), ("3", r"سه ?شنبه"), ("4", r"چهار ?شنبه"), ("5", r"پنج ?شنبه"),
                  ("6", r"جمعه"), ("0", r"(?<!\S)شنبه")):
        if re.search(rx, t):
            return k
    if re.search(r"پس ?فردا", t):
        return "+2"
    return "+1" if re.search(r"(?<!\S)فردا", t) else None


def day_line(text, schedule, today):
    """«جمعه: ۱۷:۰۰ تا ۲۳:۰۰» برای روز پرسیده‌شده؛ '' اگر روزی نگفته. today: شماره‌ی روز امروز."""
    k = day_in(text)
    if k is None or not schedule:
        return ""
    if k.startswith("+"):
        k = str((int(today) + int(k)) % 7)
    names = ("شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه")
    day = schedule.get(k) or {}
    when = " و ".join(f"{catalog.fa(s['from'])} تا {catalog.fa(s['to'])}" for s in day.get("shifts", []) if s.get("from") and s.get("to"))
    return f"📅 {names[int(k)]}: {when}" if day.get("open") and when else f"📅 {names[int(k)]}: تعطیل"
