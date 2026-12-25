"""صاحب فروشگاه ربات را از حساب مدیر (حالت آزمایش) امتحان می‌کند؛ گفتگو باید همان حافظه‌ی مشتری را داشته باشد (۴ دی ۱۴۰۵)."""
import os
import subprocess
import sys
from pathlib import Path

TG = Path(__file__).resolve().parents[1] / "tgbot"

CODE = r'''
import asyncio, os, sys, types, json, time
sys.path.insert(0, sys.argv[1])
import logging; logging.disable(logging.CRITICAL)
import bot as B, catalog
out = []
class Msg:
    def __init__(s, t): s.text, s.chat_id, s.message_id, s.caption, s.photo = t, 1, 1, None, None
    async def reply_text(s, t, **k): out.append(t); return types.SimpleNamespace(message_id=2, photo=None)
    async def reply_photo(s, *a, **k): return types.SimpleNamespace(message_id=2, photo=None)
async def nop(*a, **k): return types.SimpleNamespace(message_id=3)
async def go():
    for f in ("init_db", "load_data", "load_settings", "load_menu", "load_admins", "load_faq", "load_workhours", "load_unmatched", "load_learn"):
        await getattr(B, f)()
    B.settings.update(typing_delay=False)
    phone = lambda i, gb, price, bat: {"id": i, "name": f"آیفون 13 {gb}", "model": "13", "price": price, "stock": True, "used": True, "left": 1,
                                       "attrs": {"رنگ": "Midnight", "حافظه": f"{gb} گیگابایت", "سلامت باتری": bat}, "link": "", "cat": "آیفون کارکرده", "cats": []}
    catalog.items[:] = [phone(1, 128, 150000000, "85%"), phone(2, 128, 155000000, "91%"), phone(3, 256, 170000000, "77%")]
    catalog.updated = time.time()
    u = types.SimpleNamespace(id=1, username=None, first_name="مدیر", last_name=None, language_code="fa", is_bot=False)
    bot = types.SimpleNamespace(send_chat_action=nop, send_message=nop, set_message_reaction=nop)
    async def say(t):
        out.clear()
        await B.assistant_reply(types.SimpleNamespace(message=Msg(t), effective_user=u, effective_chat=types.SimpleNamespace(id=1, type="private")),
                                types.SimpleNamespace(bot=bot, user_data={}), t, u, dry=True)
        return "\n".join(out)
    assert "۳ مورد" in await say("۱۳ دارید")
    assert "پیشنهادم" in await say("کدوم بهتره")
    assert "پیشنهادم" in await say("از بین ۱۳ ها")
    assert "اقساط آیفون 13" in await say("پولشو یکجا ندارم")
    B.brain_ctx.clear(); B._focus.clear()
    await say("۱۳ دارید"); assert "باتری" in await say("باتریش چنده؟")
    print("OK")
try: asyncio.run(go())
except BaseException:
    import traceback; traceback.print_exc(); print(out)          # وگرنه رشته‌ی پایگاه داده خروج را نگه می‌داشت
sys.stdout.flush(); os._exit(0)
'''


def test_admin_test_mode_remembers_the_conversation(tmp_path):
    r = subprocess.run([sys.executable, "-c", CODE, str(TG)], cwd=tmp_path, env={**os.environ, "BOT_TOKEN": "0:x", "ADMIN_ID": "1"},
                       capture_output=True, text=True, timeout=60)
    assert "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-2000:]
