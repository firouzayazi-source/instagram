"""ریلزهای اینستاگرام ← یوتیوب شورتس (۸ آذر ۱۴۰۵).

اتصال: حساب یوتیوب صاحب پیج در داشبورد Composio (همان حسابی که کلید ‎ck_…‎ سرور مال آن است) وصل می‌شود؛ توکن
یوتیوب نه اینجا هست و نه در ‎.env‎. بارگذاری در فضای کاری Composio انجام می‌شود: ویدیوی ریلز از آدرس رسانه‌ی
اینستاگرام دانلود، در فضای خود Composio گذاشته و با ابزار رسمی YOUTUBE_MULTIPART_UPLOAD_VIDEO فرستاده می‌شود.

رفتار:
- پیش‌فرض خاموش. روشن که شد، فقط ریلزهای منتشرشده بعد از همان لحظه دیده می‌شوند (کارهای قدیمی سیل نمی‌شوند؛
  هر ریلز قدیمی را می‌شود از پنل دستی فرستاد).
- حالت «بپرس» (پیش‌فرض): برای هر ریلز تازه کارتی با دکمه‌ی تأیید برای مالک در تلگرام می‌آید؛ هیچ چیز بی تأیید
  منتشر نمی‌شود. حالت «خودکار» فقط اگر صاحب پیج خودش انتخاب کند.
- هر ریلز فقط یک بار (جدول yt_posts)؛ خطا ثبت و در پنل دیده می‌شود و می‌شود دوباره زد.
- عنوان از خط اول کپشن (بی هشتگ، حداکثر ۹۰ نویسه) + «#Shorts»، توضیح = کپشن کامل + پانویس صاحب پیج.
"""
import asyncio
import json
import re
import time

from . import config, db, tg_notify

KV = "youtube"
CHECK_EVERY = 30 * 60
DEFAULTS = {"enabled": False, "mode": "ask", "privacy": "public", "category": "28",
            "tags": ["آیفون", "iPhone", "استوک لند", "Shorts"],
            "footer": "🛒 فروشگاه استوک لند: https://stland.ir", "since": 0}
PRIVACY = ("public", "unlisted", "private")
SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_posts (
  media_id TEXT PRIMARY KEY,
  status TEXT NOT NULL,            -- pending | uploading | done | skipped | failed
  title TEXT, permalink TEXT, caption TEXT,
  video_id TEXT, error TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
"""
_busy: set = set()


def ensure(c) -> None:
    c.executescript(SCHEMA)


def settings(c) -> dict:
    try:
        s = json.loads(db.kv_get(c, KV) or "{}")
    except ValueError:
        s = {}
    return {**DEFAULTS, **{k: v for k, v in s.items() if k in DEFAULTS}}


def save_settings(c, new: dict) -> dict:
    s = settings(c)
    was = s["enabled"]
    for k in ("enabled", "mode", "privacy", "category", "tags", "footer"):
        if k in new:
            s[k] = new[k]
    s["enabled"] = bool(s["enabled"])
    if s["mode"] not in ("ask", "auto"):
        s["mode"] = "ask"
    if s["privacy"] not in PRIVACY:
        s["privacy"] = "public"
    s["category"] = str(s["category"] or "28")[:4]
    s["tags"] = [str(t).strip()[:30] for t in (s["tags"] or []) if str(t).strip()][:15]
    s["footer"] = str(s["footer"] or "")[:500]
    if s["enabled"] and not was:
        s["since"] = time.time()          # فقط ریلزهای بعد از روشن کردن
    db.kv_set(c, KV, json.dumps(s, ensure_ascii=False))
    return s


# ---------- متن ----------

_TAG = re.compile(r"#\S+")


def title_of(caption: str) -> str:
    line = next((ln.strip() for ln in (caption or "").splitlines() if _TAG.sub("", ln).strip()), "")
    t = re.sub(r"\s+", " ", _TAG.sub("", line)).strip(" -–|")
    t = re.sub(r"[<>]", "", t)[:90].strip() or "استوک لند"
    return f"{t} #Shorts"[:100]


def description_of(caption: str, footer: str) -> str:
    body = re.sub(r"[<>]", "", (caption or "").strip())
    out = "\n\n".join(x for x in (body, footer.strip()) if x)
    return out.encode("utf-8")[:4900].decode("utf-8", "ignore")


def tags_of(caption: str, base: list) -> list[str]:
    tags = list(base)
    for h in _TAG.findall(caption or ""):
        h = h.lstrip("#").strip()[:30]
        if h and h not in tags:
            tags.append(h)
    out, total = [], 0
    for t in tags:                      # سقف یوتیوب: حدود ۵۰۰ نویسه برای همه‌ی برچسب‌ها
        if total + len(t) + 1 > 450:
            break
        out.append(t); total += len(t) + 1
    return out


def is_video(m: dict) -> bool:
    return m.get("media_type") == "VIDEO" or m.get("media_product_type") == "REELS"


# ---------- فضای کاری Composio ----------

WORKBENCH_CODE = r'''
import json, requests
A = json.loads(__ARGS__)
def find_id(o):
    if isinstance(o, dict):
        if o.get("kind") == "youtube#video" and isinstance(o.get("id"), str):
            return o["id"]
        for k in ("id", "videoId", "video_id"):
            v = o.get(k)
            if isinstance(v, str) and len(v) == 11:
                return v
        for v in o.values():
            r = find_id(v)
            if r: return r
    if isinstance(o, list):
        for v in o:
            r = find_id(v)
            if r: return r
    return None
def find_key(o):
    if isinstance(o, dict):
        for k in ("s3key", "key"):
            if isinstance(o.get(k), str) and o[k]: return o[k]
        for v in o.values():
            r = find_key(v)
            if r: return r
    return None
out = {"ok": False}
try:
    p = "/home/user/igbot_reel.mp4"
    r = requests.get(A["url"], timeout=150, stream=True); r.raise_for_status()
    with open(p, "wb") as f:
        for ch in r.iter_content(1 << 20): f.write(ch)
    up, err = upload_local_file(p)
    key = None if err else find_key(up)
    if not key:
        out["error"] = "upload: " + str(err or up)[:300]
    else:
        res, err = run_composio_tool("YOUTUBE_MULTIPART_UPLOAD_VIDEO", {
            "title": A["title"], "description": A["description"], "tags": A["tags"],
            "categoryId": A["category"], "privacyStatus": A["privacy"],
            "videoFile": {"name": "reel.mp4", "mimetype": "video/mp4", "s3key": key}})
        vid = None if err else find_id(res)
        out = {"ok": bool(vid), "video_id": vid, "error": str(err)[:300] if err else ("" if vid else str(res)[:300])}
except Exception as e:
    out["error"] = type(e).__name__ + ": " + str(e)[:300]
print("IGBOT_RESULT " + json.dumps(out))
'''


def workbench_code(args: dict) -> str:
    return WORKBENCH_CODE.replace("__ARGS__", repr(json.dumps(args, ensure_ascii=False)))


_MARK = re.compile(r"IGBOT_RESULT (\{[^\n]*\})")


def parse_result(text) -> dict:
    """خط «IGBOT_RESULT {...}» خروجی فضای کاری، هر قدر هم داخل JSONهای تودرتو و رشته‌ی escape‌شده باشد."""
    def walk(o, depth=0):
        if depth > 6:
            return None
        if isinstance(o, str):
            m = _MARK.search(o)
            if m:
                try:
                    return json.loads(m.group(1))
                except ValueError:
                    pass
            if o.strip()[:1] in "{[":
                try:
                    return walk(json.loads(o), depth + 1)
                except ValueError:
                    return None
            return None
        if isinstance(o, dict):
            o = list(o.values())
        if isinstance(o, list):
            for v in o:
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        return None
    r = walk(text)
    if isinstance(r, dict):
        return r
    return {"ok": False, "error": "پاسخ فضای کاری Composio نامفهوم بود: " + str(text)[:200]}


def _source():
    from .insights import ComposioConnectSource
    return ComposioConnectSource()


async def run_upload(args: dict, source=None) -> dict:
    src = source or _source()
    res = await src._call("COMPOSIO_REMOTE_WORKBENCH", {
        "code_to_execute": workbench_code(args), "thought": "upload an Instagram reel to YouTube Shorts",
        "current_step": "UPLOADING_YOUTUBE_SHORT"})
    return parse_result(res)


async def channel(source=None) -> dict:
    """کانال یوتیوب وصل‌شده در Composio: {ok, title} یا {ok: False, error}."""
    if not (getattr(config, "COMPOSIO_API_KEY", "") or "").startswith("ck_"):
        return {"ok": False, "error": "کلید Composio (ck_) روی سرور نیست"}
    src = source or _source()
    try:
        d = await src._run("YOUTUBE_LIST_CHANNELS", {"part": "snippet,statistics", "mine": True})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
    items = (d or {}).get("items") or []
    if not items:
        return {"ok": False, "error": "کانال یوتیوبی در Composio وصل نیست"}
    sn, st = items[0].get("snippet") or {}, items[0].get("statistics") or {}
    return {"ok": True, "title": sn.get("title", ""), "subscribers": st.get("subscriberCount"),
            "videos": st.get("videoCount")}


# ---------- روال ----------

def _row(c, media_id: str):
    return c.execute("SELECT * FROM yt_posts WHERE media_id=?", (media_id,)).fetchone()


def _set(c, media_id: str, **kw) -> None:
    kw["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in kw)
    c.execute(f"UPDATE yt_posts SET {cols} WHERE media_id=?", (*kw.values(), media_id))


def add_pending(c, m: dict) -> bool:
    if _row(c, m["id"]):
        return False
    now = time.time()
    cap = m.get("caption") or ""
    c.execute("INSERT INTO yt_posts(media_id,status,title,permalink,caption,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
              (m["id"], "pending", title_of(cap), m.get("permalink", ""), cap[:2200], now, now))
    return True


def ask_owner(c, media_id: str) -> None:
    r = _row(c, media_id)
    s = settings(c)
    priv = {"public": "عمومی", "unlisted": "فقط با لینک", "private": "خصوصی"}[s["privacy"]]
    tg_notify.send(f"📺 ریلز تازه در اینستاگرام:\n«{r['title']}»\n{r['permalink'] or ''}\n\n"
                   f"در یوتیوب شورتس هم بارگذاری شود؟ (حالت: {priv})",
                   buttons=[[{"text": "✅ بارگذاری در یوتیوب", "data": f"yt_ok_{media_id}"},
                             {"text": "✖️ نه", "data": f"yt_no_{media_id}"}]], to="owner")


async def upload(c, ig, media_id: str, privacy: str | None = None, source=None) -> dict:
    """یک ریلز را بارگذاری می‌کند (تأییدشده). خروجی: {ok, video_id | error}."""
    ensure(c)
    if media_id in _busy:
        return {"ok": False, "error": "همین الان در حال بارگذاری است"}
    s = settings(c)
    r = _row(c, media_id)
    if r and r["status"] == "done":
        return {"ok": True, "video_id": r["video_id"], "already": True}
    _busy.add(media_id)
    try:
        m = await ig._get(media_id, fields="id,caption,media_type,media_product_type,media_url,permalink,timestamp")
        if not is_video(m) or not m.get("media_url"):
            return {"ok": False, "error": "این پست ویدیو نیست یا آدرس ویدیو در دسترس نیست"}
        if not r:
            add_pending(c, m)
        _set(c, media_id, status="uploading", error="")
        cap = m.get("caption") or ""
        args = {"url": m["media_url"], "title": title_of(cap), "description": description_of(cap, s["footer"]),
                "tags": tags_of(cap, s["tags"]), "category": s["category"],
                "privacy": privacy if privacy in PRIVACY else s["privacy"]}
        res = await run_upload(args, source)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "error": str(e)[:300]}
    finally:
        _busy.discard(media_id)
    if res.get("ok"):
        _set(c, media_id, status="done", video_id=res["video_id"], error="")
        tg_notify.send(f"✅ ریلز در یوتیوب بارگذاری شد: https://youtube.com/shorts/{res['video_id']}")
    else:
        if _row(c, media_id):
            _set(c, media_id, status="failed", error=str(res.get("error") or "")[:300])
        tg_notify.send(f"⚠️ بارگذاری یوتیوب نشد: {str(res.get('error') or '')[:200]}\nاز پنل ← محتوا ← یوتیوب دوباره بزنید.")
    return res


def skip(c, media_id: str) -> None:
    ensure(c)
    if _row(c, media_id):
        _set(c, media_id, status="skipped")


async def tick(c, ig, now: float | None = None, source=None) -> int:
    """ریلزهای تازه (بعد از روشن شدن) را پیدا می‌کند: «بپرس» ← کارت مالک؛ «خودکار» ← بارگذاری. خروجی: تعداد تازه‌ها."""
    s = settings(c)
    now = now or time.time()
    if not s["enabled"]:
        return 0
    if now - float(db.kv_get(c, "youtube_last_check") or 0) < CHECK_EVERY:
        return 0
    db.kv_set(c, "youtube_last_check", str(now))
    ensure(c)
    try:
        items = await ig.media(limit=12)
    except Exception as e:  # noqa: BLE001
        print("youtube tick:", e)
        return 0
    fresh = []
    for m in items:
        if not is_video(m):
            continue
        ts = _ts(m.get("timestamp"))
        if ts and ts < s["since"]:
            continue
        if add_pending(c, m):
            fresh.append(m["id"])
    for mid in reversed(fresh):           # قدیمی‌تر اول
        if s["mode"] == "auto":
            await upload(c, ig, mid, source=source)
        else:
            ask_owner(c, mid)
    return len(fresh)


def _ts(v) -> float:
    if not v:
        return 0.0
    from datetime import datetime
    try:
        return datetime.strptime(str(v).replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0.0


def recent(c, limit: int = 30) -> list[dict]:
    ensure(c)
    return [dict(r) for r in c.execute(
        "SELECT media_id,status,title,permalink,video_id,error,updated_at FROM yt_posts ORDER BY created_at DESC LIMIT ?",
        (limit,))]


async def upload_bg(ig, media_id: str, privacy: str | None = None) -> dict:
    with db.connect() as c:
        return await upload(c, ig, media_id, privacy)


def spawn(ig, media_id: str, privacy: str | None = None) -> None:
    """بارگذاری در پس‌زمینه (یکی دو دقیقه طول می‌کشد) تا درخواست پنل یا ربات منتظر نماند."""
    asyncio.get_running_loop().create_task(upload_bg(ig, media_id, privacy))
