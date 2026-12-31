"""خوانش دایرکت با Composio: فقط پیام‌های تازه، echo برای پیام خود پیج، پیش‌فرض فقط صندوق."""
import asyncio
import time
import json
from datetime import datetime, timezone

import pytest

from app import comment_poll, config, db, worker

T0 = 1_800_000_000.0


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")


class DmIG:
    def __init__(self):
        self.user_id = "me"
        self.convs = [{"id": "cv1", "updated_time": iso(T0 - 100)}]
        self.msgs = {"cv1": [{"id": "old", "created_time": iso(T0 - 100), "from": {"id": "u1", "username": "ali"}, "message": "قدیمی"}]}
        self.gets = []

    def via_composio(self):
        return True

    async def _get(self, path, **params):
        self.gets.append(path)
        if path == "me":
            return {"username": "stock_land.ir"}
        if path == "me/conversations":
            return {"data": self.convs}
        return {"data": self.msgs[path.split("/")[0]]}


def events(c):
    return {r["id"]: json.loads(r["payload"]) for r in c.execute("SELECT * FROM events")}


def test_only_new_messages_and_echo():
    ig = DmIG()
    db.init()
    with db.connect() as c:
        assert asyncio.run(comment_poll.poll_dms_once(ig, c, now=T0)) == {"queued": 0, "checked": 0}
        assert "cv1/messages" not in ig.gets                      # بار اول: فقط نقطه‌ی شروع
        ig.convs[0]["updated_time"] = iso(T0 + 50)
        ig.msgs["cv1"] = [
            {"id": "m3", "created_time": iso(T0 + 50), "from": {"id": "page", "username": "stock_land.ir"},
             "to": {"data": [{"id": "u1", "username": "ali"}]}, "message": "جواب همکار"},
            {"id": "m2", "created_time": iso(T0 + 40), "from": {"id": "u1", "username": "ali"}, "message": "قیمت ۱۳؟",
             "story": {"reply_to": {"id": "st9", "link": "x"}}},
            {"id": "old", "created_time": iso(T0 - 100), "from": {"id": "u1", "username": "ali"}, "message": "قدیمی"}]
        assert asyncio.run(comment_poll.poll_dms_once(ig, c, now=T0 + 60)) == {"queued": 2, "checked": 1}
        ev = events(c)
        assert set(ev) == {"m:m2", "m:m3"}
        assert ev["m:m2"]["sender"] == {"id": "u1", "username": "ali"} and ev["m:m2"]["message"]["reply_to"]["story"]["id"] == "st9"
        assert ev["m:m3"]["message"]["is_echo"] and ev["m:m3"]["recipient"]["id"] == "u1"
        n = len(ig.gets)
        assert asyncio.run(comment_poll.poll_dms_once(ig, c, now=T0 + 120))["checked"] == 0   # تازه نشده: خوانده نمی‌شود
        assert ig.gets[n:] == ["me/conversations"]


@pytest.fixture
def wenv(monkeypatch):
    from tests.test_instagram_features import IG
    monkeypatch.setattr(config, "SEND_DELAY_MIN", 0)
    monkeypatch.setattr(config, "SEND_DELAY_MAX", 0)
    db.init()
    return IG()


@pytest.mark.asyncio
async def test_polled_dm_owner_rule_answers_with_auto_reply_off(wenv):
    """دستور خود صاحب پیج («لیست») با جواب خودکار خاموش هم می‌رود؛ پیام بی‌دستور و گفتگوی دست همکار نه."""
    def ev(mid, user, text):
        return {"sender": {"id": user, "username": user}, "timestamp": int(T0 * 1000),
                "message": {"mid": mid, "text": text}, "_via": "poll"}
    with db.connect() as c:
        db.upsert_rule(c, {"name": "لیست", "channels": ["dm"], "triggers": [{"match": "contains", "value": "لیست"}],
                           "actions": {"dm_replies": ["لینک ربات"]}})

        async def run(mid, user, text):
            db.add_event(c, "m:" + mid, "message", ev(mid, user, text))
            row = [r for r in db.pending_events(c) if r["id"] == "m:" + mid][0]
            return await worker.handle_event(wenv, row, c)
        assert await run("a1", "u1", "سلام خوبی") == "skipped" and wenv.calls == []
        assert await run("a2", "u1", "لیست") == "done"
        db.set_human(c, "u2", 60)
        assert await run("a3", "u2", "لیست") == "skipped"
    assert [x[:2] for x in wenv.calls if x[0] == "dm"] == [("dm", "u1")]


@pytest.mark.asyncio
async def test_polled_echo_pauses_bot(wenv):
    with db.connect() as c:
        db.add_event(c, "m:e1", "message", {"sender": {"id": "page"}, "recipient": {"id": "u1"}, "timestamp": int(T0 * 1000),
                                            "message": {"mid": "e1", "text": "سلام", "is_echo": True}, "_via": "poll"})
        assert await worker.handle_event(wenv, db.pending_events(c)[0], c) == "admin"
        assert db.human_until(c, "u1") > 0


@pytest.mark.asyncio
async def test_polled_echo_of_bot_message_is_not_a_human(wenv):
    with db.connect() as c:
        db.add_message(c, "sent-1", "u1", "out", "لینک ربات", sender="bot")
        db.add_event(c, "m:e2", "message", {"sender": {"id": "page"}, "recipient": {"id": "u1"}, "timestamp": 1,
                                            "message": {"mid": "other-id", "text": "لینک ربات", "is_echo": True}, "_via": "poll"})
        assert await worker.handle_event(wenv, db.pending_events(c)[0], c) == "skipped"
        assert db.human_until(c, "u1") == 0


def test_speed_dm_interval_and_send_delay(monkeypatch):
    """سرعت: گفتگوی زنده ← خوانش دایرکت هر ۱۵ ثانیه، وگرنه هر دقیقه؛ مکث پیش از اولین جواب دایرکت به اندازه‌ی
    انتظاری که مشتری کشیده کم می‌شود، ولی کامنت و تکه‌های بعدی مکث کامل دارند."""
    import time as _t
    db.init()
    with db.connect() as c:
        assert comment_poll.dm_interval(c) == 60
        db.add_message(c, "x1", "u1", "in", "سلام", created_at=_t.time() - 30)
        assert comment_poll.dm_interval(c) == comment_poll.DM_FAST
        db.add_message(c, "x0", "u2", "in", "قدیمی", created_at=_t.time() - 3600)
        assert comment_poll.dm_interval(c) == comment_poll.DM_FAST
    monkeypatch.setattr(config, "SEND_DELAY_MIN", 5)
    monkeypatch.setattr(config, "SEND_DELAY_MAX", 5)
    now_ms = int(_t.time() * 1000)
    assert worker.send_delay("dm", {"timestamp": now_ms - 40_000}, True) == 0          # ۴۰ ثانیه منتظر مانده
    assert 2.5 <= worker.send_delay("dm", {"timestamp": now_ms - 2_000}, True) <= 3.1   # فقط باقی‌مانده‌ی مکث
    assert worker.send_delay("dm", {"timestamp": now_ms - 40_000}, False) == 5          # تکه‌ی بعدی: مکث کامل
    assert worker.send_delay("public", {"timestamp": now_ms - 40_000}, True) == 5       # کامنت: مکث کامل
