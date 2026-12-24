"""گفتگوهای چندپیامی روی هر دو مسیر واقعی (تلگرام و دایرکت) و قاعده‌های tgbot/dialog.py."""
import subprocess
import sys
from pathlib import Path

import pytest

from app import ai, brain_engine, db, memory, orders
from tests.test_brain_engine import env, tg_data  # noqa: F401  (همان داده‌ی نمونه)

TG = Path(__file__).resolve().parent.parent / "tgbot"
dialog = brain_engine.dialog


@pytest.mark.parametrize("name", ["dialogs.tsv", "dialogs_heldout.tsv", "dialogs_heldout2.tsv", "dialogs_heldout3.tsv", "dialogs_focus.tsv", "dialogs_focus_heldout.tsv"])
def test_no_irrelevant_answer_in_dialogs(name):
    r = subprocess.run([sys.executable, "tools/dialog_check.py", f"tests/{name}"], cwd=TG, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def test_situations():
    s = dialog.situation
    assert s("واریز کردم") == "paid" and s("سفارشم کجاست؟") == "order" and s("گرونه") == "pricey"
    assert s(brain_engine.brain.spell("سلام سفارش دادم کی میرسه دستم", [])) == "order" and s("۱۷ پرو کی میاد؟") == "restock"
    assert s("فردا ساعت ۵ میام") == "visit" and s("ممنون نمیخوام") == "decline"
    for t in ("گرون‌ترین گوشی چنده", "قیمت ۱۳ پرو چنده", "لیست قیمت بفرستید", "آدرس کجاست", "چطوری واریز کنم", "سلام", "۱۳ دارید؟"):
        assert s(t) == "", t
    assert s("چقدر باید بدم؟") == "" and s("چقدر باید بدم؟", trade=True) == "tradein"


def test_variant_pair_keeps_the_number():
    assert "13 پرو" in brain_engine.brain.norm(dialog.expand("۱۳ نرمال با پرو چه فرقی داره"))
    assert dialog.expand("۱۳ با ۱۴ پرو چه فرقی داره") == "۱۳ با ۱۴ پرو چه فرقی داره"


def test_context_product_is_not_a_price_question(env):  # noqa: F811
    """ریشه‌ی جواب‌های بی‌ربط دایرکت: بعد از پرسیدن یک مدل، هر پیامی دوباره لیست قیمت می‌گرفت."""
    for t in ("مرسی", "ممنون خداحافظ", "آدرستون کجاست", "گارانتی داره؟"):
        r = brain_engine.decide(t, None, "آیفون ۱۳ پرو")
        assert r and "💰" not in r[1], t
    assert "۱۹۰" in brain_engine.decide("چنده؟", None, "آیفون ۱۳ پرو")[1]          # کامنت و جواب پست: مدل از پست
    assert "پیش‌پرداخت" in brain_engine.decide("قسطی چطور؟", None, "آیفون ۱۳ پرو")[1]


def test_tradein_phone_is_not_remembered_as_wanted(env):  # noqa: F811
    with db.connect() as c:
        db.add_message(c, "m1", "u", "in", "گوشیم ۱۳ هست میخوام معاوضه کنم")
        memory.remember(c, "u", "گوشیم ۱۳ هست میخوام معاوضه کنم")
        assert not memory.recall(c, "u").get("product") and memory.trading(c, "u")


def test_buy_words_after_seeing_a_product():
    assert orders.wants_order("میخوامش") and orders.wants_order("همینو میخوام")
    assert not orders.wants_order("همین رنگ رو میخوام ببینم")


async def test_long_message_goes_to_ai_seller_only_when_ready(env, monkeypatch):  # noqa: F811
    text = "سلام من یه گوشی میخوام برای کار که هم باتریش خوب باشه هم دوربینش و قیمتش هم خیلی بالا نباشه و اگه میشه قسطی هم بدید چی پیشنهاد میکنید"
    assert dialog.is_long(text)
    seen = []

    async def agent(*a, **k):
        seen.append(1); return ai.Decision("reply", reply="جواب هوش مصنوعی", intent="other", confidence=1.0)
    monkeypatch.setattr(ai, "_decide_agent", agent)
    with db.connect() as c:
        ai.save_settings(c, {"enabled": True, "dm_enabled": True, "brain_enabled": True})
        monkeypatch.setattr(ai, "_agent_ready", lambda c, s: False)
        await ai.decide(c, channel="dm", text=text, user_id="u")
        assert not seen
        monkeypatch.setattr(ai, "_agent_ready", lambda c, s: True)
        d = await ai.decide(c, channel="dm", text=text, user_id="u")
        assert seen and d.reply == "جواب هوش مصنوعی"


def test_price_objection_does_not_silence_telegram_bot():
    code = r"""
import asyncio, os, sys, tempfile
os.chdir(tempfile.mkdtemp()); os.environ.update(BOT_TOKEN='0:x', ADMIN_ID='1'); sys.path.insert(0, %r)
from types import SimpleNamespace as NS
import bot as B
B.faq[:] = [dict(x) for x in B.DEFAULT_INTENTS]
sent, forwarded, silenced = [], [], []
async def reply_text(t, **k): sent.append(t)
async def nop(*a, **k): pass
async def fwd(*a, **k): forwarded.append(1); return True
B.forward_to_admin = fwd; B._typing = nop; B._bg = lambda co, *a: co.close()
B.set_human = lambda *a: silenced.append(1)
msg = NS(reply_text=reply_text, chat_id=5)
u = NS(id=5, first_name='x', username=None)
ok = asyncio.run(B.assistant_reply(NS(message=msg, effective_user=u), NS(bot=None), 'چرا انقدر گرونید؟', u))
assert ok and sent and forwarded and not silenced, (ok, sent, forwarded, silenced)
print('OK'); sys.stdout.flush(); os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-2500:]
