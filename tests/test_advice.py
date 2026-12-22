"""راهنمای آفلاین (tgbot/advice.py): پیشنهاد خرید از موجودی زنده، مشکل‌های رایج و پیام چندسؤالی؛ بی API."""
import re

import pytest

from app import ai, brain_engine, db
from tests.test_brain_engine import env, tg_data  # noqa: F401

advice = brain_engine.advice


def say(text, **k):
    r = brain_engine.decide(text, **k)
    assert r, text
    return r


def test_recommendation_is_only_from_stock_and_real_prices(env):  # noqa: F811
    act, reply, *_ = say("بهترین گوشی برای عکاسی چیه")
    assert act == "reply" and "آیفون ۱۳ پرو" in reply and "۱۹۰٬۰۰۰٬۰۰۰" in reply
    prices = {int(p.replace("٬", "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))) for p in re.findall(r"[۰-۹٬]{9,}", reply)}
    assert prices <= {190_000_000, 125_000_000}                      # هیچ عددی بیرون از فهرست زنده
    assert "۱۳ پرو" not in say("با ۱۳۰ میلیون چی پیشنهاد میدید")[1]          # از بودجه بیرون نمی‌زند


def test_budget_below_stock_offers_cheapest_and_installments(env):  # noqa: F811
    reply = say("با ۳۰ میلیون چی بگیرم")[1]
    assert "موجود نداریم" in reply and "۱۲۵٬۰۰۰٬۰۰۰" in reply and "قسطی" in reply


def test_specific_questions_are_not_hijacked(env):  # noqa: F811
    for t in ("قیمت ۱۳ پرو چنده", "شارژر دارید", "کدوم بهتره ۱۳ یا ۱۴", "گارانتی دارید", "پیشنهاد قاب دارید", "بهترین آیپد کدومه"):
        assert not advice.wants_advice(t), t
    assert advice.guide("شارژر ۲۰ وات دارید") == ("", "") and advice.guide("قیمت تعویض باتری چنده") == ("", "")


@pytest.mark.parametrize("text,name", [("گوشیم شارژ نگه نمیداره", "charge"), ("گوشیم افتاد تو آب", "water"), ("آیفونم روشن نمیشه", "off"),
                                       ("حافظه گوشیم پر شده", "storage"), ("ایکلود گوشی قبلیمو چطور پاک کنم", "erase")])
def test_troubleshooting(env, text, name):  # noqa: F811
    assert advice.guide(text)[0] == name
    act, reply, *_ = say(text)
    assert "۱." in reply and act == ("handoff" if name in advice.REPAIR else "reply")     # مشکل دستگاه: همکار هم خبردار می‌شود


def test_every_part_of_a_multi_question_is_answered(env):  # noqa: F811
    reply = say("۱۳ پرو چنده؟ گارانتی داره؟ قسطی هم میدید؟")[1]
    assert "۱۹۰٬۰۰۰٬۰۰۰" in reply and "مهلت تست" in reply and "پیش‌پرداخت" in reply


def test_compare_with_previous_model_and_follow_up(env):  # noqa: F811
    assert "آیفون ۱۳ پرو در برابر آیفون ۱۴ پرو" in say("با ۱۴ پرو چه فرقی داره؟", prev="آیفون ۱۳ پرو", product_hint="آیفون ۱۴ پرو")[1]
    reply = say("دوربینش خوبه؟", product_hint="آیفون ۱۳ پرو")[1]
    assert reply.startswith("📱 آیفون ۱۳ پرو") and "پیشنهاد" not in reply


@pytest.mark.asyncio
async def test_unknown_dm_tells_the_customer_what_to_ask(env):  # noqa: F811
    with db.connect() as c:
        ai.save_settings(c, {"brain_enabled": True, "enabled": False})
        d = await ai.decide(c, channel="dm", text="زکخحج قثفغ", user_id="u1")
    assert d.action == "handoff" and "قیمت ۱۳ پرو" in d.reply
