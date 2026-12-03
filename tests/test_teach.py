"""آموزش یک‌باره: دسته‌بندی صف نفهمیده‌ها، شکل‌های تازه‌ی سنجیده، صفحه‌های تأیید در تلگرام، و جواب همکارها در بازبینی شبانه."""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app import ai, brain_engine, db, review, teach
from tests.test_brain_engine import env, tg_data  # noqa: F401

TG = Path(__file__).resolve().parent.parent / "tgbot"


@pytest.fixture
def teach_env(env, monkeypatch, tmp_path):
    monkeypatch.setattr(ai.config, "ANTHROPIC_API_KEY", "x")
    (tmp_path / "faq.json").write_text(json.dumps(brain_engine.intents(), ensure_ascii=False), encoding="utf-8")
    (tmp_path / "unmatched.json").write_text(json.dumps([
        {"text": "قسطی میفروشین یا نه داداش", "count": 3}, {"text": "مصطفی", "count": 1},
        {"text": "تعمیر صفحه هم انجام میدید", "count": 2}], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ai.config, "TG_DATA_DIR", str(tmp_path))
    brain_engine._cache.clear()
    with db.connect() as c:
        ai.save_settings(c, {"enabled": True, "provider": "anthropic", "model": "claude-opus-5-5"})
    return tmp_path


class Fake:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    async def complete(self, model, system, messages, effort, schema=None, hint=None, max_tokens=2048):
        self.calls.append(schema)
        return json.dumps(self.answers.pop(0), ensure_ascii=False), {"input_tokens": 1000, "output_tokens": 200}, "end_turn"


def test_backlog_cleaned(teach_env):
    ai.set_client(Fake([{"items": [
        {"question": "قسطی میفروشین یا نه داداش", "kind": "example", "intent_id": "i_install", "answer": "", "why": "اقساط"},
        {"question": "مصطفی", "kind": "ignore", "intent_id": "", "answer": "", "why": "اسم"},
        {"question": "تعمیر صفحه هم انجام میدید", "kind": "new_answer", "intent_id": "", "answer": "بله، ۲ میلیون تومان", "why": ""},
        {"question": "جمله‌ای که پرسیده نشده", "kind": "ignore", "intent_id": "", "answer": "", "why": ""}]}]), "anthropic")
    with db.connect() as c:
        items = asyncio.run(teach.backlog(c))
        assert c.execute("SELECT COUNT(*) FROM ai_log WHERE channel='teach'").fetchone()[0] == 1
    assert [(x["q"], x["kind"]) for x in items] == [("قسطی میفروشین یا نه داداش", "example"), ("مصطفی", "ignore")]


def test_vet_rejects_known_and_conflicting(teach_env):
    its = teach._intents()
    good = teach.vet(its, "i_install", [
        "شرایط قسطیتون چطوره",            # همین الان فهمیده می‌شود ← زائد
        "آدرس مغازه کجاست",               # موضوع دیگری را محکم می‌گیرد
        "کم کم پول بدم حساب میکنی",       # تازه
        "ماهیانه چقد باید واریز کنم بابتش"])
    assert "شرایط قسطیتون چطوره" not in good and "آدرس مغازه کجاست" not in good
    for p in good:                       # هر چه ماند، با افزوده شدن به موضوع خودش فهمیده می‌شود
        aug = teach._augment(its, "i_install", good)
        assert brain_engine.brain.match(p, aug)[0]["id"] == "i_install"


def test_run_queues_pages(teach_env):
    ai.set_client(Fake([
        {"items": [{"question": "مصطفی", "kind": "ignore", "intent_id": "", "answer": "", "why": "اسم"}]},
        *[{"intents": []} for _ in range(30)]]), "anthropic")
    rep = asyncio.run(teach.run("all"))
    assert rep["backlog"] == 1 and rep["pages"] == 1 and rep["cost"] > 0
    ops = [json.loads(f.read_text(encoding="utf-8")) for f in (teach_env / "inbox").glob("*.json")]
    assert ops[0]["op"] == "teach_suggest" and ops[0]["items"][0]["kind"] == "ignore"


def test_off_without_ai(env):
    with db.connect() as c:
        with pytest.raises(RuntimeError):
            asyncio.run(teach.backlog(c))


def test_staff_answers_in_night_review(teach_env):
    (teach_env / "staff_pairs.json").write_text(json.dumps([
        {"q": "تعمیر هم دارید", "a": "نه فقط فروش داریم", "ts": time.time()},
        {"q": "قدیمی", "a": "x", "ts": time.time() - 3 * 86400}], ensure_ascii=False), encoding="utf-8")
    with db.connect() as c:
        d = review.collect(c)
    assert d["staff_answers"] == [{"question": "تعمیر هم دارید", "staff_answer": "نه فقط فروش داریم"}]


def test_bot_teach_pages(tmp_path):
    code = r"""
import asyncio, os, sys, types
os.environ.setdefault('BOT_TOKEN','0:x'); os.environ.setdefault('ADMIN_ID','1')
sys.path.insert(0, %r)
import bot
class Q:
    def __init__(s, data): s.data = data; s.answers = []
    async def answer(s, t='', **k): s.answers.append(t)
    @property
    def message(s):
        async def edit(*a, **k): pass
        return types.SimpleNamespace(edit_text=edit)
async def run():
    await bot.init_db(); await bot.load_faq(); await bot.load_unmatched(); await bot.load_settings()
    await bot.log_unmatched('مصطفی')
    tok, p = bot.teach_store({"title": "t", "page": 1, "pages": 1, "items": [
        {"q": "مصطفی", "kind": "ignore", "why": "اسم"},
        {"q": "کم کم بدم", "kind": "examples", "iid": "i_install", "examples": ["کم کم پول بدم حساب میکنی", "ماهیانه واریز کنم"]},
        {"q": "x", "kind": "examples", "iid": "ناموجود", "examples": ["a b"]}]})
    assert len(p["items"]) == 2 and 'سؤال نیست' in bot.teach_text(p)
    await bot.teach_callback(Q(f"tc_all_{tok}"), f"tc_all_{tok}")
    assert all(x["st"] == "ok" for x in p["items"])
    assert not any(u["text"] == 'مصطفی' for u in bot.unmatched)
    assert 'ماهیانه واریز کنم' in bot.faq_item('i_install')['examples']
    await bot.staff_pair_add('تعمیر دارید', 'نه')
    assert bot.json.load(open('staff_pairs.json', encoding='utf-8'))[-1]['a'] == 'نه'
    await bot.db.close()
try:
    asyncio.run(run()); print('OK', flush=True)
except BaseException:
    import traceback; traceback.print_exc(); sys.stderr.flush()
os._exit(0)
""" % str(TG)
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert "OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


CREDIT = ("400 Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade "
          "or purchase credits. (request_id: req_x, path: /v1/messages)")


def test_plain_errors_and_credit_alert(teach_env):
    assert "شارژ" in ai.plain_error(RuntimeError(CREDIT))
    assert "نامعتبر" in ai.plain_error(RuntimeError("401 invalid x-api-key"))
    assert "شلوغ" in ai.plain_error(RuntimeError("529 overloaded_error"))
    assert ai.plain_error(ValueError("something odd")).startswith("ValueError: something odd")

    class Broke:
        async def complete(self, *a, **k):
            raise RuntimeError(CREDIT)
    ai.set_client(Broke(), "anthropic")
    with db.connect() as c:
        with pytest.raises(RuntimeError, match="شارژ"):
            asyncio.run(teach.backlog(c))
        with pytest.raises(RuntimeError):
            asyncio.run(teach.backlog(c))
    notes = [json.loads(f.read_text(encoding="utf-8")) for f in (teach_env / "notify").glob("*.json")]
    assert len(notes) == 1 and "اعتبار" in notes[0]["text"] and notes[0]["to"] == "owner"     # یک بار در ۱۲ ساعت


def test_night_review_records_plain_error(teach_env):
    class Broke:
        async def complete(self, *a, **k):
            raise RuntimeError(CREDIT)
    ai.set_client(Broke(), "anthropic")
    with db.connect() as c:
        c.execute("INSERT INTO ai_log(created_at,channel,user_id,input,action,status,is_test) "
                  "VALUES (strftime('%s','now'),'dm','u1','سلام','reply','sent',0)")
        assert asyncio.run(review.run(c, force=True)) is None
        assert "شارژ" in db.kv_get(c, "night_review_error")
