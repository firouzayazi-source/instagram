"""آموزش یک‌باره‌ی مغز آفلاین با هوش مصنوعی (۱۲ آذر ۱۴۰۵؛ app/teach.py).

پیشنهادها صفحه‌به‌صفحه برای تأیید به ربات تلگرام می‌روند؛ هیچ چیز خودکار اعمال نمی‌شود. با پایتون ‎.venv‎ اجرا شود.

    .venv/bin/python tools/ai_teach.py --dry-run          # فقط نشان می‌دهد چه پیشنهاد می‌شود (هزینه‌ی API دارد)
    .venv/bin/python tools/ai_teach.py                    # صف نفهمیده‌ها + شکل‌های تازه‌ی سؤال‌ها ← تلگرام
    .venv/bin/python tools/ai_teach.py --only backlog     # فقط صف نفهمیده‌ها
    .venv/bin/python tools/ai_teach.py --only paraphrase --per-intent 15
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["backlog", "paraphrase"], default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=400, help="حداکثر سؤال نفهمیده (پرتکرارها اول)")
    ap.add_argument("--per-intent", type=int, default=25)
    a = ap.parse_args(argv)
    from app import db, teach
    db.init()
    try:
        rep = asyncio.run(teach.run(a.only or "all", dry=a.dry_run, limit=a.limit, per_intent=a.per_intent))
    except RuntimeError as e:
        print("❌", e)
        return 1
    k = rep.get("backlog_kinds") or {}
    if a.only != "paraphrase":
        print(f"صف نفهمیده‌ها: {rep['backlog']} پیشنهاد (موضوع آماده {k.get('example', 0)}، جواب تازه {k.get('new_answer', 0)}، "
              f"سؤال نیست {k.get('ignore', 0)})")
    if a.only != "backlog":
        print(f"شکل‌های تازه: {rep['paraphrase']} جمله‌ی سنجیده")
    if a.dry_run:
        for x in rep.get("backlog_items") or []:
            print(f"  [{x['kind']}] {x['q']} ← {x.get('iid') or x.get('answer') or x.get('why')}")
        for g in rep.get("paraphrase_items") or []:
            print(f"  {g['iid']}: " + " | ".join(g["examples"][:6]))
        print("فقط نمایش بود؛ برای فرستادن به تلگرام بی --dry-run اجرا کنید.")
    else:
        print(f"{rep['pages']} صفحه‌ی پیشنهاد برای تأیید به ربات تلگرام رفت.")
    print(f"هزینه‌ی این اجرا: ${rep['cost']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
