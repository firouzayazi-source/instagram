"""API پاسخ هوشمند و پایگاه دانش. همه‌ی مسیرها نشست می‌خواهند."""
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from . import ai, auth, config, db, knowledge, learning, secrets_env, shared_kb, site_sync

router = APIRouter(prefix="/api/ai", dependencies=[Depends(auth.require_session)])


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(422, str(e))


# ---------- تنظیمات و آمار ----------

@router.get("/settings")
def get_settings():
    with db.connect() as c:
        st = ai.settings(c)
        return {"settings": st, "providers": ai.providers_info(), "intents": ai.INTENT_FA,
                "has_key": ai.has_key(st["provider"])}


@router.put("/settings")
def put_settings(body: dict):
    with db.connect() as c:
        return {"settings": _guard(ai.save_settings, c, body)}


@router.get("/stats")
def get_stats():
    from . import facts
    with db.connect() as c:
        return {**ai.stats(c), "truth": facts.health()}


@router.get("/review")
def get_review():
    """آخرین بازبینی شبانه‌ی مغز مرکزی (app/review.py)."""
    from . import review
    with db.connect() as c:
        return {"review": review.last(c)}


@router.post("/review/run")
async def run_review():
    """بازبینی همین حالا (از پنل)؛ پیشنهادها مثل هر شب برای تأیید به تلگرام می‌روند."""
    from . import review
    with db.connect() as c:
        s = ai.settings(c)
        if not (s["enabled"] and ai._usable(s["provider"])):
            raise HTTPException(422, "هوش مصنوعی روشن نیست یا کلیدش ثبت نشده")
        rep = await review.run(c, force=True)
    if rep is None:
        with db.connect() as c2:
            why = db.kv_get(c2, "night_review_error")
        raise HTTPException(422, why or "گفتگویی برای بازبینی نبود یا سرویس هوش مصنوعی جواب نداد")
    return {"review": rep}


class TestIn(BaseModel):
    channel: str = "dm"
    text: str


@router.post("/test")
async def test(body: TestIn):
    """پاسخ ربات را بدون ارسال نشان می‌دهد. هزینه‌ی API دارد."""
    if body.channel not in ("comment", "dm") or not body.text.strip():
        raise HTTPException(422, "کانال یا متن نامعتبر")
    with db.connect() as c:
        d = await ai.decide(c, channel=body.channel, text=body.text.strip(), user_id="test", username="test", is_test=True)
        cost = c.execute("SELECT cost FROM ai_log WHERE id=?", (d.log_id,)).fetchone()
        err = c.execute("SELECT error FROM ai_log WHERE id=?", (d.log_id,)).fetchone()
    return {"action": d.action, "reply": d.reply, "public_reply": d.public_reply, "intent": d.intent,
            "confidence": d.confidence, "handoff_reason": d.handoff_reason, "skip_reason": d.skip_reason,
            "cost": cost[0] if cost else 0, "error": err[0] if err else None}


# ---------- پرسش‌های رایج ----------

class FaqIn(BaseModel):
    question: str
    keywords: str = ""
    answer: str
    enabled: bool = True


@router.get("/faq")
def faq_list():
    with db.connect() as c:
        return knowledge.list_faq(c)


@router.post("/faq")
def faq_create(body: FaqIn):
    with db.connect() as c:
        return {"id": _guard(knowledge.save_faq, c, body.model_dump())}


@router.put("/faq/{fid}")
def faq_update(fid: int, body: FaqIn):
    with db.connect() as c:
        return {"id": _guard(knowledge.save_faq, c, {**body.model_dump(), "id": fid})}


@router.delete("/faq/{fid}")
def faq_delete(fid: int):
    with db.connect() as c:
        knowledge.delete_faq(c, fid)
    return {"ok": True}


# ---------- فایل‌ها ----------

@router.get("/docs")
def docs_list():
    with db.connect() as c:
        return knowledge.list_docs(c)


@router.post("/docs")
async def docs_upload(request: Request, name: str = Query(..., min_length=1, max_length=200)):
    """بدنه‌ی درخواست خود فایل است (نه فرم)."""
    data = await request.body()
    if not data:
        raise HTTPException(422, "فایل خالی است")
    with db.connect() as c:
        return _guard(knowledge.add_doc, c, name, data)


@router.get("/docs/{did}")
def docs_preview(did: int):
    with db.connect() as c:
        return {"preview": knowledge.doc_preview(c, did)}


@router.post("/docs/{did}/enable")
def docs_enable(did: int, body: dict):
    with db.connect() as c:
        knowledge.set_doc_enabled(c, did, bool(body.get("enabled")))
    return {"ok": True}


@router.delete("/docs/{did}")
def docs_delete(did: int):
    with db.connect() as c:
        knowledge.delete_doc(c, did)
    return {"ok": True}


# ---------- محصولات ----------

class ProductIn(BaseModel):
    name: str
    storage: str = ""
    color: str = ""
    condition: str = "new"
    price: int | str | None = None
    in_stock: bool = True
    notes: str = ""
    enabled: bool = True


@router.get("/products")
def products_list():
    with db.connect() as c:
        return knowledge.list_products(c)


@router.post("/products")
def products_create(body: ProductIn):
    with db.connect() as c:
        return {"id": _guard(knowledge.save_product, c, body.model_dump())}


@router.put("/products/{pid}")
def products_update(pid: int, body: ProductIn):
    with db.connect() as c:
        return {"id": _guard(knowledge.save_product, c, {**body.model_dump(), "id": pid})}


@router.delete("/products/{pid}")
def products_delete(pid: int):
    with db.connect() as c:
        knowledge.delete_product(c, pid)
    return {"ok": True}


class ImportIn(BaseModel):
    text: str
    replace: bool = False


@router.post("/products/import")
def products_import(body: ImportIn):
    with db.connect() as c:
        return {"imported": _guard(knowledge.import_products, c, body.text, body.replace)}


# ---------- همگام‌سازی با سایت ----------

def _sync_view(st: dict) -> dict:
    return {**st, "has_wc_key": bool(config.WC_CONSUMER_KEY and config.WC_CONSUMER_SECRET)}


@router.get("/site-sync")
def site_sync_get():
    with db.connect() as c:
        return _sync_view(site_sync.get_settings(c))


@router.put("/site-sync")
def site_sync_put(body: dict):
    with db.connect() as c:
        return _sync_view(_guard(site_sync.save_settings, c, body))


@router.post("/site-sync/run")
async def site_sync_run():
    """همگام‌سازی همین الان. خطای خواندن سایت در last_error برمی‌گردد، نه به صورت خطای HTTP."""
    with db.connect() as c:
        try:
            st = await site_sync.sync(c)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return _sync_view(st)


# ---------- لاگ و بازخورد ----------

_LOG_FILTERS = {
    "all": "1", "reply": "action='reply'", "handoff": "action='handoff'",
    "ignore": "action IN ('ignore','skip')", "error": "action='error' OR status='failed'", "bad": "feedback='bad'",
    "test": "is_test=1",
}


@router.get("/log")
def log_list(filter: str = "all", limit: int = Query(50, le=200), before: float | None = None):
    where = f"({_LOG_FILTERS.get(filter, '1')})"
    if filter != "test":
        where += " AND is_test=0"
    args: list = []
    if before:
        where += " AND created_at<?"
        args.append(before)
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            f"SELECT * FROM ai_log WHERE {where} ORDER BY created_at DESC LIMIT ?", [*args, limit])]


class FeedbackIn(BaseModel):
    feedback: str                      # good | bad | ""
    correct_answer: str = ""           # اگر پر شود، به پرسش‌های رایج اضافه می‌شود
    keywords: str = ""


@router.post("/log/{lid}/feedback")
def log_feedback(lid: int, body: FeedbackIn):
    if body.feedback not in ("good", "bad", ""):
        raise HTTPException(422, "بازخورد نامعتبر")
    with db.connect() as c:
        row = c.execute("SELECT input FROM ai_log WHERE id=?", (lid,)).fetchone()
        if not row:
            raise HTTPException(404)
        c.execute("UPDATE ai_log SET feedback=? WHERE id=?", (body.feedback or None, lid))
        faq_id, shared = None, False
        if body.correct_answer.strip():
            if shared_kb.ready():
                # دانش مشترک: از این به بعد هم اینستاگرام و هم تلگرام همین را جواب می‌دهند
                _guard(shared_kb.save_intent, {"keys": body.keywords, "examples": [row["input"][:300]],
                                               "answer": body.correct_answer.strip()})
                shared = True
            else:
                faq_id = knowledge.save_faq(c, {"question": row["input"][:300], "keywords": body.keywords,
                                                "answer": body.correct_answer})
    return {"ok": True, "faq_id": faq_id, "shared": shared}


# ---------- دانش مشترک اینستاگرام و تلگرام ----------

@router.get("/kb")
def kb_get():
    with db.connect() as c:
        old = len(knowledge.list_faq(c))
    return {"ready": shared_kb.ready(), "intents": shared_kb.intents() if shared_kb.ready() else [],
            "sections": shared_kb.sections(), "actions": shared_kb.ACTIONS, "pending": shared_kb.pending(),
            "old_faq": old}


@router.post("/kb/intents")
def kb_intent_save(body: dict):
    _guard(shared_kb.save_intent, body)
    return {"queued": True}


@router.delete("/kb/intents/{iid}")
def kb_intent_delete(iid: str):
    _guard(shared_kb.delete_intent, iid)
    return {"queued": True}


@router.put("/kb/sections/{key}")
def kb_section_save(key: str, body: dict):
    _guard(shared_kb.save_section, key, body.get("text", ""))
    return {"queued": True}


@router.post("/kb/migrate-faq")
def kb_migrate_faq():
    """پرسش‌های رایج قدیمی (فقط اینستاگرام) به دانش مشترک می‌روند و از جدول قدیمی پاک می‌شوند."""
    with db.connect() as c:
        moved = 0
        for f in knowledge.list_faq(c):
            _guard(shared_kb.save_intent, {"keys": f["keywords"], "examples": [f["question"]], "answer": f["answer"],
                                           "enabled": bool(f["enabled"])})
            knowledge.delete_faq(c, f["id"])
            moved += 1
    return {"moved": moved}


# ---------- ارجاع به انسان ----------

@router.get("/handoffs")
def handoffs_list(status: str = "open"):
    where = "status=?" if status in ("open", "done") else "1"
    args = (status,) if status in ("open", "done") else ()
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            f"SELECT h.*, l.reply AS bot_reply FROM handoffs h LEFT JOIN ai_log l ON l.id=h.ai_log_id "
            f"WHERE {where.replace('status', 'h.status')} ORDER BY h.created_at DESC LIMIT 200", args)]


@router.post("/handoffs/{hid}/resolve")
def handoff_resolve(hid: int, body: dict | None = None):
    done = (body or {}).get("done", True)
    with db.connect() as c:
        c.execute("UPDATE handoffs SET status=?, resolved_at=? WHERE id=?",
                  ("done" if done else "open", time.time() if done else None, hid))
    return {"ok": True}


# ---------- کاربران مسدود ----------

class BlockIn(BaseModel):
    user_id: str
    username: str | None = None
    reason: str = ""


@router.get("/blocked")
def blocked_list():
    with db.connect() as c:
        return knowledge.list_blocked(c)


@router.post("/blocked")
def blocked_add(body: BlockIn):
    if not body.user_id.strip():
        raise HTTPException(422, "شناسه‌ی کاربر لازم است")
    with db.connect() as c:
        knowledge.block(c, body.user_id.strip(), body.username, body.reason)
    return {"ok": True}


@router.delete("/blocked/{user_id}")
def blocked_remove(user_id: str):
    with db.connect() as c:
        knowledge.unblock(c, user_id)
    return {"ok": True}


# ---------- کلید سرویس‌های هوش مصنوعی (در ‎.env‎ سرور؛ هرگز برگردانده نمی‌شود) ----------

@router.get("/keys")
def keys_get():
    return {"items": secrets_env.status()}


@router.put("/keys/{name}")
def keys_put(name: str, body: dict):
    try:
        items = secrets_env.set_value(name, str(body.get("value") or ""))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"items": items, "providers": ai.providers_info()}


# ---------- رضایت مشتری و آموخته‌ها ----------

@router.get("/learned")
def learned_get():
    with db.connect() as c:
        st = ai.settings(c)
        votes = [dict(r) for r in c.execute(
            "SELECT id, channel, input, reply, customer_vote, voted_at FROM ai_log WHERE customer_vote<>'' "
            "ORDER BY voted_at DESC LIMIT 50")]
        return {"items": learning.items(c), "stats": learning.stats(c), "votes": votes,
                "ask_feedback": st["ask_feedback"], "auto_learn": st["auto_learn"], "ready": shared_kb.ready()}


@router.delete("/learned/{lid}")
def learned_undo(lid: int):
    with db.connect() as c:
        try:
            ok = learning.undo(c, lid)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if not ok:
        raise HTTPException(404, "پیدا نشد یا قبلاً برگردانده شده")
    return {"ok": True}


@router.post("/learned/from-log/{log_id}")
def learned_from_log(log_id: int):
    """یاد دادن دستی یک جواب خوب از لاگ (همان قواعد: قیمت و موجودی لحظه‌ای یاد گرفته نمی‌شود)."""
    with db.connect() as c:
        r = c.execute("SELECT * FROM ai_log WHERE id=?", (log_id,)).fetchone()
        if not r:
            raise HTTPException(404)
        if not learning.learnable(r):
            raise HTTPException(422, "این جواب یاد گرفته نمی‌شود (قیمت یا موجودی لحظه‌ای دارد، جواب موتور فهم است، یا ارجاع است)")
        if not learning.learn(c, log_id):
            raise HTTPException(422, "قبلاً یاد گرفته شده یا دانش مشترک در دسترس نیست")
    return {"ok": True}


# ---------- یوتیوب (۸ آذر ۱۴۰۵): ریلز ← شورتس ----------

class YoutubeSettingsIn(BaseModel):
    enabled: bool | None = None
    mode: str | None = None
    privacy: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    footer: str | None = None


@router.get("/youtube")
async def youtube_state(check: bool = False):
    from . import youtube
    with db.connect() as c:
        out = {"settings": youtube.settings(c), "posts": youtube.recent(c)}
    if check:
        out["channel"] = await youtube.channel()
    return out


@router.put("/youtube")
def youtube_save(body: YoutubeSettingsIn):
    from . import youtube
    with db.connect() as c:
        return youtube.save_settings(c, {k: v for k, v in body.model_dump().items() if v is not None})


@router.get("/youtube/videos")
async def youtube_videos(request: Request):
    """ریلزهای اخیر اینستاگرام با وضعیت یوتیوب هر کدام (برای فرستادن دستی، حتی قدیمی‌ها)."""
    from . import youtube
    items = await request.app.state.ig.media(limit=24)
    with db.connect() as c:
        youtube.ensure(c)
        st = {r["media_id"]: r for r in youtube.recent(c, 200)}
    return [{"id": m["id"], "title": youtube.title_of(m.get("caption") or ""), "permalink": m.get("permalink"),
             "thumb": m.get("thumbnail_url") or "", "timestamp": m.get("timestamp"),
             "status": (st.get(m["id"]) or {}).get("status", ""), "video_id": (st.get(m["id"]) or {}).get("video_id")}
            for m in items if youtube.is_video(m)]


@router.post("/youtube/{media_id}/upload")
def youtube_upload(media_id: str, request: Request):
    from . import youtube
    import re as _re
    mid = _re.sub(r"[^0-9A-Za-z_]", "", media_id)[:40]
    youtube.spawn(request.app.state.ig, mid)
    return {"ok": True, "status": "uploading"}


@router.post("/youtube/{media_id}/skip")
def youtube_skip(media_id: str):
    from . import youtube
    with db.connect() as c:
        youtube.skip(c, media_id)
    return {"ok": True}


# ---------- آموزش یک‌باره‌ی مغز آفلاین (۱۲ آذر ۱۴۰۵) ----------
_teach_running = {"on": False}


@router.post("/teach/run")
async def teach_run(only: str = Query("all", pattern="^(all|backlog|paraphrase)$")):
    """در پس‌زمینه؛ پیشنهادها صفحه‌به‌صفحه برای تأیید به ربات تلگرام می‌روند و خلاصه با هزینه در تلگرام می‌آید."""
    import asyncio as _aio
    from . import teach, tg_notify
    if _teach_running["on"]:
        raise HTTPException(409, "آموزش همین الان در حال اجراست")

    async def job():
        _teach_running["on"] = True
        try:
            rep = await teach.run(only)
            tg_notify.send(f"🎓 آموزش یک‌باره تمام شد: {rep['backlog']} پیشنهاد از صف نفهمیده‌ها، "
                           f"{rep['paraphrase']} جمله‌ی تازه‌ی سنجیده؛ {rep['pages']} صفحه برای تأیید در چت ربات. "
                           f"هزینه: ${rep['cost']}", to="owner")
        except Exception as e:  # noqa: BLE001
            tg_notify.send(f"⚠️ آموزش یک‌باره انجام نشد: {str(e)[:200]}", to="owner")
        finally:
            _teach_running["on"] = False
    _aio.get_running_loop().create_task(job())
    return {"ok": True, "started": True}
