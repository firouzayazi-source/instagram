"""موضوع گفتگو (۳ دی ۱۴۰۵): از اولین پیام تا آخرین، ربات یادش هست درباره‌ی چه حرف می‌زنند.

صاحب پیج: «می‌پرسه ۱۳ داری، می‌فرسته؛ بعد می‌گه باتریش چنده، دیگه نمی‌فهمه». قبلاً فقط اسم مدلی که مشتری گفته بود یاد
می‌ماند، نه گوشی‌هایی که خود ربات نشان داده بود. حالت (state) یک دیکشنری ساده است که هر کانال جای خودش نگه می‌دارد:
  items   شناسه‌ی گوشی‌هایی که الان حرفشان است (آخرین لیست، یا همان یکی که مشتری انتخاب کرد)
  asked   مدلی که خواسته و موجود نبود (گوشی‌های نشان‌داده هم‌خانواده‌اند)
  ask     آخرین چیزی که پرسید (battery، price…) تا «۱۴ چی؟» همان سؤال درباره‌ی ۱۴ باشد
  topic   آخرین موضوع غیر از کالا (اقساط، ارسال…) تا «هزینش چقدره؟» بعد از ارسال، هزینه‌ی ارسال باشد
  last    item یا topic: حرف آخر کدام بود
حرف مشتری که عوض شد (مدل تازه، «لیست»، معاوضه) موضوع هم عوض می‌شود. هر عدد از فهرست زنده می‌آید، نه از حافظه."""
import html
import re
import time

import apple_db
import brain
import catalog
import concepts
import dialog
import specs

TTL = 12 * 3600
MAX_KEEP, MAX_SHOW = 30, 6
S, E = concepts.S, concepts.E

_ASKS = [      # (نام، سؤال مشتری)؛ اولی که بخورد
    ("battery", r"باتری|باطری|هلث|health"),
    ("registry", r"رجیستر|ریجستر|رجستر"),
    ("warranty", r"گارانتی|ضمانت|مهلت تست"),
    ("storage", rf"حافظه|{S}(?:چند|چقدر) گیگ|{S}گیگش"),
    ("color", r"رنگ"),
    ("state", rf"{S}(?:سالم|تمیز|خط و خش|خش|تعمیر|باز شده|باز نشده|دست خورده|دست نخورده|قطعه|ضربه|نو(?:ه|ست|عه)?|اک(?:ه|بنده)?|کارکرده(?:س|ست)?|استوکه?|چقدر کار کرده|چند ماه کار کرده){E}"),
    ("left", rf"{S}(?:هنوز (?:هست|دارید|دارین|موجوده)|چند تا (?:دارید|دارین|مونده|موجوده)|موجوده|موجود هست|هستش هنوز){E}"),
    ("price", rf"{S}(?:قیمت\S*|چند|چنده|چقدر\S*|چقد\S*){E}"),
]
_ASKS = [(k, re.compile(rx)) for k, rx in _ASKS]
_ORD = [(re.compile(rf"{S}(?:اولی|اولیه|اولیش|شماره (?:1|یک)|گزینه (?:1|یک|اول)){E}"), 0),
        (re.compile(rf"{S}(?:دومی|دومیه|دومیش|شماره (?:2|دو)|گزینه (?:2|دو|دوم)){E}"), 1),
        (re.compile(rf"{S}(?:سومی|سومیه|سومیش|شماره (?:3|سه)|گزینه (?:3|سه|سوم)){E}"), 2),
        (re.compile(rf"{S}(?:چهارمی|شماره (?:4|چهار)){E}"), 3), (re.compile(rf"{S}(?:پنجمی|شماره (?:5|پنج)){E}"), 4),
        (re.compile(rf"{S}(?:اخری|اخریه|اخریش){E}"), -1)]
_CHEAP = re.compile(rf"{S}(?:ارزونه|ارزونش|ارزونترش|ارزون ?ترینش|ارزونتره|ارزون تره|ارزونترینش){E}")
_DEAR = re.compile(rf"{S}(?:گرونه|گرونش|گرونترش|گرون ?ترینش|گرونتره){E}")
# «گرونه»، «خیلی گرونه که»: اعتراض به قیمت است، نه انتخاب گران‌ترینِ لیست (عکس صاحب پیج، ۱۱ دی)؛ «اون گرونه»، «گرونه چنده» انتخاب است
_COSTLY = re.compile(r"^(?:(?:خیلی|خب|وای|اوه|چقدر|چقد|چه|یکم|یه کم|انقدر|اینقدر|نه|ولی|اخه|قیمتش|واقعا|بابا|داداش|باز|هنوز)\s+)*گرونه"
                     r"(?:\s+(?:که|برام|برای من|واسم|خیلی|دیگه|بابا|داداش|عزیز|واقعا|قیمتش|نسبت به بازار))*$")
# «باتری بالا می‌خوام»، «باتری بهتر ندارید؟»: گوشی با باتری بهتر می‌خواهد، نه تکرار درصد همین‌ها
_HIGH_BAT = re.compile(r"(?:باتری|هلث)\S*\s+(?:\S+\s+)?(?:بالا|بالاتر|بهتر|سالم|سالمتر|سالم تر|قوی|قویتر|قوی تر|خوب|بیشتر|نو تر)(?!\S)"
                       r"(?:\s+(?:می ?خوام|می ?خواستم|می ?خواهم|لازم دارم|باشه|ن?دارید|ن?دارین|ن?داری|بدید|بدین|معرفی\S*|چی|هم|رو|نیست|هست|تر|موجوده?|بفرست\S*)(?!\S))*$")
GOOD_BAT = 85
# «باتریش فابریکه؟»، «تعویض شده؟»، «قطعه‌ای عوض شده؟»: جوابش در دفترچه‌ی سلامت همان کالاست (به گفته‌ی صاحب پیج، نه سؤال از همکار)
_CHANGED = re.compile(rf"(?:باتری|قطعه|قطعات|چیزی)\S* .*(?:تعویض|عوض|تعمیر)\S* ?(?:ی )?(?:شده|نشده|شدس|نشدس|شدست|کردید|کردین|ن?خورده|(?:هست|نیست)){E}|"
                      rf"(?:باتری)\S* .*{S}(?:فابریک\S*|اصل|اصلی|اصلیه|اصله|اورجینال\S*|شرکتی|شرکتیه|تعویضی\S*){E}|"
                      rf"{S}(?:باز|تعمیر) (?:شده|نشده|شدس|نشدس|شدست){E}|"
                      r"^(?:تعویض|عوض) (?:شده|نشده|شدس|نشدس|شدست)$|^فابریک(?:ه|ن|س|ست)?$")
# «باتریش ۷۷ درصده، بد نیست؟»: نگرانی از درصد، نه پرسیدن خود درصد
_BAT_WORRY = re.compile(rf"(?:باتری|هلث)\S* .*(?:بد (?:نیست|نباشه)|کم نیست|پایین نیست|{S}(?:کمه|پایینه|ضعیفه)|خیلی (?:کم|پایین)|مشکلی? (?:نداره|نیست|نمیشه)|زود (?:خالی|تموم)|خراب نیست)")
_AWAY = re.compile(rf"{S}(?:فرق\S*|تفاوت\S*|مقایسه\S*|بهتر\S*|بهترین|پیشنهاد\S*|کدوم\S*|کدام\S*|بودجه\S*|لیست|تخفیف|عوض|تعویض|معاوضه|گوشیم|گوشیمو|موبایلم)")
_VERSUS = re.compile(rf"{S}(?:فرقشون|فرق ?(?:این|اینا|اینها|دوتاش|دو تاش)\S*|تفاوتشون|مقایسه\S*|کدومش|کدومشون|کدوم(?: \S+)? بهتره?)\S*")
_WHICH = re.compile(rf"{S}(?:کدوم|کدومش|کدومشون|کدومو|کدوما|کدام|کدو){E}")
# «کدوم بهتره؟»، «کدوم از این ۱۳ها که دادی؟»، «فرقشون چیه؟»، «بهترینشون کدومه؟»: انتخاب بین همین‌هایی که نشان داد
_CHOOSE = re.compile(rf"{S}(?:کدوم|کدومش|کدومشون|کدومو|کدومه|کدام|کدو){E}|{S}(?:فرقشون|تفاوتشون|فرقش|بهترینشون|بهترینش|فرق (?:این|اینا|اینها)\S*|مقایسه ?(?:شون|کن\S*)|از (?:بین|میون|میان) (?:این|همین|اینا|اونا|گوشی|\d+)\S*|بین (?:این|همین)\S*)")
_FOR_USE = re.compile(rf"{S}(?:برای|واسه|بودجه\S*|مدل|رنگ|شهر|پاساژ|خیابون|روز){E}")
_ITSELF = re.compile(rf"{S}(?:خود گوشی|خودش|گوشیه|گوشیش){E}")
_BUY = re.compile(rf"{S}(?:میخوامش|همینو میخوام|همین رو میخوام|همینو برمیدارم|برش میدارم|برمیدارمش|میخرمش|رزروش\S*|(?:رو|و) میخوام|سفارش (?:بدم|میدم|میخوام)|خریدارشم|رزرو (?:کن\S*|میخوام)|نگهش دار\S*|برام نگه\S*){E}")
_SAME = re.compile(rf"{S}(?:چی|چطور|چطوره|چیه|پس|هم){E}")

# ادامه‌ی موضوعی که کالا نیست: بعد از «ارسال دارید؟»، «هزینش چقدره؟» یعنی هزینه‌ی ارسال
_TOPIC = {
    "i_install": r"چند ?ماه\S*|پیش(?! ?(?:شما|تون))\S*|ضامن\S*|چک|چکش|سود\S*|مدارک\S*|سفته|درصد|هر ماه|ماهی|قسطش\S*|شرایطش\S*|سند|کارمند\S*",
    "i_shipping": rf"(?:{concepts.CITY}|تهران|قم)\S*|شهرستان\S*|هزین\S*|کرایه\S*|طول|چند روز\S*|چند روزه|کی میرسه|چقدر\S*|چقد\S*|پولش|رایگان\S*|بیمه\S*|امن\S*|چطوری|چجوری|با چی",
    "i_warranty": r"چند (?:روز|ماه|وقت)\S*|شامل\S*|تا کی|شرایطش\S*|کجا\S*|چجوری|چطوری", "i_return": r"چند (?:روز|وقت)\S*|تا کی|شرایطش\S*|چجوری|چطوری|پولم\S*|پول",
    "i_registry": r"هزین\S*|چقدر\S*|چقد\S*|چند|چنده|به نام\S*|انجام\S*|خودتون", "i_address": r"پارکینگ\S*|طبقه\S*|پاساژ\S*|چطوری|چجوری|دور\S*|نزدیک\S*|دقیق\S*|نقشه\S*|لوکیشن\S*",
    "i_hours": r"جمعه\S*|پنجشنبه\S*|فردا|ظهر\S*|عصر\S*|شب\S*|صبح\S*|تعطیل\S*|تا کی", "i_payment": r"شماره|شمارش|کارت|شبا|قسط\S*|چک",
    "i_snapppay": r"شرایط\S*|چند ?ماه\S*|مدارک\S*|چجوری|چطوری|سقف\S*", "i_tradein": r"چند|چنده|چقدر\S*|چقد\S*|کارشناسی\S*|چجوری|چطوری|مدارک\S*|کارتن\S*|جعبه\S*",
}
_TOPIC = {k: re.compile(rf"{S}(?:{v}){E}") for k, v in _TOPIC.items()}


def fresh(state, now=None):
    """همان حالت اگر هنوز تازه است، وگرنه یک حالت خالی."""
    return state if state and (now or time.time()) - state.get("ts", 0) < TTL else {}


def show(state, items, asked=""):
    """ربات این کالاها را نشان داد: از این به بعد حرف همین‌هاست. asked: مدلی که خواسته بود و موجود نبود."""
    ids = [str(x["id"]) for x in items[:MAX_KEEP]]
    state.update(items=ids, list=ids, asked=asked, last="item", ts=time.time())
    state.pop("pending", None); state.pop("chose", None)
    return state


def show_near(state, near, model):
    """مدل با این مشخصات نبود و هم‌خانواده‌هایش رفت. اگر خود مدل هست («۲۵۶ ندارید؟») حرف هنوز همان مدل است."""
    own = catalog.search({"model": model, "phone": True}) if model else []
    return show(state, own) if own else show(state, near, model)


def show_named(state, text):
    """«۱۳ پرو و ۱۴ پرو دارید؟»: حرف هر دو است، نه فقط آخرینی که جوابش رفت."""
    ms = specs.find_models(text)
    if len(ms) < 2 or not catalog.items or dialog.is_trade(text):
        return False
    xs = [x for m in ms for x in catalog.search({"model": m, "phone": True})]
    if len({x["model"] for x in xs}) >= 2:
        show(state, xs)
        return True
    return False


def topic(state, intent_id):
    """جواب یک موضوع دیگر رفت (اقساط، ارسال…). کالاها یادش می‌مانند."""
    if intent_id in _TOPIC:
        state.update(topic=intent_id, last="topic", ts=time.time())
    return state


def items_of(state, key="items"):
    """items: گوشی‌هایی که الان حرفشان است؛ list: همه‌ی آخرین لیست («سومی چند؟» و بعد «ارزونه چی؟» از همان لیست است)."""
    by = {str(x["id"]): x for x in catalog.in_stock()}
    return [by[i] for i in (state or {}).get(key) or [] if i in by]


def one(raw):
    """«خط و خش» یک چیز است، نه دو سؤال."""
    raw = re.sub(r"خط\s*و\s*خش", "خش", raw or "")
    return re.sub(r"[،؛؟?!.\n]+", " ", raw) if _BAT_WORRY.search(brain.norm(raw)) else raw      # «باتریش ۷۷ درصده، بد نیست؟»


def ask_of(text):
    t = brain.norm(text)
    return next((k for k, rx in _ASKS if rx.search(t)), "")


def _ORD_ANY(t):
    return any(rx.search(t) for rx, _ in _ORD)


def _pick(t, q, xs):
    """(کالاهایی که منظورش است، انتخاب روشن بود؟). «دومی»، «مشکیه»، «۲۵۶ ایش»، «ارزونه»، یا مدلی از همان لیست."""
    for rx, i in _ORD:
        if rx.search(t) and len(xs) > (i if i >= 0 else 0):
            return [xs[i]], True
    out, by = xs, False
    if q.get("model"):
        out, by = [x for x in out if x["model"] == q["model"]], True
    if q.get("color"):
        out, by = [x for x in out if any(e in x["attrs"].get("رنگ", "").lower() or e in x["attrs"].get("رنگ", "") for e in (q["color"][0], *q["color"][1]))], True
    if q.get("storage"):
        out, by = [x for x in out if q["storage"] in brain.norm(x["attrs"].get("حافظه", "") + " " + x["name"])], True
    # «اونی که باتریش ۸۵ه»، «۱۵۵ تومنیه»: با عددی که در لیست دید نشانش می‌دهد
    if q.get("battery") and (hit := [x for x in out if catalog._battery(x) == q["battery"]]):
        out, by = hit, True
    elif q.get("max") and q.get("min") and not _ORD_ANY(t) and (hit := [x for x in out if x["price"] and abs(x["price"] - (q["max"] + q["min"]) / 2) < 1_500_000]):
        out, by = hit[:1], True
    if out and _CHEAP.search(t):
        out, by = [min(out, key=lambda x: x["price"] or 10 ** 12)], True
    elif out and _DEAR.search(t):
        out, by = [max(out, key=lambda x: x["price"])], True
    return out, by


def label(x):
    a, name = x["attrs"], x["name"]
    bits = [a.get("رنگ", "")] + ([a.get("حافظه", "")] if not re.search(r"\d{3}|ترا", name) else [])
    return name + "".join(f" · {b}" for b in bits if b and b not in name)


def _value(ask, x):
    a = x["attrs"]
    if ask == "battery":
        b = a.get("سلامت باتری")
        return catalog.fa(b) if b else ("نو و پلمب" if not x["used"] else "در لیست ثبت نشده")
    if ask == "price":
        return catalog.fmt_price(x["price"])
    if ask == "color":
        return a.get("رنگ") or "در لیست ثبت نشده"
    if ask == "storage":
        return a.get("حافظه") or "در لیست ثبت نشده"
    if ask == "registry":
        return a.get("رجیستر") or "در لیست ثبت نشده"
    if ask == "warranty":
        return "کارکرده؛ ۷ روز مهلت تست برای ایراد فنی" if x["used"] else "نو و پلمب؛ گارانتی شرکتی خودش"
    if ask == "state":
        b = a.get("سلامت باتری")
        return ("کارکرده؛ پیش از فروش بررسی شده، ۷ روز مهلت تست فنی" + (f"، باتری {catalog.fa(b)}" if b else "")) if x["used"] else "نو و پلمب"
    if ask == "left":
        return "موجوده ✅" + (f" ({catalog.fa(x['left'])} عدد)" if x.get("left") else "")
    return ""


_HEAD = {"battery": "🔋 سلامت باتری", "price": "💰 قیمت", "color": "🎨 رنگ", "storage": "💾 حافظه", "registry": "📝 رجیستری",
         "warranty": "🛡 گارانتی", "state": "🔍 وضعیت", "left": "📦 موجودی"}


def _sep(x):
    """اسم کالا و «:»؛ بعد از رنگ انگلیسی، دونقطه را سر جای فارسی‌اش نگه می‌دارد."""
    t = label(x)
    return t + ("\u200f:" if re.search(r"[A-Za-z]$", t) else ":")


def _high_battery(text, state, q):
    """گوشی‌های موجود با باتری بهتر: اول همان مدلی که حرفش است؛ اگر باتری خوبی ندارد صادقانه می‌گوید و نزدیک‌ترین‌ها از نظر قیمت را می‌آورد."""
    bat = lambda x: catalog._battery(x) or 0
    row = lambda x: f"• {_sep(x)} {catalog.fa(bat(x))}%، {catalog.fmt_price(x['price'])}"
    every = [x for x in catalog.search({"phone": True}) if bat(x) and x["price"]]
    models = {q["model"]} if q.get("model") else {x["model"] for x in items_of(state, "list") if x["model"]} if state else set()
    own = sorted((x for x in every if x["model"] in models), key=lambda x: (-bat(x), x["price"]))
    good = [x for x in own if bat(x) >= GOOD_BAT][:3]
    if good:
        head, xs = "🔋 از همین‌ها، باتری‌های بالاتر:" if len(good) > 1 else "🔋 از همین‌ها، بهترین باتری:", good
    else:
        rest = [x for x in every if x["model"] not in models and bat(x) >= max(GOOD_BAT, bat(own[0]) + 1 if own else 0)]
        near = own[0]["price"] if own else 0
        xs = sorted(sorted(rest, key=lambda x: abs(x["price"] - near))[:3], key=lambda x: x["price"])
        if own:
            head = f"🔋 بالاترین باتری بین {'آیفون‌های ' + catalog.model_name(own[0]['model']).replace('آیفون ', '') if len(models) == 1 else 'همین گوشی‌ها'}، {catalog.fa(bat(own[0]))}٪ه:\n{row(own[0])}"
            head += "\n\nبا باتری بالاتر، نزدیک به همین قیمت این‌ها رو داریم:" if xs else "\n\nفعلاً باتری بالاتر از این تو کارکرده‌ها موجود نیست."
            if not xs:
                show(state, own[:1])
                return {"text": head, "html": False, "items": own[:1]}
        else:
            head = f"🔋 گوشی‌های موجود با باتری {catalog.fa(GOOD_BAT)}٪ به بالا، از ارزان‌ترین:"
        if not xs:
            return None
    show(state, xs); state["ask"] = "battery"
    return {"text": head + "\n" + "\n".join(map(row, xs)), "html": False, "items": xs}


def _book(x, word):
    """مقدار یک سطر دفترچه‌ی سلامت («باتری»، «باز شدن»)؛ "" اگر نیست."""
    return next((v for k, v in (x.get("health") or {}).items() if k.startswith(word)), "")


def _changed(text, t, state, q):
    """فابریک بودن باتری، تعویض قطعه و باز شدن، فقط از دفترچه‌ی سلامت هر کالا؛ جایی که دفترچه نیست چیزی ادعا نمی‌شود."""
    rule = "هر قطعه‌ای عوض شده باشه، تو توضیحات و دفترچه‌ی سلامت همون گوشی می‌نویسیم 🙏"
    pool = [x for x in items_of(state, "list") if x["model"]] if state else []
    got, clear = _pick(t, {k: v for k, v in q.items() if k != "battery"}, pool) if pool else ([], False)
    xs = [x for x in (got if clear and got else items_of(state) if state else []) if x["model"]]
    if q.get("model") and not any(x["model"] == q["model"] for x in xs):
        xs = catalog.search({"model": q["model"], "phone": True})
        if xs:
            show(state, xs)
    if not xs:
        return {"text": rule + "\nمدلش رو بگید تا همون رو براتون نگاه کنم.", "html": False, "items": []}
    bat = not re.search(r"قطعه|قطعات|چیزی|باز |تعمیر", t)          # «تعویض شده؟» تنها یعنی باتری

    def told(x):
        if not x["used"]:
            return "نو و پلمبه ✅"
        if not x.get("health"):
            return "دفترچه‌ی سلامتش هنوز تو سایت ثبت نشده"
        if bat:
            v = _book(x, "باتری")
            return "باتریش اصلی و سالمه ✅" if v == "اصلی و سالم" else f"باتری: {v}" if v else "وضعیت باتریش تو دفترچه ثبت نشده"
        rep = [f"{k} {v}" for k, v in x["health"].items() if re.search("تعویض|تعمیر", v) and not k.startswith("باز شدن")]
        return "؛ ".join(rep) if rep else "قطعه‌ی تعویضی تو دفترچه‌ش ثبت نشده" + (f"، {o}" if (o := _book(x, "باز شدن")) else "") + " ✅"
    state.update(last="item", ts=time.time())
    body = f"{'🔋' if bat else '🔍'} {_sep(xs[0])} {told(xs[0])}" if len(xs) == 1 else \
        "\n".join(f"• {_sep(x)} {told(x)}" for x in xs[:MAX_SHOW])
    return {"text": f"{body}\n\n{rule}", "html": False, "items": xs}


def _worry(t, state, q):
    """نگرانی از درصد باتری، با لحن خود صاحب پیج: راحت، راستگو، با راه‌حل. «فابریک» فقط وقتی دفترچه‌ی همان گوشی بگوید «اصلی»."""
    xs = [x for x in items_of(state) if x["model"]] if state else []
    hit = [x for x in (items_of(state, "list") if state else []) if q.get("battery") and catalog._battery(x) == q["battery"]]
    xs = hit[:1] if hit else xs if len(xs) == 1 and not q.get("battery") else []
    b = q.get("battery") or (catalog._battery(xs[0]) if xs else None)
    if not b or not 50 <= b <= 100:
        return None
    if xs:
        state.update(items=[str(xs[0]["id"])], last="item", ts=time.time())
    if b >= GOOD_BAT:
        return {"text": f"{catalog.fa(b)}٪ برای گوشی کارکرده خوبه 🙂 خیالتون راحت.", "html": False, "items": xs}
    state["offer"] = "battery"
    why = "باتریش فابریکه و این درصد برای گوشی کارکرده طبیعیه." if xs and _book(xs[0], "باتری").startswith("اصلی") else \
        "این درصد برای گوشی کارکرده طبیعیه."
    return {"text": f"نگران نباشید، برای کار سبک جواب می‌ده. {why} اگه نیاز بود، راحت براتون عوضش می‌کنیم؛ فقط هزینه‌ی باتری جداست 🙏 "
                    "اگه باتری بالاتر می‌خواید بگید تا نشونتون بدم.", "html": False, "items": xs}


def _reply(ask, xs, state, text):
    """متن جواب یک سؤال درباره‌ی همین کالاها."""
    xs = [x for x in xs if x["model"]] or xs
    models = {x["model"] for x in xs}
    if ask == "color" and len(models) == 1 and None not in models:      # «رنگ دیگه؟»: همه‌ی رنگ‌های موجود همان مدل
        m = models.pop()
        cols = list(dict.fromkeys(x["attrs"].get("رنگ") for x in catalog.search({"model": m, "phone": True}) if x["attrs"].get("رنگ")))
        if cols:
            return f"🎨 رنگ‌های موجود {catalog.model_name(m)}: " + "، ".join(cols)
    pre = f"{catalog.model_name(state['asked'])} الان موجود نیست؛ درباره‌ی گوشی‌هایی که فرستادم:\n" if state.get("asked") else ""
    if len(xs) == 1:
        out = f"{_HEAD[ask]} {_sep(xs[0])} {_value(ask, xs[0])}"
    else:
        out = f"{_HEAD[ask]}:\n" + "\n".join(f"• {_sep(x)} {_value(ask, x)}" for x in xs[:MAX_SHOW])
        if len(xs) > MAX_SHOW:
            out += f"\nو {catalog.fa(len(xs) - MAX_SHOW)} گوشی دیگه؛ اسم مدل رو بنویسید تا همون رو بگم."
        if _WHICH.search(brain.norm(text)) and ask in ("battery", "price"):      # «باتری کدوم بهتره؟»
            num = (lambda x: -(catalog._battery(x) or 0)) if ask == "battery" else (lambda x: x["price"] or 10 ** 12)
            out += f"\n👈 {'بیشترین سلامت باتری' if ask == 'battery' else 'ارزان‌ترین'}: {label(min(xs, key=num))}"
    if ask == "state" and re.search(r"تعمیر|باز|دست|قطعه|ضربه", brain.norm(text)) or \
            "ثبت نشده" in out:
        out += "\nجزئیات دقیق‌تر همین گوشی رو همکارم می‌گه؛ کافیه بنویسید «همکار»."
    return pre + out


def _why(x, pool):
    """«چرا سومی گرون‌تره؟»: تفاوت‌های ثبت‌شده با ارزان‌ترین همان لیست."""
    low = min((y for y in pool if y["price"]), key=lambda y: y["price"], default=None)
    if not low or low is x or x["price"] <= low["price"]:
        return ""
    a, b, why = x["attrs"], low["attrs"], []
    if a.get("حافظه") and a.get("حافظه") != b.get("حافظه"):
        why.append(f"حافظه‌اش {a['حافظه']} است" + (f" (اون یکی {b['حافظه']})" if b.get("حافظه") else ""))
    if x["model"] != low["model"]:
        why.append(f"مدلش {catalog.model_name(x['model'])} است")
    if low["used"] and not x["used"]:
        why.append("نو و پلمبه")
    elif (catalog._battery(x) or 0) > (catalog._battery(low) or 0):
        why.append(f"باتریش سالم‌تره ({catalog.fa(a['سلامت باتری'])})")
    head = f"{label(x)} از {label(low)} {catalog.short_price(x['price'] - low['price'])} گرون‌تره"
    return f"{head}؛ چون " + " و ".join(why) + "." if why else f"{head}. دلیل دقیقش رو همکارم می‌گه؛ کافیه بنویسید «همکار»."


def _choose(xs, again=False):
    """(متن، گوشی پیشنهادی). انتخاب بین چند گوشی نشان‌داده، فقط با عددهای فهرست: باتری، قیمت، حافظه، نو یا کارکرده؛ و یک پیشنهاد با دلیلش."""
    xs = xs[:MAX_SHOW]
    gb = lambda x: max([int(n) * (1024 if n in ("1", "2") else 1) for n in re.findall(r"\d+", brain.norm(x["attrs"].get("حافظه", "")))] or [0])  # noqa: E731
    bat = lambda x: catalog._battery(x) or (100 if not x["used"] else 0)  # noqa: E731
    rows = []
    for i, x in enumerate(xs, 1):
        bits = [_value("price", x)] + ([f"باتری {catalog.fa(x['attrs']['سلامت باتری'])}"] if x["attrs"].get("سلامت باتری") else []) + \
               (["کارکرده"] if x["used"] else ["نو و پلمب"])
        rows.append(f"{catalog.fa(i)}. {label(x)}: " + "، ".join(bits))
    priced = [x for x in xs if x["price"]] or xs
    low, best, big = min(priced, key=lambda x: x["price"]), max(xs, key=lambda x: (bat(x), -x["price"])), max(xs, key=gb)
    no = lambda x: f"شماره‌ی {catalog.fa(xs.index(x) + 1)}"  # noqa: E731
    out = ["⚖️ مقایسه‌ی همین گوشی‌ها:"] + rows + ["", f"💰 ارزان‌ترین: {no(low)}"]
    if bat(best) and bat(best) > min(bat(x) for x in xs):
        out.append(f"🔋 باتری بهتر: {no(best)}")
    if gb(big) > min(gb(x) for x in xs):
        out.append(f"💾 حافظه‌ی بیشتر: {no(big)}")
    pick = low
    if best is low:
        tip = f"{no(low)}؛ هم ارزان‌تره هم باتری بهتری داره" if bat(best) > min(bat(x) for x in xs) else f"{no(low)}؛ ارزان‌ترینشونه"
    elif bat(best) > bat(low) and best["price"] and best["price"] <= low["price"] * 1.1:
        pick = best
        tip = f"{no(best)}؛ با {catalog.short_price(best['price'] - low['price'])} بیشتر، باتری سالم‌تری داره"
    else:
        tip = f"{no(low)} به‌صرفه‌تره" + (f"؛ اگه باتری براتون مهمه {no(best)}" if bat(best) > bat(low) else "")
    if gb(big) > gb(low) and big is not low and no(big) not in tip:
        tip += f"، و اگه جا زیاد لازم دارید {no(big)}"
    if again:                                # همین الان جدولش رفت: تکرار نه، فقط جواب
        return f"👈 پیشنهادم {label(pick)} ({_value('price', pick)}) از همین لیسته: {tip}.\nقسطی هم حسابش کنم براتون؟", pick
    return "\n".join(out + [f"👈 پیشنهادم: {tip}.", "", "هر کدوم رو خواستید شماره‌ش رو بگید، مثلاً «دومی قسطی چند میشه؟»"]), pick


def _specs(xs, text):
    """دوربین، صفحه، وزن… هر مدلِ مورد بحث، از دانشنامه‌ی اپل."""
    out = []
    for m in list(dict.fromkeys(x["model"] for x in xs if x["model"]))[:3]:
        name = specs.name_of(m)
        r = next((r for r in apple_db.find(name) if r.get("category") == "iphone"), None)
        got = dialog.fact_lines(r, text) if r else []
        if got:
            out.append(f"📱 {name}\n" + "\n".join(got))
    return "\n\n".join(out)


def with_install(ps):
    """«۱۳ داری؟ قسطی هم می‌دی؟» ← (بخش‌ها، جمله‌ی اول با لحن صاحب پیج، گوشی‌هایی که باید یکی‌شان را انتخاب کند).
    چند گوشی از آن مدل: حساب قسط بعد از انتخاب مشتری؛ یکی: همان‌جا حساب می‌شود."""
    x = next((v for k, _, v in ps if k == "inst"), None)
    if not x or len(ps) != 2 or not any(k == "item" and v.get("id") in ("i_price", "i_stock", "i_products") for k, _, v in ps):
        return ps, "", []
    xs = catalog.search({"model": x["model"], "phone": True})
    yes = "بله داریم 🙂 قسطی هم می‌دیم، با چک یا طلا."
    if len(xs) < 2:
        return ps, yes, []
    return [p for p in ps if p[0] != "inst"], yes + " کدومش رو براتون حساب کنم؟", xs


def answer(text, state, cfg=None, intent_id="", install=False):
    """جواب پیامی که به گوشی‌های همین گفتگو برمی‌گردد: {"text", "html", "items", "buy"} یا None اگر حرف تازه‌ای است.
    state به‌روز می‌شود. install: موتور فهم گفته منظور اقساط است («پولشو یکجا ندارم»)."""
    t = brain.norm(text)
    q = catalog.parse(text)
    n = len(t.split())
    pool = items_of(state, "list") if state else []
    both = list(dict.fromkeys(x["model"] for x in pool if x["model"])) if state else []
    if both and n <= 7 and len(both) in (2, 3) and _VERSUS.search(t) and not ask_of(text) and not q.get("model") and not q.get("variant"):
        state.update(last="item", ts=time.time())          # «کدومش بهتره؟»، «فرقشون چیه؟»: همین‌هایی که نشان داد
        return {"text": specs.compare_text(both[:2]), "html": True, "kind": "compare", "items": [x for x in pool if x["model"] in both[:2]]}
    if both and n <= 10 and _CHOOSE.search(t) and not ask_of(text) and not _FOR_USE.search(t) and not dialog.is_trade(text):
        some = [x for x in pool if x["model"]]
        if q.get("model"):
            some = [x for x in some if x["model"] == q["model"]]
        if 2 <= len(some) <= 8 and len({x["model"] for x in some}) <= 3:
            again = state.get("chose") == [str(x["id"]) for x in some] and not re.search(r"فرق|تفاوت|مقایسه", t)
            show(state, some, state.get("asked", "")); state["chose"] = [str(x["id"]) for x in some]
            body, pick = _choose(some, again)
            if again:                        # حرف از این به بعد همان پیشنهاد است؛ «آره» یعنی حساب اقساطش
                state.update(items=[str(pick["id"])], offer="install")
            return {"text": body, "html": False, "kind": "compare", "items": some}
    offer = state.pop("offer", "") if state else ""
    if offer == "install" and brain._YES.match(t):
        install = True
    if offer == "pick" and n <= 4 and not ask_of(text) and _pick(t, q, pool)[1]:      # «کدومش رو براتون حساب کنم؟» ← «دومی»
        install = True
    if state is not None and catalog.items and n <= 12 and not dialog.is_trade(text) and not q.get("acc") \
            and not re.search(rf"{S}(?:گوشیم|گوشیمو|موبایلم|باتریم|باتریمو|دارم){E}", t):
        if offer == "battery" and (brain._YES.match(t) or re.search(rf"{S}(?:نشون|معرفی)\S*", t)) and (r := _high_battery(text, state, {})):
            return r
        if _CHANGED.search(t):
            return _changed(text, t, state, q)
        if _BAT_WORRY.search(t) and (r := _worry(t, state, q)):
            return r
    if state is not None and catalog.items and n <= 8 and not dialog.is_trade(text) and not q.get("battery") and not q.get("acc") \
            and not re.search(rf"{S}(?:گوشیم|گوشیمو|موبایلم|چجوری|چطور\S*|کدوم\S*){E}", t) and _HIGH_BAT.search(t):
        r = _high_battery(text, state, q)
        if r:
            return r
    if _COSTLY.match(t):
        return None
    if not state or not catalog.items or n > 14 or not n or dialog.is_trade(text) or q.get("acc") \
            or (_AWAY.search(t) and not (_WHICH.search(t) and ask_of(text) in ("battery", "price", "color", "storage"))):
        return None
    ask, xs = ask_of(text), items_of(state)
    general = dialog.is_general(text) and not _CHEAP.search(t) and not _DEAR.search(t)
    # «۱۴ چی؟» بعد از «باتریش چنده؟»، یا «۱۳ پرو» بعد از «باتری کدوم گوشی؟»: همان سؤال درباره‌ی مدل تازه
    shown = {x["model"] for x in xs}
    if q.get("model") and q["model"] not in shown:
        want = state.get("pending") or (state.get("ask") if state.get("last") == "item" and _SAME.search(t) and not ask else "") or \
            (ask if ask not in ("", "price", "left") else "")
        new = catalog.search({k: q[k] for k in ("model", "storage", "color") if k in q} | {"phone": True}) if want in _HEAD and n <= 6 else []
        if not new or want == "price":
            return None
        show(state, new); state["ask"] = want
        return {"text": _reply(want, new, state, text), "html": False, "items": new}
    if len(pool) <= 1 and (_CHEAP.search(t) or _DEAR.search(t)) and not ask:
        return None                          # «ارزونترش؟» وقتی یکی بیشتر نیست: گزینه‌ی ارزان‌تر می‌خواهد
    if general or not xs or (ask == "state" and re.search(rf"{S}(?:ن?دارید|ن?دارین|ن?داری){E}", t)):
        return None                          # «نو هم دارید ازش؟» جستجوی تازه در همان مدل است
    if _WHICH.search(t) and ask:
        xs = pool or xs                      # «حافظه کدوم بیشتره؟» از کل لیست
        state["items"] = [str(x["id"]) for x in xs]
    got, clear = _pick(t, q, pool or xs)
    if clear and len(xs) == 1 and got and len(got) > 1 and xs[0] in got:
        got = xs                             # «این ۱۲ باتریش چنده؟» وقتی یکی را انتخاب کرده: همان یکی
    if any(k in q for k in ("max", "min", "battery")) and not clear:
        return None                          # بودجه یا درصدی که مال این گوشی‌ها نیست: جستجوی تازه
    if clear and not got:
        return None                          # رنگ یا حافظه‌ای که در این‌ها نیست: جستجوی تازه در همان مدل
    if clear:
        xs = got
        state.update(items=[str(x["id"]) for x in got], last="item", ts=time.time())
        if len(got) == 1:
            state["asked"] = ""
        if len(got) == 1 and re.search(rf"{S}چرا{E}", t) and (why := _why(got[0], pool)):
            return {"text": why, "html": False, "items": got}
        if ask == "battery" and q.get("battery") and _ASKS[-1][1].search(t):
            ask = "price"                    # «اونی که باتریش ۷۷ درصده چنده؟»: باتری نشانی است، قیمت سؤال
    phones = [x for x in xs if x["model"]]
    if not phones:
        return None
    if state.get("last") == "topic" and state.get("topic") == "i_install" and len(phones) == 1 and cfg and n <= 6:
        rows = catalog.installments(phones[0]["price"], cfg)      # بعد از حساب اقساط: «پیشش چقدره؟»، «چند ماهه؟»
        if rows and re.search(rf"{S}پیش", t):
            return {"text": f"💳 پیش‌پرداخت {label(phones[0])}: حداقل {catalog.fmt_price(rows[0][2])}", "html": False, "kind": "install", "items": phones}
        if rows and re.search(rf"{S}(?:چند ?ماه|هر ماه|ماهی|قسطش)", t):
            return {"text": f"🗓 اقساط {label(phones[0])}:\n" + "\n".join(f"• {catalog.fa(r[0])} ماهه: ماهی {catalog.fmt_price(r[4])}" for r in rows),
                    "html": False, "kind": "install", "items": phones}
    if (install or dialog._INSTALL.search(t)) and not dialog._TERMS.search(t) and cfg:
        x = next((x for x in sorted(phones, key=lambda x: x["price"] or 10 ** 12) if x.get("price")), None)
        body = catalog.installment_html(x, cfg) if x else ""
        if body:
            if len(phones) > 1:
                body = f"برای ارزان‌ترینِ همین‌ها حساب کردم؛ اگه یکی دیگه مد نظرتونه بگید «دومی» یا اسمش رو بنویسید 🙂\n\n{body}"
            topic(state, "i_install")
            return {"text": body, "html": True, "kind": "install", "items": [x]}
    if _BUY.search(t) and len(phones) == 1:
        return {"text": f"عالیه 👌 {label(phones[0])}، {_value('price', phones[0])}", "html": False, "items": phones, "buy": True}
    if state.get("last") == "topic" and ask in ("price", "") and not clear and not re.search(rf"{S}قیمت", t) and _TOPIC[state["topic"]].search(t):
        return None                          # «هزینش چقدره؟» بعد از ارسال (follow_topic)
    facts = _specs(phones, text) if ask in ("", "state", "price", "color") else ""
    if facts:
        state.update(last="item", ts=time.time())
        return {"text": facts, "html": False, "items": phones}
    if not ask and clear and n <= 4 and (not intent_id or intent_id in _OK or re.search(rf"{S}(?:ارزون|گرون)\S* رو{E}", t)):
        ask = "price"                        # «دومی»، «مشکیه»: همان را نشان بده
    if not ask or (intent_id and intent_id not in _OK and not clear and not _ITSELF.search(t) and not _WHICH.search(t)):
        return None
    state.update(ask=ask, last="item", ts=time.time())
    return {"text": _reply(ask, phones, state, text), "html": False, "items": phones}


# نیت‌هایی که سؤال درباره‌ی خود کالا هم می‌تواند باشد؛ بقیه (آدرس، ساعت، ارسال…) حرف دیگری‌اند
_OK = {"i_price", "i_stock", "i_genuine", "i_condition", "i_warranty", "i_registry", "i_specs", "i_products", "i_advisor", "i_return"}


def follow_topic(text, state, intent_id="", score=0.0):
    """نیتی که این پیام کوتاه ادامه‌ی آن است («هزینش چقدره؟» بعد از ارسال)، یا ""."""
    t = brain.norm(text)
    top = (state or {}).get("topic") or ""
    if (state or {}).get("last") != "topic" or top not in _TOPIC or len(t.split()) > 6 or intent_id == top:
        return ""
    if intent_id and intent_id not in ("i_price", "i_stock", "i_address", "i_hours", "i_order", "i_help") and score >= 1.0:
        return ""                            # خودش موضوع روشن دیگری است
    if dialog.own_model(text) or dialog.is_general(text) or re.search(rf"{S}(?:قیمت|گوشی|باتری)", t):
        return ""
    return top if _TOPIC[top].search(t) else ""


# جواب آماده‌ی این‌ها کلی است و همین الان رفته: سؤال دقیق‌تر («هزینش چقدره؟») مال همکار است، نه تکرار همان متن
TO_HUMAN = {"i_shipping", "i_warranty", "i_return", "i_registry", "i_tradein", "i_snapppay"}
EXACT = "جواب دقیق این رو همکارم می‌ده؛ سؤالتون رو بهش رسوندم 🙏"


def wait(state, text):
    """سؤال درباره‌ی گوشی‌ای که هنوز معلوم نیست کدام است: پیام بعدی اگر فقط اسم مدل بود، جواب همین سؤال است."""
    a = ask_of(text)
    if a in ("battery", "color", "storage", "registry", "state") and not items_of(state) and not dialog.own_model(text):
        state.update(pending=a, ts=time.time())
    return state


def note(state):
    """یک خط برای همکار یا هوش مصنوعی: الان حرف کدام گوشی است."""
    xs = [x for x in items_of(state) if x["model"]][:3]
    return "حرف این گوشی‌ها بود: " + "، ".join(html.unescape(label(x)) for x in xs) if xs else ""
