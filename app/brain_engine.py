"""مغز مشترک اینستاگرام و تلگرام: موتور فهم ربات تلگرام (tgbot/brain.py) برای هر کانال.

بدون هیچ API و بدون هزینه. همان نیت‌ها (faq.json)، همان فهرست کالای سایت (catalog.json) و همان
متن بخش‌ها (data.json) که ربات تلگرام دارد و از پنل مدیریتش ویرایش می‌شود، اینجا هم خوانده می‌شود؛
پس دانش یکی است. خروجی متن ساده است (بدون دکمه و HTML) تا در دایرکت اینستاگرام هم کار کند.

اگر پیام را محکم نفهمید None برمی‌گرداند تا لایه‌ی بعد (هوش مصنوعی یا ارجاع) تصمیم بگیرد؛
هیچ‌وقت چیزی از خودش نمی‌سازد.
"""
import html
import json
import random
import re
import sys
from datetime import datetime
from pathlib import Path

from . import config

TG_DIR = Path(__file__).resolve().parent.parent / "tgbot"
if str(TG_DIR) not in sys.path:
    sys.path.insert(0, str(TG_DIR))

import apple_db  # noqa: E402  (tgbot/apple_db.py: دانشنامه‌ی محصولات اپل)
import advice  # noqa: E402  (tgbot/advice.py: راهنمای آفلاین خرید و مشکل‌ها)
import appleid  # noqa: E402  (tgbot/appleid.py)
import brain  # noqa: E402  (tgbot/brain.py)
import catalog  # noqa: E402  (tgbot/catalog.py)
import focus as conv_focus  # noqa: E402  (tgbot/focus.py: موضوع گفتگو)
import dialog  # noqa: E402  (tgbot/dialog.py: موقعیت‌ها و سؤال‌های ادامه‌دار)
import specs  # noqa: E402  (tgbot/specs.py)

SHOP_NAME = "استوک لند"
SITE = "https://stland.ir"
INACTIVE_BRANDS = ("آیپد", "مک‌بوک", "اپل‌واچ", "ایرپاد")
MAX_ITEMS = 3
# همان الگوهای ربات تلگرام (tgbot/bot.py)
LIST_RX = re.compile(r"(?:^|\s)(?:لیست|لیستتون|لیستو|لیستش)(?:\s|$)|همین (?:دو|سه|چند) ?تا.*دار|چی\s*(?:دارید|دارین|داری)|"
                     r"چه\s*(?:گوشی|مدل|محصول|کالا|ایفون)\S*\s*(?:دارید|دارین|موجود)|"
                     r"موجودی(?:ا|ها)?(?:تون|تان)|محصولات(?:تون)?|کالاها(?:تون)?")
HAVE_RX = re.compile(r"(?<!\S)(?:دارید|دارین|داری|دارن|هست|هستش|موجود\S*|قیمت\S*|چند|چنده|چقدر\S*|چقد|"
                     r"میخوام|میخواستم|میخام|میخواهم|لازم دارم|بخرم|نشون ?بده|نشونم ?بده|نشون ?بدید|ببینم)(?!\S)")
# نیت ربات تلگرام ← دسته‌ی نیت در لاگ پنل
# شناسه‌ی واقعی نیت اقساط ربات تلگرام i_install است (i_installment هرگز نبود و اقساط «other» ثبت می‌شد؛ ۶ آذر ۱۴۰۵)
_INTENT = {"i_price": "price", "i_stock": "availability", "i_install": "installment", "i_snapppay": "installment",
           "i_order": "purchase", "i_greet": "greeting"}

_cache: dict = {}   # نام فایل → (mtime، داده)


def data_dir() -> Path:
    return Path(config.TG_DATA_DIR)


def _load_json(name: str, default):
    p = data_dir() / name
    try:
        mt = p.stat().st_mtime
    except OSError:
        return default
    hit = _cache.get(name)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return hit[1] if hit else default
    _cache[name] = (mt, d)
    if name == "catalog.json":
        catalog.set_items(d.get("items") or [])
        catalog.updated = float(d.get("updated") or 0)
    return d


def intents() -> list:
    faq = _load_json("faq.json", [])
    faq = [x for x in faq if isinstance(x, dict) and (x.get("answer") or x.get("action"))]
    return brain.with_sections(faq, lambda k: bool(_section(k).strip())) if faq else []


def available() -> bool:
    return bool(intents())


def _catalog_ready() -> bool:
    _load_json("catalog.json", {})
    return bool(catalog.items)


def _plain(text: str) -> str:
    """HTML ربات تلگرام ← متن ساده؛ لینک‌ها به شکل «نام: آدرس»."""
    t = re.sub(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', lambda m: f"{m.group(2)}: {m.group(1)}", text or "", flags=re.S)
    t = re.sub(r"<br\s*/?>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(t)).strip()


def _join(*parts) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def _short_link(x: dict) -> str:
    return f"{SITE}/?p={x['id']}" if x.get("id") else x.get("link", "")


def _item_line(x: dict, link: bool = True) -> str:
    a = x.get("attrs") or {}
    bits = [a.get("حافظه", ""), a.get("رنگ", ""), a.get("وضعیت", "") if x.get("model") else "",
            f"باتری {a['سلامت باتری']}" if a.get("سلامت باتری") else ""]
    bits = " · ".join(b for b in bits if b)
    last = " · 🔥 آخرین عدد" if x.get("left") == 1 else ""
    return (f"• {x['name']}" + (f" · {bits}" if bits else "") + f"\n  💰 {catalog.fmt_price(x['price'])}{last}"
            + (f"\n  {_short_link(x)}" if link else ""))


def _with_budget(q: dict, budget: int) -> dict:
    """بودجه‌ای که مشتری قبلاً گفته، برای جستجوی کلی («یه گوشی با دوربین خوب»)؛ وقتی مدل مشخصی خواسته یا
    خودش قیمت داده، بودجه‌ی قبلی اعمال نمی‌شود («۱۶ پرو مکس چنده؟» نباید «موجود نداریم» بگیرد)."""
    if budget and q and not any(k in q for k in ("model", "max", "min", "sort", "acc")) and \
            any(k in q for k in ("phone", "variant", "color", "storage", "new", "battery")):
        q = {**q, "max": budget}
    return q


def log_search(q_desc: str, found: bool, who: str | None) -> None:
    """جستجوی کالای اینستاگرام یا فروشنده‌ی هوشمند ← گزارش تقاضای ربات تلگرام (صف inbox)؛ خطا بی‌اثر."""
    if not who or not q_desc:
        return
    try:
        from . import shared_kb
        if shared_kb.ready():
            shared_kb._queue({"op": "search_log", "q": q_desc[:120], "found": bool(found), "who": str(who)[:80]})
    except Exception:  # noqa: BLE001
        pass


def _price_list(limit: int = 14) -> str | None:
    """«لیست قیمت بدید» در دایرکت: هر مدل موجود با کمترین قیمتش، از ارزان به گران؛ جزئیات در سایت."""
    low: dict = {}
    for x in catalog.search({"phone": True, "sort": "cheap"}):
        if x.get("price"):
            low.setdefault((x["model"], x["used"]), x)
    if not low:
        return None
    rows = [f"• {catalog.model_name(m)}{' (کارکرده)' if used else ' (نو)'}: از {catalog.short_price(x['price'])}"
            for (m, used), x in list(low.items())[:limit]]
    more = f"\nو {catalog.fa(len(low) - limit)} مدل دیگر" if len(low) > limit else ""
    return "📋 مدل‌های موجود امروز:\n" + "\n".join(rows) + more + f"\n\nاسم مدل رو بنویسید تا جزئیاتش رو بفرستم 🙂 لیست کامل: {SITE}"


def _catalog_reply(text: str, product: str, budget: int = 0, who: str | None = None, focus: dict | None = None) -> str | None:
    """جستجوی کالا در فهرست سایت؛ None اگر پیام جستجوی کالا نبود."""
    q = _with_budget(catalog.parse(text, product), budget)
    if not q or not catalog.is_search(q):     # فقط کلمه‌ی ناشناخته («هزینه‌ش چقدر میشه؟»): همه‌ی کالاها جوابش نیست
        out = _price_list() if LIST_RX.search(brain.norm(text)) else None
        if out and focus is not None:
            conv_focus.show(focus, [])          # لیست کامل: حرف مدل قبلی تمام شد
        return out
    res = catalog.search(q)
    if focus is not None:
        conv_focus.show(focus, res)
    what = catalog.describe(q) or "این مورد"
    if q.get("model") or q.get("variant") or q.get("acc"):
        log_search(catalog.describe(q), bool(res), who)
    if res:
        # فقط یک لینک در هر دایرکت (قواعد ایمنی پیج، ۶ آذر ۱۴۰۵): لینک اولین کالا؛ بقیه با نام و قیمت
        lines = [_item_line(x, link=(i == 0)) for i, x in enumerate(res[:MAX_ITEMS])]
        more = f"\n\nو {catalog.fa(len(res) - MAX_ITEMS)} مورد دیگر؛ لیست کامل در سایت stland.ir" if len(res) > MAX_ITEMS else ""
        hint = catalog.neighbor_line(q)    # یک اشاره به مدل بالاتر و پایین‌تر
        return f"موجودی‌های {what}:\n\n" + "\n\n".join(lines) + more + (f"\n\n{hint}" if hint else "")
    near = catalog.search(q, family=True) if q.get("model") else []
    if near:
        if focus is not None:
            conv_focus.show_near(focus, near[:2], q.get("model", ""))
        return (f"الان {what} موجود نداریم 🙏 گزینه‌های نزدیک:\n\n" +
                "\n\n".join(_item_line(x, link=(i == 0)) for i, x in enumerate(near[:2])))
    return f"الان {what} موجود نداریم 🙏 لیست به‌روز همه‌ی موجودی‌ها: {SITE}"


def cards_for(text: str, product: str = "", limit: int = 10, strict: bool = False, budget: int = 0) -> list[dict]:
    """کالاهای همان جستجوی موجودی، برای کارت ویترین دایرکت: فقط آن‌هایی که عکس و قیمت دارند.
    strict: فقط وقتی پیام واقعاً کالایی را نام برده (برای پیدا کردن محصول سفارش)."""
    if not _catalog_ready():
        return []
    q = _with_budget(catalog.parse(text, product), budget)
    if not q or (strict and not any(k in q for k in ("model", "variant", "storage", "acc", "max", "min"))):
        return []
    res = catalog.search(q) or (catalog.search(q, family=True) if q.get("model") else [])
    out = []
    for x in res:
        if not (x.get("image") or "").startswith("https://") or not x.get("price"):
            continue
        a = x.get("attrs") or {}
        bits = [a.get("حافظه", ""), a.get("رنگ", ""), f"باتری {a['سلامت باتری']}" if a.get("سلامت باتری") else ""]
        out.append({"id": str(x.get("id") or ""), "title": x["name"][:80], "image": x["image"],
                    "subtitle": (f"💰 {catalog.fmt_price(x['price'])}" + "".join(f" · {b}" for b in bits if b))[:80],
                    "url": _short_link(x), "price": x["price"]})
        if len(out) >= limit:
            break
    return out


def product_by_id(pid: str) -> dict | None:
    """کالای سایت با شناسه، برای دکمه‌ی «سفارش» کارت."""
    if not pid or not _catalog_ready():
        return None
    for x in catalog.items:
        if str(x.get("id") or "") == str(pid):
            return {"id": str(x["id"]), "name": x["name"], "price": x.get("price") or None, "url": _short_link(x),
                    "left": x.get("left")}
    return None


def appleid_link():
    """(عنوان، نشانی) ربات اپل‌آیدی استوک‌لند — همان دکمه‌ی منوی ربات تلگرام؛ None اگر تنظیم نشده."""
    return appleid.find(_load_json("menu.json", []), _load_json("buttons.json", {}), _load_json("data.json", {}))


def _section(key: str) -> str:
    d = _load_json("data.json", {})
    return _plain(d.get(key, "")) if isinstance(d, dict) else ""


DAY_FA = {"0": "شنبه", "1": "یکشنبه", "2": "دوشنبه", "3": "سه‌شنبه", "4": "چهارشنبه", "5": "پنجشنبه", "6": "جمعه"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def open_at(ts: float):
    """آیا فروشگاه در این لحظه باز بوده؟ None اگر ساعت کاری تعریف نشده."""
    import jdatetime
    wh = _load_json("workhours.json", {})
    if not isinstance(wh, dict) or not wh.get("schedule") or not wh.get("enabled", True):
        return None
    dt = datetime.fromtimestamp(ts, brain_tz())
    hm = dt.strftime("%H:%M")
    wd = jdatetime.datetime.fromgregorian(datetime=dt).weekday()
    sched = wh["schedule"]
    for key, overnight in ((str(wd), False), (str((wd - 1) % 7), True)):
        day = sched.get(key, {})
        if not day.get("open"):
            continue
        for s in day.get("shifts", []):
            f, t = s.get("from", ""), s.get("to", "")
            if not (_HHMM.match(f) and _HHMM.match(t)):
                continue
            if f <= t and not overnight and f <= hm <= t:
                return True
            if f > t and ((not overnight and hm >= f) or (overnight and hm <= t)):
                return True
    return False


def _hours_text(text: str = "") -> str:
    """ساعت کاری هفتگی از همان workhours.json ربات تلگرام، با وضعیت امروز.
    text: پیام مشتری؛ اگر روز معینی را پرسیده («جمعه‌ها بازید؟») فقط همان روز."""
    import jdatetime
    st = _load_json("settings.json", {})
    if isinstance(st, dict) and st.get("store_open") is False:
        return "🔴 فروشگاه موقتاً بسته است"
    wh = _load_json("workhours.json", {})
    if not isinstance(wh, dict) or not wh.get("schedule") or not wh.get("enabled", True):
        return ""
    sched = wh["schedule"]
    today = str(jdatetime.datetime.fromgregorian(datetime=datetime.now(brain_tz())).weekday())
    one = dialog.day_line(text, sched, today) if text else ""
    if one:
        return one
    rows = []
    for k, name in DAY_FA.items():
        day = sched.get(k, {})
        shifts = [s for s in day.get("shifts", []) if _HHMM.match(s.get("from", "")) and _HHMM.match(s.get("to", ""))]
        when = " و ".join(f"{catalog.fa(s['from'])} تا {catalog.fa(s['to'])}" for s in shifts)
        mark = "👈 " if k == today else ""
        rows.append(f"{mark}{name}: {when}" if day.get("open") and when else f"{mark}{name}: تعطیل")
    return "🕐 ساعت کاری:\n" + "\n".join(rows)


def _render(item: dict, text: str, product: str, name: str):
    """(متن، کار) یک نیت؛ کار: reply | handoff."""
    values = {"name": name, "product": product, "shop": SHOP_NAME, "status": "", "hours": ""}
    answer = _plain(brain.fill(dialog.tailor(brain.pick_variant(item.get("answer", ""), product=product), text), **values))
    action = item.get("action") or ""
    if action == "prices" or item.get("id") in ("i_stock", "i_accessory"):
        cat = _catalog_reply(text, "" if item.get("id") == "i_accessory" else product) if _catalog_ready() else None
        if not cat and _catalog_ready() and catalog.parse(text, product).get("rest"):
            return "", "reply"        # کلمه‌ای هست که نفهمیدیم: حدس نمی‌زنیم، لایه‌ی بعد (هوش مصنوعی یا همکار)
        return (cat or _join(answer, f"قیمت‌های روز همیشه در سایت به‌روز است: {SITE}")), "reply"
    if action.startswith("section:"):
        return _join(answer, _section(action[8:])), "reply"
    if action == "hours":
        return _join(answer, _hours_text(text)), "reply"
    if action == "appleid":
        link = appleid_link()
        if link:
            return _join(answer.replace("از لینک زیر", "از این لینک"), f"🤖 ربات اپل‌آیدی استوک‌لند: {link[1]}"), "reply"
        return "برای خرید اپل‌آیدی همکارم همین‌جا راهنمایی‌تون می‌کنه 🙏", "handoff"
    if action == "human":
        return answer or "پیامتون رو به همکارم دادم، به‌زودی جواب می‌ده 🙏", "handoff"
    if action == "notify":
        # متن این نیت برای منوی دکمه‌ای تلگرام است («انتخاب کنید 👇»)؛ در دایرکت دکمه‌ای نیست
        q = catalog.parse(text, product) if _catalog_ready() else {}
        what = catalog.model_name(q["model"]) if q.get("model") else product
        return f"حتماً! همکارم هر وقت {what + ' ' if what else ''}رسید خبرتون می‌کنه 🔔", "handoff"
    if action in ("specs", "compare"):
        keys = specs.find_models(text)
        if action == "compare" and len(keys) >= 2:
            return _plain(specs.compare_text(keys)), "reply"
        if keys:
            return _plain(specs.spec_text(keys[0])), "reply"
        rs = apple_db.find(text)
        if rs:
            return _plain(apple_db.compare(rs, html=False) if action == "compare" and len(rs) >= 2
                          else apple_db.card(rs[0], html=False)), "reply"
    return answer, "reply"


def _many(text: str, its: list, product: str, by_id: dict, name: str, focus: dict | None = None) -> tuple[str, str] | None:
    """پیام چندسؤالی: هر بخش جواب خودش را می‌گیرد (قیمت، قسط، باتری، گارانتی…)."""
    from . import facts
    ps = dialog.parts(text, its, product) if _catalog_ready() else []
    if not ps:
        return None
    own = next(iter(specs.find_models(text)), None)
    prod = specs.name_of(own) if own else product
    intro, pick = "", []
    if facts.installment_cfg():
        full = ps
        ps, intro, pick = conv_focus.with_install(ps)
        if pick and focus is None:          # بی حافظه‌ی گفتگو نمی‌شود انتخاب بعدی را فهمید
            ps, intro, pick = full, "", []
    out, act = [intro] if intro else [], "reply"
    for kind, clause, val in ps:
        if kind == "fact":
            body = val
        elif kind == "inst":
            cfg = facts.installment_cfg()
            body = _plain(catalog.installment_html(val, cfg)) if cfg else _section("3")
        else:
            body, k = _render(val, clause, prod, name)
            act = "handoff" if k == "handoff" else act
        if body and body not in out:
            out.append(body)
    if pick and len(out) >= 2:
        conv_focus.show(focus, pick)
        focus["offer"] = "pick"             # «دومی» یعنی اقساط همان
    return (act, "\n\n".join(out)) if len(out) >= 2 else None


def instant(text: str, trade: bool = False, product: str = "") -> bool:
    """پیامی که جواب آماده برایش کافی است و هسته‌ی مرکزی لازم ندارد: احوال‌پرسی، شکایت و موقعیت فوری، یا یک خواسته‌ی
    کوتاه و روشن («آدرس؟»، «قیمت ۱۳ پرو»). هر چیز بلندتر، چندبخشی یا مبهم مال هسته است."""
    its = intents()
    try:
        text = brain.spell(text, its) or text
    except Exception:  # noqa: BLE001
        pass
    a = brain.analyze(text, its)
    q = catalog.parse(text) if _catalog_ready() else {}
    return dialog.instant(text, a, q, trade, brain.match_all(text, its), product)


def _installment_reply(text: str, product: str) -> str:
    """قسط ارزان‌ترین موجود همان مدل، با همان فرمول ربات تلگرام؛ '' اگر شرایط کلی را پرسیده یا اقساط خاموش است."""
    from . import facts
    cfg = facts.installment_cfg()
    x = dialog.installment_item(text, product) if cfg and _catalog_ready() else None
    return _plain(catalog.installment_html(x, cfg)) if x else ""


def _focus_reply(text: str, st: dict, a: dict, its: list, lead: str, name: str):
    """جواب از روی موضوع گفتگو، همان قاعده‌ی ربات تلگرام؛ None اگر حرف تازه‌ای است."""
    from . import facts
    iid = (a["intent"] or {}).get("id") or ""
    tid = conv_focus.follow_topic(text, st, iid, float(a["score"] or 0))
    if tid in conv_focus.TO_HUMAN:
        return "handoff", _join(lead, conv_focus.EXACT), _INTENT.get(tid, "other"), 1.0, f"سؤال دقیق‌تر درباره‌ی {tid}: {text[:120]}"
    r = conv_focus.answer(text, st, facts.installment_cfg(), iid, install=True) if tid == "i_install" and _catalog_ready() else None
    top = brain.resolve(tid, its)
    if top and not r:
        body, act = _render(top, text, a["product"], name)
        if body:
            return act, _join(lead, body), _INTENT.get(top.get("id"), "other"), 1.0, f"{top.get('id')}: {text[:120]}" if act == "handoff" else ""
    r = r or conv_focus.answer(text, st, facts.installment_cfg(), iid, install=iid == "i_install") if _catalog_ready() else None
    if not r:
        conv_focus.wait(st, text)
        return None
    if r.get("buy"):                     # «ثبت سفارش» را پیش از این‌جا app/orders.py گرفته؛ این «همونو میخوام» است
        return "handoff", _join(lead, r["text"], "به همکارم گفتم برای نهایی کردنش همین‌جا بهتون پیام بده 🙏"), "purchase", 1.0, \
            f"می‌خواهد بخرد: {conv_focus.label(r['items'][0])}"
    return "reply", _join(lead, _plain(r["text"])), "installment" if r.get("kind") == "install" else "availability", 1.0, ""


def decide(text: str, *args, focus: dict | None = None, **kw):
    """تصمیم موتور فهم (_decide)، و نگه داشتن موضوع گفتگو وقتی مشتری چند مدل را با هم نام برده."""
    r = _decide(text, *args, focus=focus, **kw)
    if r and focus is not None:
        conv_focus.show_named(focus, text)
    return r


def _decide(text: str, username: str | None = None, product_hint: str = "", budget: int = 0, log_who: str | None = None,
           trade: bool = False, prev: str = "", focus: dict | None = None):
    """تصمیم موتور فهم: (action، reply، intent، score، handoff_reason) یا None اگر محکم نفهمید.
    product_hint: محصولِ پست، استوری یا پیام‌های قبلی (وقتی خود پیام مدل را نگفته).
    prev: مدلی که پیش از این پیام حرفش بود («با ۱۴ پرو چه فرقی داره؟»).
    trade: پیام‌های قبلی همین مشتری درباره‌ی معاوضه‌ی گوشی خودش بوده.
    focus: موضوع گفتگو (tgbot/focus.py)؛ همین‌جا به‌روز می‌شود و صداکننده نگهش می‌دارد."""
    its = intents()
    if not its:
        return None
    raw = text
    name = ""   # نام کوچک اینستاگرام در دسترس نیست؛ نام کاربری را در سلام نمی‌آوریم
    try:        # فینگلیش و غلط تایپی، همان که ربات تلگرام می‌فهمد
        text = brain.spell(text, its) or text
    except Exception:  # noqa: BLE001
        pass
    text = dialog.with_prev(dialog.expand(text), prev)
    if product_hint and dialog.is_general(text):      # «ارزون‌ترین گوشی چنده» بعد از «۱۳ پرو»: همه‌ی گوشی‌ها
        product_hint = ""
    a = brain.analyze(text, its)
    hinted = bool(product_hint) and not a["product"] and not (_catalog_ready() and dialog.own_model(text))
    if not a["product"] and product_hint:
        a["product"] = product_hint
    tags = a["tags"]
    hour = datetime.now(brain_tz()).hour
    lead = brain.greet_line(name, hour, text=text) if "greet" in tags else ""
    if "tired" in tags:
        lead = _join(lead, brain.say("tired"))

    mood = brain.mood(raw) or brain.mood(text)      # تصحیح غلط تایپی گاهی «نمیداره» را عوض می‌کند
    if mood in ("complaint", "wait"):
        reason = "شکایت مشتری" if mood == "complaint" else "مشتری منتظر جواب است و پیگیری می‌کند"
        return "handoff", _join(lead, random.choice(brain.MOOD_LEADS[mood])), "complaint", 1.0, f"{reason}: {text[:120]}"
    if mood == "issue":
        lead = _join(lead, random.choice(brain.MOOD_LEADS["issue"]))

    by_id = {x.get("id"): x for x in its}
    custom = dialog.is_custom(a["intent"])      # چیزی که یاد گرفته شده بر راهنمای خودکار مقدم است
    gname, gtext = ("", "") if custom else advice.guide(raw, text)
    if gname in advice.REPAIR:                 # راهنمایی فوری، و همکار هم خبردار می‌شود
        return "handoff", _join(lead, gtext, advice.HANDOVER), "support", 1.0, f"مشکل فنی گوشی: {text[:120]}"
    if gname:
        extra = _render(brain.resolve("i_genuine", its), text, a["product"], name)[0] if gname == "check" and brain.resolve("i_genuine", its) else ""
        return "reply", _join(lead, gtext, extra), "support", 1.0, ""
    sit = "" if custom else dialog.situation(text, trade, (a["intent"] or {}).get("id"))       # «واریز کردم»، «سفارشم کجاست»، «گرونه»: پیش از هر جستجوی کالا
    own = custom or sit in dialog.HUMAN | {"human"}         # یادگرفته یا کار آدم: پیشنهاد خودکار جلویش را نگیرد
    if focus is not None and not own and sit not in ("decline", "trade") and mood != "issue" and len(brain.clauses(conv_focus.one(raw))) <= 1:
        r = _focus_reply(text, focus, a, its, lead, name)
        if r:
            return r
    many = _many(raw, its, a["product"], by_id, name, focus) if mood != "issue" and not own else None
    if many:
        return many[0], _join(lead, many[1]), "price", 1.0, ("پیام چندسؤالی: " + text[:120]) if many[0] == "handoff" else ""
    if mood != "issue" and _catalog_ready() and not own:
        tip = dialog.about_it(text, a["product"]) if hinted else ""
        if not tip and advice.wants_worth(text):
            tip = advice.worth(text, a["product"])
        elif not tip and advice.wants_advice(text):
            tip = advice.recommend(text, budget)[0]
        if tip:
            return "reply", _join(lead, tip), "price", 1.0, ""
    if sit in dialog.HUMAN:
        body = dialog.LEADS[sit] if sit != "visit" else _join(dialog.LEADS[sit], _hours_text(text) if dialog.day_in(text) else "")
        return "handoff", _join(lead, body), "purchase" if sit in ("paid", "visit") else "support" if sit == "order" else "other", \
            1.0, f"{dialog.REASONS[sit]}: {text[:120]}"
    if sit == "decline":
        return "reply", _join(lead, brain.say("no")), "thanks", 1.0, ""
    if sit == "advise":                        # پیشنهادی از موجودی در نیامد. مشاوره‌ی گام‌به‌گام دکمه می‌خواهد؛ در دایرکت با فروشنده‌ی هوشمند یا همکار
        return None
    if sit == "restock" and "خبر" not in brain.norm(text):                       # همین حالا موجود است؟ اول همان را بگو
        q = catalog.parse(text, a["product"]) if _catalog_ready() else {}
        cat = _catalog_reply(text, a["product"], who=log_who, focus=focus) if q.get("model") and catalog.search(q) else None
        if cat:
            return "reply", _join(lead, cat), "availability", 1.0, ""
    topic = brain.resolve(dialog.INTENT.get(sit, ""), its)
    if topic:
        body, act = _render(topic, text, a["product"], name)
        if body and focus is not None:
            conv_focus.topic(focus, topic.get("id") or "")
        if body:
            return act, _join(lead, body), "availability" if sit == "restock" else "other", 1.0, \
                (f"{topic.get('button', '')}: {text[:120]}" if act == "handoff" else "")
    if mood != "issue":
        inst = _installment_reply(text, a["product"])
        if inst:
            return "reply", _join(lead, inst), "installment", 1.0, ""
    if hinted and mood != "issue" and _catalog_ready():        # «باتریش چنده؟»، «رنگ دیگه؟»، «دوربینش خوبه؟»
        ans = dialog.follow_text(text, a["product"])
        if ans:
            return "reply", _join(lead, ans), "availability", 1.0, ""

    # مشخصات، رنگ‌ها، حافظه‌ها و سال عرضه‌ی هر محصول اپل (همان مسیر ربات تلگرام)
    if mood != "issue":
        rs = apple_db.spec_question(text)
        if rs:
            ks = specs.find_models(text)
            facts_ = dialog.fact_lines(rs[0], text) if len(rs) == 1 else []     # فقط همان چیزی که پرسیده، نه کل کارت
            body = (f"📱 {rs[0].get('name_fa') or rs[0]['name']}\n" + "\n".join(facts_) if facts_ else
                    specs.compare_text(ks) if len(rs) >= 2 and len(ks) >= 2 else
                    apple_db.compare(rs, html=False) if len(rs) >= 2 else apple_db.card(rs[0], html=False))
            return "reply", _join(lead, _plain(body)), "other", 1.0, ""

    if by_id.get("i_other") and brain.product(text).startswith(INACTIVE_BRANDS):
        body, act = _render(by_id["i_other"], text, a["product"], name)
        return act, _join(lead, body), "other", 1.0, ""

    if _catalog_ready():
        q = _with_budget(catalog.parse(text, a["product"]), budget)
        iid = (a["intent"] or {}).get("id")
        if hinted and not LIST_RX.search(brain.norm(text)):       # مدل فقط از گفتگو یا پست معلوم است
            wants = bool(a["rest"]) and (dialog.follow_query(text, a["product"], iid) is not None or
                                         dialog.hinted_search(text, q, iid, HAVE_RX))
        else:
            wants = catalog.wants_catalog(text, q, iid, HAVE_RX, LIST_RX)   # قاعده‌ی مشترک با تلگرام
        if wants:
            cat = _catalog_reply(text, a["product"], budget, who=log_who, focus=focus)
            if cat:
                return "reply", _join(lead, cat), "price", 1.0, ""

    multi = brain.match_all(text, its)
    if multi:
        parts, act = [], "reply"
        for it, _, clause in multi:
            body, k = _render(it, clause, brain.carry_product(clause, a["product"]) or a["product"], name)
            parts.append(body)
            act = "handoff" if k == "handoff" else act
        return act, _join(lead, *parts), _INTENT.get(multi[0][0].get("id"), "other"), 1.0, \
            ("درخواست همکار در پیام چندسؤالی: " + text[:120]) if act == "handoff" else ""

    it = a["intent"]
    if it:
        body, act = _render(it, text, a["product"], name)
        if not body:
            return None
        if focus is not None:
            conv_focus.topic(focus, it.get("id") or "")
        return act, _join(lead, body), _INTENT.get(it.get("id"), "other"), float(a["score"] or 0), \
            (f"{it.get('id')}: {text[:120]}" if act == "handoff" else "")

    if not a["rest"] and tags:
        if "who" in tags:
            return "reply", _join(lead, brain.who_reply(SHOP_NAME)), "greeting", 1.0, ""
        for t in ("thanks", "bye", "later", "how", "laugh", "no"):
            if t in tags:
                return "reply", _join(lead, brain.say(t)), "thanks" if t == "thanks" else "greeting", 1.0, ""
        if "greet" in tags:
            return "reply", _join(lead, brain.say("greet_chat")), "greeting", 1.0, ""
    return None


def brain_tz():
    import pytz
    return pytz.timezone("Asia/Tehran")
