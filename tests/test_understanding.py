"""منظور پشت جمله، کلمه‌ی واقعی در برابر غلط تایپی، و حرف نامربوط (۲ دی ۱۴۰۵)."""
import json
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
