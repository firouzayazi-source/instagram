"""ربات تلگرام (tgbot/) بخشی از همین پروژه است: کامپایل کد و سنجش ثابت پاسخ‌گویی دستیارش."""
import py_compile
import subprocess
import sys
from pathlib import Path

TG = Path(__file__).resolve().parent.parent / "tgbot"


def test_tgbot_compiles():
    for f in ("bot.py", "brain.py", "catalog.py", "specs.py", "profanity.py"):
        py_compile.compile(str(TG / f), doraise=True)


def test_tgbot_answer_check():
    r = subprocess.run([sys.executable, "-u", "tools/answer_check.py"], cwd=TG, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "0 شکست تازه" in r.stdout


def test_tgbot_heldout_understanding():
    """آزمون‌های کنارگذاشته (جمله‌هایی که در ساخت دیکشنری دیده نشده‌اند) هم عقب نروند."""
    for f in ("tests/heldout.tsv", "tests/heldout2.tsv"):
        r = subprocess.run([sys.executable, "-u", "tools/answer_check.py", f], cwd=TG, capture_output=True, text=True,
                           timeout=300)
        assert r.returncode == 0 and "0 شکست تازه" in r.stdout, f + "\n" + r.stdout[-2000:] + r.stderr[-2000:]


def test_address_card_has_one_hours_button(tmp_path):
    """کارت آدرس: دکمه‌ی پیشنهادی «ساعت کاری» و دکمه‌ی ثابت کنار آدرس دوتا نشوند."""
    code = r"""
import asyncio, os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
from telegram import InlineKeyboardButton as B
got = {}
async def fake_place(msg, key, kb=None): got['kb'] = kb; return True
async def fake_stat(*a, **k): pass
bot.send_place = fake_place; bot.record_stat = fake_stat
bot.place_active = lambda k: True
bot.workhours['enabled'] = True
rows = [[B('🕐 ساعت کاری', callback_data='ai_i_hours'), B('📞 تماس', callback_data='ai_i_phone')]]
asyncio.run(bot.send_section(None, '5', extra_rows=rows))
labels = [b.text for r in got['kb'].inline_keyboard for b in r]
assert sum('ساعت کاری' in t for t in labels) == 1, labels
assert '📞 تماس' in labels, labels
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]


def test_apple_id_intent_sends_bot_button(tmp_path):
    """«اپل آیدی» در تلگرام: دکمه‌ی ربات اپل‌آیدی از همان دکمه‌ی منوی ربات (نشانی از پنل مدیر)."""
    code = r"""
import asyncio, os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
bot.menu_cfg[:] = [{'key':'p_apl','label':'🆔 خرید اپل آیدی','order':9,'enabled':True}]
bot.buttons['p_apl'] = {'enabled':True,'items':[{'title':'ربات','url':'https://t.me/Stlandd_bot'}]}
bot.responses = {}
sent = []
class M:
    chat_id = 1
    async def reply_text(self, text, **kw): sent.append((text, kw))
class U: id = 99; first_name = 'x'; username = 'x'
it = next(x for x in bot.DEFAULT_INTENTS if x['id'] == 'i_appleid')
asyncio.run(bot.run_intent(M(), it, U(), None, dry=True))
text, kw = sent[-1]
urls = [b.url for r in kw['reply_markup'].inline_keyboard for b in r if getattr(b, 'url', None)]
assert 'ربات اصلی استوک‌لند' in text and urls == ['https://t.me/Stlandd_bot'], (text, urls)
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]


def test_installment_card_hides_fee_breakdown():
    """اختلاف نقد به اقساط فقط گفته می‌شود؛ مبلغ و درصدش جدا نمی‌آید، ولی در قسط حساب می‌شود."""
    sys.path.insert(0, str(TG))
    import catalog
    cfg = {"down": 100 / 3, "rate": 6, "max_months": 10, "fee_pct": 10, "fee_cap": 5_000_000}
    html_ = catalog.installment_html({"name": "آیفون نمونه", "price": 100_000_000}, cfg)
    assert "کمی فرق داره" in html_ and "هزینه‌ی نقد به اقساط" not in html_ and "۱۰٪" not in html_
    rows = catalog.installments(100_000_000, cfg)
    assert rows[0][3] > 0                                   # اختلاف همچنان در محاسبه هست


def test_installment_caps():
    """سقف مبلغ اقساط: چک معتبر ۱۰۰ میلیون، طلا ۲۰۰ میلیون؛ پیش‌پرداخت حداقل یک‌سوم."""
    sys.path.insert(0, str(TG))
    import catalog
    cfg = {"down": 100 / 3, "rate": 6, "max_months": 10, "fee_pct": 10, "fee_cap": 5_000_000}
    small = catalog.installment_html({"name": "الف", "price": 90_000_000}, cfg)     # مانده ۶۰ م
    assert "حداقل یک‌سوم" in small and "سقف اقساط" in small and "⚠️" not in small
    mid = catalog.installment_html({"name": "ب", "price": 210_000_000}, cfg)       # مانده ۱۴۰ م
    assert "از سقف چک بیشتر" in mid and "طلا" in mid
    big = catalog.installment_html({"name": "ج", "price": 330_000_000}, cfg)       # مانده ۲۲۰ م
    assert "از سقف بیشتر است" in big and "پیش‌پرداخت بیشتر" in big


def test_topic_transcript_shows_question_and_bot_reply(tmp_path):
    """تاپیک مشتری: ساعت، سؤال مشتری و جواب کوتاه ربات در یک پیام؛ بی جواب ← «با شما»."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
bot.settings['support_group'] = -100
bot.settings['ai_cc_admin'] = True
posted = []
async def fake_to_topic(b, user, card, send=None, note=''):
    class B:
        async def send_message(self, gid, text, **k): posted.append(text)
    await send(-100, 7) if send else None
    return True
bot.to_topic = fake_to_topic
async def no_card(uid): return ''
bot.customer_card = no_card
u = types.SimpleNamespace(id=55, username='ali', first_name='Ali')
class FakeBot:
    async def send_message(self, gid, text, **k): posted.append(text)
async def run():
    bot.tx_start(55, 'اقساط ایکس اس')
    bot.tx_capture(55, '<b>شرایط اقساط:</b> پیش‌پرداخت یک‌سوم https://stland.ir/product/%%d8%%a2%%db%%8c')
    bot.tx_capture(-100, 'پیام گروه')            # پیام گروه جزو جواب نیست
    await bot.tx_flush(FakeBot(), u)
    bot.tx_start(55, 'سلام کسی هست؟')
    await bot.tx_flush(FakeBot(), u)
asyncio.run(run())
assert 'اقساط ایکس اس' in posted[0] and 'پیش‌پرداخت یک‌سوم' in posted[0] and 'پیام گروه' not in posted[0], posted
assert '&lt;b&gt;' not in posted[0] and '%%d8' not in posted[0] and 'ربات جواب داد' in posted[0] and 'blockquote' in posted[0], posted   # بی برچسب و لینک بلند
assert 'منتظر جواب شما' in posted[1], posted
assert not bot.tx_active(55)
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_site_pages_offline_search():
    """ربات: سؤالی که نیتی ندارد ولی یکی از صفحه‌های سایت روشن به آن می‌خورد ← خلاصه‌ی همان صفحه با لینک."""
    sys.path.insert(0, str(TG))
    import sitepages
    sitepages.set_items([
        {"id": 1, "kind": "pages", "title": "شرایط مرجوعی و بازگشت کالا", "link": "https://stland.ir/return",
         "text": "مشتری تا ۷ روز می‌تواند گوشی کارکرده را تست کند.\nدر صورت ایراد فنی، کالا مرجوع می‌شود."},
        {"id": 2, "kind": "posts", "title": "راهنمای تشخیص آیفون اصل از تقلبی", "link": "https://stland.ir/blog/fake",
         "text": "برای تشخیص آیفون اصل، شماره سریال را در سایت اپل چک کنید."}])
    hit = sitepages.search("چطور آیفون اصل رو تشخیص بدم")
    assert hit and hit["link"].endswith("/fake") and "سریال" in hit["snippet"]
    assert sitepages.search("شرایط مرجوعی چیه")["link"].endswith("/return")
    assert sitepages.search("سلام") is None and sitepages.search("قیمت ۱۳ پرو") is None


def test_learn_from_admin_reply(tmp_path):
    """جواب همکار به سؤالی که ربات نفهمید ← «یاد بگیر» ← دفعه‌ی بعد خود ربات همان را جواب می‌دهد."""
    code = r"""
import asyncio, os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot, brain
async def run():
    await bot.init_db(); await bot.load_faq(); await bot.load_learn(); await bot.load_unmatched()
    q = 'بیمه بدنه گوشی هم انجام میدید'
    assert brain.match(q, bot.brain_intents())[0] is None or True
    it = await bot.learn_from_reply(q, 'بله، بیمه‌ی بدنه از طریق همکار ما انجام می‌شود.')
    assert it and it['answer'].startswith('بله')
    got, sc = brain.match('بیمه بدنه برای گوشی دارید', bot.brain_intents())
    assert got is not None and got['id'] == it['id'], (got and got['id'], sc)
    assert bot.learn_data['log'][0]['src'] == 'admin-reply'
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_weekly_review_with_suggestions(tmp_path):
    """گزارش هفتگی: درصد فهم، و سؤال نفهمیده با پیشنهاد آماده که با یک لمس تأیید می‌شود."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
async def run():
    await bot.init_db(); await bot.load_faq(); await bot.load_unmatched(); await bot.load_settings()
    u = types.SimpleNamespace(id=77)
    for _ in range(4): await bot.record_event(77, bot.EV_MSG)
    await bot.log_unmatched('قسطی اقساط شرایطش برای دانشجو چطوره', u)
    for t in ('بیمه بدنه گوشی دارید', 'بیمه گوشی هم میکنید', 'گوشی رو بیمه میکنید؟'):
        await bot.log_unmatched(t, u)
    cl = bot.unmatched_clusters()
    assert cl and cl[0]['label'].startswith('بیمه') and cl[0]['count'] == 3, cl
    txt, kb = await bot.weekly_review()
    assert '🧩' in txt, txt
    assert '٪' in txt and 'قسطی' in txt, txt
    cb = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert any(c.startswith('unm_') for c in cb), cb
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_hot_lead_alert(tmp_path):
    """مشتری داغ: قیمت دید و اقساط پرسید ← یک هشدار (نه دو بار در ۲۴ ساعت)."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
sent = []
class FB:
    async def send_message(self, cid, text, **k): sent.append(text)
async def run():
    await bot.init_db(); await bot.load_settings()
    u = types.SimpleNamespace(id=91, username='x', first_name='Sara')
    await bot.record_event(91, 'ai:i_price')
    assert not await bot.hot_check(FB(), u)
    await bot.record_event(91, 'ai:i_install')
    assert await bot.hot_check(FB(), u) and 'مشتری داغ' in sent[0]
    assert not await bot.hot_check(FB(), u)
    await bot.load_learn(); await bot.record_event(91, bot.EV_MSG)
    brief = await bot.morning_brief()
    assert 'مشتری داغ' in brief, brief
    assert '_hot' not in await bot.customer_card(91)
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_tradein_appraisal_card(tmp_path):
    """کارشناسی معاوضه: سه جواب ← یک کارت کامل برای همکار، بی قیمت."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
cards = []; said = []
async def fake_handoff(b, user, why='', icon='', extra=''): cards.append((why, extra))
bot.notify_handoff = fake_handoff
bot.set_human = lambda *a, **k: None
class Msg:
    async def reply_text(self, t, **k): said.append(t)
async def run():
    await bot.init_db(); await bot.load_faq()
    u = types.SimpleNamespace(id=31, username=None, first_name='R')
    st = bot.ti_state[31] = {'ts': bot.time.time(), 'step': 0, 'a': []}
    assert await bot.ti_typed(Msg(), u, None, st, '۱۳ پرو ۲۵۶')
    assert await bot.ti_typed(Msg(), u, None, st, '۸۷ درصد')
    await bot.ti_answer(Msg(), u, None, st, bot.TI_COND[1])
    assert 31 not in bot.ti_state and cards and '۱۳ پرو ۲۵۶' in cards[0][1] and '۸۷' in cards[0][1] and 'خط و خش' in cards[0][1]
    assert not any('تومان' in x or 'میلیون' in x for x in said)
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_aftersale_due_once(tmp_path):
    """پیگیری بعد از خرید: فقط سفارش تلگرامِ تحویل‌شده‌ی ۷ تا ۱۰ روز پیش، و فقط یک بار."""
    import sqlite3, time
    db = tmp_path / "core.db"
    now = time.time()
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY, channel TEXT, user_id TEXT, name TEXT, product TEXT, status TEXT, updated_at REAL)")
        c.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?)", [
            (1, "tg", "500", "علی رضایی", "آیفون ۱۳", "done", now - 8 * 86400),
            (2, "tg", "501", "x", "y", "done", now - 2 * 86400),          # هنوز زود است
            (3, "ig", "777", "x", "y", "done", now - 8 * 86400),          # اینستاگرام: هرگز
            (4, "tg", "502", "x", "y", "shipped", now - 8 * 86400)])
    code = r"""
import os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
due = bot.aftersale_due(path=%r)
assert [r[0] for r in due] == [1], due
bot.settings['aftersale_done'] = [1]
assert bot.aftersale_due(path=%r) == []
print('OK')
""" % (str(TG), str(db), str(db))
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_ab_report_counts_buy_signals(tmp_path):
    """آزمایش متن‌ها: شکل ۱ به ۶ نفر، ۳ نفرشان بعدش اقساط پرسیدند؛ شکل ۲ به ۶ نفر، ۱ نفر."""
    code = r"""
import asyncio, os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
async def run():
    await bot.init_db(); await bot.load_faq()
    iid = bot.faq[0]['id']
    for u in range(6):
        await bot.db.execute("INSERT INTO events VALUES (?,?,datetime('now','-1 day','localtime'))", (u, f'v:{iid}:0'))
        await bot.db.execute("INSERT INTO events VALUES (?,?,datetime('now','-1 day','localtime'))", (100+u, f'v:{iid}:1'))
    for u in (0, 1, 2, 100):
        await bot.db.execute("INSERT INTO events VALUES (?,?,datetime('now','localtime'))", (u, 'ai:i_install'))
    await bot.db.commit()
    rep = await bot.ab_report()
    assert rep and '۳/۶' in rep[0] and '۱/۶' in rep[0], rep
    assert 'v:' not in await bot.customer_card(0)
    await bot.db.close()
try:
    asyncio.run(run()); print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_visit_booking_and_reminder(tmp_path):
    """رزرو بازدید: فقط ساعت‌های داخل شیفت، کارت برای همکار، یادآوری یک بار."""
    code = r"""
import asyncio, os, sys, types, re
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
from datetime import timedelta
cards = []; said = []
async def fake_handoff(b, user, why='', icon='', extra=''): cards.append((why, extra))
bot.notify_handoff = fake_handoff
bot.workhours = {'enabled': True, 'schedule': {str(d): {'open': True, 'shifts': [{'from': '10:00', 'to': '14:00'}]} for d in range(7)}}
class Msg:
    async def reply_text(self, t, **k): said.append((t, k.get('reply_markup')))
    async def edit_text(self, t, **k): said.append((t, k.get('reply_markup')))
    async def edit_reply_markup(self, **k): pass
async def run():
    await bot.init_db()
    now = bot.datetime.now(bot.IRAN_TZ).replace(hour=12, minute=30)
    days = bot.visit_days(now)
    assert days and days[0][0] == 1 and days[0][2] == ['10:00','11:00','12:00','13:00'], days   # امروز دیگر دیر است
    u = types.SimpleNamespace(id=41, username=None, first_name='S')
    q = types.SimpleNamespace(from_user=u, message=Msg())
    await bot.visit_callback(q, None, 'vis_go')
    kb = said[-1][1].inline_keyboard
    off = kb[0][0].callback_data
    await bot.visit_callback(q, None, off)
    t = said[-1][1].inline_keyboard[-1][-1].callback_data
    await bot.visit_callback(q, None, t)
    assert cards and 'رزرو بازدید' in cards[-1][0] and 'ساعت' in cards[-1][1]
    cur = await bot.visit_upcoming(41); assert cur
    at = bot.datetime.strptime(cur[1], '%%Y-%%m-%%d %%H:%%M').replace(tzinfo=bot.IRAN_TZ)
    assert await bot.visits_due(at - timedelta(minutes=90)) == []
    due = await bot.visits_due(at - timedelta(minutes=30)); assert [r[1] for r in due] == [41]
    await bot.visit_callback(q, None, 'vis_x')
    assert await bot.visit_upcoming(41) is None and 'لغو' in cards[-1][0]
    bot.settings['visits'] = False
    assert bot.visit_days(now) == []
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_referral_link_and_record(tmp_path):
    """دعوت دوست: لینک اختصاصی، ثبت یک‌باره‌ی معرف، خبر به معرف، نه خوددعوتی."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
sent = []
class B:
    username = 'Shop_bot'
    async def send_message(self, chat, text, **k): sent.append((chat, text))
async def run():
    await bot.init_db(); await bot.load_faq()
    a = types.SimpleNamespace(id=5001, username=None, first_name='A', last_name=None, language_code='fa', is_bot=False)
    f = types.SimpleNamespace(id=5002, username=None, first_name='F', last_name=None, language_code='fa', is_bot=False)
    await bot.save_user(a); await bot.save_user(f)
    t = await bot.ref_text(5001, 'Shop_bot')
    assert 'https://t.me/Shop_bot?start=ref_5001' in t and 'هنوز کسی' in t
    assert await bot.ref_record(B(), a, 'ref_5001') is None          # خودش را دعوت نمی‌کند
    assert await bot.ref_record(B(), f, 'ref_9999') is None          # معرف ناشناس
    assert await bot.ref_record(B(), f, 'ref_5001') == 5001 and sent and sent[0][0] == 5001
    assert await bot.ref_record(B(), f, 'ref_5001') is None          # فقط یک بار
    assert await bot.ref_count(5001) == 1 and await bot.ref_of(5002) == 5001
    bot.settings['ref_reward'] = 'جایزه‌ی آزمایشی'
    assert 'جایزه‌ی آزمایشی' in await bot.ref_text(5001, 'Shop_bot') and '۱ نفر' in await bot.ref_text(5001, 'Shop_bot')
    card = await bot.customer_card(5002); assert 'معرف' in card
    it, sc = bot.brain.match('لینک دعوت میخوام', bot.brain_intents()); assert it and it['id'] == 'i_invite', it
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_staff_report_and_sla(tmp_path):
    """عملکرد تیم: زمان انتظار هر جواب ثبت می‌شود؛ هشدار انتظار فقط یک بار و فقط بعد از سقف."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
from datetime import timedelta
async def run():
    await bot.init_db()
    u = types.SimpleNamespace(id=6001, username=None, first_name='C', last_name=None, language_code='fa', is_bot=False)
    await bot.save_user(u)
    old = (bot.datetime.now(bot.IRAN_TZ) - timedelta(minutes=20)).strftime('%%Y-%%m-%%d %%H:%%M:%%S')
    await bot.db.execute("UPDATE users SET open_msg_at=? WHERE user_id=6001", (old,)); await bot.db.commit()
    bot.settings['sla_min'] = 30
    assert await bot.sla_due() == []
    bot.settings['sla_min'] = 15
    due = await bot.sla_due(); assert [r[0] for r in due] == [6001]
    bot._sla_sent.add((6001, old)); assert await bot.sla_due() == []
    bot.settings['sla_min'] = 0; assert await bot.sla_due() == []
    await bot.mark_answered(6001, staff=1)
    rep = await bot.staff_report(7)
    assert len(rep) == 1 and rep[0][1] == 1 and 1150 <= rep[0][2] <= 1300, rep
    assert 'دقیقه' in bot.staff_lines(rep)[0]
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_bale_mode_settings(tmp_path):
    """BOT_PLATFORM=bale: توکن و مدیرهای جدا، سرور بله، لینک ble.ir، سفارش با کانال bale، بی مینی‌اپ."""
    code = r"""
import os, sys
os.environ.pop('BOT_TOKEN', None)
os.environ.update(BOT_PLATFORM='bale', BALE_BOT_TOKEN='1:b', BALE_ADMIN_ID='77')
sys.path.insert(0, %r)
import bot
assert bot.IS_BALE and bot.OWNER_ID == 77 and bot.ORDER_CHANNEL == 'bale' and bot.CORE_CHANNEL == 'bale'
bot.BOT_USERNAME = 'shop_bot'
assert bot.deep_link('insta') == 'https://ble.ir/shop_bot?start=insta'
b = bot.link_button('سایت', 'https://' + bot.SHOP_SITE + '/x')
assert b.url and not b.web_app
t = bot.TxBot('1:b', base_url='https://tapi.bale.ai/bot')
assert 'tapi.bale.ai' in t.base_url
assert bot.bale_plain('<b>سلام &amp; خوش</b> <a href="https://x.ir/a">سایت</a> <i>مثلاً</i>') == 'سلام & خوش سایت (https://x.ir/a) مثلاً'
import asyncio
seen = []
async def fake(self, endpoint, data=None, *a, **k): seen.append(data); return True
bot._ExtBot._post = fake
asyncio.run(t._post('sendMessage', {'chat_id': 5, 'text': '<b>سلام</b>', 'parse_mode': 'HTML'}))
assert seen[-1] == {'chat_id': 5, 'text': 'سلام'}, seen
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_bale_shares_telegram_knowledge(tmp_path):
    """ربات بله دانش را از پوشه‌ی تلگرام می‌خواند، تغییرش را بار می‌کند و هرگز در آن نمی‌نویسد."""
    import json
    tg = tmp_path / "telegram"; bl = tmp_path / "bale"; tg.mkdir(); bl.mkdir()
    item = {"id": "x_test", "button": "آزمون", "keys": ["کلمه‌ی آزمونی"], "answer": "جواب یک", "enabled": True}
    (tg / "faq.json").write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
    code = r"""
import asyncio, os, sys, json, time
os.environ.pop('BOT_TOKEN', None)
os.environ.update(BOT_PLATFORM='bale', BALE_BOT_TOKEN='1:b', BALE_ADMIN_ID='77')
sys.path.insert(0, %r)
import bot
async def run():
    assert bot.FAQ_FILE == os.path.join('..','telegram','faq.json') and bot.FAQ_FILE in bot.SHARED_FILES
    await bot.init_db(); await bot.load_settings(); await bot.load_faq()
    assert bot.faq_item('x_test')['answer'] == 'جواب یک'
    before = open(bot.FAQ_FILE, encoding='utf-8').read()
    bot.faq_item('x_test')['answer'] = 'دست‌کاری در بله'; await bot.save_faq()
    assert open(bot.FAQ_FILE, encoding='utf-8').read() == before        # بله نمی‌نویسد
    inbox = os.path.join('..', 'telegram', 'inbox')
    ops = [json.load(open(os.path.join(inbox, f), encoding='utf-8')) for f in sorted(os.listdir(inbox))]
    up = [o for o in ops if o['item']['id'] == 'x_test']
    assert len(up) == 1 and up[0]['merge'] and up[0]['item']['answer'] == 'دست‌کاری در بله', ops
    for f in os.listdir(inbox): os.remove(os.path.join(inbox, f))
    await bot.save_faq(); assert os.listdir(inbox) == []                   # بی تغییر، چیزی نمی‌رود
    it = bot.faq_item('x_test'); it['examples'] = ['الف']
    bot.apply_panel_op({'op': 'intent_upsert', 'merge': True, 'item': {'id': 'x_test', 'examples': ['ب', 'الف']}})
    assert it['examples'] == ['الف', 'ب'], it                              # افزودنی، نه جایگزین
    await bot.log_unmatched('سؤال نفهمیده‌ی بله')                       # یک مغز: به فهرست مشترک تلگرام
    ops = [json.load(open(os.path.join(inbox, f), encoding='utf-8')) for f in os.listdir(inbox)]
    assert any(o.get('op') == 'unmatched_add' and o['text'] == 'سؤال نفهمیده‌ی بله' and o['src'] == 'bale' for o in ops) and bot.unmatched == []
    seen = {p: bot._mtime(p) for p in bot._shared_loaders()}
    d = json.loads(before); [x for x in d if x['id'] == 'x_test'][0]['answer'] = 'جواب دو'
    time.sleep(0.05); open(bot.FAQ_FILE, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False))
    os.utime(bot.FAQ_FILE, (time.time() + 5, time.time() + 5))
    assert 'faq.json' in await bot.shared_reload(seen)
    assert bot.faq_item('x_test')['answer'] == 'جواب دو'
    open(bot.FAQ_FILE, 'w').write('{broken'); os.utime(bot.FAQ_FILE, (time.time() + 9, time.time() + 9))
    assert await bot.shared_reload(seen) == [] and bot.faq_item('x_test')['answer'] == 'جواب دو'   # فایل نیمه‌کاره نادیده
    assert os.path.exists(bot.FAQ_FILE) and not os.path.exists(bot.FAQ_FILE + '.corrupt')
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=bl, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_admin_command_with_invisible_mark():
    """«‏/review» (با نشان نامرئی جهت از کیبورد فارسی) دستور است، نه پیام مشتری."""
    code = r"""
import os, sys
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
assert bot.text_command('‏/review') == ('review', [])
assert bot.text_command('‫/sla ۲۰‬') == ('sla', ['۲۰'])
assert bot.text_command('/review@Poshtibani_stland_bot') == ('review', [])
assert bot.text_command('ریویو') is None and bot.text_command('قیمت / اقساط') is None
assert all(callable(getattr(bot, f)) for f in bot.ADMIN_TEXT_CMDS.values())
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_review_detail_card_and_standard_answer(tmp_path):
    """بازبینی: کارت جزئیات (متن کامل، پرسنده، لینک گفتگو)، «جواب استاندارد» نیت تازه با همان سؤال می‌سازد،
    «سؤال استاندارد» اگر ربات فهمید هر دو جمله را به همان نیت یاد می‌دهد."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
said = []
class Msg:
    async def reply_text(self, t, **k): said.append((t, k.get('reply_markup')))
async def run():
    await bot.init_db(); await bot.load_settings(); await bot.load_faq()
    u = types.SimpleNamespace(id=7001, username='cust', first_name='Ali', last_name=None, language_code='fa', is_bot=False)
    await bot.save_user(u)
    bot.settings['support_group'] = -1001234567890
    await bot.db.execute("UPDATE users SET topic_id=55 WHERE user_id=7001"); await bot.db.commit()
    await bot.log_unmatched('زلزلاخ پیمونک ارغوانی دارین', u)
    await bot.log_unmatched('ایرپاد فیکس رو تعمیر میکنید', None, 'ig', who='@sara.ig')
    a = next(x for x in bot.unmatched if x['text'].startswith('زلزلاخ'))
    txt, kb = await bot.unm_card(a)
    urls = [b.url for r in kb.inline_keyboard for b in r if b.url]
    assert 'زلزلاخ پیمونک ارغوانی دارین' in txt and 'Ali' in txt and urls == ['https://t.me/c/1234567890/55'], (txt, urls)
    ig = next(x for x in bot.unmatched if x['text'].startswith('ایرپاد'))
    txt, kb = await bot.unm_card(ig)
    assert '@sara.ig' in txt and [b.url for r in kb.inline_keyboard for b in r if b.url] == ['https://ig.me/m/sara.ig']
    # جواب استاندارد
    upd = types.SimpleNamespace(message=Msg()); ctx = types.SimpleNamespace(user_data={'mode': 'unm_ans', 'unm_id': a['id'], 'unm_group': [], 'unm_std': ''})
    assert await bot.unm_typed(upd, ctx, 'unm_ans', 'نداریم، ولی مدل مشابهش هست 🙏')
    it = bot.faq[-1]
    assert it['answer'].startswith('نداریم') and 'زلزلاخ پیمونک ارغوانی دارین' in it['examples']
    assert not any(x['text'].startswith('زلزلاخ') for x in bot.unmatched) and 'mode' not in ctx.user_data
    assert any(b.callback_data == f"unm_send_{it['id']}_7001" for r in said[-1][1].inline_keyboard for b in r)
    hit, sc = bot.brain.match('زلزلاخ پیمونک ارغوانی دارین', bot.brain_intents()); assert hit is it
    # سؤال استاندارد ← نیت موجود
    ctx = types.SimpleNamespace(user_data={'mode': 'unm_std', 'unm_id': ig['id']})
    assert await bot.unm_typed(upd, ctx, 'unm_std', 'قسطی میفروشید؟')
    inst = next(x for x in bot.faq if 'قسطی میفروشید؟' in (x.get('examples') or []))
    assert ig['text'] in inst['examples'] and not any(x['text'].startswith('ایرپاد') for x in bot.unmatched)
    await bot.db.close()
try:
    asyncio.run(run())
    print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]


def test_topic_card_menu_tap_and_fix_button(tmp_path):
    """تاپیک: دکمه‌ی منو یک خط کم‌رنگ؛ پیام نوشتاری «مشتری نوشت / ربات جواب داد (موضوع)» با دکمه‌ی «جواب درست نبود»
    که سؤال را از نیت اشتباه برمی‌دارد و کارت اصلاح را در چت خصوصی مدیر می‌فرستد."""
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
posted = []
async def fake_to_topic(b, user, card, send=None, note=''):
    await send(-100, 7); return True
bot.to_topic = fake_to_topic
async def nohot(b, u): pass
bot.hot_check = nohot
class FakeBot:
    async def send_message(self, gid, text, **k): posted.append((gid, text, k.get('reply_markup')))
u = types.SimpleNamespace(id=56, username=None, first_name='Sara', last_name=None, language_code='fa', is_bot=False)
async def run():
    await bot.init_db(); await bot.load_settings(); await bot.load_faq()
    bot.settings['support_group'] = -100
    bot.menu_cfg[:] = [{'key': 'appleid', 'label': '🍎 ربات فروش اپل آیدی', 'enabled': True}]
    bot.tx_start(56, '🍎 ربات فروش اپل آیدی'); bot.tx_capture(56, 'ربات فروش اپل آیدی'); await bot.tx_flush(FakeBot(), u)
    assert 'از منو' in posted[-1][1] and 'blockquote' not in posted[-1][1] and posted[-1][2] is None, posted[-1]
    inst = bot.faq_item('i_install'); inst.setdefault('examples', []).append('ایکس اس مکس دارین')
    bot.tx_start(56, 'ایکس اس مکس دارین')
    bot.brain_ctx[56] = {'intent': 'i_install', 'ts': bot.time.time()}
    bot.tx_capture(56, 'اقساط داریم'); await bot.tx_flush(FakeBot(), u)
    gid, text, kb = posted[-1]
    assert 'مشتری نوشت' in text and 'ایکس اس مکس دارین' in text and 'موضوع:' in text and kb, text
    cb = kb.inline_keyboard[0][0].callback_data; assert cb.startswith('txfix_')
    answered = []
    async def ans(t='', show_alert=False): answered.append(t)
    q = types.SimpleNamespace(from_user=types.SimpleNamespace(id=1), answer=ans)
    ctx = types.SimpleNamespace(bot=FakeBot())
    await bot.tx_fix_callback(q, ctx, cb[6:])
    assert 'ایکس اس مکس دارین' not in inst['examples']
    assert bot.unmatched_find('ایکس اس مکس دارین') and posted[-1][0] == 1 and 'به اشتباه' in posted[-1][1]
    await bot.db.close()
try:
    asyncio.run(run()); print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]


def test_transcript_card_in_admin_dm_without_group(tmp_path):
    """بی گروه پشتیبانی (مثل بله): همان کارت روشن با دکمه‌ی اصلاح در چت خصوصی مدیر؛ ریپلای روی کارت به مشتری می‌رسد."""
    code = r"""
import asyncio, os, sys, types
os.environ.update(BOT_TOKEN='0:x', ADMIN_ID='1'); os.environ.pop('BOT_PLATFORM', None)   # نه متغیرهای پوسته‌ی سرور
sys.path.insert(0, %r)
import bot
sent = []
class FakeBot:
    async def send_message(self, chat, text, **k):
        sent.append((chat, text, k.get('reply_markup'))); return types.SimpleNamespace(message_id=900 + len(sent))
async def nohot(b, u): pass
bot.hot_check = nohot
u = types.SimpleNamespace(id=57, username='bb', first_name='Bale', last_name=None, language_code='fa', is_bot=False)
async def run():
    await bot.init_db(); await bot.load_settings(); await bot.load_faq()
    assert not bot.support_group() and bot.transcript_on()
    bot.menu_cfg[:] = [{'key': '1', 'label': '🌐 شبکه‌های اجتماعی', 'enabled': True}]
    bot.tx_start(57, '🌐 شبکه‌های اجتماعی'); bot.tx_capture(57, 'اینستاگرام ما'); await bot.tx_flush(FakeBot(), u)
    assert sent == []                                     # دکمه‌ی منو در چت مدیر شلوغی نمی‌کند
    bot.tx_start(57, 'گلس دارین'); bot.tx_capture(57, 'بله داریم'); await bot.tx_flush(FakeBot(), u)
    chat, text, kb = sent[-1]
    assert chat == 1 and 'مشتری نوشت' in text and 'Bale' in text and 'گلس دارین' in text
    cbs = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert any(c.startswith('txfix_') for c in cbs) and 'chat_57' in cbs
    assert await bot.thread_user(1, 900 + len(sent)) == 57
    await bot.db.close()
try:
    asyncio.run(run()); print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]


def test_night_review_approval_and_regression(tmp_path):
    """پیشنهادهای بازبینی شبانه: تأیید یک‌لمسی (جمله‌ی نمونه یا جواب تازه)؛ آزمون یادگرفته‌ها عوض شدن جواب قبلی را می‌گیرد."""
    code = r"""
import asyncio, os, sys, types
os.environ.update(BOT_TOKEN='0:x', ADMIN_ID='1'); os.environ.pop('BOT_PLATFORM', None)
sys.path.insert(0, %r)
import bot
sent = []
class FakeBot:
    async def send_message(self, chat, text, **k): sent.append((chat, text, k.get('reply_markup')))
async def run():
    await bot.init_db(); await bot.load_settings(); await bot.load_faq(); await bot.load_reg()
    os.makedirs('inbox', exist_ok=True)
    import json
    json.dump({'op': 'review_suggest', 'summary': 'دو سؤال اقساط بی‌جواب ماند', 'items': [
        {'q': 'زلزلاخ قسطی', 'kind': 'example', 'iid': 'i_install', 'why': 'غلط تایپی'},
        {'q': 'پیمونک ارغوانی تعمیر', 'kind': 'new_answer', 'answer': 'بله، گوشی رو بیارید فروشگاه 🔧', 'why': 'چند بار پرسیده شد'},
        {'q': 'نامعتبر', 'kind': 'example', 'iid': 'ناموجود'}],
        'leads': [{'channel': 'dm', 'who': '@sara', 'why': 'اقساط پرسید'}], 'gaps': ['هزینه‌ی ارسال']},
        open('inbox/1-a.json', 'w', encoding='utf-8'), ensure_ascii=False)
    assert await bot.process_panel_inbox(FakeBot()) == 1
    chat, text, kb = sent[-1]
    assert chat == bot.OWNER_ID and 'دو سؤال اقساط' in text and '@sara' in text and 'هزینه‌ی ارسال' in text
    r = bot.settings['ai_review']; assert len(r['items']) == 2
    answered = []
    async def ans(t='', show_alert=False): answered.append(t)
    async def edit(*a, **k): pass
    q = types.SimpleNamespace(answer=ans, message=types.SimpleNamespace(edit_text=edit))
    await bot.review_callback(q, 'sg_ok_' + r['items'][0]['id'])
    hit, _ = bot.brain.match('زلزلاخ قسطی', bot.brain_intents()); assert hit['id'] == 'i_install'
    await bot.review_callback(q, 'sg_all')
    it = bot.faq[-1]; assert it['answer'].startswith('بله، گوشی') and 'پیمونک ارغوانی تعمیر' in it['examples']
    assert all(x['st'] == 'ok' for x in r['items'])
    # آزمون یادگرفته‌ها: هر دو ثبت شدند و درست‌اند
    broke, ok, total = bot.reg_check(); assert broke == [] and ok == total == 2
    # یادگیری تازه‌ای که جمله‌ی قبلی را به موضوع دیگری می‌برد ← هشدار
    other = bot.faq_item('i_address'); other.setdefault('examples', []).append('زلزلاخ قسطی')
    bot.faq_item('i_install')['examples'].remove('زلزلاخ قسطی')
    w = bot.reg_warn(); assert 'زلزلاخ قسطی' in w and 'عوض کرد' in w
    assert bot.reg_warn() == ''                          # همان خرابی دوباره هشدار نمی‌دهد
    await bot.db.close()
try:
    asyncio.run(run()); print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]


def test_speed_typing_loop_and_latency():
    """سرعت تلگرام: «در حال نوشتن…» تا رسیدن جواب مغز مرکزی تکرار می‌شود و زمان جواب برای گزارش صبح ثبت می‌شود."""
    code = r"""
import asyncio, os, sys
os.environ.update(BOT_TOKEN='0:x', ADMIN_ID='1'); os.environ.pop('BOT_PLATFORM', None)
sys.path.insert(0, %r)
import bot
acts = []
class B:
    async def send_chat_action(self, chat_id, action): acts.append(action)
async def run():
    stop = asyncio.Event()
    t = asyncio.create_task(bot._keep_typing(B(), 5, stop, every=0.05))
    await asyncio.sleep(0.18); stop.set(); await t
    n = len(acts); assert n >= 3, acts
    await asyncio.sleep(0.1); assert len(acts) == n          # بعد از جواب دیگر نمی‌فرستد
asyncio.run(run())
for v in (0.4, 0.6, 0.8, 1.0, 9.0): bot.note_latency(v)
st = bot.latency_stats(); assert st['n'] == 5 and st['median'] == 0.8 and st['p90'] == 9.0
print('OK')
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_product_search_survives_owner_made_price_answer(tmp_path):
    """صاحب فروشگاه برای «قیمت» جواب خودش را ساخته و نیت پیش‌فرض i_price کاشته نشده: «xs» و «زیر ۸۰» باز هم جستجوی کالاست
    (۱ دی ۱۴۰۵: روی سرور همه‌ی این پیام‌ها «متوجه نشدم» می‌گرفتند)."""
    import json
    code = ("import os,sys,json; os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1');"
            f"sys.path.insert(0,{str(TG)!r}); import bot as B;"
            "D=[{**d,'enabled':True,'_seed':B._seed_snapshot(d)} for d in B.DEFAULT_INTENTS if d['id']!='i_price'];"
            "D.append({'id':'b1','keys':['قیمت','لیست قیمت'],'answer':'لیست قیمت امروز','enabled':True,'hits':1});"
            "json.dump(D,open('own.json','w'),ensure_ascii=False); sys.stdout.flush(); os._exit(0)")
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True, timeout=60)
    msgs = ["xs", "لیست", "13 نرمال", "زیر 80", "سفید", "هفت پلاس", "آیفون ۱۳ دارید", "۱۴ پرو مکس"]
    (tmp_path / "q.json").write_text(json.dumps([[m, 1] for m in msgs], ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, "tools/answer_check.py", "scan", str(tmp_path / "q.json"), "--faq", str(tmp_path / "own.json")],
                       cwd=TG, capture_output=True, text=True, timeout=60)
    assert f"{len(msgs)}/{len(msgs)}" in r.stdout and "catalog" in r.stdout, r.stdout + r.stderr[-1500:]
