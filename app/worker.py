"""پردازشگر صف: رویداد → قانون → ارسال → لاگ."""
import asyncio
import json
import random
import time

from . import ai, channels, config, crm, db, dm_menu, forms, knowledge, leads, links, learning, memory, moderation, orders, push, safety, tg_notify
from .rules import Incoming, find_rule, pick

MAX_RETRIES = 3


def parse_event(kind: str, payload: dict) -> Incoming | None:
    if kind == "comment":
        return Incoming(
            channel="comment",
            user_id=str(payload.get("from", {}).get("id", "")),
            text=payload.get("text", ""),
            media_id=str(payload.get("media", {}).get("id", "")),
        )
    sender = str(payload.get("sender", {}).get("id", ""))
    if kind == "message":
        msg = payload.get("message", {})
        if msg.get("is_echo") or msg.get("is_deleted"):
            return None
        if any(a.get("type") == "story_mention" for a in msg.get("attachments") or []):
            return Incoming(channel="dm", user_id=sender, text=msg.get("text") or "", source="mention")
        images = [str((a.get("payload") or {}).get("url") or "") for a in msg.get("attachments") or []
                  if a.get("type") == "image" and str((a.get("payload") or {}).get("url") or "").startswith("https://")]
        if not msg.get("text"):
            if images:     # عکس بدون متن: شاید رسید پرداخت سفارش باشد
                return Incoming(channel="dm", user_id=sender, text="", images=images)
            return None     # ویس، استیکر و… بدون متن: جواب خودکار ندارد
        story = (msg.get("reply_to") or {}).get("story") or {}
        return Incoming(channel="dm", user_id=sender, text=msg["text"], source="story_reply" if story else "",
                        media_id=str(story.get("id") or "") or None, images=images)
    if kind == "postback":
        pb = payload.get("postback") or {}
        text = pb.get("title") or pb.get("payload") or ""
        return Incoming(channel="dm", user_id=sender, text=text, source="icebreaker",
                        payload=str(pb.get("payload") or "")) if text else None
    return None


def _message_id(kind: str, payload: dict) -> str:
    return (payload.get("postback") if kind == "postback" else payload.get("message", {})).get("mid", "")


def _shown_text(inc: Incoming) -> str:
    if inc.source == "mention":
        return "📣 شما را در استوری‌اش منشن کرد" + (f": {inc.text}" if inc.text else "")
    if inc.source == "story_reply":
        return f"↩️ (جواب به استوری) {inc.text}"
    if inc.images and not inc.text:
        return "🖼 عکس"
    return inc.text


FEEDBACK_QR = ["👍 مفید بود", "👎 نه"]     # زیر جواب‌های هوش مصنوعی؛ لمسش همین متن را برمی‌گرداند
STORY_NOTE = ("این پیام جواب مشتری به یکی از استوری‌های پیج است. متن یا تصویر استوری را نمی‌بینی؛ اگر به آن "
              "اشاره کرد و از متن پیام معلوم نیست درباره‌ی کدام محصول است، کوتاه بپرس.")


async def store_incoming(ig, c, kind: str, payload: dict, inc: Incoming) -> None:
    """کامنت یا پیام را در صندوق و پرونده‌ی مشتری ثبت می‌کند."""
    if kind == "comment":
        username = payload.get("from", {}).get("username")
        db.add_comment(c, payload["id"], inc.media_id, inc.user_id, username, inc.text, payload.get("parent_id"))
        crm.touch(c, "ig", inc.user_id, username, "comment", inc.text)
    else:
        ts = payload.get("timestamp")
        db.add_message(c, _message_id(kind, payload), inc.user_id, "in", _shown_text(inc), ts / 1000 if ts else None)
        if not db.conversation_username(c, inc.user_id):
            p = await ig.profile(inc.user_id)
            if p.get("username"):
                db.set_conversation_username(c, inc.user_id, p["username"])
            if "is_user_follow_business" in p:
                inc.is_follower = bool(p["is_user_follow_business"])
        crm.touch(c, "ig", inc.user_id, db.conversation_username(c, inc.user_id), "message", inc.text)


async def handle_echo(c, payload: dict) -> str:
    """پیامی که از طرف پیج رفته. اگر ربات نفرستاده، همکار از خود اپ اینستاگرام جواب داده:
    در صندوق ثبت می‌شود و ربات برای آن نفر ساکت می‌شود."""
    msg = payload.get("message", {})
    mid, user = msg.get("mid", ""), str(payload.get("recipient", {}).get("id", ""))
    if not mid or not user or c.execute("SELECT 1 FROM messages WHERE id=?", (mid,)).fetchone():
        return "skipped"           # پیام خود ربات (یا تکراری)
    if payload.get("_via") == "poll" and c.execute(
            "SELECT 1 FROM messages WHERE user_id=? AND direction='out' AND sender='bot' AND text=? AND created_at>?",
            (user, msg.get("text") or "", time.time() - 600)).fetchone():
        return "skipped"           # همان پیام ربات که با شناسه‌ی دیگری برگشته
    db.add_message(c, mid, user, "out", msg.get("text") or "📎 پیوست", sender="admin")
    db.set_human(c, user, ai.settings(c)["human_pause_minutes"])
    return "admin"


async def handle_event(ig, row, c, extra_texts: list[str] | None = None, store_only: bool = False) -> str:
    """یک رویداد را پردازش می‌کند. خروجی: done | skipped | ignored | hidden | human | merged | admin
    extra_texts: پیام‌های قبلی همان نفر که منتظر ماندند و با این یکی یک جواب می‌گیرند.
    store_only: فقط ثبت در صندوق (پیامی که با پیام بعدی‌اش یکی شد)."""
    payload = json.loads(row["payload"])
    if row["kind"] == "message" and payload.get("message", {}).get("is_echo"):
        return await handle_echo(c, payload)
    inc = parse_event(row["kind"], payload)
    if inc is None or not inc.user_id:
        return "skipped"
    if inc.user_id == config.IG_USER_ID:
        return "ignored"       # نوشته‌ی خود پیج: نه جواب، نه اعلان «کامنت جدید»
    polled = payload.get("_via") == "poll"
    if polled and row["kind"] == "message" and c.execute(
            "SELECT 1 FROM messages WHERE id=?", (_message_id(row["kind"], payload),)).fetchone():
        return "ignored"   # بی اعلان: پیام قدیمی که خوانش دوباره آورده (رویدادش پاک شده بود): نه ثبت دوباره، نه جواب
    if polled and row["kind"] == "message" and payload.get("sender", {}).get("username") \
            and not db.conversation_username(c, inc.user_id):
        db.add_message(c, _message_id(row["kind"], payload), inc.user_id, "in", _shown_text(inc),
                       (payload.get("timestamp") or 0) / 1000 or None)
        db.set_conversation_username(c, inc.user_id, payload["sender"]["username"])   # نام از خود پیام؛ درخواست جدا لازم نیست
    await store_incoming(ig, c, row["kind"], payload, inc)
    if store_only:
        return "merged"
    if safety.active(c):
        return "braked"    # توقف اضطراری: فقط صندوق (منو و فرم هم نه)؛ وضعیت جدا تا ابزار صف عقب‌افتاده سراغش نرود
    ts = (payload.get("timestamp") or 0) / 1000
    if polled and inc.channel == "dm" and ts and time.time() - ts > WINDOW:
        return "ignored"   # پیام قدیمی‌تر از پنجره‌ی ۲۴ ساعته (مثلاً بعد از قطعی): جواب خودکار ممنوع است
    if inc.channel == "dm" and channels.enabled("instagram") and not knowledge.is_blocked(c, inc.user_id) \
            and not db.human_until(c, inc.user_id):
        # منوی ثابت و فرم در جریان: صاحب پیج خودش متن‌ها را تعیین کرده، پس حتی با جواب خودکار خاموش هم می‌روند
        handled = await handle_menu_or_form(ig, row, c, payload, inc)
        if handled:
            return handled
    if extra_texts and inc.text:
        inc.text = "\n".join([*extra_texts, inc.text])
    rules_only = False
    if polled and row["kind"] != "comment":
        from . import comment_poll
        if not comment_poll.dm_reply_enabled(c):
            # جواب خودکار خاموش: دستوری که صاحب پیج خودش ساخته («لیست») همچنان جواب می‌دهد؛ مغز، خوشامد و سفارش نه
            if db.human_until(c, inc.user_id) or \
                    find_rule(db.load_rules(c), inc, lambda rid, uid: db.last_hit(c, rid, inc.user_id)) is None:
                return "skipped"
            rules_only = True
    if not channels.enabled("instagram") or safety.active(c):
        return "ignored"   # کانال خاموش یا توقف اضطراری: پیام در صندوق ثبت می‌شود ولی پاسخ خودکار نمی‌رود
    if knowledge.is_blocked(c, inc.user_id):
        return "ignored"
    s = ai.settings(c)
    if inc.channel == "dm" and inc.text.strip() in FEEDBACK_QR:
        return await handle_feedback(ig, row, c, payload, inc, s)
    if inc.channel == "dm" and not rules_only:
        # فروش در دایرکت: دکمه‌ی «سفارش»، گفتگوی سفارش در حال انجام، یا عکس رسید
        username = db.conversation_username(c, inc.user_id)
        human = bool(db.human_until(c, inc.user_id))
        hint = memory.recall(c, inc.user_id).get("product", "")    # «ثبت سفارش» برای همان مدلی که می‌پرسید
        inc.prev_product = hint
        memory.remember(c, inc.user_id, inc.text)
        reply = None
        if inc.payload.startswith("ORDER:") and s["order_enabled"] and not human:
            reply = orders.start(c, inc.user_id, username, product_id=inc.payload[6:])
        elif inc.images and not inc.text:
            reply = orders.receipt(c, inc.user_id, username, inc.images[0])   # رسید حتی وقتی همکار در گفتگوست
        elif not human:
            reply = orders.handle(c, inc.user_id, username, inc.text, inc.images, s, hint=hint)
        if reply:
            await _send(ig, c, row["id"], None, "dm", payload, inc, reply)
            return "done"
        if inc.images and not inc.text:
            return "skipped"    # عکس بی‌متن که رسید نبود: همکار ببیند
        if human:
            return "human"      # همکار در حال گفتگوست؛ ربات ساکت می‌ماند
    if inc.channel == "comment":
        reason = moderation.check(inc.text, s)
        if reason:
            await hide_comment(ig, c, payload["id"], reason)
            return "hidden"     # کامنت مخفی‌شده جواب نمی‌گیرد
    if inc.channel == "dm" and not rules_only and s["welcome_text"].strip() and db.is_first_message(c, inc.user_id):
        await _send(ig, c, row["id"], None, "dm", payload, inc, s["welcome_text"].strip())
    rules = db.load_rules(c)
    # «یک بار برای هر کاربر» و فاصله: برای کامنت جدا برای هر پست (کسی که ماه پیش لیست گرفته، روی پست تازه هم می‌گیرد)
    hit_key = f"{inc.user_id}|{inc.media_id}" if inc.channel == "comment" and inc.media_id else inc.user_id
    rule = find_rule(rules, inc, lambda rid, uid: db.last_hit(c, rid, hit_key))
    bl = payload.get("_backlog") or {}          # کامنت قدیمی که tools/backlog_comments.py در صف گذاشته
    if rule is None and inc.channel == "comment" and bl.get("reply"):
        ok = await _send(ig, c, row["id"], None, "public", payload, inc, bl["reply"])
        return "done" if ok else "skipped"
    if rule is None:
        if payload.get("_via") == "poll" and inc.channel == "comment":
            return "ignored"    # کامنت خوانده‌شده با Composio فقط با دستورها جواب می‌گیرد، نه هوش مصنوعی خودسر
        # دایرکت خوانده‌شده (با «جواب خودکار دایرکت» روشن، داخل پنجره‌ی ۲۴ ساعته و بی ترمز؛ همه بالاتر وارسی شد):
        # اگر دستوری نخورد، همان مغز مشترک جواب می‌دهد (۲ آذر ۱۴۰۵، با تأیید صاحب پیج). پیش از این، این شرط دایرکت را هم
        # کنار می‌گذاشت و مغز هرگز به دایرکت اینستاگرام جواب نمی‌داد.
        if inc.source == "mention":
            return await handle_mention(ig, row, c, payload, inc, s)
        return await handle_ai(ig, row, c, payload, inc)
    adv = rule.get("advanced", {})
    if adv.get("require_follow"):
        if inc.is_follower is None:
            inc.is_follower = await ig.is_follower(inc.user_id)
        if inc.is_follower is False:      # نامعلوم (خطای خواندن) یعنی «نه» نیست؛ دروازه رد می‌شود
            text = adv.get("follow_prompt") or "اول پیج رو فالو کن، بعد دوباره پیام بده 🙏"
            await _send(ig, c, row["id"], rule["id"], "public" if inc.channel == "comment" else "dm", payload, inc, text)
            return "done"
    over = adv.get("max_uses") and rule.get("use_count", 0) >= adv["max_uses"]
    n = rule.get("use_count", 0) + 1          # شمارنده فقط بعد از ارسال موفق جلو می‌رود (ارسال ناموفق سهمیه نمی‌خورد)
    acts = rule["actions"]
    if over:     # سقف پاسخ پر شده: فقط پیام جایگزین (در دایرکت به کامنت‌گذار یا در گفتگو)
        alt = adv.get("over_limit_reply", "")
        acts = {"private_replies": [alt], "public_replies": []} if inc.channel == "comment" else {"dm_replies": [alt]}
    sent = False
    username = (payload.get("from") or {}).get("username") if inc.channel == "comment" else db.conversation_username(c, inc.user_id)
    # شمارش کلیک با نشانی کوتاه (/l/) کنار گذاشته شد: لینک پنهان در دایرکت خودکار، الگوی پیج هک‌شده است و
    # اینستاگرام یک ساعت بعد از چنین دایرکت‌هایی (۲۵ آبان ۱۴۰۵، ساعت ۲:۱۵) پیج را قفل کرد. همیشه لینک اصلی.
    track = False

    def prep(t):
        """لینک ربات با نشانه‌ی دستور، نام کاربر، و لینک ردیابی‌شده."""
        t = links.personalize(leads.track_links(t, rule["id"]), username)
        return links.track_text(c, t, rule["id"]) if t and track else t
    btns = []
    try:
        btns = links.clean_buttons(acts.get("buttons"))
    except ValueError:
        pass
    btns = links.track_buttons(c, [{**b, "url": leads.track_links(b["url"], rule["id"])} for b in btns], rule["id"]) \
        if btns and track else btns
    # شماره‌ی متن: به نوبت (پیش‌فرض) یا تصادفی؛ در «دایرکت و جواب زیر کامنت» هر دو متن هم‌شماره‌اند
    idx = random.randrange(1_000_000) if adv.get("random_pick") else n - 1
    if inc.channel == "comment" and bl.get("old") and (acts.get("private_replies") or acts.get("dm_replies")):
        # بیش از ۷ روز از کامنت گذشته: اینستاگرام دیگر اجازه‌ی دایرکت به کامنت‌گذار نمی‌دهد؛ به‌جای «ارسال شد»
        # (که دروغ می‌شد) زیر کامنت می‌گوییم دایرکت بدهد
        acts = {"comment_mode": "public", "public_replies": [bl.get("old_text") or "برای دریافت، یک پیام به دایرکت پیج بده 📩"]}
    public_only = inc.channel == "comment" and acts.get("comment_mode") == "public"    # فقط جواب زیر کامنت، بی دایرکت
    form_prev = forms.snapshot(c, inc.user_id) if acts.get("form_id") else None     # فرم نیمه‌کاره‌ی قبلی
    form_q = forms.start(c, acts["form_id"], inc.user_id) if acts.get("form_id") and not over and not public_only else None
    private_failed = False
    if inc.channel == "comment":
        if public_only:
            acts = {**acts, "private_replies": []}
        # دستوری قدیمی که هم کامنت دارد هم دایرکت و فقط متن دایرکت نوشته شده: همان متن به کامنت‌گذار دایرکت می‌شود
        elif not acts.get("private_replies") and acts.get("dm_replies"):
            acts = {**acts, "private_replies": acts["dm_replies"]}
        for kind in ("private", "public"):
            text = prep(pick(acts.get(f"{kind}_replies", []), idx))
            if kind == "private" and form_q:     # به هر کامنت فقط یک دایرکت می‌شود فرستاد: سؤال اول همراه همان پیام
                text = "\n\n".join(x for x in (text, form_question_text(*form_q)) if x)
            if kind == "public" and private_failed:
                # دایرکت نرسید؛ «ارسال شد» دروغ می‌شد. فقط اگر خود دستور جواب عمومی دارد، به‌جایش راهنمای دایرکت
                text = "برای دریافت، یه پیام به دایرکت پیج بده 📩" if text else None
            if kind == "public" and text:
                # قفل ۲۵ آبان: هرگز دو جواب یکسان پشت‌سرهم؛ اگر متن دیگری هست همان. سقف روزانه و بقیه در _send
                variants = [prep(t) for t in acts.get("public_replies") or [] if t]
                last = c.execute("SELECT text FROM replies WHERE kind='public' AND ok=1 ORDER BY id DESC LIMIT 1").fetchone()
                others = [t for t in variants if t != text]
                if last and last[0] == text and others:
                    text = random.choice(others)
            if text:
                ok = await _send(ig, c, row["id"], rule["id"], kind, payload, inc, text,
                                 buttons=(btns or None) if kind == "private" and not form_q else None)
                sent |= ok
                if kind == "private" and not ok:
                    private_failed = True
                if kind == "private" and form_q and not ok:
                    (forms.restore(c, form_prev) if form_prev else forms.cancel(c, inc.user_id))
    else:
        text = prep(pick(acts.get("dm_replies", []), idx))
        if text:
            sent |= await _send(ig, c, row["id"], rule["id"], "dm", payload, inc, text,
                                quick_replies=None if form_q or btns else acts.get("quick_replies") or None,
                                buttons=(btns or None) if not form_q else None)
        if form_q and not await _send(ig, c, row["id"], rule["id"], "dm", payload, inc, form_q[0], quick_replies=form_q[1]):
            (forms.restore(c, form_prev) if form_prev else forms.cancel(c, inc.user_id))
    if adv.get("pause_ai_minutes") and inc.channel == "dm":
        db.set_human(c, inc.user_id, float(adv["pause_ai_minutes"]))   # «توقف هوش مصنوعی» بعد از این دستور
    if adv.get("handoff"):
        _rule_handoff(c, rule, inc, payload, s)
    # دایرکت به کامنت‌گذار نرسید: نه «جواب‌گرفته» حساب می‌شود (تا با کامنت بعدی دوباره امتحان شود) نه از سهمیه کم می‌شود
    if sent and not private_failed:
        db.bump_rule(c, rule["id"])
        db.record_hit(c, rule["id"], hit_key)
        fu = adv.get("followup")  # {"after_seconds": 3600, "text": "..."}
        if fu and fu.get("text") and fu.get("after_seconds"):
            db.add_followup(c, rule["id"], inc.user_id, fu["text"], float(fu["after_seconds"]))
    return "done"


def form_question_text(text: str, options: list[str] | None) -> str:
    """سؤال فرم وقتی دکمه نمی‌شود فرستاد (دایرکت به کامنت‌گذار): گزینه‌ها در متن."""
    return text + (("\n" + " / ".join(options)) if options else "")


async def handle_menu_or_form(ig, row, c, payload, inc: Incoming) -> str | None:
    """لمس دکمه‌ی منوی ثابت یا جواب سؤال فرم. None یعنی این پیام مال هیچ‌کدام نیست."""
    text = dm_menu.reply_for(c, inc.payload, inc.text)
    if text:
        if not await _send(ig, c, row["id"], None, "dm", payload, inc, text):
            raise RuntimeError("جواب دکمه‌ی منو فرستاده نشد")       # در «رویداد با خطا» دیده شود، نه «انجام شد»
        return "done"
    if not inc.text.strip() or not forms.active(c, inc.user_id):
        return None
    snap = forms.snapshot(c, inc.user_id)
    res = forms.answer(c, inc.user_id, db.conversation_username(c, inc.user_id) or "", inc.text)
    if res is None:
        return None
    if not await _send(ig, c, row["id"], None, "dm", payload, inc, res["text"], quick_replies=res["quick_replies"]):
        if not res["done"]:
            forms.restore(c, snap)          # مشتری سؤال بعدی را ندید: فرم همان‌جا بماند تا جوابش دوباره پذیرفته شود
            raise RuntimeError("سؤال بعدی فرم فرستاده نشد")
    if res["done"]:
        if res["phone"]:
            c.execute("UPDATE customers SET phone=?, phone_at=? WHERE id=? AND phone=''",
                      (res["phone"], time.time(), crm.cid("ig", inc.user_id)))
        tg_notify.send(topic="ig", text=f"{_origin(inc)}\n📝 فرم «{res['form']}» تازه پر شد.\nپنل ← پاسخ هوشمند ← فرم‌ساز")   # بدون اطلاعات مشتری
    return "done"


def _origin(inc: Incoming) -> str:
    """خط اول هر خبر مشتری: دقیقاً کجا نوشته."""
    return "📸 کامنت اینستاگرام" if inc.channel == "comment" else "📸 دایرکت اینستاگرام"


def _rule_handoff(c, rule: dict, inc: Incoming, payload: dict, s: dict) -> None:
    """دستوری که «سپردن به همکار» دارد: در فهرست ارجاع‌ها، پوش و تلگرام."""
    username = payload.get("from", {}).get("username") if inc.channel == "comment" else db.conversation_username(c, inc.user_id)
    reason = f"دستور «{rule['name']}»"
    c.execute("INSERT INTO handoffs(created_at,channel,user_id,username,comment_id,text,reason) VALUES (?,?,?,?,?,?,?)",
              (time.time(), inc.channel, inc.user_id, username, payload.get("id") if inc.channel == "comment" else None,
               inc.text, reason))
    asyncio.create_task(push.notify_all("نیاز به پاسخ شما 🙋", f"{username or inc.user_id}: {inc.text}"[:160], "/#/ai/handoffs"))
    if s["notify_telegram"]:
        tg_notify.send(topic="ig", text=f"{_origin(inc)}\n👤 {'@' + username if username else inc.user_id}\n🙋 {reason}\n\n💬 {inc.text[:500]}"
                       f"\n\n🔗 https://ig.stland.ir/#/customers/ig:{inc.user_id}")


async def handle_feedback(ig, row, c, payload, inc: Incoming, s: dict) -> str:
    """«👍 مفید بود» / «👎 نه» زیر جواب هوش مصنوعی: رأی ثبت می‌شود؛ جواب پسندیده به دانش آفلاین می‌رود؛
    ناپسند به همکار سپرده می‌شود."""
    r = c.execute("SELECT id FROM ai_log WHERE user_id=? AND channel='dm' AND action='reply' AND customer_vote='' "
                  "AND model<>'brain' AND created_at>? ORDER BY created_at DESC LIMIT 1",
                  (inc.user_id, time.time() - 6 * 3600)).fetchone()
    up = inc.text.strip() == FEEDBACK_QR[0]
    if r:
        learning.vote(c, r[0], learning.UP if up else learning.DOWN, s, owner=inc.user_id)
    if up:
        await _send(ig, c, row["id"], None, "dm", payload, inc, "ممنون از نظرت 🙏 اگه سؤال دیگه‌ای داری بپرس.")
        return "done"
    await _send(ig, c, row["id"], None, "dm", payload, inc, "ممنون که گفتی 🙏 سؤالت رو به همکارم دادم تا دقیق‌تر جواب بده.")
    username = db.conversation_username(c, inc.user_id)
    c.execute("INSERT INTO handoffs(created_at,channel,user_id,username,text,reason,ai_log_id) VALUES (?,?,?,?,?,?,?)",
              (time.time(), "dm", inc.user_id, username, inc.text, "مشتری جواب هوش مصنوعی را نپسندید", r[0] if r else None))
    db.set_human(c, inc.user_id, s["human_pause_minutes"])
    asyncio.create_task(push.notify_all("👎 جواب ربات پسندیده نشد", f"{username or inc.user_id}", "/#/ai/handoffs"))
    if s["notify_telegram"]:
        tg_notify.send(topic="ig", text=f"{_origin(inc)}\n👎 مشتری جواب ربات را نپسندید\n👤 {'@' + username if username else inc.user_id}"
                       f"\n\n🔗 https://ig.stland.ir/#/customers/ig:{inc.user_id}")
    return "done"


async def hide_comment(ig, c, comment_id: str, reason: str) -> bool:
    try:
        await ig.hide_comment(comment_id, True)
    except Exception as e:  # noqa: BLE001
        print("hide comment failed:", e)
        return False
    c.execute("UPDATE comments SET hidden=1, hidden_reason=?, read=1 WHERE id=?", (reason, comment_id))
    return True


async def handle_mention(ig, row, c, payload, inc: Incoming, s: dict) -> str:
    """منشن در استوری بدون دستور مخصوص: تشکر خودکار (اگر روشن باشد)، به نوبت."""
    if not (s["mention_reply_enabled"] and s["mention_replies"]):
        return "ignored"
    n = int(db.kv_get(c, "mention_count") or 0)
    db.kv_set(c, "mention_count", str(n + 1))
    ok = await _send(ig, c, row["id"], None, "dm", payload, inc, pick(s["mention_replies"], n))
    return "done" if ok else "skipped"


# ── سرعت (۶ آذر ۱۴۰۵): «دیده شد / در حال نوشتن…» همان لحظه‌ی رسیدن پیام، نه بعد از آماده شدن جواب
TYPING_TTL = 20                 # اینستاگرام «در حال نوشتن» را حدود ۲۰ ثانیه نشان می‌دهد
_typing_at: dict = {}           # user_id ← آخرین «در حال نوشتن»
_bg_actions: set = set()


async def _sender_actions(ig, uid: str) -> None:
    for action in ("mark_seen", "typing_on"):      # بهترین تلاش؛ خطایش کاری را متوقف نمی‌کند
        try:
            await ig.sender_action(uid, action)
        except Exception:  # noqa: BLE001
            pass


def early_typing(ig, c, uid: str) -> None:
    """در پس‌زمینه، تا مشتری همان لحظه ببیند پیامش دیده شد و جواب در راه است (هوش مصنوعی چند ثانیه فکر می‌کند)."""
    if not uid or not ai.settings(c)["typing_indicator"] or time.time() - _typing_at.get(uid, 0) < TYPING_TTL:
        return
    _typing_at[uid] = time.time()
    if len(_typing_at) > 2000:
        _typing_at.clear()
    t = asyncio.create_task(_sender_actions(ig, uid))
    _bg_actions.add(t)
    t.add_done_callback(_bg_actions.discard)


def send_delay(kind: str, payload: dict, first: bool) -> float:
    """مکث طبیعی پیش از ارسال (SEND_DELAY_MIN تا MAX). برای اولین پیام دایرکت، زمانی که مشتری از لحظه‌ی فرستادن
    پیامش منتظر مانده (خوانش، فکر کردن) از آن کم می‌شود: فاصله‌ی واقعی پیام مشتری تا جواب ما همان‌قدر طبیعی می‌ماند
    و دو بار منتظر نمی‌ماند. کامنت و تکه‌های بعدی پیام بلند همان مکث کامل را دارند."""
    base = random.uniform(config.SEND_DELAY_MIN, config.SEND_DELAY_MAX)
    ts = payload.get("timestamp")
    if kind != "dm" or not first or not isinstance(ts, (int, float)) or ts <= 0:
        return base
    waited = time.time() - ts / 1000
    return max(0.0, base - max(0.0, waited))


_sent_events: dict = {}         # event_id ← زمان اولین ارسال (برای «اولین پیام همین رویداد»)


async def handle_ai(ig, row, c, payload, inc: Incoming) -> str:
    """وقتی هیچ قانونی نخورد: پاسخ هوشمند. خروجی: done | ignored | skipped"""
    if inc.channel == "comment":
        username = payload.get("from", {}).get("username")
    else:
        username = db.conversation_username(c, inc.user_id)
        early_typing(ig, c, inc.user_id)
    s = ai.settings(c)
    mnote = db.media_note(c, inc.media_id)
    notes = [STORY_NOTE] if inc.source == "story_reply" else []
    if mnote.get("note") or mnote.get("product"):
        what = "استوری" if inc.source == "story_reply" else "پستی"
        notes.append(f"این پیام درباره‌ی {what} است که صاحب پیج درباره‌اش نوشته: "
                     f"{mnote.get('product', '')} {mnote.get('note', '')}".strip())
    memo = memory.recall(c, inc.user_id) if inc.channel == "dm" else {}
    trade = inc.channel == "dm" and memory.trading(c, inc.user_id)
    if memory.note(memo):
        notes.append(memory.note(memo))
    st = memory.focus(c, inc.user_id) if inc.channel == "dm" else None
    if st is not None and (line := memory.brain_engine.conv_focus.note(st)):
        notes.append(line)
    d = await ai.decide(c, channel=inc.channel, text=inc.text, user_id=inc.user_id, username=username, event_id=row["id"], focus=st,
                        note="\n".join(notes), s=s, product_hint=mnote.get("product", "") or memo.get("product", ""),
                        budget=memo.get("budget", 0), trade=trade, prev=inc.prev_product)
    if st is not None:
        memory.save_focus(c, inc.user_id, st)
    crm.auto_tag(c, crm.cid("ig", inc.user_id), d.intent)
    if d.action == "ignore" or (d.action == "skip" and d.skip_reason == "emoji"):
        return "ignored"
    if d.action in ("skip", "error"):
        return "skipped"
    sent = False
    if inc.channel == "comment":
        if d.reply:
            sent |= await _send(ig, c, row["id"], None, "private", payload, inc, d.reply)
        if d.public_reply:
            sent |= await _send(ig, c, row["id"], None, "public", payload, inc, d.public_reply)
    elif d.cards and s["showcase_cards"]:
        intro = d.reply.split("\n")[0].strip() or "موجودی‌ها 👇"
        hint = next((ln for ln in d.reply.split("\n") if ln.startswith("💡")), "")
        if hint:
            intro = f"{intro}\n{hint}"     # اشاره به مدل‌های نزدیک، در همان پیام، نه پیام جدا
        sent = await _send(ig, c, row["id"], None, "dm", payload, inc, intro)
        if sent and not await _send_cards(ig, c, row["id"], inc, d.cards):
            await _send(ig, c, row["id"], None, "dm", payload, inc, d.reply)    # کارت نرفت: همان متن کامل
    elif d.reply:
        text = d.reply
        model = (c.execute("SELECT model FROM ai_log WHERE id=?", (d.log_id,)).fetchone() or [""])[0] if d.log_id else ""
        ask = ai.should_ask_feedback(c, s, inc.user_id) and d.action == "reply" and model not in ("", "brain")   # فقط جواب هوش مصنوعی
        if s["order_enabled"] and d.intent == "price" and "💰" in text:      # نتیجه‌ی قیمت با کالای موجود
            text = f"{text}\n\n{orders.cta(len(inc.user_id) + int(time.time() // 3600))}"
        sent = await _send(ig, c, row["id"], None, "dm", payload, inc, text,
                           quick_replies=((FEEDBACK_QR if ask else []) +
                                          (s["dm_quick_replies"] if s["quick_replies_enabled"] else []))[:13] or None)
    ai.mark_log(c, d.log_id, "sent" if sent else "failed")
    if d.action == "handoff":
        ai.create_handoff(c, d, channel=inc.channel, user_id=inc.user_id, username=username, text=inc.text,
                          comment_id=payload.get("id") if inc.channel == "comment" else None)
        title = "🔥 مشتری آماده‌ی خرید" if d.intent == "purchase" else (
            "⚠️ شکایت مشتری" if d.intent == "complaint" else "نیاز به پاسخ شما 🙋")
        body = f"{username or inc.user_id}: {d.handoff_reason or inc.text}"[:160]
        asyncio.create_task(push.notify_all(title, body, "/#/ai/handoffs"))
        if s["notify_telegram"]:
            tg_notify.send(topic="ig", text=f"{_origin(inc)}\n{title}\n👤 {'@' + username if username else inc.user_id}"
                           f"\n\n💬 {inc.text[:500]}"
                           + (f"\n\n📝 {d.handoff_reason}" if d.handoff_reason else "")
                           + f"\n\n🔗 https://ig.stland.ir/#/customers/ig:{inc.user_id}")
    return "done"


WINDOW = 23 * 3600     # پنجره‌ی پیام‌رسانی اینستاگرام ۲۴ ساعت است؛ یک ساعت حاشیه
FOLLOWUP_BATCH = 2     # پیگیری‌های سررسیده در هر دور؛ بعد از توقف یا قطعی یک‌جا نمی‌روند


async def process_followups(ig, c, now: float | None = None) -> int:
    """پیگیری‌های سررسیده را به دایرکت می‌فرستد. فقط اگر پنجره‌ی ۲۴ ساعت باز باشد موفق می‌شود."""
    n = 0
    if safety.active(c) or not channels.enabled("instagram"):
        return 0
    for f in db.due_followups(c, now)[:FOLLOWUP_BATCH]:
        last_in = c.execute("SELECT MAX(created_at) FROM messages WHERE user_id=? AND direction='in'", (f["user_id"],)).fetchone()[0]
        if not last_in or (now or time.time()) - last_in > WINDOW:
            # قاعده‌ی اینستاگرام: پیام خودکار فقط تا ۲۴ ساعت بعد از آخرین پیام مشتری؛ تلاش بیرون از پنجره هم نشانه‌ی بد است
            db.finish_followup(c, f["id"], "error", "پنجره‌ی ۲۴ ساعته بسته بود؛ فرستاده نشد")
            continue
        if knowledge.is_blocked(c, f["user_id"]) or db.human_until(c, f["user_id"]) or safety.link_problems(f["text"]):
            db.finish_followup(c, f["id"], "error", "مسدود، همکار در گفتگو، یا لینک کوتاه‌شده؛ فرستاده نشد")
            continue
        if n:
            await asyncio.sleep(random.uniform(config.SEND_DELAY_MIN, config.SEND_DELAY_MAX))
        try:
            ig_id = await ig.send_dm(f["user_id"], f["text"])
            db.log_reply(c, f"fu:{f['id']}", f["rule_id"], "dm", f["user_id"], f["text"], ig_id=ig_id, ok=True)
            db.add_message(c, ig_id or f"fu:{f['id']}", f["user_id"], "out", f["text"], sender="bot")   # پژواکش «همکار» حساب نشود
            db.finish_followup(c, f["id"], "done")
            n += 1
        except Exception as e:  # noqa: BLE001
            db.log_reply(c, f"fu:{f['id']}", f["rule_id"], "dm", f["user_id"], f["text"], ok=False, error=str(e))
            db.finish_followup(c, f["id"], "error", str(e))
    return n


DM_MAX = 1000      # اینستاگرام پیام دایرکت بلندتر را نمی‌پذیرد


def _retryable(err: str) -> bool:
    """خطایی که یقیناً یعنی «پیام نرفت» و تکرارش امن است (سرور اینستاگرام یا محدودیت نرخ)."""
    return any(k in err for k in ("IG 500", "IG 502", "IG 503", "IG 504", "IG 429", "is_transient': True",
                                   '"is_transient": true', "Please retry", "rate limit"))


def _fit(text: str, limit: int = DM_MAX) -> str:
    """دایرکت به کامنت‌گذار فقط یک پیام است: اگر بلندتر بود، از آخرین خط کامل بریده و راهنمای ادامه اضافه می‌شود."""
    if len(text) <= limit:
        return text
    tail = "\n…\n(بقیه رو در دایرکت بپرس 🌸)"
    cut = text[:limit - len(tail)]
    if "\n" in cut[len(cut) // 2:]:
        cut = cut[:cut.rfind("\n")]
    return cut.rstrip() + tail


def _chunks(text: str, limit: int = DM_MAX) -> list[str]:
    """دایرکت در گفتگو (پنجره‌ی ۲۴ ساعته): متن بلند در چند پیام پشت‌سرهم، از مرز خط."""
    out, cur = [], ""
    for line in text.split("\n"):
        if len(line) > limit and cur:
            out.append(cur.rstrip("\n")); cur = ""          # ترتیب: اول آنچه پیش از این خط جمع شده
        while len(line) > limit:
            out.append(line[:limit]); line = line[limit:]
        if len(cur) + len(line) + 1 > limit and cur:
            out.append(cur.rstrip("\n")); cur = ""
        cur += line + "\n"
    if cur.strip():
        out.append(cur.rstrip("\n"))
    return out or [text]


# ── سقف دایرکت خودکار (۶ آذر ۱۴۰۵، docs/INSTAGRAM_SAFETY.md): دو ربات که به هم جواب بدهند، یا یک مزاحم که پشت‌سرهم
# پیام بدهد، ربات ما را به موجی از دایرکت خودکار می‌کشاند که الگوی اسپم است.
DM_USER_LIMIT = 15         # دایرکت خودکار به یک نفر در ۱۰ دقیقه (یک سفارش کامل حدود ۸ پیام است؛ حلقه‌ی دو ربات حدود ۴۰)؛ بعدش همکار
DM_USER_WINDOW = 600
DM_HOURLY_LIMIT = 60       # دایرکت خودکار روی کل پیج در یک ساعت
_URL_RX = __import__("re").compile(r"https?://\S+", __import__("re").I)


def one_link(text: str) -> str:
    """فقط اولین لینک یک دایرکت می‌ماند؛ خطی که بعد از برداشتن لینک‌های بعدی خالی شود هم می‌رود."""
    urls = _URL_RX.findall(text or "")
    if len(urls) <= 1:
        return text
    first, out, seen = urls[0], [], False
    for line in text.split("\n"):
        new = line
        for u in _URL_RX.findall(line):
            if u == first and not seen:
                seen = True
                continue
            new = new.replace(u, "")
        if line.strip() and not new.strip().strip(":：").strip():
            continue
        if new != line and new.rstrip().endswith((":", "：")):
            new = new.rstrip().rstrip(":：").rstrip() + " در سایت stland.ir"     # «لیست کامل:» بی لینک
        out.append(new.rstrip())
    return "\n".join(out).strip()


def dm_cap_problem(c, user_id: str, now: float | None = None) -> str:
    now = now or time.time()
    n_user = c.execute("SELECT COUNT(*) FROM messages WHERE user_id=? AND direction='out' AND sender='bot' AND created_at>?",
                       (user_id, now - DM_USER_WINDOW)).fetchone()[0]
    if n_user >= DM_USER_LIMIT:
        return f"سقف دایرکت خودکار به یک نفر ({DM_USER_LIMIT} در ۱۰ دقیقه)"
    n_all = c.execute("SELECT COUNT(*) FROM messages WHERE direction='out' AND sender='bot' AND created_at>?",
                      (now - 3600,)).fetchone()[0]
    if n_all >= DM_HOURLY_LIMIT:
        return f"سقف دایرکت خودکار پیج ({DM_HOURLY_LIMIT} در ساعت)"
    return ""


def _dm_capped(c, user_id: str, why: str) -> None:
    """یک نفر: گفتگو به همکار (ربات برایش ساکت) و یک ارجاع؛ کل پیج: یک خبر تلگرام در ساعت."""
    if why.startswith("سقف دایرکت خودکار به یک نفر"):
        db.set_human(c, user_id, 60)
        if not c.execute("SELECT 1 FROM handoffs WHERE user_id=? AND status='open'", (user_id,)).fetchone():
            c.execute("INSERT INTO handoffs(created_at,channel,user_id,text,reason) VALUES (?,?,?,?,?)",
                      (time.time(), "dm", user_id, "پیام‌های پشت‌سرهم", f"{why}؛ ربات برای این نفر یک ساعت ساکت شد"))
    else:
        hour = time.strftime("%Y%m%d%H")
        if db.kv_get(c, "dm_cap_alert") != hour:
            db.kv_set(c, "dm_cap_alert", hour)
            tg_notify.send(f"⚠️ {why} رسید؛ تا ساعت بعد دایرکت‌ها فقط در صندوق پنل ثبت می‌شوند و جواب خودکار نمی‌گیرند.")


async def _send(ig, c, event_id, rule_id, kind, payload, inc, text, quick_replies=None, buttons=None) -> bool:
    # قواعد ایمنی پیج (app/safety.py): لینک در جواب عمومی کامنت و لینک کوتاه‌شده در هر پیام خودکار نمی‌رود
    bad = ("جواب عمومی کامنت لینک ندارد (الگوی اسپم)؛ لینک فقط در دایرکت" if kind == "public" and safety.has_link(text) else
           "؛ ".join(safety.link_problems(text + " " + " ".join(b.get("url", "") for b in buttons or []))))
    if kind == "public" and not bad:
        # برای هر مسیر جواب عمومی (دستور، هوش مصنوعی، فالو، …): سقف روزانه، کوتاه، و هرگز دو جواب یکسان پیاپی
        if public_replies_today(c) >= PUBLIC_DAILY_LIMIT:
            return False                       # سقف روزانه: بی‌صدا فقط دایرکت می‌ماند
        last = c.execute("SELECT text FROM replies WHERE kind='public' AND ok=1 ORDER BY id DESC LIMIT 1").fetchone()
        if last and last[0] == text:
            return False
        if len(text) > PUBLIC_MAX:
            bad = f"جواب عمومی حداکثر {PUBLIC_MAX} نویسه"
    if kind == "dm" and not bad:
        bad = dm_cap_problem(c, inc.user_id)
        if bad:
            _dm_capped(c, inc.user_id, bad)
        else:
            text = one_link(text)        # فقط یک لینک در هر دایرکت خودکار
    if bad:
        db.log_reply(c, event_id, rule_id, kind, payload.get("id", "") or inc.user_id, text, ok=False, error="ایمنی: " + bad)
        return False
    if kind == "private":
        text = _fit(text, 640 if buttons else DM_MAX)       # پیام دکمه‌دار اینستاگرام تا ۶۴۰ نویسه
    elif kind == "dm" and buttons and len(text) > 640:
        text = _fit(text, 640)
    elif kind == "dm" and len(text) > DM_MAX:
        parts = _chunks(text)
        for p in parts[:-1]:
            if not await _send(ig, c, event_id, rule_id, kind, payload, inc, p):
                return False
        text = parts[-1]
    target = payload.get("id", "") if kind in ("public", "private") else inc.user_id
    if kind == "dm" and ai.settings(c)["typing_indicator"] and time.time() - _typing_at.get(target, 0) >= TYPING_TTL:
        _typing_at[target] = time.time()
        await _sender_actions(ig, target)
    first = event_id not in _sent_events
    if first:
        _sent_events[event_id] = time.time()
        if len(_sent_events) > 5000:
            _sent_events.clear()
    await asyncio.sleep(send_delay(kind, payload, first))
    for attempt in range(MAX_RETRIES):
        try:
            if kind == "public":
                # اینستاگرام فقط به کامنت سطح اول جواب می‌دهد؛ جواب به یک ریپلای زیر همان رشته (کامنت اصلی) می‌رود
                ig_id = await ig.reply_comment(payload.get("parent_id") or target, text)
            elif kind == "private":
                ig_id = await (ig.private_reply(target, text, buttons=buttons) if buttons else ig.private_reply(target, text))
            elif buttons:
                ig_id = await ig.send_dm(target, text, quick_replies=quick_replies, buttons=buttons)
            elif quick_replies:
                ig_id = await ig.send_dm(target, text, quick_replies=quick_replies)
            else:
                ig_id = await ig.send_dm(target, text)
            logged = text + ("\n" + "\n".join(f"🔗 {b['title']}: {b['url']}" for b in buttons) if buttons else "")
            db.log_reply(c, event_id, rule_id, kind, target, logged, ig_id=ig_id, ok=True)   # سقف دایرکت لینک‌دار دکمه را هم بشمارد
            if kind == "public":
                db.mark_comment(c, target, answered=True)
            else:
                if kind == "private":
                    db.mark_comment(c, target, answered=True)
                db.add_message(c, ig_id or f"out:{event_id}:{kind}", inc.user_id, "out", text, sender="bot")
            return True
        except Exception as e:  # noqa: BLE001
            err = str(e)
            if buttons and "2534022" not in err and err.startswith("IG 4"):    # فقط ردِ صریح قالب دکمه، نه timeout
                # دکمه پذیرفته نشد: همان پیام با لینک‌ها در متن (پیام مهم‌تر از شکل آن است)
                text = text + "\n\n" + "\n".join(f"{b['title']}: {b['url']}" for b in buttons)
                text = _fit(text) if kind == "private" else text
                buttons = None
                continue
            # خطاهای پنجره‌ی زمانی (۲۴ ساعت / ۷ روز) با تکرار درست نمی‌شوند. جواب عمومی و دایرکت گفتگو فقط با خطای
            # صریح سرور دوباره فرستاده می‌شوند: بعد از timeout ممکن است پیام رفته باشد و تکرارش جواب تکراری می‌ساخت
            # (دایرکت به کامنت‌گذار تکراری نمی‌شود: اینستاگرام فقط یکی را می‌پذیرد)
            if "2534022" in err or attempt == MAX_RETRIES - 1 or (kind != "private" and not _retryable(err)):
                db.log_reply(c, event_id, rule_id, kind, target, text, ok=False, error=err)
                return False
            await asyncio.sleep(2 ** attempt)
    return False


async def _send_cards(ig, c, event_id, inc, cards: list[dict]) -> bool:
    text = "🛍 " + " | ".join(x["title"] for x in cards[:10])
    try:
        ig_id = await ig.send_cards(inc.user_id, cards)
    except Exception as e:  # noqa: BLE001
        db.log_reply(c, event_id, None, "dm", inc.user_id, text, ok=False, error=str(e))
        return False
    db.log_reply(c, event_id, None, "dm", inc.user_id, text, ig_id=ig_id, ok=True)
    db.add_message(c, ig_id or f"out:{event_id}:cards", inc.user_id, "out", text, sender="bot")
    return True


INTEREST = ("price", "purchase", "availability", "installment")


def followup_candidates(c, s: dict, now: float | None = None) -> list[dict]:
    """مشتری‌هایی که قیمت یا موجودی پرسیدند، جواب گرفتند و دست‌کم چند ساعت ساکت‌اند؛ هنوز پنجره‌ی ۲۴ ساعته باز است،
    سفارش نداده‌اند، پیگیری نگرفته‌اند، همکار با آن‌ها در گفتگو نیست و مسدود نیستند."""
    now = now or time.time()
    lo, hi = now - 23 * 3600, now - s["auto_followup_hours"] * 3600
    ph = ",".join("?" * len(INTEREST))
    rows = c.execute(
        f"""SELECT cv.user_id FROM conversations cv
            WHERE cv.answered=1
              AND (SELECT MAX(created_at) FROM messages m WHERE m.user_id=cv.user_id AND m.direction='in') BETWEEN ? AND ?
              AND EXISTS (SELECT 1 FROM ai_log a WHERE a.user_id=cv.user_id AND a.intent IN ({ph}) AND a.created_at>?)
              AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.user_id=cv.user_id AND o.created_at>?)
              AND NOT EXISTS (SELECT 1 FROM auto_followups f WHERE f.user_id=cv.user_id)
              AND NOT EXISTS (SELECT 1 FROM blocked_users b WHERE b.user_id=cv.user_id)
              AND NOT EXISTS (SELECT 1 FROM order_flow w WHERE w.user_id=cv.user_id)
            LIMIT 20""", (lo, hi, *INTEREST, lo, now - 7 * 86400)).fetchall()
    return [{"user_id": r[0]} for r in rows if not db.human_until(c, r[0])]


async def auto_followups(ig, c, now: float | None = None) -> int:
    """پیگیری خودکار (اگر در پنل روشن باشد): هر نفر فقط یک بار، با مدلی که درباره‌اش پرسیده بود."""
    s = ai.settings(c)
    if not s["auto_followup_enabled"] or not channels.enabled("instagram") or safety.active(c):
        return 0
    n = 0
    for x in followup_candidates(c, s, now):
        uid = x["user_id"]
        product = memory.recall(c, uid, max_age=24 * 3600).get("product") or "گوشی"
        text = s["auto_followup_text"].replace("{product}", product)
        if safety.link_problems(text):
            return n
        if n:
            await asyncio.sleep(random.uniform(40, 100))       # فاصله‌ی طبیعی بین پیگیری‌ها
        ok, err, ig_id = True, None, None
        try:
            ig_id = await ig.send_dm(uid, text)
        except Exception as e:  # noqa: BLE001
            ok, err = False, str(e)
        c.execute("INSERT OR REPLACE INTO auto_followups(user_id,sent_at,ok) VALUES (?,?,?)", (uid, time.time(), int(ok)))
        db.log_reply(c, f"afu:{uid}", None, "dm", uid, text, ig_id=ig_id, ok=ok, error=err)
        if ok:
            db.add_message(c, ig_id or f"afu:{uid}", uid, "out", text, sender="bot")
            n += 1
    return n


def _sender(row) -> str:
    try:
        p = json.loads(row["payload"])
    except ValueError:
        return ""
    return str(p.get("sender", {}).get("id", "")) if row["kind"] in ("message", "postback") else ""


def plan_batches(rows, wait: float, now: float | None = None) -> list[tuple]:
    """با انتظار روشن، دایرکت‌های پشت‌سرهم هر نفر یک گروه می‌شوند و فقط وقتی آخرینشان «جا افتاد»
    (wait ثانیه از آن گذشت) با هم پردازش می‌شوند. خروجی: [(row، store_only، extra_texts)]."""
    now = now or time.time()
    if wait <= 0:
        return [(r, False, None) for r in rows]
    out, groups = [], {}
    for r in rows:
        is_echo = '"is_echo": true' in r["payload"]
        s = _sender(r) if r["kind"] == "message" and not is_echo else ""     # echo (پیام خود پیج) گروه نمی‌شود
        if not s:
            out.append((r, False, None))
        else:
            groups.setdefault(s, []).append(r)
    for rs in groups.values():
        if now - rs[-1]["created_at"] < wait:
            continue                     # هنوز ممکن است پیام بعدی بیاید؛ در صف می‌ماند
        texts = []
        for r in rs[:-1]:
            out.append((r, True, None))
            t = (json.loads(r["payload"]).get("message") or {}).get("text")
            if t:
                texts.append(t)
        out.append((rs[-1], False, texts or None))
    return out


COMMENT_LIMIT_KEY = "comment_hourly_limit"   # سقف جواب خودکار به کامنت در ساعت
COMMENT_LIMIT_DEFAULT = 30    # بعد از قفل پیج (۲۵ آبان ۱۴۰۵) از ۱۰۰ پایین آمد
COMMENT_LIMIT_MAX = 60        # بیشتر از این حتی با تنظیم پنل هم نه
LINK_DM_LIMIT = 15            # دایرکت لینک‌دار به کامنت‌گذارها در ساعت (موج دایرکت لینک‌دار الگوی اسپم است)
BACKLOG_RESERVE = 10          # از سقف ساعتی، این‌قدر همیشه برای کامنت‌های تازه می‌ماند


def comment_limit(c) -> int:
    try:
        return max(1, min(COMMENT_LIMIT_MAX, int(db.kv_get(c, COMMENT_LIMIT_KEY) or COMMENT_LIMIT_DEFAULT)))
    except ValueError:
        return COMMENT_LIMIT_DEFAULT


PUBLIC_DAILY_LIMIT = 25      # جواب عمومی زیر کامنت در ۲۴ ساعت؛ بعد از آن کامنت‌گذار فقط دایرکت می‌گیرد
PUBLIC_MAX = 150


def public_replies_today(c, now: float | None = None) -> int:
    return c.execute("SELECT COUNT(*) FROM replies WHERE ok=1 AND kind='public' AND created_at>?",
                     ((now or time.time()) - 86400,)).fetchone()[0]


def link_dms_last_hour(c, now: float | None = None) -> int:
    rows = c.execute("SELECT text FROM replies WHERE ok=1 AND kind='private' AND created_at>?",
                     ((now or time.time()) - 3600,)).fetchall()
    return sum(1 for (t,) in rows if safety.has_link(t))


def comment_replies_last_hour(c, now: float | None = None) -> int:
    """کامنت‌هایی که در ساعت گذشته جواب خودکار گرفتند (عمومی یا دایرکت به کامنت‌گذار؛ هر کامنت یک بار)."""
    return c.execute("SELECT COUNT(DISTINCT event_id) FROM replies WHERE ok=1 AND kind IN ('public','private') "
                     "AND event_id LIKE 'c:%' AND created_at>?", ((now or time.time()) - 3600,)).fetchone()[0]


def _limit_alert(c) -> None:
    hour = time.strftime("%Y-%m-%d %H")
    if db.kv_get(c, "comment_limit_alert") != hour:
        db.kv_set(c, "comment_limit_alert", hour)
        tg_notify.send(f"⏸ سقف {leads.fa(comment_limit(c))} جواب کامنت در ساعت پر شد؛ بقیه‌ی کامنت‌ها در صف می‌مانند و ساعت بعد به ترتیب "
                       "جواب می‌گیرند (تا پیج به‌خاطر جواب‌های پشت‌سرهم محدود نشود). سقف: پنل ← پاسخ هوشمند.")


async def run_forever(ig, stop: asyncio.Event, comments: bool | None = None) -> None:
    """دو صف جدا (main.py دو بار اجرا می‌کند): دایرکت‌ها (comments=False) هیچ‌وقت پشت موج کامنت نمی‌مانند؛
    کامنت‌ها (comments=True) با سقف ساعتی. comments=None یعنی یک صف برای همه (تست‌ها)."""
    next_afu = 0.0
    while not stop.is_set():
        try:
            with db.connect() as c:
                rows = db.pending_events(c, limit=50, comments=comments)
                # با توقف اضطراری کامنت‌ها بی‌سقف خوانده و فقط در صندوق ثبت می‌شوند (handle_event ← ignored)، نه اینکه
                # در صف بمانند و بعد از برداشتن توقف یک‌جا جواب بگیرند (موج جواب به کامنت‌های کهنه)
                if comments and rows and not safety.active(c):
                    room = comment_limit(c) - comment_replies_last_hour(c)
                    if link_dms_last_hour(c) >= LINK_DM_LIMIT:
                        room = 0
                    if room <= 0 and rows:
                        _limit_alert(c)
                        rows = []
                        await asyncio.sleep(30)
                    # کامنت‌های قدیمی (صف عقب‌افتاده) فقط با ظرفیت اضافه؛ همیشه جا برای کامنت‌های تازه می‌ماند
                    rows = [r for i, r in enumerate(rows) if '"_backlog"' not in r["payload"] or i < room - BACKLOG_RESERVE]
                    rows = rows[:min(max(room, 0), 1)]      # کامنت‌ها یکی‌یکی و با فاصله‌ی طبیعی (پایین)
                if comments is not True:
                    await process_followups(ig, c)
                if comments is not True and time.time() >= next_afu:
                    next_afu = time.time() + 600       # پیگیری خودکار: هر ۱۰ دقیقه یک بار بررسی
                    try:
                        await auto_followups(ig, c)
                    except Exception as e:  # noqa: BLE001
                        print("auto followup failed:", e)
                wait = ai.settings(c)["batch_wait_seconds"]
        except Exception as e:  # noqa: BLE001   # خطای لحظه‌ای پایگاه داده حلقه را نکشد
            print("worker loop failed:", e)
            await asyncio.sleep(2)
            continue
        plan = plan_batches(rows, wait)
        if not plan:
            await asyncio.sleep(1)
            continue
        for row, store_only, extra in plan:
            try:
                with db.connect() as c:
                    try:
                        status = await handle_event(ig, row, c, extra_texts=extra, store_only=store_only)
                        db.finish_event(c, row["id"], status)
                    except Exception as e:  # noqa: BLE001
                        status = "error"
                        db.finish_event(c, row["id"], "error", str(e))
                    mode = db.kv_get(c, "push_mode") or "unanswered"
            except Exception as e:  # noqa: BLE001   # حتی اگر ثبت نتیجه نشد، صف نمی‌میرد
                print("worker event failed:", e)
                await asyncio.sleep(2)
                continue
            if status == "error" or mode == "all" or (mode == "unanswered" and status == "skipped"):
                asyncio.create_task(_notify(row, status))
            if comments and status == "done":
                # فاصله‌ی تصادفی بین جواب کامنت‌ها: جواب‌های پشت‌سرهم ماشینی دیده می‌شوند
                try:
                    await asyncio.wait_for(stop.wait(), timeout=random.uniform(config.COMMENT_GAP_MIN, config.COMMENT_GAP_MAX))
                except asyncio.TimeoutError:
                    pass


async def insights_loop(ig, stop: asyncio.Event) -> None:
    """تحلیل محتوا: هر ۹۰ دقیقه عکس فوری از استوری‌های زنده (آمارشان بعد از ۲۴ ساعت از دست می‌رود)،
    هر ۱۲ ساعت آمار پست‌ها و ریلزهای ۴۵ روز اخیر. اگر منبعی تنظیم نباشد، بی‌صدا منتظر می‌ماند."""
    from . import insights
    next_media = 0.0
    while not stop.is_set():
        for what in ("stories", "media"):
            if what == "media" and time.time() < next_media:
                continue
            if insights.source(ig) is None:
                break
            try:
                with db.connect() as c:
                    r = await insights.run(c, ig, what)
                    db.kv_set(c, f"insights_{what}", json.dumps({"at": time.time(), "ok": True, **r}, ensure_ascii=False))
                if what == "media":
                    next_media = time.time() + 12 * 3600
            except Exception as e:  # noqa: BLE001
                try:
                    with db.connect() as c:
                        db.kv_set(c, f"insights_{what}", json.dumps({"at": time.time(), "ok": False, "error": str(e)[:300]},
                                                                  ensure_ascii=False))
                except Exception as e2:  # noqa: BLE001
                    print("insights status write failed:", e2)
                if what == "media":
                    next_media = time.time() + 3600
        try:
            await asyncio.wait_for(stop.wait(), timeout=90 * 60)
        except asyncio.TimeoutError:
            pass


async def _notify(row, status: str) -> None:
    payload = json.loads(row["payload"])
    inc = parse_event(row["kind"], payload)
    if inc is None:
        return
    who = payload.get("from", {}).get("username") or inc.user_id
    kind = "📸 کامنت" if inc.channel == "comment" else "📸 دایرکت"
    title = f"{kind} اینستاگرام" + (" (بی‌پاسخ)" if status != "done" else "")
    url = "/#/comments" if inc.channel == "comment" else f"/#/messages/{inc.user_id}"
    await push.notify_all(title, f"{who}: {inc.text[:80]}", url)


async def refresh_token_loop(ig, stop: asyncio.Event) -> None:
    """هر روز چک می‌کند؛ اگر کمتر از ۳۰ روز از انقضا مانده بود تمدید می‌کند."""
    while not stop.is_set():
        with db.connect() as c:
            exp = float(db.kv_get(c, "token_expires_at") or 0)
        if exp and exp - time.time() < 30 * 86400:
            try:
                token, ttl = await ig.refresh_token()
                ig.token = token
                with db.connect() as c:
                    db.kv_set(c, "access_token", token)
                    db.kv_set(c, "token_expires_at", str(time.time() + ttl))
            except Exception as e:  # noqa: BLE001
                print("token refresh failed:", e)
        await asyncio.sleep(86400)
