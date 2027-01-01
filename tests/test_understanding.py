"""منظور پشت جمله، کلمه‌ی واقعی در برابر غلط تایپی، و حرف نامربوط (۲ دی ۱۴۰۵)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

TG = Path(__file__).resolve().parents[1] / "tgbot"
sys.path.insert(0, str(TG))
import brain  # noqa: E402
import catalog  # noqa: E402
import concepts  # noqa: E402
import lexicon  # noqa: E402

INTENTS = [{"id": "i_payment", "keys": ["پرداخت", "نقد", "شبا"]}, {"id": "i_price", "keys": ["قیمت", "چقدر", "چند حساب میکنید"]},
           {"id": "i_install", "keys": ["قسط", "چک"]}, {"id": "i_tradein", "keys": ["میخرید", "تعویض"]},
           {"id": "i_other", "keys": ["ایرپادز"]}, {"id": "i_hours", "keys": ["باز"]}, {"id": "i_genuine", "keys": ["اصل"]},
           {"id": "i_return", "keys": ["مرجوع"]}, {"id": "i_stock", "keys": ["دارید"]}]


@pytest.mark.parametrize("w", ["ندارم", "نداره", "نخورده", "ساله", "بشم", "بخورم", "بیکارم", "قطع", "میزنی", "ایراد", "برمیداشتی"])
def test_real_words_are_never_corrected(w):
    assert lexicon.known(w) and brain.spell(w, INTENTS) == w


@pytest.mark.parametrize("w,fixed", [("گارنتی", "گارانتی"), ("قیمط", "قیمت")])
def test_real_typos_still_corrected(w, fixed):
    assert not lexicon.known(w) and brain.spell(w, INTENTS) == fixed


@pytest.mark.parametrize("text,want", [
    ("پولشو یه جا ندارم چه راهی هست", "i_install"), ("شبا هم هستین یا زود میبندین", "i_hours"),
    ("گوشیا رو قبل فروش چک میکنید", "i_genuine"), ("موبایلم رو میخوام نقد کنم", "i_tradein"),
    ("گوشی خودمو بیارم چند حساب میکنید", "i_tradein"), ("اگه یه هفته بعد دیدم ایراد داره تکلیفم چیه", "i_return"),
    ("با چک میشه خرید", "i_install"), ("میخری", "i_tradein"),
    ("موتور هم میخری", None), ("چقدر دلم گرفته امروز", None)])
def test_meaning(text, want):
    assert (brain.match(text, INTENTS)[0] or {}).get("id") == want


def test_owner_answer_beats_concepts():
    mine = {"id": "f_12", "keys": ["یه جا ندارم"]}
    assert brain.match("پولشو یه جا ندارم چه راهی هست", INTENTS + [mine])[0] is mine
    off = [dict(x, enabled=x["id"] != "i_install") for x in INTENTS]        # موضوعی که صاحب فروشگاه خاموش کرده
    assert (brain.match("پولشو یه جا ندارم چه راهی هست", off)[0] or {}).get("id") != "i_install"


def test_owner_made_topic_without_default_intent():
    mine = {"id": "f_9", "keys": ["اقساط"]}
    its = [x for x in INTENTS if x["id"] != "i_install"] + [mine]
    assert brain.match("پولشو یه جا ندارم چه راهی هست", its)[0] is mine


OWNER = [{"id": "bT", "keys": ["گوشی کارکرده میخرید", "معاوضه"], "answer": "کارشناسی"}, {"id": "bP", "keys": ["قیمت"], "answer": "سایت"}]


@pytest.mark.parametrize("faq,want", [
    ([{"id": "bI", "keys": ["شرایط اقساط", "خرید قسطی"], "answer": "شرایط ما"}], "bI"),       # جواب خود صاحب فروشگاه
    ([], "i_install"),                                                                        # هیچ: متن زنده‌ی بخش «شرایط اقساط»
    ([{"id": "i_install", "keys": ["قسط"], "action": "section:3", "enabled": False}], None),  # خاموشش کرده
    ([{"id": "bQ", "keys": ["چک برگشتی", "رنگ چک", "دسته چک گم شده", "مهلت چک"], "answer": "نه"}], "i_install")])
def test_server_without_default_intents(faq, want):
    """روی سرور بسیاری از نیت‌های پیش‌فرض نیستند؛ «پولشو یکجا ندارم» آن‌جا «متوجه نشدم» می‌گرفت."""
    its = brain.with_sections(OWNER + faq, lambda k: k == "3")
    for text in ("پولشو یکجا ندارم", "پولش رو یکجا ندارم", "قسط"):
        assert (brain.match(brain.spell(text, its), its)[0] or {}).get("id") == want
    assert brain.match("موبایلم رو میخوام نقد کنم", its)[0]["id"] == "bT"


def test_scan_uses_the_servers_own_settings(tmp_path):
    """سنجش نباید نیت‌های پیش‌فرضی را که سرور ندارد خودش اضافه کند."""
    (tmp_path / "faq.json").write_text(json.dumps(OWNER, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "settings.json").write_text(json.dumps({"assistant_seed_v": 999, "secret": "x"}), encoding="utf-8")
    (tmp_path / "q.json").write_text(json.dumps([["گارانتی دارید", 1]], ensure_ascii=False), encoding="utf-8")
    out = subprocess.run([sys.executable, "tools/answer_check.py", "scan", str(tmp_path / "q.json"), "--faq", str(tmp_path / "faq.json")],
                         cwd=TG, capture_output=True, text=True, timeout=60).stdout
    assert "i_warranty" not in out


REVIVE = """
import asyncio, json, os, sys
sys.path.insert(0, sys.argv[1])
import logging; logging.disable(logging.CRITICAL)
import bot as B
async def go():
    await B.init_db(); await B.load_settings(); await B.load_faq()
    ids = [x["id"] for x in B.faq]
    B.faq[:] = [x for x in B.faq if x["id"] != "i_invite"]          # حذف دستی بعد از برگشت
    await B.save_faq(); B.settings["assistant_seed_v"] = 0; await B.save_settings()
    await B.load_faq()
    print(json.dumps([ids, [x["id"] for x in B.faq], B.settings.get("assistant_ids")]))
asyncio.run(go()); sys.stdout.flush(); os._exit(0)
"""


def _revive(tmp_path, faq, seen):
    (tmp_path / "faq.json").write_text(json.dumps(faq, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "settings.json").write_text(json.dumps({"assistant_seed_v": 20, "assistant_seeded": True, "assistant_ids": seen}), encoding="utf-8")
    env = {**os.environ, "BOT_TOKEN": "0:x", "ADMIN_ID": "1"}
    out = subprocess.run([sys.executable, "-c", REVIVE, str(TG)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out.strip().splitlines()[-1])


def test_lost_topics_come_back_once(tmp_path):
    seen = sorted(set(re.findall(r'"id":"(i_\w+)"', (TG / "bot.py").read_text(encoding="utf-8"))))
    mine = [{"id": "bP", "keys": ["قیمت"], "answer": "قیمت در سایت", "enabled": True}, {"id": "i_photo", "keys": ["عکس"], "answer": "متن خودم", "enabled": True}]
    first, second, _ = _revive(tmp_path, mine, seen)
    assert {"i_install", "i_warranty", "i_address", "i_shipping", "bP"} <= set(first)
    assert "i_price" not in first                         # صاحب فروشگاه برای «قیمت» جواب خودش را دارد
    saved = {x["id"]: x for x in json.loads((tmp_path / "faq.json").read_text(encoding="utf-8"))}
    assert saved["i_photo"]["answer"] == "متن خودم" and saved["bP"]["answer"] == "قیمت در سایت"
    assert "i_invite" not in second                       # حذف دستی بعد از آن محترم است
    assert json.loads((tmp_path / "faq.before-revive.json").read_text(encoding="utf-8")) == mine


def test_a_few_deleted_topics_stay_deleted(tmp_path):
    ids = sorted(set(re.findall(r'"id":"(i_\w+)"', (TG / "bot.py").read_text(encoding="utf-8"))))
    keep = [{"id": i, "keys": [f"کلید{n}"], "answer": "x", "enabled": True} for n, i in enumerate(ids) if i not in ("i_tradein", "i_android")]
    first, _, _ = _revive(tmp_path, keep, ids)
    assert "i_tradein" not in first and "i_android" not in first


def test_default_answers_match_the_owners_facts():
    """متن‌هایی که صاحب پیج ۲ دی ۱۴۰۵ تأیید یا اصلاح کرد."""
    code = "import os,sys,json;sys.path.insert(0,sys.argv[1]);import bot as B;print(json.dumps({d['id']:d.get('answer','') for d in B.DEFAULT_INTENTS}));sys.stdout.flush();os._exit(0)"
    out = subprocess.run([sys.executable, "-c", code, str(TG)], env={**os.environ, "BOT_TOKEN": "0:x", "ADMIN_ID": "1"},
                         capture_output=True, text=True, timeout=60).stdout
    a = json.loads(out.strip().splitlines()[-1])
    assert "دیجی‌پی" in a["i_payment"] and "دیجی‌پی" in a["i_snapppay"] and not any("اسنپ" in x for x in a.values())
    assert "کارکرده‌ها ۷ روز مهلت تست" in a["i_return"] and "گارانتی شرکتی" in a["i_return"]
    assert not [i for i, x in a.items() if "عزیز" in x]          # ممنوع صاحب پیج (docs/voice)
    assert "فیروز ایازی" in a["i_owner"] and "سید" not in a["i_owner"]


def test_catalog_word_is_not_a_prefix_of_another():
    assert "variant" not in catalog.parse("ساعت پرواز تهران مشهد کیه") and "acc" not in catalog.parse("قابل شما رو نداره")


@pytest.mark.parametrize("text,want", [("ایفون", True), ("یه ایفون میخوام", True), ("یه ایفون 13 مکس با شرایطی که گفتم", True),
                                       ("ایفونم رو", False), ("گوشیمو", False), ("مناسب ایفون 17", False)])
def test_bare_iphone_shows_phones_not_accessories(text, want):
    never = re.compile(r"(?!)")          # بی کمک «دارید/قیمت/لیست»
    assert catalog.wants_catalog(text, catalog.parse(text), None, never, never) is want


def test_budget_in_words():
    q = catalog.parse("بیست میلیون")
    assert q["min"] < 20_000_000 < q["max"]


def test_concept_ids_exist():
    src = (TG / "bot.py").read_text(encoding="utf-8")
    assert not [i for i, *_ in concepts.RULES if f'"{i}"' not in src]


def test_hard_phrases_do_not_regress(tmp_path):
    """جمله‌های سخت دسته‌های ۱ تا ۴: جواب اشتباه نزدیک صفر بماند (سپردن به همکار غلط نیست)."""
    rows = [ln.rstrip("\n").split("\t") for n in ("", "2", "3", "4")
            for ln in (TG / f"tests/hard_paraphrases{n}.tsv").read_text(encoding="utf-8").splitlines() if ln and ln[0] != "#"]
    q = tmp_path / "q.json"
    q.write_text(json.dumps([[t, 1] for t, _ in rows], ensure_ascii=False), encoding="utf-8")
    out = subprocess.run([sys.executable, "tools/answer_check.py", "scan", str(q)], cwd=TG, capture_output=True, text=True, timeout=60).stdout
    got, cur = {}, ""
    for ln in out.splitlines():
        if m := re.match(r"── (\S+)", ln):
            cur = m[1]
        elif m := re.match(r"\s+×\d+\s+(.*)", ln):
            got[m[1].strip()] = cur
    safe = {"unknown", "dym", "human", "smalltalk"}
    wrong = [(t, w, got.get(t.strip())) for t, w in rows if got.get(t.strip()) not in safe | set(w.split("|"))]
    right = sum(got.get(t.strip()) in w.split("|") for t, w in rows if w != "NONE")
    assert len(wrong) <= 4, wrong
    assert right >= 0.93 * sum(w != "NONE" for _, w in rows)


def test_hesitant_goodbye_and_number_words():
    import brain
    for t in ("باشه فک کنم خبر میدم", "فکرامو بکنم خبرت میکنم", "مشورت کنم خبر میدم"):
        assert "later" in brain.smalltalk(t)[0], t
    for t in ("فکر کنم", "فکر کنم باتریش خرابه", "۱۳ اومد خبرم کنید", "خبر", "کی خبر میدید"):
        assert "later" not in brain.smalltalk(t)[0], t
    assert "13" in brain.num_words("سیزده دارید")
    for t in ("ساعت یازده دارید", "یازده دارم"):
        assert "11" not in brain.num_words(t), t


def test_health_book_comes_from_the_product_page_and_survives_a_failed_page():
    import asyncio
    li = '<li class="is-ok"><span>%s</span><b><svg viewBox="0"><path d="M5"/></svg>%s</b></li>'
    page = '<section class="stl-hc" aria-label="x"><ul>' + li % ("باتری", "تعویض شده — بدون پیغام") + li % ("تاچ", "سالم") + "</ul></section>" + li % ("بیرون", "نه")
    assert catalog.health_book(page) == {"باتری": "تعویض شده — بدون پیغام", "تاچ": "سالم"}
    assert catalog.health_book("<p>دفترچه ندارد</p>") is None and catalog.health_book("") is None

    def phone(i, link=catalog.SITE + "/product/x"):
        return {"id": i, "name": "آیفون 13", "price": 1, "stock": True, "used": True, "model": "13", "link": link, "attrs": {}}
    calls = []

    class Client:
        ok = True

        async def get(self, url, **k):
            calls.append(url)
            if not self.ok:
                raise OSError("down")
            return type("R", (), {"text": page, "raise_for_status": lambda s: None})()
    old, c = catalog.items, Client()
    try:
        first = asyncio.run(catalog.add_health([phone(1), phone(2, "https://other.example/x")], c))
        assert first[0]["health"]["باتری"].startswith("تعویض") and len(calls) == 1      # فقط صفحه‌ی خود سایت
        catalog.items = first
        assert asyncio.run(catalog.add_health([phone(1)], c))[0]["health"] and len(calls) == 1      # تا یک ساعت دوباره نمی‌خواند
        c.ok = False
        assert asyncio.run(catalog.add_health([phone(1)], c, every=0))[0]["health"]["تاچ"] == "سالم"
    finally:
        catalog.items = old
