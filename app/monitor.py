"""نظارت، قیف فروش و خلاصه‌ی روزانه.

- هشدار: اگر خوانش کامنت، دایرکت یا آمار بیش از ۱۰ دقیقه خطا بدهد یا بی‌خبر بماند، یک پیام به تلگرام
  مدیر می‌رود (یک بار برای هر خرابی) و با درست شدنش یک پیام «برطرف شد».
- قیف: کامنت ← دایرکت خودکار ← ورود به ربات تلگرام از اینستاگرام ← سفارش.
- خلاصه‌ی روزانه: هر شب ساعت ۲۲:۳۰ تهران به تلگرام مدیر. فقط عدد؛ متن پیام مشتری‌ها در آن نیست.
"""
import asyncio
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import comment_poll, config, db, leads, tg_notify

TEHRAN = ZoneInfo("Asia/Tehran")
STATE_KEY = "monitor_state"
DIGEST_KEY = "digest_enabled"       # "0" یعنی خاموش؛ پیش‌فرض روشن
DIGEST_AT = (22, 30)
FAIL_AFTER = 600                    # ثانیه خطای پیوسته پیش از هشدار
STALE_AFTER = 900                   # ثانیه بی‌خبری از خوانشی که باید هر دقیقه اجرا شود
# نام ← (برچسب، بی‌خبری مجاز به ثانیه یا None، فقط با پل Composio؟)
CHECKS = {comment_poll.STATUS_KEY: ("خوانش کامنت‌ها", STALE_AFTER, True),
          comment_poll.DM_STATUS_KEY: ("خوانش دایرکت‌ها", STALE_AFTER, True),
          "insights_stories": ("ذخیره‌ی آمار استوری", None, True),
          "backup_check": ("بکاپ شبانه", 30 * 3600, False)}      # tools/backup_check.py بعد از هر بکاپ
FAQ_DROP = 5                        # این‌قدر موضوع یک‌جا کم شود، هشدار
REMIND_AFTER = 2 * 3600             # یادآوری خرابی‌ای که هنوز برطرف نشده
AUTH_RX = re.compile(r"\b190\b|session has been invalidated|validating access token|OAuthException", re.I)
CONN_LOST = ("🔴 اتصال اینستاگرام قطع شد\n\nبرنامه الان نه کامنت‌ها و دایرکت‌ها را می‌بیند و نه جواب می‌دهد. "
             "تا وصل شود، مشتری‌ها را خودتان در اپ اینستاگرام جواب بدهید تا کسی بی‌جواب نماند.\n\n"
             "وصل کردن دوباره: dashboard.composio.dev از مرورگر کامپیوتر ← Instagram ← New ← ورود با stock_land.ir ← Allow "
             "(معمولاً بعد از عوض شدن رمز پیج)")
fa = lambda n: f"{int(n or 0):,}".translate(str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬"))  # noqa: E731


def check_health(c, bridge_active: bool, now: float | None = None) -> list[str]:
    """پیام‌هایی که باید به مدیر برود (خرابی تازه یا برطرف شدن). وضعیت در kv نگه داشته می‌شود."""
    now = now or time.time()
    state = json.loads(db.kv_get(c, STATE_KEY) or "{}")
    out = []
    # اتصال قطع (دسترسی باطل، مثلاً بعد از عوض شدن رمز): یک هشدار روشن همان لحظه و یادآوری هر ۲ ساعت تا وصل شود
    polls = (comment_poll.STATUS_KEY, comment_poll.DM_STATUS_KEY)
    conn = state.setdefault("conn", {})
    lost = bridge_active and any(
        (st := json.loads(db.kv_get(c, k) or "null")) and not st.get("ok") and AUTH_RX.search(str(st.get("error", "")))
        for k in polls)
    if lost:
        conn.setdefault("since", now)
        if now - conn.get("alert_at", 0) >= REMIND_AFTER:
            first = "alert_at" not in conn
            conn["alert_at"] = now
            hrs = int((now - conn["since"]) // 3600)
            out.append(CONN_LOST if first else f"⏰ یادآوری: اتصال اینستاگرام هنوز قطع است ({fa(hrs)} ساعت)\n\n" + CONN_LOST)
    elif conn.get("alert_at"):
        from . import safety
        braked = safety.state(c).get("on")
        out.append("✅ اتصال اینستاگرام برگشت؛ برنامه دوباره کامنت‌ها و دایرکت‌ها را می‌خواند"
                   + ("، ولی توقف اضطراری (که با قطع اتصال خودکار روشن شد) هنوز روشن است و جوابی نمی‌رود. اگر پیج سالم "
                      "است، از پنل ← بیشتر ← حساب، رمز و توقف اضطراری برش دارید." if braked else " و جواب می‌دهد.")
                   + " پیام‌های این مدت را در پنل (کامنت‌ها و پیام‌ها) ببینید.")
        conn.clear()
    else:
        conn.clear()
    # توقف اضطراری روشن مانده: یادآوری هر ۳ ساعت تا مشتری‌ها فراموش نشوند
    from . import safety
    br, bs = safety.state(c), state.setdefault("brake", {})
    if br.get("on"):
        if now - bs.get("alert_at", br.get("at", now)) >= 3 * 3600:
            bs["alert_at"] = now
            out.append("⏰ توقف اضطراری هنوز روشن است: هیچ جواب خودکاری نمی‌رود. مشتری‌ها را خودتان جواب بدهید، یا اگر "
                       "پیج سالم است توقف را بردارید (پنل ← بیشتر ← حساب، رمز و توقف اضطراری).")
    else:
        bs.clear()
    # موضوع‌های ربات یک‌جا کم شد (۲ دی ۱۴۰۵: هفته‌ها فقط ۲ موضوع از ۳۵ تا مانده بود و هیچ‌کس خبر نداشت)
    from . import brain_engine
    faq = brain_engine._load_json("faq.json", None)
    if isinstance(faq, list):
        n, ks = len(faq), state.setdefault("knowledge", {})
        if ks.get("peak", 0) - n >= FAQ_DROP:
            out.append(f"⚠️ دانش ربات کم شد: از {fa(ks['peak'])} موضوع به {fa(n)}\n\nاگر خودتان پاکشان نکرده‌اید، ربات خیلی از "
                       "سؤال‌ها را دیگر نمی‌فهمد. نسخه‌ی شب‌های قبل در /var/backups/igbot (tg-json) هست.")
            ks["peak"] = n
        ks["peak"] = max(n, ks.get("peak", 0))
    for key, (label, stale_after, bridge_only) in CHECKS.items():
        if lost and key in polls:
            state.get(key, {}).clear()      # همان هشدار «اتصال قطع شد» کافی است
            continue
        st = json.loads(db.kv_get(c, key) or "null")
        s = state.setdefault(key, {})
        if st is None and not bridge_only and stale_after:
            # هرگز ثبت نشده (مثلاً cron بکاپ نصب نیست یا ثبت نتیجه شکست خورد): بعد از همان مهلت هم هشدار
            first = s.setdefault("none_since", now)
            if now - first > stale_after and not s.get("alerted"):
                s["alerted"] = True
                out.append(f"⚠️ {label} هنوز هیچ‌وقت اجرا نشده\n\nروی سرور: crontab -l و tools/backup_check.py")
            continue
        if (bridge_only and not bridge_active) or st is None:
            s.clear()
            continue
        stale = bool(stale_after) and now - st.get("at", now) > stale_after
        bad = stale or not st.get("ok")
        if bad:
            s.setdefault("since", now)
            remind = s.get("alerted") and key != "backup_check" and now - s.get("alert_at", now) >= REMIND_AFTER
            if (not s.get("alerted") and now - s["since"] >= (0 if stale else FAIL_AFTER)) or remind:
                s["alerted"] = True
                s["alert_at"] = now
                why = "چند دقیقه است اجرا نشده" if stale else str(st.get("error", ""))[:200]
                where = "روی سرور: tools/backup_check.py" if key == "backup_check" else "پنل ← پیشخوان ← سلامت سیستم"
                out.append(f"⚠️ {label} کار نمی‌کند\n{why}\n\n{where}")
        else:
            if s.get("alerted"):
                out.append(f"✅ {label} دوباره کار می‌کند")
            s.clear()
    db.kv_set(c, STATE_KEY, json.dumps(state, ensure_ascii=False))
    return out


def health_summary(c, bridge_active: bool, now: float | None = None) -> list[dict]:
    """وضعیت هر بررسی برای پیشخوان: {"label", "ok", "at", "error"}؛ بررسی‌ای که هنوز اجرا نشده نمی‌آید."""
    now = now or time.time()
    out = []
    for key, (label, stale_after, bridge_only) in CHECKS.items():
        st = json.loads(db.kv_get(c, key) or "null")
        if st is None or (bridge_only and not bridge_active):
            continue
        stale = bool(stale_after) and now - st.get("at", now) > stale_after
        out.append({"label": label, "ok": bool(st.get("ok")) and not stale, "at": st.get("at"),
                    "error": "مدتی است اجرا نشده" if stale else str(st.get("error", ""))[:200]})
    return out


def tg_entries(since: float, until: float | None = None) -> int | None:
    """کاربران تازه‌ی ربات تلگرام که از لینک‌های اینستاگرام (start=insta…) آمده‌اند. None اگر در دسترس نیست."""
    p = Path(config.TG_DATA_DIR) / "users.db"
    if not p.exists():
        return None
    f = lambda t: datetime.fromtimestamp(t, TEHRAN).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    try:
        with sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=3) as t:
            return t.execute("SELECT COUNT(*) FROM users WHERE source LIKE 'insta%' AND joined_at>=? AND joined_at<?",
                             (f(since), f(until or time.time() + 60))).fetchone()[0]
    except sqlite3.Error:
        return None


def funnel(c, days: int = 7, now: float | None = None) -> dict:
    from . import insights
    insights.ensure(c)
    now = now or time.time()
    since = now - days * 86400
    q = lambda sql, *a: c.execute(sql, a).fetchone()[0]  # noqa: E731
    posts = []
    for r in c.execute(
            "SELECT c.media_id m, COUNT(*) n, SUM(c.answered) a,"
            " (SELECT COUNT(*) FROM replies r JOIN comments c2 ON c2.id=r.target_id"
            "   WHERE c2.media_id=c.media_id AND r.kind='private' AND r.ok=1 AND r.created_at>?) dm"
            " FROM comments c WHERE c.created_at>? AND c.media_id IS NOT NULL GROUP BY c.media_id ORDER BY n DESC LIMIT 10",
            (since, since)):
        ms = c.execute("SELECT caption, permalink, kind FROM media_stats WHERE media_id=?", (r["m"],)).fetchone()
        posts.append({"media_id": r["m"], "comments": r["n"], "answered": r["a"] or 0, "dms": r["dm"],
                      "caption": ms["caption"] if ms else "", "permalink": ms["permalink"] if ms else "",
                      "kind": ms["kind"] if ms else ""})
    return {
        "days": days,
        "comments": q("SELECT COUNT(*) FROM comments WHERE created_at>?", since),
        "auto_public": q("SELECT COUNT(*) FROM replies WHERE kind='public' AND ok=1 AND event_id NOT LIKE 'manual:%' AND created_at>?", since),
        "auto_dms": q("SELECT COUNT(*) FROM replies WHERE kind='private' AND ok=1 AND created_at>?", since),
        "dm_in": q("SELECT COUNT(*) FROM messages WHERE direction='in' AND created_at>?", since),
        "waiting": q("SELECT COUNT(*) FROM conversations WHERE answered=0 AND last_at>?", now - 86400),
        "tg_entries": tg_entries(since, now),
        "orders": q("SELECT COUNT(*) FROM orders WHERE created_at>?", since),
        "orders_ig": q("SELECT COUNT(*) FROM orders WHERE channel='ig' AND created_at>?", since),
        "send_errors": q("SELECT COUNT(*) FROM replies WHERE ok=0 AND created_at>?", since),
        "posts": posts,
    }


def tg_day(since: float) -> dict | None:
    """روز ربات تلگرام از پایگاه خودش (فقط خواندن)؛ None اگر در دسترس نیست. متن پیام مشتری‌ها خوانده نمی‌شود."""
    p = Path(config.TG_DATA_DIR) / "users.db"
    if not p.exists():
        return None
    at = datetime.fromtimestamp(since, TEHRAN).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=3) as t:
            q = lambda sql, *a: t.execute(sql, a).fetchone()[0] or 0  # noqa: E731
            waits = sorted(r[0] for r in t.execute("SELECT wait_sec FROM staff_replies WHERE ts>=? AND wait_sec IS NOT NULL", (at,)))
            return {"new": q("SELECT COUNT(*) FROM users WHERE joined_at>=?", at),
                    "people": q("SELECT COUNT(DISTINCT user_id) FROM events WHERE key='_msg' AND ts>=?", at),
                    "msgs": q("SELECT COUNT(*) FROM events WHERE key='_msg' AND ts>=?", at),
                    "miss": q("SELECT COUNT(*) FROM events WHERE key='_miss' AND ts>=?", at),
                    "hot": q("SELECT COUNT(DISTINCT user_id) FROM events WHERE key='_hot' AND ts>=?", at),
                    "staff": q("SELECT COUNT(*) FROM staff_replies WHERE ts>=?", at),
                    "wait": waits[len(waits) // 2] if waits else None,
                    "open": q("SELECT COUNT(*) FROM users WHERE COALESCE(open_msg_at,'')<>''")}
    except sqlite3.Error:
        return None


R = "\u200f"      # هر خط راست‌به‌چپ شروع شود؛ عدد و ایموجی ترتیبش را عوض نکند


def digest_text(c, now: float | None = None) -> str:
    """گزارش شب: اول کاری که مانده، بعد هر کانال؛ عدد صفر نشان داده نمی‌شود، چون فقط شلوغی است."""
    now = now or time.time()
    f = funnel(c, 1, now)
    day = datetime.fromtimestamp(now, TEHRAN)
    start = day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    st = [json.loads(r[0]) for r in c.execute("SELECT metrics FROM story_stats WHERE posted_at>=?", (start,))]
    tg = tg_day(start)
    row = lambda icon, label, n, extra="": [f"{icon} {label}: {fa(n)}{extra}"] if n else []  # noqa: E731
    left = row("🔴", "منتظر جواب در تلگرام", (tg or {}).get("open"), " (تاپیک «📥 منتظر جواب»)") + \
        row("🔴", "منتظر جواب در دایرکت", f["waiting"], " (پنل ← صندوق)") + \
        row("⚠️", "ارسال ناموفق اینستاگرام", f["send_errors"], " (پنل ← صندوق)")
    n_ig, n_all = f["orders_ig"], f["orders"]
    sale = row("🛒", "سفارش تازه", n_all, f" (اینستاگرام {fa(n_ig)}، تلگرام و بله {fa(n_all - n_ig)})" if n_all else "") + \
        row("🔥", "مشتری داغ", (tg or {}).get("hot"))
    bot = []
    if tg:
        bot = row("👥", "مشتری‌هایی که نوشتند", tg["people"], f" ({fa(tg['msgs'])} پیام)") + \
            row("🆕", "مشتری تازه", tg["new"], f" ({fa(f['tg_entries'])} نفر از لینک اینستاگرام)" if f["tg_entries"] else "") + \
            row("🤔", "پیامی که ربات نفهمید", tg["miss"]) + \
            row("🧑‍💼", "جواب همکارها", tg["staff"], f"، میانه‌ی انتظار {fa(max(1, round(tg['wait'] / 60)))} دقیقه" if tg["wait"] is not None else "")
    elif f["tg_entries"]:
        bot = row("🚪", "مشتری تازه‌ی ربات از لینک اینستاگرام", f["tg_entries"])
    ig = row("📩", "دایرکت دریافتی", f["dm_in"]) + row("💬", "کامنت تازه", f["comments"]) + \
        row("↩️", "جواب خودکار زیر کامنت", f["auto_public"]) + row("✉️", "دایرکت خودکار", f["auto_dms"])
    if st:
        views = [m.get("views") or 0 for m in st]
        ig += [f"📱 استوری: {fa(len(st))} عدد، میانگین {fa(sum(views) / len(views))} بازدید"]
    names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    out = [f"📊 گزارش {names[day.weekday()]} (همه‌ی کانال‌ها)"]
    for title, lines in (("📌 مانده برای شما", left or ["✅ هیچ پیامی بی‌جواب نمانده"]), ("💰 فروش", sale or ["امروز سفارشی ثبت نشد"]),
                         ("✈️ ربات تلگرام", bot or ["امروز کسی ننوشت"]), ("📸 اینستاگرام", ig or ["امروز خبری نبود"])):
        out += ["", title] + ["   " + x for x in lines]
    return "\n".join(R + x if x else "" for x in out)


def digest_due(c, now: float | None = None) -> bool:
    now = now or time.time()
    if db.kv_get(c, DIGEST_KEY) == "0":
        return False
    t = datetime.fromtimestamp(now, TEHRAN)
    due = t.replace(hour=DIGEST_AT[0], minute=DIGEST_AT[1], second=0, microsecond=0)
    return due <= t < due + timedelta(hours=1) and db.kv_get(c, "digest_last") != t.strftime("%Y-%m-%d")


async def monitor_loop(ig, stop: asyncio.Event, interval: float = 300, grace: float = 180) -> None:
    try:       # بعد از ری‌استارت، اول خوانش‌ها فرصت اجرا داشته باشند (هشدار بی‌خبری الکی نیاید)
        await asyncio.wait_for(stop.wait(), timeout=grace)
        return
    except asyncio.TimeoutError:
        pass
    while not stop.is_set():
        try:
            with db.connect() as c:
                for msg in check_health(c, comment_poll.active(ig)):
                    tg_notify.send(msg)
                today = datetime.now(TEHRAN).strftime("%Y-%m-%d")
                if digest_due(c):
                    if tg_notify.send(digest_text(c)):
                        db.kv_set(c, "digest_last", today)
                if leads.remind_due(c):
                    msg = leads.remind_text(c)
                    if msg is None or tg_notify.send(msg):
                        db.kv_set(c, "lead_remind_last", today)
                if db.kv_get(c, "prune_last") != today:
                    db.kv_set(c, "prune_last", today)
                    db.prune(c)
                if leads.weekly_due(c):
                    if tg_notify.send(leads.weekly_text(c)):
                        db.kv_set(c, "weekly_last", today)
                from . import review     # بازبینی شبانه‌ی مغز مرکزی (ساعت ۳)
                if review.due(c):
                    await review.run(c)
                from . import youtube    # ریلز تازه ← یوتیوب (پیش‌فرض خاموش؛ «بپرس» یعنی کارت تأیید مالک)
                await youtube.tick(c, ig)
        except Exception as e:  # noqa: BLE001
            print("monitor failed:", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
