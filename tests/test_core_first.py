"""هسته‌ی مرکزی اول (۱ دی ۱۴۰۵): دایرکت، تلگرام و بله همه از فروشنده‌ی هوشمند جواب می‌گیرند؛ موتور آفلاین برای ساده‌ها و پشتیبان."""
import json
import os
import subprocess
import sys

import pytest

from app import agent, ai, brain_engine, config, db, facts, orders, tg_notify, worker
from tests.test_brain_engine import env, tg_data  # noqa: F401
from tests.test_core_brain import FakeClaude, _use
from tests.test_internal import HARNESS, TG

HARD = "۱۳ پرو برای عکاسی خوبه یا بهتره برم سراغ یه چیز دیگه؟"
ANSWER = _use("reply_to_customer", {"text": "برای عکاسی انتخاب خوبیه 🙂 چه بودجه‌ای مد نظرتونه؟", "intent": "other", "confidence": 0.9})


def _on(c, **k):
    ai.save_settings(c, {"enabled": True, "dm_enabled": True, "brain_enabled": True, "provider": "anthropic", "model": "claude-opus-5-5", **k})


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(ai.config, "ANTHROPIC_API_KEY", "x")


@pytest.mark.asyncio
async def test_dm_simple_offline_and_rest_goes_to_core(env, key):  # noqa: F811
    fake = FakeClaude([ANSWER])
    ai.set_client(fake, "anthropic")
    with db.connect() as c:
        _on(c)
        d = await ai.decide(c, channel="dm", text="آدرستون کجاست", user_id="u1")
        assert "خیابان نمونه" in d.reply and not fake.calls             # ساده: فوری و بی‌هزینه
        d = await ai.decide(c, channel="dm", text="کلاهبردارید پولمو پس بدید", user_id="u1")
        assert d.action == "handoff" and d.intent == "complaint" and not fake.calls
        d = await ai.decide(c, channel="dm", text=HARD, user_id="u1")
        assert d.reply.startswith("برای عکاسی") and len(fake.calls) == 1


@pytest.mark.asyncio
async def test_core_sees_offline_draft_and_falls_back_to_it(env, key):  # noqa: F811
    text = "سلام گارانتی گوشی های کارکرده شما چطوریه اگر خراب شد"
    offline = brain_engine.decide(text)
    assert offline and not brain_engine.instant(text)
    fake = FakeClaude([ANSWER])
    ai.set_client(fake, "anthropic")
    with db.connect() as c:
        _on(c)
        await ai.decide(c, channel="dm", text=text, user_id="u2")
        assert "پیش‌نویس موتور آفلاین" in fake.calls[0]["messages"][0]["content"]

        class Down:
            async def tool_turn(self, *a, **k):
                raise RuntimeError("overloaded 529")
        ai.set_client(Down(), "anthropic")
        d = await ai.decide(c, channel="dm", text=text, user_id="u2")       # هسته قطع: مشتری همان لحظه جواب آفلاین می‌گیرد
        assert d.action == "reply" and "مهلت تست" in d.reply


@pytest.mark.asyncio
async def test_core_first_can_be_turned_off(env, key):  # noqa: F811
    fake = FakeClaude([])
    ai.set_client(fake, "anthropic")
    with db.connect() as c:
        _on(c, core_first=False)
        await ai.decide(c, channel="dm", text="گارانتی گوشی های کارکرده شما چطوریه", user_id="u3")
        assert not fake.calls and not ai.core_on(c)


def test_internal_think_first(env, key, monkeypatch, tmp_path):  # noqa: F811
    from fastapi.testclient import TestClient
    from app import internal
    from app.main import create_app
    monkeypatch.setattr(config, "WEB_DIST", str(tmp_path / "nodist"))
    internal.ensure_key()
    k = internal.key_path().read_text().strip()
    ai.set_client(FakeClaude([ANSWER, ANSWER]), "anthropic")
    with TestClient(create_app(None)) as cl:
        def ask(ch):
            return cl.post("/internal/think", headers={"X-Internal-Key": k},
                           json={"channel": ch, "user_id": "9", "text": HARD, "first": True}).json()
        assert ask("telegram")["skip_reason"] == "core_off"             # هوش مصنوعی خاموش: فوری، بی معطلی
        with db.connect() as c:
            _on(c)
        assert ask("telegram")["reply"].startswith("برای عکاسی") and ask("bale")["reply"].startswith("برای عکاسی")
    with db.connect() as c:
        assert {r[0] for r in c.execute("SELECT DISTINCT user_id FROM ai_log")} == {"tg:9", "bale:9"}


def _bot(tmp_path, text, platform="telegram", mode="reply"):
    data = tmp_path / "data"
    tg = data / "telegram"
    tg.mkdir(parents=True, exist_ok=True)
    (data / "internal.key").write_text("k-123")
    (tmp_path / "h.py").write_text(HARNESS.replace("زکخحج قثفغ ضصث", text), encoding="utf-8")
    r = subprocess.run([sys.executable, "-u", str(tmp_path / "h.py"), str(TG), mode], cwd=tg, capture_output=True, text=True,
                       timeout=60, env={**os.environ, "BOT_PLATFORM": platform, "BALE_BOT_TOKEN": "0:x", "BALE_ADMIN_ID": "1",
                                        **({"KNOWLEDGE_DIR": str(tg)} if platform == "bale" else {})})
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("platform", ["telegram", "bale"])
def test_bots_ask_core_first(tmp_path, platform):
    out = _bot(tmp_path, HARD, platform)
    assert out["replies"] == ["جواب هوش مصنوعی مرکزی ✅"]
    body = out["seen"][0][2]
    assert body["first"] is True and body["channel"] == platform


def test_bot_answers_simple_itself_and_survives_core_down(tmp_path):
    out = _bot(tmp_path, "گارانتی دارن؟")
    assert out["seen"] == [] and "گارانتی" in out["replies"][0]
    out = _bot(tmp_path, "گارانتی گوشی های کارکرده شما چطوریه اگر خراب شد", mode="down")
    assert out["replies"] and "مهلت تست" in " ".join(out["replies"])


# ---------- ابزارهای تازه ----------

def test_orders_tool_shows_only_own_orders(env):  # noqa: F811
    with db.connect() as c:
        for uid, p in (("1", "آیفون ۱۳"), ("2", "آیفون ۱۵")):
            c.execute("INSERT INTO orders(channel,user_id,username,product,product_id,price,name,phone,city,address,status,created_at,"
                      "updated_at) VALUES ('tg',?,'',?,'',1,'نام','0912','قم','آدرس','shipped',strftime('%s','now'),0)", (uid, p))
    agent.WHO.set("tg:1")
    r = agent.run_tool("customer_orders", {"user_id": "2"})             # ورودی مدل اثری ندارد
    assert [o["product"] for o in r["orders"]] == ["آیفون ۱۳"] and r["orders"][0]["status"] == orders.STATUSES["shipped"]
    assert "0912" not in json.dumps(r) and "آدرس" not in json.dumps(r, ensure_ascii=False)
    agent.WHO.set(None)
    assert agent.run_tool("customer_orders", {})["ok"] is False


def test_overview_and_tradein_tools(env):  # noqa: F811
    r = facts.models_overview(130_000_000)
    assert [m["model"] for m in r["models"]] == ["آیفون ۱۳"] and r["models"][0]["from_price_toman"] == 125_000_000
    assert agent.run_tool("tradein_estimate", {"model": "۱۳ پرو", "storage": "256", "battery": 88, "condition": "clean"})["ok"] is False
    assert {t["name"] for t in agent.TOOLS} >= {"models_overview", "customer_orders", "tradein_estimate", "site_search"}


def test_customer_price_is_not_accepted_as_source(env):  # noqa: F811
    """«۱۳ پرو زیر ۵۰ میلیون دارید؟»: شرح جستجو مبلغ مشتری را دارد؛ مدل نباید بتواند همان را به‌عنوان قیمت بگوید."""
    trace = [{"tool": "search_products", "result": facts.search_products("۱۳ پرو زیر ۵۰ میلیون")}]
    assert agent.verify("بله، ۱۳ پرو ۵۰ میلیون", trace)


# ---------- اعلان‌ها ----------

def test_core_failure_alert_once_then_quiet(env, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(tg_notify, "send", lambda text, **k: sent.append((text, k)) or True)
    with db.connect() as c:
        for _ in range(5):
            ai.core_down(c, RuntimeError("overloaded"))
    assert len(sent) == 1 and sent[0][1]["to"] == "owner" and "موتور آفلاین" in sent[0][0]


@pytest.mark.asyncio
async def test_reread_old_dm_is_not_a_new_message(env):  # noqa: F811
    """خوانش دوباره‌ی پیام قدیمی: نه جواب، نه اعلان «دایرکت جدید» (وضعیت skipped اعلان می‌داد)."""
    from tests.test_instagram_features import IG
    ev = {"sender": {"id": "u1", "username": "ali"}, "timestamp": 1000, "message": {"mid": "a1", "text": "سلام"}, "_via": "poll"}
    with db.connect() as c:
        db.add_message(c, "a1", "u1", "in", "سلام")
        db.add_event(c, "m:a1", "message", ev)
        assert await worker.handle_event(IG(), db.pending_events(c)[0], c) == "ignored"


def test_reply_is_cut_at_a_sentence():
    t = "جمله‌ی اول کامل است.\n" * 200
    assert ai.fit(t, 1800).endswith("کامل است.") and len(ai.fit(t, 1800)) <= 1800


def test_keyword_beats_generic_example_and_hypothetical_issue(env):  # noqa: F811
    for t, want in (("گارانتی گوشی های کارکرده شما چطوریه", "مهلت تست"), ("ارسال گوشی های کارکرده شما به شیراز چطوریه", "تیپاکس")):
        assert want in brain_engine.decide(t)[1], t
    mood = brain_engine.brain.mood
    assert mood("اگر خراب شد چی") is None and mood("گوشیم خراب شده") == "issue" and mood("گوشی که خریدم خراب شده") == "complaint"
