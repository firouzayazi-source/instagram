"""سنجش گفتگوی چندپیامی، روی هر دو مسیر واقعی: ربات تلگرام (assistant_reply) و دایرکت اینستاگرام (brain_engine.decide).

    python3 tools/dialog_check.py                                 # tests/dialogs.tsv
    python3 tools/dialog_check.py tests/dialogs_heldout.tsv -v    # با متن جواب‌ها

answer_check.py هر پیام را تنها و فقط در مسیر تلگرام می‌سنجد؛ جواب بی‌ربط بیشتر وسط گفتگو و در دایرکت پیدا می‌شد.
فایل: هر گفتگو چند خط، یک خط خالی بین گفتگوها. هر خط: «پیام<TAB>عبارت باقاعده‌ای که باید در جواب باشد» (- یعنی مهم نیست).
نتیجه‌ی هر پیام: ✅ جواب درست · 🙋 نگفت و به هوش مصنوعی یا همکار داد (بد نیست) · ❌ جواب بی‌ربط. فقط ❌ آزمون را رد می‌کند.
"""
import asyncio
import inspect
import json
import logging
import os
import re
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace as NS

ROOT = os.environ.get("CHECK_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CATALOG = [
    ("آیفون 11 128", "iPhone 11", "128 گیگابایت", "مشکی", "کارکرده", 52_000_000, "آیفون کارکرده", "82%"),
    ("آیفون 12 128", "iPhone 12", "128 گیگابایت", "آبی", "کارکرده", 68_000_000, "آیفون کارکرده", "85%"),
    # چند گوشی از یک مدل، با رنگ انگلیسی مثل خود سایت («کدوم بهتره؟» وسط همین‌ها پرسیده می‌شود؛ عکس صاحب پیج، ۳ دی)
    ("آیفون 12 128 گیگ", "iPhone 12", "128 گیگابایت", "Black", "کارکرده", 70_000_000, "آیفون کارکرده", "91%"),
    ("آیفون 12 256 گیگ", "iPhone 12", "256 گیگابایت", "White", "کارکرده", 80_000_000, "آیفون کارکرده", "77%"),
    ("آیفون 13 128", "iPhone 13", "128 گیگابایت", "مشکی", "کارکرده", 92_000_000, "آیفون کارکرده", "88%"),
    ("آیفون 13 پرو 256", "iPhone 13 Pro", "256 گیگابایت", "طلایی", "کارکرده", 135_000_000, "آیفون کارکرده", "86%"),
    ("آیفون 13 پرو مکس 256", "iPhone 13 Pro Max", "256 گیگابایت", "گرافیتی", "کارکرده", 150_000_000, "آیفون کارکرده", "90%"),
    ("آیفون 14 پرو 256", "iPhone 14 Pro", "256 گیگابایت", "مشکی", "کارکرده", 185_000_000, "آیفون کارکرده", "89%"),
    ("آیفون 15 128", "iPhone 15", "128 گیگابایت", "صورتی", "نو", 210_000_000, "آیفون", None),
    ("آیفون 15 پرو مکس 256", "iPhone 15 Pro Max", "256 گیگابایت", "نچرال", "کارکرده", 290_000_000, "آیفون کارکرده", "92%"),
    ("آیفون 16 128", "iPhone 16", "128 گیگابایت", "مشکی", "نو", 260_000_000, "آیفون", None),
    ("شارژر 20 وات اپل", None, None, None, None, 2_500_000, "شارژر", None),
    ("قاب سیلیکونی آیفون 13", None, None, None, None, 900_000, "قاب", None),
]
HEALTH = {"آیفون 12 128": {"باتری": "تعویض شده — بدون پیغام", "باز شدن و تعمیر": "فقط برای همان تعویضِ قطعه، بدون تعمیر"},      # متن واقعی سایت
          "آیفون 12 256 گیگ": {"باتری": "اصلی و سالم", "باز شدن و تعمیر": "باز نشده"},
          "آیفون 13 128": {"باتری": "اصلی و سالم", "باز شدن و تعمیر": "باز نشده"}}
SECTIONS = {"1": "شبکه‌های اجتماعی ما", "2": "سایت ما", "3": "شرایط کلی اقساط", "4": "شماره تماس ما", "5": "نشانی فروشگاه ما"}
DEFER = re.compile(r"⟦(?:AI|همکار)⟧|متوجه نشدم|مطمئن نیستم درست فهمیده")


def load(path):
    convs, cur = [], []
    for ln in open(path, encoding="utf-8"):
        ln = ln.rstrip("\n")
        if ln.startswith("#"):
            continue
        if not ln.strip():
            if cur:
                convs.append(cur); cur = []
            continue
        text, _, want = ln.partition("\t")
        cur.append((text.strip(), want.strip() or "-"))
    return convs + ([cur] if cur else [])


class Msg:
    def __init__(s, uid, text):
        s.chat_id, s.text, s.message_id, s.caption, s.photo, s.replies = uid, text, 1, None, None, []

    async def reply_text(s, t, **k):
        s.replies.append(t); return NS(message_id=2, photo=None)

    async def reply_photo(s, *a, **k):
        s.replies.append(k.get("caption") or ""); return NS(message_id=2, photo=None)

    async def edit_text(s, *a, **k):
        pass


async def main():
    args = [a for a in sys.argv[1:] if a != "-v"]
    verbose = "-v" in sys.argv
    path = os.path.abspath(args[0]) if args else os.path.join(ROOT, "tgbot", "tests", "dialogs.tsv")
    convs = load(path)
    work = tempfile.mkdtemp(prefix="dialog_check_")
    os.chdir(work)
    os.environ.update(BOT_TOKEN="0:check", ADMIN_ID="1", DB_PATH=work + "/bot.db", TG_DATA_DIR=work)
    sys.path[:0] = [ROOT, os.path.join(ROOT, "tgbot")]      # اول ریشه: tgbot/app.py هم هست
    logging.disable(logging.CRITICAL)
    import bot as B
    import catalog as C
    from app import brain_engine as E
    from app import db, memory

    for f in ("init_db", "load_human", "load_pages", "load_topics", "load_data", "load_banners", "load_workhours", "load_buttons",
              "load_settings", "load_stats", "load_menu", "load_places", "load_admins", "load_faq", "load_unmatched", "load_learn"):
        await getattr(B, f)()
    B.settings.update(typing_delay=False)
    B.responses.update(SECTIONS)
    items = [C.normalize({"id": i, "name": n, "permalink": f"https://stland.ir/p/{i}", "is_in_stock": True,
                          "prices": {"price": str(p), "currency_minor_unit": 0}, "categories": [{"name": cat}],
                          "attributes": [{"name": k, "terms": [{"name": v}]} for k, v in
                                         (("مدل", m), ("حافظه", g), ("رنگ", c), ("وضعیت", s), ("سلامت باتری", b)) if v]})
             for i, (n, m, g, c, s, p, cat, b) in enumerate(CATALOG, 1)]
    for x in items:
        x["health"] = HEALTH.get(x["name"])
    C.set_items(items); C.updated = time.time()
    with open("catalog.json", "w", encoding="utf-8") as f:
        json.dump({"items": items, "updated": time.time()}, f, ensure_ascii=False)
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(SECTIONS, f, ensure_ascii=False)

    async def human(update, *a, **k):
        update.message.replies.append("⟦همکار⟧ " + (k.get("ack_lead") or "")); return True

    async def nop(*a, **k):
        return NS(message_id=3)
    B.forward_to_admin, B.notify_handoff = human, nop
    bot = NS(send_chat_action=nop, send_message=nop, set_message_reaction=nop)
    db.init()
    _d = getattr(E, "_decide", E.decide)
    has_trade, has_prev = ("trade" in inspect.signature(_d).parameters, "prev" in inspect.signature(_d).parameters)

    has_focus = "focus" in inspect.signature(_d).parameters

    async def telegram(uid, conv):
        u = NS(id=uid, first_name="مشتری", username=None, last_name=None, language_code="fa", is_bot=False)
        await B.save_user(u)
        out = []
        for text, _ in conv:
            m = Msg(uid, text)
            try:
                await asyncio.wait_for(B.assistant_reply(NS(message=m, effective_user=u, effective_chat=NS(id=uid, type="private")),
                                                         NS(bot=bot, user_data={}), text, u), 8)
            except Exception as e:  # noqa: BLE001
                m.replies.append(f"⚠️ {type(e).__name__}: {e}")
            out.append("\n".join(m.replies))
        return out

    def instagram(uid, conv):
        out, uid = [], str(uid)
        with db.connect() as c:
            for i, (text, _) in enumerate(conv):
                db.add_message(c, f"{uid}-{i}", uid, "in", text)
                before = memory.recall(c, uid).get("product", "")
                memory.remember(c, uid, text)
                memo = memory.recall(c, uid)
                kw = {"trade": memory.trading(c, uid)} if has_trade else {}
                kw.update({"prev": before} if has_prev else {})
                if has_focus:
                    kw["focus"] = memory.focus(c, uid)
                r = E.decide(text, None, memo.get("product", ""), memo.get("budget", 0), **kw)
                if has_focus:
                    memory.save_focus(c, uid, kw["focus"])
                out.append("⟦AI⟧" if r is None else ("⟦همکار⟧ " if r[0] == "handoff" else "") + r[1])
        return out

    total = {}
    bad = 0
    for ch, name in (("tg", "تلگرام"), ("ig", "دایرکت اینستاگرام")):
        n = {"✅": 0, "🙋": 0, "❌": 0}
        for i, conv in enumerate(convs):
            replies = await telegram(7000 + i, conv) if ch == "tg" else instagram(7000 + i, conv)
            for (text, want), got in zip(conv, replies):
                plain = re.sub(r"<[^>]+>", "", got)
                mark = "❌" if "⚠️ " in got[:3] or not got.strip() else "✅" if want == "-" or re.search(want, plain) else \
                    "🙋" if DEFER.search(got) else "❌"
                n[mark] += 1
                if mark == "❌" or verbose:
                    print(f"{mark} [{name} #{i + 1}] {text}\n      → {' ⏎ '.join(plain.split(chr(10)))[:220]}")
        total[name] = n; bad += n["❌"]
    for name, n in total.items():
        s = sum(n.values())
        print(f"{name}: ✅ {n['✅']} · 🙋 {n['🙋']} · ❌ {n['❌']} از {s} پیام ({100 * n['❌'] / s:.0f}٪ بی‌ربط)")
    return 1 if bad else 0


if __name__ == "__main__":
    code = 2
    try:
        code = asyncio.run(main())
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(code)          # رشته‌ی aiosqlite نگذارد پایان برنامه گیر کند
