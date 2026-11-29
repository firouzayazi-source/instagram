"""ریلز ← یوتیوب شورتس: متن‌ها، کد فضای کاری Composio، بپرس/خودکار، یک بار برای هر ریلز، خطا."""
import asyncio
import json

import pytest

from app import config, db, tg_notify, youtube


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    tg = tmp_path / "tg"
    tg.mkdir()
    (tg / "faq.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(config, "TG_DATA_DIR", str(tg))
    db.init()
    youtube._busy.clear()
    return tg


def notes(tg):
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((tg / "notify").glob("*.json"))]


class FakeIG:
    def __init__(self, items):
        self.items = items

    async def media(self, limit=12):
        return self.items

    async def _get(self, mid, **k):
        return next(m for m in self.items if m["id"] == mid)


class FakeSource:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    async def _call(self, name, args):
        self.calls.append((name, args))
        out = {"ok": True, "video_id": "abcDEF12345", "error": ""} if self.ok else {"ok": False, "error": "quota"}
        # خروجی واقعی فضای کاری: stdout داخل JSON
        return {"content": [{"type": "text", "text": json.dumps({"data": {"stdout": "IGBOT_RESULT " + json.dumps(out) + "\n"}})}]}


REEL = {"id": "1801", "media_type": "VIDEO", "media_product_type": "REELS", "media_url": "https://cdn.example/v.mp4",
        "permalink": "https://instagram.com/reel/x", "timestamp": "2026-11-29T10:00:00+0000",
        "caption": "🔥 مقایسه‌ی ۱۳ پرو و ۱۴ پرو\nکدوم بخریم؟ #آیفون #stockland"}


def test_text_building():
    assert youtube.title_of(REEL["caption"]) == "🔥 مقایسه‌ی ۱۳ پرو و ۱۴ پرو #Shorts"
    assert youtube.title_of("#فقط_هشتگ") == "استوک لند #Shorts"
    d = youtube.description_of(REEL["caption"], "🛒 stland.ir")
    assert d.startswith("🔥") and d.endswith("🛒 stland.ir")
    t = youtube.tags_of(REEL["caption"], ["iPhone"])
    assert t[:1] == ["iPhone"] and "آیفون" in t and "stockland" in t


def test_workbench_code_is_safe_python():
    code = youtube.workbench_code({"url": "https://x/y.mp4", "title": "a \"quote\" ''' and \\ back", "description": "d",
                                   "tags": ["t"], "category": "28", "privacy": "public"})
    compile(code, "wb", "exec")                         # ورودی کاربر کد را نمی‌شکند
    assert "YOUTUBE_MULTIPART_UPLOAD_VIDEO" in code and "upload_local_file" in code
    assert youtube.parse_result('x IGBOT_RESULT {"ok": true, "video_id": "abc"}\n')["video_id"] == "abc"
    assert youtube.parse_result("nothing")["ok"] is False


def test_off_by_default_and_ask_mode(env):
    with db.connect() as c:
        assert youtube.settings(c)["enabled"] is False
        assert asyncio.run(youtube.tick(c, FakeIG([REEL]), now=2e9)) == 0      # خاموش: هیچ
        s = youtube.save_settings(c, {"enabled": True})
        assert s["mode"] == "ask" and s["since"] > 0
        db.kv_set(c, "youtube", json.dumps({**s, "since": 0}))
        assert asyncio.run(youtube.tick(c, FakeIG([REEL, {"id": "9", "media_type": "IMAGE"}]), now=2e9)) == 1
        assert asyncio.run(youtube.tick(c, FakeIG([REEL]), now=2e9 + 4000)) == 0    # همان ریلز دوباره نه
        assert youtube.recent(c)[0]["status"] == "pending"
    n = notes(env)
    assert n[0]["to"] == "owner" and n[0]["buttons"][0][0]["data"] == "yt_ok_1801"


def test_upload_once_and_failure(env):
    src = FakeSource()
    with db.connect() as c:
        r = asyncio.run(youtube.upload(c, FakeIG([REEL]), "1801", source=src))
        assert r["ok"] and youtube.recent(c)[0]["video_id"] == "abcDEF12345"
        args = src.calls[0][1]
        assert src.calls[0][0] == "COMPOSIO_REMOTE_WORKBENCH" and "https://cdn.example/v.mp4" in args["code_to_execute"]
        again = asyncio.run(youtube.upload(c, FakeIG([REEL]), "1801", source=src))
        assert again.get("already") and len(src.calls) == 1                          # یک بار برای هر ریلز
        bad = asyncio.run(youtube.upload(c, FakeIG([{**REEL, "id": "1802"}]), "1802", source=FakeSource(ok=False)))
        assert not bad["ok"] and [p for p in youtube.recent(c) if p["media_id"] == "1802"][0]["status"] == "failed"
    assert any("youtube.com/shorts/abcDEF12345" in x["text"] for x in notes(env))


def test_auto_mode_uploads(env):
    src = FakeSource()
    with db.connect() as c:
        youtube.save_settings(c, {"enabled": True, "mode": "auto"})
        s = youtube.settings(c)
        db.kv_set(c, "youtube", json.dumps({**s, "since": 0}))
        assert asyncio.run(youtube.tick(c, FakeIG([REEL]), now=2e9, source=src)) == 1
        assert youtube.recent(c)[0]["status"] == "done"


def test_notify_buttons_whitelist(tmp_path):
    import subprocess, sys
    from pathlib import Path
    TG = Path(__file__).resolve().parent.parent / "tgbot"
    code = r"""
import os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
kb = bot._notify_kb([[{"text": "ok", "data": "yt_ok_1"}, {"text": "bad", "data": "stg_store_open"}]])
assert [b.callback_data for b in kb.inline_keyboard[0]] == ["yt_ok_1"]
assert bot._notify_kb([[{"text": "bad", "data": "adm_x"}]]) is None
print("OK")
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
