"""میز کار تیم در گروه تلگرام (۴ دی ۱۴۰۵): یک کارت انتظار، جواب آماده با یک لمس، فهرست منتظرها، گزارش شب."""
import collections
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from app import config, db, monitor

TG = Path(__file__).resolve().parents[1] / "tgbot"
sys.path.insert(0, str(TG))
import desk  # noqa: E402


def test_latin_name_never_scrambles_the_line():
    s = desk.wait_card("mahdi 🐾", 17, "باتریش چنده؟ <b>", "حرف این گوشی‌ها بود: آیفون 13", acked=True)
    assert "\u2068mahdi 🐾\u2069" in s and all(x.startswith("\u200f") for x in s.split("\n") if x)
    assert "۱۵ دقیقه" in s and "&lt;b&gt;" in s and s.startswith("\u200f🔴")


def test_board_lists_oldest_first_and_empty_state():
    s = desk.board([("علی", 40, "قیمت"), ("Sara", 3, "")])
    assert "۲ نفر منتظر" in s and s.index("علی") < s.index("Sara") and "🔴" in s and "🟡" in s
    assert "کسی منتظر نیست" in desk.board([])


def test_no_function_is_silently_replaced():
    """۲ دی: یک تابع تازه هم‌نام تابع قدیمی شد و «اطلاع‌رسانی» دو روز بی‌صدا خراب بود."""
    for f in list(TG.glob("*.py")) + list((TG.parent / "app").glob("*.py")):
        names = re.findall(r"^(?:async )?def (\w+)", f.read_text(encoding="utf-8"), re.M)
        assert not [n for n, k in collections.Counter(names).items() if k > 1], f.name


CODE = r'''
import asyncio, os, sys, types, time
sys.path.insert(0, sys.argv[1])
import logging; logging.disable(logging.CRITICAL)
import bot as B
from datetime import timedelta
calls = []
class Bot:
    n = 100
    def __getattr__(s, name):
        async def f(*a, **k):
            calls.append((name, a, k)); Bot.n += 1
            return types.SimpleNamespace(message_id=Bot.n, message_thread_id=Bot.n, photo=None)
        return f
sent = lambda name, chat=None: [c for c in calls if c[0] == name and (chat is None or (c[1] and c[1][0] == chat) or c[2].get("chat_id") == chat)]
async def go():
    for f in ("init_db", "load_data", "load_banners", "load_workhours", "load_buttons", "load_settings", "load_stats", "load_menu", "load_places", "load_admins", "load_faq", "load_topics"):
        await getattr(B, f)()
    B.settings.update(support_group=-1005, sla_min=15, typing_delay=False); B.is_open = lambda: True
    B.responses["5"] = "نشانی ما"
    u = types.SimpleNamespace(id=61, username="m", first_name="mahdi", last_name=None, language_code="fa", is_bot=False)
    await B.save_user(u); await B.set_topic(61, 9)
    at = (B.datetime.now(B.IRAN_TZ) - timedelta(minutes=17)).strftime("%Y-%m-%d %H:%M:%S")
    await B.db.execute("UPDATE users SET open_msg_at=?, human_until=? WHERE user_id=61", (at, time.time() + 999)); await B.db.commit()
    B.last_text[61] = ("آدرستون کجاست؟", time.time())
    bot = Bot()
    await B.desk_tick(bot); await B.desk_tick(bot)
    g = [c for c in sent("send_message", -1005) if c[2].get("message_thread_id") == 9]
    assert len(g) == 1 and "آدرستون" in g[0][1][1], g                        # یک کارت، نه دو هشدار
    kb = [b.callback_data for r in g[0][2]["reply_markup"].inline_keyboard for b in r]
    assert kb[0] == "qa_61_i_address" and "qdone_61" in kb, kb                 # جوابی که به سؤالش می‌خورد، اول
    assert len(sent("send_message", 61)) == 1                                  # «پیامتون رسید» یک بار
    board = [c for c in sent("send_message", -1005) if c not in g]
    assert len(board) == 1 and "mahdi" in board[0][1][1] and board[0][2]["reply_markup"].inline_keyboard[0][0].url == "https://t.me/c/5/9"
    B._wait_acked.clear(); B._card_text.clear(); calls.clear()                 # ری‌استارت: نه کارت دوم، نه «پیامتون رسید» دوم
    await B.desk_tick(bot); assert not sent("send_message"), calls
    q = types.SimpleNamespace(data="qa_61_i_address", from_user=types.SimpleNamespace(id=1, first_name="فیروز"), answers=[])
    async def answer(t, **k): q.answers.append(t)
    q.answer = answer
    await B.desk_cb(q, types.SimpleNamespace(bot=bot))
    assert any("نشانی ما" in str(c) for c in calls if c[0].startswith("send") and (61 in c[1] or c[2].get("chat_id") == 61)), calls
    assert "برای مشتری رفت" in q.answers[-1] and any("جواب داده شد" in str(c) for c in sent("edit_message_text"))
    assert not await B.open_count()
    calls.clear(); await B.board_refresh(bot); assert "کسی منتظر نیست" in str(calls)
    B.topics[:] = [{"id": "t_1", "title": "🔔 قیمت"}]; assert B.topic_item("t_1")["title"] == "🔔 قیمت"
    print("OK")
asyncio.run(go()); sys.stdout.flush(); os._exit(0)
'''


def test_waiting_card_quick_answer_and_board(tmp_path):
    r = subprocess.run([sys.executable, "-c", CODE, str(TG)], cwd=tmp_path, env={**os.environ, "BOT_TOKEN": "0:x", "ADMIN_ID": "1"},
                       capture_output=True, text=True, timeout=60)
    assert "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-2500:]


def test_report_reads_telegram_numbers_without_message_text(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TG_DATA_DIR", str(tmp_path))
    now = time.time()
    at = datetime.fromtimestamp(now, monitor.TEHRAN).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(tmp_path / "users.db") as t:
        t.executescript("CREATE TABLE users(user_id,joined_at,source,open_msg_at);CREATE TABLE events(user_id,key,ts);CREATE TABLE staff_replies(admin_id,user_id,wait_sec,ts)")
        t.execute("INSERT INTO users VALUES(1,?,'insta',?)", (at, at))
        t.executemany("INSERT INTO events VALUES(1,?,?)", [("_msg", at), ("_msg", at), ("_miss", at)])
        t.execute("INSERT INTO staff_replies VALUES(9,1,600,?)", (at,))
    db.init()
    with db.connect() as c:
        s = monitor.digest_text(c, now)
    assert "منتظر جواب در تلگرام: ۱" in s and "نوشتند: ۱ (۲ پیام)" in s and "میانه‌ی انتظار ۱۰ دقیقه" in s and ": ۰" not in s
