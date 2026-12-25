"""میز کار تیم در گروه تلگرام (۴ دی ۱۴۰۵): متن کارت انتظار، فهرست «📥 منتظر جواب» و کمک‌های نمایش. فقط متن می‌سازد؛ فرستادن با bot.py.

صاحب پیج (با عکس): «راحت‌تر و بهتر هم ببینم هم پاسخ بدم». قبلاً برای یک مشتری منتظر دو هشدار جدا می‌آمد، هیچ‌کدام نمی‌گفت
چه پرسیده، و اسم لاتین جمله را به‌هم می‌ریخت («mahdi دقیقه است منتظر ۱۵»)."""
import html

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
fa = lambda n: str(n).translate(_FA)  # noqa: E731
RLM, FSI, PDI = "\u200f", "\u2068", "\u2069"


def name(x, limit=30):
    """اسم مشتری، جدا از جهت جمله: اسم لاتین یا ایموجی ترتیب کلمه‌های فارسی را عوض نمی‌کند."""
    x = " ".join(str(x or "").split()) or "مشتری"
    return f"{FSI}{html.escape(x[:limit])}{PDI}"


def age(mins):
    """سن انتظار، پله‌ای: پیام ثابت هر دقیقه ویرایش نشود."""
    mins = max(0, int(mins))
    if mins < 5:
        return "تازه"
    if mins < 60:
        return f"{fa(mins // 5 * 5)} دقیقه"
    if mins < 1440:
        return f"{fa(mins // 60)} ساعت"
    return f"{fa(mins // 1440)} روز"


def light(mins, limit=15):
    return "🔴" if mins >= (limit or 15) else "🟡"


def one_line(t, limit=90):
    t = " ".join(str(t or "").split())
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"


def wait_card(who, mins, question="", phones="", acked=False, limit=15):
    """کارت انتظار در تاپیک خود مشتری؛ یکی، و سر جایش به‌روز می‌شود."""
    out = [f"{RLM}{light(mins, limit)} <b>منتظر جواب شماست</b> · {age(mins)}", f"{RLM}👤 {name(who)}"]
    if question:
        out += ["", f"{RLM}❓ <b>«{html.escape(one_line(question, 300))}»</b>"]
    if phones:
        out.append(f"{RLM}📱 {html.escape(phones)}")
    out += ["", f"{RLM}✍️ همین‌جا بنویسید تا برایش برود، یا یکی از جواب‌های آماده را بزنید 👇"]
    if acked:
        out.append(f"{RLM}<i>«پیامتون رسید» برایش رفته است.</i>")
    return "\n".join(out)


def done_card(who, mins, how="جواب داده شد"):
    return f"{RLM}✅ <b>{how}</b> · {name(who)}" + (f" · بعد از {age(mins)}" if mins >= 5 else "")


def board(rows, limit=15, now=""):
    """rows: [(اسم، دقیقه، سؤال)] قدیمی‌ترین اول."""
    if not rows:
        return f"{RLM}📥 <b>منتظر جواب</b>\n\n{RLM}✅ کسی منتظر نیست."
    out = [f"{RLM}📥 <b>{fa(len(rows))} نفر منتظر جواب</b>", ""]
    for who, mins, q in rows[:10]:
        out.append(f"{RLM}{light(mins, limit)} <b>{name(who)}</b> · {age(mins)}" + (f"\n{RLM}   «{html.escape(one_line(q, 70))}»" if q else ""))
    if len(rows) > 10:
        out.append(f"{RLM}و {fa(len(rows) - 10)} نفر دیگر")
    return "\n".join(out + ["", f"{RLM}<i>روی اسم بزنید تا گفتگویش باز شود 👇</i>"])


# ── پیگیری مشتری داغی که ساکت شده (۴ دی ۱۴۰۵): متن آماده؛ فقط با لمس تیم می‌رود
def followup_text(first_name, phones, product=""):
    """phones: [(برچسب، قیمت خوانا)] گوشی‌های همین گفتگو که هنوز موجودند. فقط چیزی گفته می‌شود که همین الان درست است."""
    who = " ".join(str(first_name or "").split())[:20]
    hi = f"سلام {who} جان 🌸" if who else "سلام 🌸"
    if len(phones) == 1:
        return f"{hi}\n{phones[0][0]} که پرسیده بودید هنوز موجوده ({phones[0][1]}).\nاقساطش رو براتون حساب کنم؟"
    if phones:
        rows = "\n".join(f"• {n}: {p}" for n, p in phones[:3])
        return f"{hi}\nاین گوشی‌ها که دیدید هنوز موجودن:\n{rows}\nکدوم رو براتون قسطی حساب کنم؟"
    about = f" درباره‌ی {product}" if product else ""
    return f"{hi}\nچند ساعت پیش{about} پرسیده بودید. اگه سؤالی مونده، همین‌جا بنویسید تا راهنمایی‌تون کنم 🙂"


def followup_card(who, hours, why, text):
    return "\n".join([f"{RLM}⏰ <b>مشتری داغ ساکت شده</b> · {fa(hours)} ساعت",
                      f"{RLM}👤 {name(who)}" + (f" · {html.escape(why)}" if why else ""), "",
                      f"{RLM}<b>متن پیشنهادی:</b>", f"<blockquote>{html.escape(text)}</blockquote>",
                      f"{RLM}<i>بدون لمس شما چیزی فرستاده نمی‌شود. برای متن خودتان، همین‌جا بنویسید.</i>"])
