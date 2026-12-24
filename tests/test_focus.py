"""موضوع گفتگو (tgbot/focus.py، ۳ دی ۱۴۰۵): حافظه‌ی هماهنگ از اولین پیام تا آخرین، در هر سه کانال."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app import brain_engine, db, memory

TG = Path(__file__).resolve().parents[1] / "tgbot"
catalog, focus = brain_engine.catalog, brain_engine.conv_focus


def item(i, name, model, price, color, used=True, battery="85%"):
    attrs = {"مدل": "iPhone " + model, "رنگ": color, "وضعیت": "کارکرده" if used else "نو"}
    if battery:
        attrs["سلامت باتری"] = battery
    return {"id": i, "name": name, "model": model, "price": price, "stock": True, "used": used, "attrs": attrs, "link": "", "cat": "", "cats": []}


@pytest.fixture(autouse=True)
def stock():
    old = list(catalog.items)
    catalog.items[:] = [item(1, "آیفون 13 پرو 256", "13 pro", 135_000_000, "طلایی", battery="86%"),
                        item(2, "آیفون 13 128", "13", 92_000_000, "مشکی", battery="88%"),
                        item(3, "آیفون 15 128", "15", 210_000_000, "صورتی", used=False, battery=None)]
    yield
    catalog.items[:] = old


def test_attribute_question_uses_the_phones_the_bot_showed():
    st = focus.show({}, catalog.items[:2], "13 mini")
    r = focus.answer("باتریش چنده؟", st)
    assert "88" in r["text"].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")) and "۱۳ مینی الان موجود نیست" in r["text"]
    assert focus.answer("دومی چنده؟", st)["items"][0]["id"] == 2
    assert st["items"] == ["2"]                                  # از این به بعد حرف همین یکی است
    assert "مشکی" in focus.answer("گارانتیش چیه", st)["text"]


def test_subject_changes_only_when_the_customer_changes_it():
    st = focus.show({}, [catalog.items[1]])
    for other in ("آدرستون کجاست", "گوشیمو عوض میکنید", "لیست قیمت", "۱۵ دارید؟", "تا ۵۰ میلیون چی دارید"):
        assert focus.answer(other, st) is None, other
    assert st["items"] == ["2"]
    focus.answer("باتریش چنده", st)
    r = focus.answer("۱۵ چی؟", st)                               # همان سؤال، مدل تازه
    assert r["items"][0]["id"] == 3 and "باتری" in r["text"] and st["items"] == ["3"]


def test_sold_item_and_old_talk_are_forgotten():
    st = focus.show({}, [catalog.items[1]])
    catalog.items[1]["stock"] = False
    assert focus.answer("باتریش چنده", st) is None               # فروش رفته: عدد قدیمی گفته نمی‌شود
    assert focus.fresh({**st, "ts": time.time() - focus.TTL - 1}) == {}


def test_follow_up_after_a_topic_goes_to_a_colleague_not_a_repeat():
    st = focus.topic({}, "i_shipping")
    assert focus.follow_topic("هزینش چقدره؟", st, "i_price", 0.5) == "i_shipping" and "i_shipping" in focus.TO_HUMAN
    assert focus.follow_topic("قیمت ۱۳ چنده", st, "i_price", 1.0) == ""


def test_question_before_the_model_is_answered_when_the_model_comes():
    st = focus.wait({}, "باتریش چند درصده")
    assert "88" in focus.answer("۱۳", st)["text"].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))


def test_instagram_memory_keeps_focus_and_product_apart():
    db.init()
    with db.connect() as c:
        memory.save_focus(c, "u-focus", focus.show({}, [catalog.items[1]]))
        assert memory.focus(c, "u-focus")["items"] == ["2"]
        c.execute("UPDATE conv_memo SET product='آیفون ۱۳', budget=5 WHERE user_id='u-focus'")
        memory.save_focus(c, "u-focus", focus.show({}, [catalog.items[0]]))
        assert memory.recall(c, "u-focus") == {"product": "آیفون ۱۳", "budget": 5}
        c.execute("UPDATE conv_memo SET focus='خراب' WHERE user_id='u-focus'")
        assert memory.focus(c, "u-focus") == {}


def test_telegram_memory_survives_a_restart(tmp_path):
    code = """
import asyncio, os, sys, json
sys.path.insert(0, sys.argv[1])
import logging; logging.disable(logging.CRITICAL)
import bot as B
async def go():
    await B.init_db(); await B.focus_show(7, [{"id": 42}]); B._focus.clear()          # ری‌استارت
    print(json.dumps(await B.focus_of(7))); print(json.dumps(await B.focus_of(8)))
asyncio.run(go()); sys.stdout.flush(); os._exit(0)
"""
    out = subprocess.run([sys.executable, "-c", code, str(TG)], cwd=tmp_path, env={**os.environ, "BOT_TOKEN": "0:x", "ADMIN_ID": "1"},
                         capture_output=True, text=True, timeout=60).stdout.strip().splitlines()
    assert json.loads(out[-2])["items"] == ["42"] and json.loads(out[-1]) == {}
