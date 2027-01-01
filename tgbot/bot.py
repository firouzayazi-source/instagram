import os, re, json, time, random, asyncio, logging, aiosqlite, jdatetime, pytz, zipfile, io, html, secrets, traceback, hashlib
from datetime import datetime, timedelta
import aiofiles, types
import appleid     # لینک ربات اپل‌آیدی از تنظیمات منو
import brain       # موتور فهم پیام — بدون هیچ API بیرونی
import specs       # مشخصات فنی آیفون‌ها (مقایسه)
import apple_db    # دانشنامه‌ی همه‌ی محصولات اپل (مشخصات، رنگ، حافظه، سال)
import tradein     # تخمین اولیه‌ی قیمت گوشی کارکرده‌ی مشتری با جدول صاحب فروشگاه
import profanity   # تشخیص فحش و توهین
import advice      # راهنمای آفلاین خرید و مشکل‌های رایج (مشترک با اینستاگرام)
import desk        # متن کارت انتظار و فهرست «منتظر جواب» در گروه تیم
import focus       # موضوع گفتگو: گوشی‌هایی که حرفشان است (مشترک با اینستاگرام)
import dialog      # موقعیت‌ها و سؤال‌های ادامه‌دار (مشترک با اینستاگرام)
import catalog     # لیست کالای زنده از سایت (stland.ir)
import sitepages   # صفحه‌ها و نوشته‌های سایت برای جواب آفلاین (به‌جز کالا)
from telegram import (Update, ReplyKeyboardMarkup, ReplyKeyboardRemove, InlineKeyboardMarkup,
                      InlineKeyboardButton, BotCommand, BotCommandScopeChat,
                      BotCommandScopeDefault, WebAppInfo)
from telegram.error import Forbidden, BadRequest, Conflict, NetworkError
from telegram.ext import (ApplicationBuilder, ApplicationHandlerStop, CommandHandler,
                           MessageHandler, CallbackQueryHandler, ContextTypes, TypeHandler, filters)

os.environ.pop("HTTP_PROXY", None); os.environ.pop("HTTPS_PROXY", None)
os.environ.pop("ALL_PROXY", None); os.environ["NO_PROXY"] = "*"

def _env(name):
    v = (os.environ.get(name) or "").strip()
    if not v:
        raise SystemExit(
            f"❌ متغیر محیطی {name} تنظیم نشده است.\n"
            f"   فایل .env کنار bot.py را بسازید و مقداردهی کنید:\n"
            f"       BOT_TOKEN=...\n"
            f"       ADMIN_ID=...\n"
            f"   (در systemd باید EnvironmentFile=/opt/telegram-bot/.env باشد)")
    return v

# همین کد ربات «بله» هم هست (۲۸ آبان ۱۴۰۵): BOT_PLATFORM=bale، با توکن و مدیرهای جدا و پوشه‌ی داده‌ی جدا.
# API بله همان شکل API تلگرام است؛ فقط نشانی سرورش فرق می‌کند. تاپیک ندارد، پس کارت‌ها به چت مدیرها می‌رود.
PLATFORM = (os.environ.get("BOT_PLATFORM") or "telegram").strip().lower()
IS_BALE = PLATFORM == "bale"
CORE_CHANNEL = "bale" if IS_BALE else "telegram"     # برای /internal/* هسته
ORDER_CHANNEL = "bale" if IS_BALE else "tg"          # ستون channel در سفارش‌ها و پرونده‌ی مشتری
LINK_HOST = "ble.ir" if IS_BALE else "t.me"
TOKEN = _env("BALE_BOT_TOKEN" if IS_BALE else "BOT_TOKEN")
# ADMIN_ID می‌تواند یک آیدی باشد یا چند آیدی جداشده با کاما.
# اولین آیدی «مالک» است: تنها کسی که مدیر اضافه/کم می‌کند و بک‌آپ را
# بازمی‌گرداند. بقیه فقط به پنل دسترسی دارند.
try:
    _ADMIN_ENV = [int(x) for x in re.split(r"[,\s]+", _env("BALE_ADMIN_ID" if IS_BALE else "ADMIN_ID").strip()) if x]
except ValueError:
    raise SystemExit("❌ ADMIN_ID باید عدد باشد (آیدی عددی تلگرام، نه یوزرنیم).\n"
                     "   برای چند مدیر با کاما جدا کنید:  ADMIN_ID=11111111,22222222")
if not _ADMIN_ENV:
    raise SystemExit("❌ ADMIN_ID خالی است.")
OWNER_ID = _ADMIN_ENV[0]     # مالک — مقصد بک‌آپ و گزارش خطا
_admins: set = set(_ADMIN_ENV)
_admins_extra: list = []     # مدیرهای افزوده‌شده از پنل (admins.json)

def is_admin(uid) -> bool: return uid in _admins
def is_owner(uid) -> bool: return uid == OWNER_ID
def admin_ids() -> list:
    """مالک همیشه اول فهرست."""
    return sorted(_admins, key=lambda x: (x != OWNER_ID, x))
DATA_FILE = "data.json"; DB_FILE = "users.db"; BANNER_FILE = "banner.json"
WORKHOURS_FILE = "workhours.json"; BUTTONS_FILE = "buttons.json"
MENU_FILE = "menu.json"; BACKUPS_FILE = "backups.json"; PLACES_FILE = "places.json"
SETTINGS_FILE = "settings.json"; STATS_FILE = "stats.json"
ADMINS_FILE = "admins.json"; BROADCAST_FILE = "broadcast.json"
FAQ_FILE = "faq.json"; UNMATCHED_FILE = "unmatched.json"
PAGES_FILE = "pages.json"; TOPICS_FILE = "topics.json"
SITE_PAGES_FILE = "site_pages.json"   # صفحه‌ها و نوشته‌های سایت (sitepages.py)
CATALOG_FILE = "catalog.json"  # آخرین لیست کالای سایت — اگر سایت موقتاً در دسترس نبود
LEARN_FILE = "learn.json"      # آنچه دستیار خودش یاد گرفته (با امکان پس‌گرفتن)
# ── یک دانش برای همه‌ی ربات‌ها (۲۹ آبان ۱۴۰۵): ربات بله دانش و متن‌ها را از پوشه‌ی ربات تلگرام می‌خواند
# (همان جایی که مغز اینستاگرام هم می‌خواند)، پس هر چه در تلگرام یا پنل وب اضافه شود یا ربات یاد بگیرد، هر سه
# پلتفرم همان را جواب می‌دهند. بله فقط می‌خواند و هر دقیقه تغییرها را بار می‌کند؛ هرگز در آن فایل‌ها نمی‌نویسد
# (دو برنامه که یک فایل JSON را بازنویسی کنند، تغییرهای هم را پاک می‌کنند). مشتری‌ها، مدیرها، تنظیمات و بنرها جدا می‌مانند.
KNOWLEDGE_DIR = (os.environ.get("KNOWLEDGE_DIR") or (os.path.join("..","telegram") if IS_BALE else "")).strip()
SHARED_FILES: set = set()
if KNOWLEDGE_DIR:
    FAQ_FILE, LEARN_FILE, DATA_FILE, WORKHOURS_FILE, MENU_FILE, PLACES_FILE, PAGES_FILE, BUTTONS_FILE = (
        os.path.join(KNOWLEDGE_DIR, f) for f in (FAQ_FILE, LEARN_FILE, DATA_FILE, WORKHOURS_FILE, MENU_FILE,
                                                 PLACES_FILE, PAGES_FILE, BUTTONS_FILE))
    SHARED_FILES = {FAQ_FILE, LEARN_FILE, DATA_FILE, WORKHOURS_FILE, MENU_FILE, PLACES_FILE, PAGES_FILE, BUTTONS_FILE}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ── محافظت از توکن در لاگ‌ها
# httpx هر درخواست را در سطح INFO لاگ می‌کند و توکن داخلِ خودِ URL است:
#   "HTTP Request: POST https://api.telegram.org/bot<TOKEN>/getMe"
# یعنی توکن با متن ساده در journalctl می‌نشست و با هر کپی‌کردن لاگ بیرون
# می‌رفت. هرکس آن رشته را داشته باشد کنترل کامل ربات را دارد.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("telegram.ext.Application").setLevel(logging.INFO)

class _RedactToken(logging.Filter):
    """تور ایمنی: اگر توکن از هر مسیر دیگری (خطا، traceback، کتابخانه‌ی
    ناشناس) به لاگ راه پیدا کرد، جایش ‹توکن› نوشته می‌شود."""
    def filter(self, record):
        try:
            msg = record.getMessage()
            if TOKEN and TOKEN in msg:
                record.msg = msg.replace(TOKEN, "‹توکن پنهان شد›"); record.args = ()
        except Exception:
            pass
        return True

for _h in logging.getLogger().handlers:
    _h.addFilter(_RedactToken())

logger = logging.getLogger(__name__)
IRAN_TZ = pytz.timezone("Asia/Tehran")

# ── زمان
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
# ارقام فارسی/عربی → انگلیسی (کاربر ممکن است شماره را با کیبورد فارسی بنویسد)
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
MONTH_FA = {1:"فروردین",2:"اردیبهشت",3:"خرداد",4:"تیر",5:"مرداد",6:"شهریور",
            7:"مهر",8:"آبان",9:"آذر",10:"دی",11:"بهمن",12:"اسفند"}
DAY_FA   = {"0":"شنبه","1":"یکشنبه","2":"دوشنبه","3":"سه‌شنبه",
            "4":"چهارشنبه","5":"پنجشنبه","6":"جمعه"}

def to_fa(v): return str(v).translate(_FA)

def shamsi_now():
    now = datetime.now(IRAN_TZ); j = jdatetime.datetime.fromgregorian(datetime=now)
    return f"{to_fa(j.day)} {MONTH_FA[j.month]} {to_fa(j.year)} — {to_fa(now.strftime('%H:%M'))}"

def gregorian_now(): return datetime.now(IRAN_TZ).strftime("%Y-%m-%d %H:%M:%S")

# ── منو
MENU_ITEMS = {"1":"🌐 شبکه‌های اجتماعی","2":"🌐 سایت استوک لند",
              "3":"💰 شرایط اقساط","4":"📞 پشتیبانی","5":"📍 آدرس فروشگاه",
              "6":"🔖 دکمه ذخیره ۱","7":"🔖 دکمه ذخیره ۲"}
# پیکربندی منوی اصلی — قابل تغییر از پنل ادمین (menu.json)
# هر آیتم: key (ثابت), label (قابل تغییر), order (ترتیب), enabled (روشن/خاموش)
DEFAULT_MENU = [
    {"key":"1","label":"🌐 شبکه‌های اجتماعی","order":1,"enabled":True,"width":"half"},
    {"key":"2","label":"🌐 سایت استوک لند","order":2,"enabled":True,"width":"half"},
    {"key":"3","label":"💰 شرایط اقساط","order":3,"enabled":True,"width":"half"},
    {"key":"5","label":"📍 آدرس فروشگاه","order":4,"enabled":True,"width":"half"},
    {"key":"workhours","label":"🕐 ساعت کاری","order":6,"enabled":False,"width":"half"},
    {"key":"4","label":"📞 پشتیبانی","order":7,"enabled":True,"width":"half"},
    {"key":"6","label":"🔖 دکمه ذخیره ۱","order":8,"enabled":False,"width":"half"},
    {"key":"7","label":"🔖 دکمه ذخیره ۲","order":9,"enabled":False,"width":"half"},
    {"key":"notify","label":"🔔 اطلاع‌رسانی","order":5,"enabled":True,"width":"half"},
]
menu_cfg = []

# بخش‌های پایه — همیشه هستند و حذف نمی‌شوند
BASE_SECTIONS = {"welcome":"🏠 خوش‌آمدگویی",
                 "workhours":"🕐 ساعت کاری",
                 "1":"🌐 شبکه‌های اجتماعی","2":"🌐 سایت استوک لند",
                 "3":"💰 شرایط اقساط","4":"📞 پشتیبانی","5":"📍 آدرس فروشگاه",
                 "6":"🔖 دکمه ذخیره ۱","7":"🔖 دکمه ذخیره ۲",
                 "notify":"🔔 اطلاع‌رسانی"}
# SECTION_NAMES = پایه + بخش‌های سفارشیِ ادمین (pages.json).
# عمداً همان dict می‌ماند تا همه‌ی کدهایی که SECTION_NAMES[key] یا
# «for k in SECTION_NAMES» می‌زنند بدون تغییر کار کنند.
SECTION_NAMES = dict(BASE_SECTIONS)
pages: list = []          # [{"key":"p_ab12cd34","title":"🛍 محصولات"}]

def is_custom(key): return str(key).startswith("p_")

# موضوع‌های اطلاع‌رسانی — کاربر خودش انتخاب می‌کند از چه چیزی خبردار شود.
# رضایت‌محور: بدون این، هر پیام همگانی برای همه می‌رود و آدم‌ها بلاک می‌کنند.
topics: list = []         # [{"id":"t_ab12","title":"🔔 لیست قیمت تازه"}]
def new_topic_id(): return "t_"+secrets.token_hex(3)
def topic_item(tid): return next((x for x in topics if x["id"]==tid),None)
def new_page_key(): return "p_"+secrets.token_hex(4)

# ── state
responses=None; banners={}; workhours={}; buttons={}; settings={}; stats={}; places={}

DEFAULT_WH = {"enabled":True,"schedule":{
    "0":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "1":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "2":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "3":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "4":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "5":{"open":True,"shifts":[{"from":"11:00","to":"14:00"},{"from":"17:00","to":"22:00"}]},
    "6":{"open":True,"shifts":[{"from":"17:00","to":"23:00"}]}},
    "msg_open":"✅ هم‌اکنون باز است","msg_closed":"🔴 هم‌اکنون بسته است"}
DEFAULT_SETTINGS = {"notify_new_user":True,"store_open":True,"forward_user_msgs":True,
                    "faq_auto":True,        # پاسخ خودکار به سؤال‌های آماده
                    "faq_shortcut":True,    # میان‌بر #کلیدواژه هنگام پاسخ مدیر
                    "log_unmatched":True,   # ثبت سؤال‌هایی که جوابی نداشتند
                    "track_visits":True,    # حافظه‌ی رفتار مشتری (کارت شناخت)
                    "aftersale":True,       # پیگیری یک هفته بعد از تحویل سفارش
                    "visits":True,          # رزرو زمان بازدید حضوری از مغازه
                    "referral":True,        # باشگاه مشتری: لینک دعوت اختصاصی
                    "followup":True,        # پیشنهاد پیگیری مشتری داغی که ساکت شده (فقط با لمس تیم فرستاده می‌شود)
                    "sla_min":15,           # هشدار: پیام بی‌جواب بیش از این چند دقیقه در ساعت کاری (۰ = خاموش)
                    "vision":True,          # فهم عکس مشتری (فقط وقتی کلید هوش مصنوعی در پنل هست)
                    "voice":False,          # فهم ویس (۷ آذر ۱۴۰۵: پیش‌فرض خاموش، به خواست صاحب فروشگاه؛ کلید OpenAI یا Gemini لازم)
                    "demand_weekly":True,   # گزارش «خواستند و نداشتیم» کنار گزارش هفتگی
                    "price_drop":True,      # خبر افت قیمت کالایی که مشتری جزئیاتش را دیده (یک بار، با «دیگه خبر نده»)
                    "morning_brief":True,   # گزارش صبحگاهی ساعت ۹
                    "weekly_digest":True,   # خلاصه‌ی هفته کنار بکاپ جمعه
                    "miniapp":True,         # لینک سایت داخل تلگرام باز شود
                    "assistant":True,       # دستیار هوشمند (موتور داخلی، بدون API)
                    "typing_delay":True,    # «در حال نوشتن…» پیش از جواب
                    "ai_cc_admin":True,     # رونوشت پاسخ‌های دستیار برای مدیرها
                    "profanity_filter":True,  # تذکر به پیام توهین‌آمیز
                    "chat_mode":False}      # روشن = بدون منو، فقط صفحه‌ی چت (پیش‌فرض: منو + دستیار)

# ── helpers
def get_banner(k): banners.setdefault(k,{"file_id":None,"active":False}); return banners[k]
def get_sec_btns(k): buttons.setdefault(k,{"enabled":True,"items":[]}); return buttons[k]
def get_place(k):
    places.setdefault(k,{"lat":None,"lon":None,"title":"","address":"","active":False})
    return places[k]
def get_setting(k): return settings.get(k,DEFAULT_SETTINGS.get(k,True))

def chat_mode():
    """حالت چت: نه منوی پایین، نه دکمه‌ی پیشنهادی — مشتری می‌نویسد و دستیار
    راهنمایی می‌کند. فقط وقتی معنا دارد که دستیار روشن باشد."""
    return bool(get_setting("chat_mode") and get_setting("assistant") and get_setting("faq_auto"))

HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

def valid_shift(sh):
    return bool(HHMM_RE.match(sh.get("from","")) and HHMM_RE.match(sh.get("to","")))

def in_shift(ns, sh):
    """آیا ساعت ns داخل شیفت است؟ شیفت‌های نیمه‌شب‌گذر (۲۲:۰۰ تا ۰۲:۰۰) هم پشتیبانی می‌شوند."""
    if not valid_shift(sh): return False
    f,t = sh["from"], sh["to"]
    if f <= t: return f <= ns <= t          # شیفت عادی
    return ns >= f or ns <= t                # از نیمه‌شب رد می‌شود

def is_open():
    if not get_setting("store_open"): return False
    if not workhours.get("enabled",True): return True
    now=datetime.now(IRAN_TZ); j=jdatetime.datetime.fromgregorian(datetime=now)
    ns=now.strftime("%H:%M")
    # شیفتی که از نیمه‌شب گذشته، متعلق به «دیروز» است
    today=str(j.weekday()); yday=str((j.weekday()-1) % 7)
    sched=workhours.get("schedule",{})
    d=sched.get(today,{})
    if d.get("open",False) and any(in_shift(ns,sh) for sh in d.get("shifts",[])
                                   if sh.get("from","") <= sh.get("to","")):
        return True
    for key in (today,yday):
        dd=sched.get(key,{})
        if not dd.get("open",False): continue
        for sh in dd.get("shifts",[]):
            if sh.get("from","") > sh.get("to","") and in_shift(ns,sh): return True
    return False

def next_open_text():
    """«فردا از ۱۱:۰۰» یا «شنبه از ۱۷:۰۰» — نزدیک‌ترین شیفتی که هنوز نیامده."""
    if not workhours.get("enabled",True): return ""
    now=datetime.now(IRAN_TZ); sched=workhours.get("schedule",{})
    for off in range(0,8):
        d=now+timedelta(days=off)
        j=jdatetime.datetime.fromgregorian(datetime=d)
        day=sched.get(str(j.weekday()),{})
        if not day.get("open",False): continue
        starts=sorted(sh["from"] for sh in day.get("shifts",[]) if valid_shift(sh))
        for st in starts:
            if off==0 and st<=now.strftime("%H:%M"): continue
            when=("امروز" if off==0 else "فردا" if off==1 else DAY_FA.get(str(j.weekday()),""))
            return f"{when} از ساعت {to_fa(st)}"
    return ""

def wh_today_block():
    if not workhours.get("enabled",True): return None
    j=jdatetime.datetime.fromgregorian(datetime=datetime.now(IRAN_TZ))
    wd=str(j.weekday()); day=workhours.get("schedule",{}).get(wd,{})
    lines=[status_line() or "",""]
    lines.append(f"📅 امروز {DAY_FA.get(wd,'')}")
    if not day.get("open"):
        lines.append("امروز تعطیل هستیم.")
    else:
        icons=["🌅","🌇","🌃","🕯"]
        for i,sh in enumerate(day.get("shifts",[])):
            if not valid_shift(sh): continue
            mark="🟢" if in_shift(datetime.now(IRAN_TZ).strftime("%H:%M"),sh) else (icons[i] if i<len(icons) else "🕐")
            lines.append(f"{mark} {to_fa(sh['from'])} تا {to_fa(sh['to'])}")
    return "\n".join(x for x in lines if x is not None).strip()

def wh_full_table():
    rows=[]
    for k,name in DAY_FA.items():
        day=workhours.get("schedule",{}).get(k,{})
        if not day.get("open"): rows.append(f"❌ {name}: تعطیل")
        else:
            sh=" و ".join(f"{to_fa(s['from'])} تا {to_fa(s['to'])}" for s in day.get("shifts",[]))
            rows.append(f"✅ {name}: {sh}")
    return "\n".join(rows)

def new_btn_id():
    """شناسه یکتا — time.time() ثانیه‌ای بود و دو دکمه در یک ثانیه شناسه یکسان می‌گرفتند."""
    return "b" + secrets.token_hex(4)

# طرح‌های مجاز برای دکمه‌های لینک؛ لینک نامعتبر باعث می‌شود تلگرام کل پیام
# آن بخش را رد کند و بخش برای همه کاربران از کار بیفتد.
# میزبان باید حداقل یک نقطه و یک TLD حرفی داشته باشد، وگرنه چیزی مثل
# «https://سلام» هم قبول می‌شد و دکمه در تلگرام رد می‌شد.
_URL_RE = re.compile(
    r"^https?://"                       # طرح
    r"(?:[^\s:@/]+(?::[^\s@/]*)?@)?"     # user:pass اختیاری
    r"[\w\u0080-\uffff-]+"              # برچسب اول دامنه
    r"(?:\.[\w\u0080-\uffff-]+)*"      # برچسب‌های میانی
    r"\.[A-Za-z\u0080-\uffff]{2,}"      # TLD
    r"(?::\d{1,5})?"                    # پورت اختیاری
    r"(?:[/?#]\S*)?$",                  # مسیر اختیاری
    re.IGNORECASE)

def normalize_url(text):
    """لینک را نرمال و اعتبارسنجی می‌کند. اگر معتبر نبود None برمی‌گرداند."""
    t=(text or "").strip()
    if not t: return None
    if t.startswith(("tg://","mailto:")): return t
    if not t.lower().startswith(("http://","https://")): t="https://"+t
    return t if _URL_RE.match(t) and len(t)<=2048 else None

# ════════════════════════════════════════════════
#  زبان بصری ربات — یک قالب واحد برای همه‌ی پیام‌ها
# ════════════════════════════════════════════════
HR   = "━━━━━━━━━━━━━━━"
CAP_LIMIT  = 1024      # سقف caption عکس در تلگرام
TEXT_LIMIT = 4096      # سقف متن پیام

def esc(t): return html.escape(str(t or ""))

def _fit(t,limit):
    if len(t)<=limit: return t
    cut=t[:limit-2].rsplit("\n",1)[0]
    return (cut or t[:limit-2])+"…"

def build_msg(title,content,sec_key=None,limit=TEXT_LIMIT):
    """قالب استاندارد: عنوان پررنگ، خط جداکننده، متن.

    خروجی HTML است؛ محتوای ادمین escape می‌شود تا کاراکترهایی مثل < پیام را
    نشکنند.
    """
    body=esc(content).strip()
    return _fit(f"<b>{esc(title)}</b>\n{HR}\n{body}" if body else f"<b>{esc(title)}</b>",limit)

def status_line():
    """نوار وضعیت زنده — «الان بازیم یا نه» مهم‌ترین چیزی است که مشتری می‌پرسد."""
    if not get_setting("store_open"): return "🔴 فروشگاه موقتاً بسته است"
    if not workhours.get("enabled",True): return None
    j=jdatetime.datetime.fromgregorian(datetime=datetime.now(IRAN_TZ))
    day=workhours.get("schedule",{}).get(str(j.weekday()),{})
    if is_open():
        now=datetime.now(IRAN_TZ).strftime("%H:%M")
        end=next((sh["to"] for sh in day.get("shifts",[]) if in_shift(now,sh)),None)
        return f"🟢 هم‌اکنون باز هستیم" + (f" · تا {to_fa(end)}" if end else "")
    if not day.get("open"): return "🔴 امروز تعطیل هستیم"
    nxt=next((sh["from"] for sh in day.get("shifts",[]) if sh.get("from","")>datetime.now(IRAN_TZ).strftime("%H:%M")),None)
    return "🔴 هم‌اکنون بسته است" + (f" · بازگشایی {to_fa(nxt)}" if nxt else "")

def progress_bar(v,t,n=8):
    if t==0: return "░"*n
    f=int(n*v/t); return "▓"*f+"░"*(n-f)

_stats_dirty = False
_last_err_report = 0.0      # زمان آخرین گزارش خطا به ادمین
_ERR_REPORT_GAP  = 60.0     # حداقل فاصله بین دو گزارش (ثانیه)

EV_MSG = "_msg"          # کلید ویژه: پیام آزادِ مشتری
EV_ABUSE = "_abuse"      # پیام توهین‌آمیز (برای کارت مشتری)
EV_HOT = "_hot"          # مشتری داغ (برای گزارش صبحگاهی)
EV_MISS = "_miss"        # پیامی که دستیار نفهمید (برای درصد فهم در گزارش هفتگی)

async def record_stat(k,uid=None):
    """شمارنده‌ی کلی (برای آمار) + رویداد شخصی (برای کارت شناخت مشتری)."""
    global _stats_dirty
    stats[k]=stats.get(k,0)+1
    _stats_dirty=True   # فقط flag — بدون disk write
    if uid is not None and get_setting("track_visits"):
        try: await record_event(uid,k)
        except Exception as e: logger.debug(f"record_event: {e}")

async def record_event(uid,key):
    await db.execute("INSERT INTO events(user_id,key,ts) VALUES(?,?,?)",
                     (uid,key,gregorian_now()))
    await db.commit()

# بازه‌های چهارساعته — ۲۴ خط در پیام تلگرام خوانا نیست
HOUR_BUCKETS = [(0,4,"🌙 ۰۰–۰۴"),(4,8,"🌅 ۰۴–۰۸"),(8,12,"☀️ ۰۸–۱۲"),
                (12,16,"🌤 ۱۲–۱۶"),(16,20,"🌇 ۱۶–۲۰"),(20,24,"🌃 ۲۰–۲۴")]

async def busy_hours(days=30):
    """پیام‌های مشتری در هر بازه‌ی ساعتی — «کی باید کنار گوشی باشم».

    ts به وقت تهران و به‌صورت متن ذخیره شده، پس strftime مستقیم همان
    ساعت محلی را می‌دهد و تبدیل منطقه‌ی زمانی لازم نیست.
    """
    async with db.execute(
        "SELECT CAST(strftime('%H',ts) AS INTEGER) h,COUNT(*) c FROM events "
        "WHERE key=? AND ts>=datetime('now',?,'localtime') GROUP BY h",
        (EV_MSG,f"-{days} days")) as c:
        rows=await c.fetchall()
    per_hour={h:n for h,n in rows if h is not None}
    buckets=[(lbl,sum(per_hour.get(h,0) for h in range(a,b))) for a,b,lbl in HOUR_BUCKETS]
    peak=max(per_hour.items(),key=lambda x:x[1])[0] if per_hour else None
    return buckets,peak,sum(per_hour.values())

async def prune_events(days=90):
    await db.execute("DELETE FROM events WHERE ts<datetime('now',?,'localtime')",
                     (f"-{days} days",))
    await db.commit()

async def _stats_flush_loop():
    """هر ۳۰ ثانیه اگر آمار تغییر کرده باشد، ذخیره می‌کند."""
    global _stats_dirty
    while True:
        await asyncio.sleep(30)
        # بدون این try، یک خطای نوشتن (دیسک پر، دسترسی) تسک را می‌کشت و
        # آمار تا ری‌استارت بعدی دیگر ذخیره نمی‌شد — آن هم بی‌صدا
        try:
            if _stats_dirty: await save_stats(); _stats_dirty=False
        except Exception as e: logger.error(f"stats_flush: {e}")

# ── load/save
async def _rj(path,default):
    """خواندن JSON. فایلِ خراب قرنطینه می‌شود تا ذخیره‌ی بعدی رویش ننویسد."""
    try:
        async with aiofiles.open(path,"r",encoding="utf-8") as f:
            return json.loads(await f.read())
    except FileNotFoundError:
        pass                      # اولین اجرا — طبیعی است
    except Exception as e:
        if path in SHARED_FILES:          # فایل ربات دیگر است: قرنطینه‌اش کار ما نیست
            logger.error(f"⚠️ {path} خوانده نشد ({e})"); return default() if callable(default) else default
        # فایل هست ولی خراب است. اگر کاری نکنیم، ذخیره‌ی بعدی محتوای
        # فروشگاه را با پیش‌فرض بازنویسی و برای همیشه نابود می‌کند.
        bad=f"{path}.corrupt"
        try:
            os.replace(path,bad)
            logger.error(f"⚠️ {path} خراب بود ({e}) — به {bad} منتقل شد و پیش‌فرض بارگذاری شد.")
        except Exception as e2:
            logger.error(f"⚠️ {path} خراب است ({e}) و قرنطینه هم نشد: {e2}")
    return default() if callable(default) else default

_wj_locks: dict = {}   # path → قفل؛ دو نوشتن هم‌زمانِ یک فایل یک .tmp مشترک را خراب می‌کردند

async def _wj(path,data):
    """نوشتن اتمیک. در صورت شکست False برمی‌گرداند تا فراخوان بتواند خبر بدهد."""
    if path in SHARED_FILES:      # دانش مشترک فقط از ربات تلگرام و پنل وب نوشته می‌شود
        logger.debug(f"shared (read-only here): {path}"); return True
    tmp=path+".tmp"
    try:
        async with _wj_locks.setdefault(path,asyncio.Lock()):
            async with aiofiles.open(tmp,"w",encoding="utf-8") as f:
                await f.write(json.dumps(data,ensure_ascii=False,indent=2))
            os.replace(tmp,path)   # atomic — اگر crash کند فایل اصلی سالم می‌ماند
        return True
    except Exception as e:
        logger.error(f"write {path}: {e}")
        try: os.unlink(tmp)
        except Exception: pass
        return False

async def load_topics():
    global topics
    d=await _rj(TOPICS_FILE,lambda:None)
    if d is None:
        topics=[{"id":new_topic_id(),"title":"💰 لیست قیمت تازه"},
                {"id":new_topic_id(),"title":"🎁 تخفیف‌ها و پیشنهادها"},
                {"id":new_topic_id(),"title":"✨ محصولات تازه"}]
        await save_topics(); return
    topics=[x for x in d if isinstance(x,dict) and x.get("id") and x.get("title")] \
           if isinstance(d,list) else []

async def save_topics(): return await _wj(TOPICS_FILE,topics)

# ── اشتراک کاربر
async def sub_toggle(uid,tid):
    """برمی‌گرداند: وضعیت تازه (True=مشترک شد)."""
    async with db.execute("SELECT 1 FROM subs WHERE user_id=? AND topic=?",(uid,tid)) as c:
        on=(await c.fetchone()) is not None
    if on: await db.execute("DELETE FROM subs WHERE user_id=? AND topic=?",(uid,tid))
    else:   await db.execute("INSERT OR REPLACE INTO subs(user_id,topic,ts) VALUES(?,?,?)",
                             (uid,tid,gregorian_now()))
    await db.commit()
    return not on

async def user_subs(uid):
    async with db.execute("SELECT topic FROM subs WHERE user_id=?",(uid,)) as c:
        return {r[0] for r in await c.fetchall()}

async def sub_count(tid):
    return await _cnt("SELECT COUNT(*) FROM subs s JOIN users u ON u.user_id=s.user_id "
                      "WHERE s.topic=? AND u.is_blocked=0 AND u.has_left=0",(tid,))

async def load_pages():
    """بخش‌های سفارشی را به SECTION_NAMES تزریق می‌کند تا بقیه‌ی ربات
    (متن، بنر، دکمه، آمار، بک‌آپ) بدون هیچ تغییری با آن‌ها کار کند."""
    global pages
    data=await _rj(PAGES_FILE,list)
    pages=[x for x in data if isinstance(x,dict) and x.get("key") and x.get("title")] \
          if isinstance(data,list) else []
    SECTION_NAMES.clear(); SECTION_NAMES.update(BASE_SECTIONS)
    for pg in pages: SECTION_NAMES[pg["key"]]=pg["title"]
    logger.info(f"pages: {len(pages)} بخش سفارشی")

async def save_pages():
    SECTION_NAMES.clear(); SECTION_NAMES.update(BASE_SECTIONS)
    for pg in pages: SECTION_NAMES[pg["key"]]=pg["title"]
    invalidate_menu_cache()
    return await _wj(PAGES_FILE,pages)

def page_item(key): return next((x for x in pages if x["key"]==key),None)

async def load_data():
    global responses
    responses=await _rj(DATA_FILE,lambda:dict(MENU_ITEMS,welcome="✨ خوش آمدید به ربات استوک لند"))
    if DATA_FILE in SHARED_FILES: _shared_snap["data"]=dict(responses or {})
async def save_data():
    if DATA_FILE in SHARED_FILES:       # ربات بله: متن بخش تغییرکرده از صف پنل به دانش مشترک
        try:
            for k,v in (responses or {}).items():
                if _shared_snap["data"].get(k)!=v: shared_queue({"op":"section_set","key":k,"text":str(v or "")})
        except OSError as e:
            logger.error(f"shared push data: {e}"); return False
        _shared_snap["data"]=dict(responses or {}); return True
    return await _wj(DATA_FILE,responses)

async def load_banners():
    global banners
    banners=await _rj(BANNER_FILE,dict)
    # migration: فرمت قدیمی flat (show_on, caption) → فرمت section-based
    if "show_on" in banners or "caption" in banners:
        old=banners.copy(); banners={}
        for k in SECTION_NAMES:
            if k in old and isinstance(old[k],dict):
                banners[k]=old[k]
        logger.info("banner.json: فرمت قدیمی شناسایی و migrate شد")
        await save_banners()
    for k in SECTION_NAMES: banners.setdefault(k,{"file_id":None,"active":False})
async def save_banners(): await _wj(BANNER_FILE,banners)

async def load_workhours():
    global workhours
    workhours=await _rj(WORKHOURS_FILE,dict)
    if not workhours: workhours=dict(DEFAULT_WH); await save_workhours()
async def save_workhours(): await _wj(WORKHOURS_FILE,workhours)

async def load_buttons():
    global buttons
    buttons=await _rj(BUTTONS_FILE,dict)
    for k in SECTION_NAMES: buttons.setdefault(k,{"enabled":True,"items":[]})
async def save_buttons(): await _wj(BUTTONS_FILE,buttons)

async def load_places():
    global places
    places=await _rj(PLACES_FILE,dict)
async def save_places(): return await _wj(PLACES_FILE,places)

async def load_menu():
    global menu_cfg
    invalidate_menu_cache()
    menu_cfg = await _rj(MENU_FILE, list)
    if not menu_cfg:
        menu_cfg = [dict(m) for m in DEFAULT_MENU]; await save_menu()
    else:
        valid = {d["key"] for d in DEFAULT_MENU} | {p["key"] for p in pages}
        # حذف کلیدهایی که دیگر وجود ندارند (مثلاً catalog از نسخه‌های قبلی)
        # وگرنه دکمه‌ای در منو می‌ماند که هیچ هندلری ندارد.
        dropped = [m["key"] for m in menu_cfg if m.get("key") not in valid]
        if dropped:
            menu_cfg = [m for m in menu_cfg if m.get("key") in valid]
            logger.info(f"menu: دکمه‌های منسوخ حذف شدند → {dropped}")
        # اطمینان از وجود همه کلیدها (اگر نسخه قدیمی بود)
        existing = {m["key"] for m in menu_cfg}
        for d in DEFAULT_MENU:
            if d["key"] not in existing: menu_cfg.append(dict(d))
        for m in menu_cfg:
            m.setdefault("width","half")
        if dropped: await save_menu()
    if not settings.get("_menu_v2"):
        await _menu_v2_migrate()

async def _menu_v2_migrate():
    """یک‌بار: «ساعت کاری» از منو به زیر «آدرس فروشگاه» می‌رود و دکمه‌ی
    ربات اپل آیدی (اگر هست) یک دکمه‌ی پهنِ تهِ منو می‌شود. اگر مدیر بعداً
    از پنل تغییرش دهد، همان می‌ماند."""
    wh=menu_item("workhours")
    if wh: wh["enabled"]=False
    on=[m for m in menu_sorted() if m.get("enabled",True)]
    apple=next((m for m in on if
                re.search(r"اپل\s*آ?یدی|apple\s*id",m.get("label",""),re.I)),None)
    if apple:
        apple["order"]=max(m.get("order",0) for m in menu_cfg)+1
        apple["width"]="full"
    settings["_menu_v2"]=True
    await save_menu(); await save_settings()

async def save_menu():
    invalidate_menu_cache()
    return await _wj(MENU_FILE, menu_cfg)

async def reset_menu():
    global menu_cfg
    menu_cfg=[dict(m) for m in DEFAULT_MENU]
    await save_menu()

def menu_sorted():
    """آیتم‌های منو مرتب‌شده بر اساس order."""
    return sorted(menu_cfg, key=lambda m: m.get("order", 99))

def _menu_texts():
    return {m.get("label","") for m in menu_cfg} | {"❌ لغو عملیات"}

def menu_item(key):
    return next((m for m in menu_cfg if m["key"] == key), None)

def menu_row_partner(key):
    """اگر این دکمه half باشد و در یک ردیف با دکمه half دیگری جفت شده،
    کلید جفتش را برمی‌گرداند؛ وگرنه None. (فقط دکمه‌های فعال)"""
    m = menu_item(key)
    if not m or m.get("width","half")!="half" or not m.get("enabled",True): return None
    items=[x for x in menu_sorted() if x.get("enabled",True)]
    # شبیه‌سازی جفت‌سازی main_menu
    pending=None
    for x in items:
        if x.get("width","half")=="full":
            pending=None
        else:
            if pending:
                if pending["key"]==key: return x["key"]
                if x["key"]==key: return pending["key"]
                pending=None
            else:
                pending=x
    return None

async def load_settings():
    global settings
    settings=await _rj(SETTINGS_FILE,dict)
    if not settings:
        settings=dict(DEFAULT_SETTINGS)
        await save_settings()
    # یک‌بار: منو برمی‌گردد (حالت چت مدتی پیش‌فرض بود). اگر مدیر بعداً خودش
    # حالت چت را روشن کند، همان می‌ماند.
    if not settings.get("_menu_restored"):
        settings["chat_mode"]=False; settings["_menu_restored"]=True
        await save_settings()
    pd_off.clear(); pd_off.update(int(x) for x in settings.get("pd_off") or [] if str(x).lstrip("-").isdigit())
async def save_settings(): await _wj(SETTINGS_FILE,settings)

# ── مدیران
async def load_admins():
    """مدیرهای .env همیشه هستند؛ admins.json فقط مدیرهای افزوده‌شده از پنل است.
    اگر فایل خراب شود، مالک هرگز دسترسی‌اش را از دست نمی‌دهد."""
    global _admins_extra
    data=await _rj(ADMINS_FILE,list)
    _admins_extra=[int(x) for x in data
                   if isinstance(x,(int,str)) and str(x).lstrip("-").isdigit()] if isinstance(data,list) else []
    _admins.clear(); _admins.update(_ADMIN_ENV); _admins.update(_admins_extra)
    logger.info(f"admins: {len(_admins)} مدیر ({len(_admins_extra)} از پنل)")

async def save_admins(): return await _wj(ADMINS_FILE,_admins_extra)

async def add_admin(uid:int):
    if uid in _admins: return False
    _admins_extra.append(uid); _admins.add(uid); await save_admins(); return True

async def del_admin(uid:int):
    """مالک و مدیرهای .env از پنل حذف نمی‌شوند — وگرنه ممکن است کسی
    خودش را از ربات بیرون بیندازد و راه برگشتی نماند."""
    if uid in _ADMIN_ENV: return False
    if uid in _admins_extra: _admins_extra.remove(uid)
    _admins.discard(uid); await save_admins(); return True

async def notify_admins(bot,text,exclude=None,**kw):
    """یک خبر به همه‌ی مدیرها. خطای یک مدیر جلوی بقیه را نمی‌گیرد."""
    sent=0
    for aid in admin_ids():
        if exclude is not None and aid==exclude: continue
        try:
            await bot.send_message(aid,text,**kw); sent+=1
        except Exception as e: logger.debug(f"notify_admins {aid}: {e}")
    return sent
async def load_stats():
    global stats; stats=await _rj(STATS_FILE,dict)
async def save_stats(): await _wj(STATS_FILE,stats)

# ── database
db=None

async def safe_edit(msg,text,**kw):
    # اگر پیام عکس/کپشن دارد، edit_text کار نمی‌کند → پیام را حذف و پیام متنی جدید بفرست
    if getattr(msg,"photo",None) or getattr(msg,"caption",None) is not None:
        try: await msg.delete()
        except Exception: pass
        try: await msg.reply_text(text,**kw); return
        except Exception as e: logger.error(f"safe_edit(photo): {e}"); return
    try: await msg.edit_text(text,**kw)
    except Exception as e:
        if "not modified" in str(e).lower(): return
        try: await msg.reply_text(text,**kw)
        except Exception: logger.error(f"safe_edit: {e}")

async def init_db():
    global db
    db=await aiosqlite.connect(DB_FILE)
    # بهینه‌سازی SQLite — ایمن و سریع‌تر
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA synchronous=NORMAL")   # ایمن با WAL، سریع‌تر از FULL
    await db.execute("PRAGMA cache_size=-8000")     # ۸ مگابایت cache در RAM
    await db.execute("PRAGMA temp_store=MEMORY")    # عملیات موقت در RAM
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,username TEXT,first_name TEXT,
            joined_at TEXT,last_seen TEXT,is_blocked INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS idx_ls ON users(last_seen);
        CREATE TABLE IF NOT EXISTS subs(
            user_id INTEGER,topic TEXT,ts TEXT,
            PRIMARY KEY(user_id,topic));
        CREATE INDEX IF NOT EXISTS idx_sub_t ON subs(topic);
        CREATE TABLE IF NOT EXISTS events(
            user_id INTEGER,key TEXT,ts TEXT);
        CREATE INDEX IF NOT EXISTS idx_ev_u ON events(user_id,ts);
        CREATE INDEX IF NOT EXISTS idx_ev_k ON events(key,ts);
        CREATE TABLE IF NOT EXISTS threads(
            admin_id INTEGER,msg_id INTEGER,user_id INTEGER,ts TEXT,
            PRIMARY KEY(admin_id,msg_id));
        CREATE TABLE IF NOT EXISTS searches(
            ts TEXT,user_id INTEGER,q TEXT,found INTEGER);
        CREATE INDEX IF NOT EXISTS idx_srch_ts ON searches(ts);
        CREATE TABLE IF NOT EXISTS followups(user_id INTEGER PRIMARY KEY,ts TEXT,text TEXT,status TEXT);
        CREATE TABLE IF NOT EXISTS wait_cards(user_id INTEGER PRIMARY KEY,mid INTEGER,at TEXT);
        CREATE TABLE IF NOT EXISTS conv_focus(user_id INTEGER PRIMARY KEY,state TEXT,ts REAL);
        CREATE TABLE IF NOT EXISTS waitlist(
            user_id INTEGER,product TEXT,ts TEXT,
            PRIMARY KEY(user_id,product));
        CREATE INDEX IF NOT EXISTS idx_wl_p ON waitlist(product);
        CREATE TABLE IF NOT EXISTS visits(
            id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,at TEXT,
            status TEXT DEFAULT 'ok',reminded INTEGER DEFAULT 0,ts TEXT);
        CREATE INDEX IF NOT EXISTS idx_vis_at ON visits(at);
        CREATE TABLE IF NOT EXISTS referrals(
            user_id INTEGER PRIMARY KEY,referrer INTEGER,ts TEXT);
        CREATE INDEX IF NOT EXISTS idx_ref_r ON referrals(referrer);
        CREATE TABLE IF NOT EXISTS staff_replies(
            admin_id INTEGER,user_id INTEGER,wait_sec INTEGER,ts TEXT);
        CREATE INDEX IF NOT EXISTS idx_staff_ts ON staff_replies(ts);
        CREATE TABLE IF NOT EXISTS watch(
            user_id INTEGER,pid TEXT,name TEXT,price INTEGER,ts TEXT,notified INTEGER DEFAULT 0,
            PRIMARY KEY(user_id,pid));
        CREATE INDEX IF NOT EXISTS idx_watch_ts ON watch(ts);
    """)
    for sql in ["ALTER TABLE users ADD COLUMN is_blocked INTEGER DEFAULT 0",
                "ALTER TABLE users ADD COLUMN has_left INTEGER DEFAULT 0",
                "ALTER TABLE users ADD COLUMN source TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN open_msg_at TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN reminded INTEGER DEFAULT 0",
                # حافظه‌ی دستیار: آخرین موضوع و محصول، و نیازِ ثبت‌شده در مشاور خرید
                "ALTER TABLE users ADD COLUMN mem_intent TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN mem_product TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN mem_at TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN mem_greet_at TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN mem_profile TEXT DEFAULT ''",
                # مدیری که گفتگو با این مشتری به او سپرده شده (۰ = همه‌ی مدیرها)
                "ALTER TABLE users ADD COLUMN assignee INTEGER DEFAULT 0",
                # تاپیکِ این مشتری در گروه پشتیبانی (۰ = هنوز ندارد)
                "ALTER TABLE users ADD COLUMN topic_id INTEGER DEFAULT 0",
                # تا کِی گفتگو دست همکار است (epoch) — تا با ری‌استارت از دست نرود
                "ALTER TABLE users ADD COLUMN human_until REAL DEFAULT 0"]:
        try: await db.execute(sql)
        except Exception as e:
            # «ستون تکراری» یعنی مهاجرت قبلاً انجام شده — بقیه خطاها واقعی‌اند
            if "duplicate column" not in str(e).lower():
                logger.error(f"مهاجرت دیتابیس ناموفق: {sql} → {e}")
    await db.commit()
    # تست واقعی نوشتن — بهتر است همین‌جا با پیام واضح بمیریم تا اینکه بعداً
    # موقع اولین /start کاربر بترکد و ربات ظاهراً «بی‌صدا» شود
    try:
        await db.execute("CREATE TABLE IF NOT EXISTS _wtest(x INTEGER)")
        await db.execute("DROP TABLE IF EXISTS _wtest")
        await db.commit()
    except Exception as e:
        raise SystemExit(
            f"❌ دیتابیس قابل نوشتن نیست: {e}\n"
            f"   مسیر: {os.path.abspath(DB_FILE)}\n"
            f"   کاربرِ اجراکننده‌ی سرویس باید اجازه نوشتن در این پوشه را داشته باشد\n"
            f"   (SQLite علاوه بر فایل دیتابیس، به نوشتن در خودِ پوشه هم نیاز دارد).\n"
            f"   رفع سریع:  sudo chown -R $(whoami) {os.path.dirname(os.path.abspath(DB_FILE))}")

_seen_uids: dict = {}   # uid → زمان آخرین save_user
_SEEN_TTL  = 300        # 5 دقیقه — اگر اخیراً ذخیره شده، skip کن

async def save_user(u):
    now_ts=time.time()
    if u.id in _seen_uids and now_ts-_seen_uids[u.id]<_SEEN_TTL: return
    now=gregorian_now()
    # یک UPSERT به‌جای INSERT+UPDATE — نصف کردن نوشتن روی مسیر داغ هر پیام.
    # نام ستون‌ها صریح است تا افزودن ستون جدید این کوئری را نشکند.
    await db.execute(
        "INSERT INTO users(user_id,username,first_name,joined_at,last_seen)"
        " VALUES(?,?,?,?,?)"
        " ON CONFLICT(user_id) DO UPDATE SET"
        "   username=excluded.username,"
        "   first_name=excluded.first_name,"
        "   last_seen=excluded.last_seen",
        (u.id,u.username or"",u.first_name or"",now,now))
    await db.commit()
    _seen_uids[u.id]=now_ts

async def mark_left(uid, left=1):
    """کاربری که ربات را بلاک/حذف کرده. جدا از is_blocked (که بلاکِ ادمین است)."""
    await db.execute("UPDATE users SET has_left=? WHERE user_id=?",(left,uid)); await db.commit()

async def left_count(): return await _cnt("SELECT COUNT(*) FROM users WHERE has_left=1")

# ── رشته‌ی گفتگو: هر پیامی که در چت مدیر مربوط به یک مشتری است ثبت می‌شود،
# تا وقتی مدیر رویش ریپلای زد بدانیم پاسخ برای چه کسی است.
async def link_thread(admin_id,msg_id,user_id):
    await db.execute(
        "INSERT OR REPLACE INTO threads(admin_id,msg_id,user_id,ts) VALUES(?,?,?,?)",
        (admin_id,msg_id,user_id,gregorian_now()))
    await db.commit()

async def thread_user(admin_id,msg_id):
    async with db.execute("SELECT user_id FROM threads WHERE admin_id=? AND msg_id=?",
                          (admin_id,msg_id)) as c:
        r=await c.fetchone()
    return r[0] if r else None

async def thread_last_msg(admin_id,user_id):
    """تازه‌ترین پیام مربوط به این مشتری در چت این مدیر — برای اینکه
    یادآوری به‌صورت ریپلای برود و با یک تپ به همان پیام بپرد."""
    async with db.execute(
        "SELECT msg_id FROM threads WHERE admin_id=? AND user_id=? ORDER BY msg_id DESC LIMIT 1",
        (admin_id,user_id)) as c:
        r=await c.fetchone()
    return r[0] if r else None

# ── سپردن گفتگو به یک مدیر: پیام‌های بعدی آن مشتری فقط برای همان مدیر می‌رود
async def get_assignee(uid):
    async with db.execute("SELECT assignee FROM users WHERE user_id=?",(uid,)) as c:
        r=await c.fetchone()
    return r[0] if r and r[0] in _admins else 0   # مدیرِ حذف‌شده یعنی دوباره همه

async def set_assignee(uid,aid):
    await db.execute("UPDATE users SET assignee=? WHERE user_id=?",(aid,uid)); await db.commit()

async def card_targets(uid):
    """مدیرهایی که کارت پیام این مشتری را می‌گیرند."""
    a=await get_assignee(uid)
    return [a] if a else admin_ids()

def reply_kb(uid):
    """دکمه‌های زیر کارت پیام مشتری: ورود به گفتگو و سپردن به مدیر دیگر."""
    row=[InlineKeyboardButton("✍️ پاسخ",callback_data=f"chat_{uid}")]
    if len(_admins)>1: row.append(InlineKeyboardButton("👮 سپردن",callback_data=f"asg_{uid}"))
    return InlineKeyboardMarkup([row])

REPLY_HINT="↩️ برای پاسخ «✍️ پاسخ» را بزنید یا روی همین پیام ریپلای کنید."

# ── گروه پشتیبانی با تاپیک: هر مشتری یک تاپیک جدا، تیم داخل همان تاپیک
# عادی می‌نویسد و ربات برای مشتری می‌فرستد. با ده مشتری هم‌زمان چیزی قاطی نمی‌شود.
TOPIC_HINT=("✍️ برای پاسخ، همین‌جا عادی بنویسید — هر پیامی برای مشتری می‌رود.\n"
            "📝 یادداشت داخلی (برای مشتری نمی‌رود): با ! یا @ شروع کنید.\n"
            "🧑‍💼 با اولین جواب شما ربات برای این مشتری ساکت می‌شود؛ ۶۰ دقیقه بی‌پیامیِ تیم "
            "یا «🤖 برگرداندن به ربات» یا بستن تاپیک = ربات دوباره جواب می‌دهد.")

def support_group(): return settings.get("support_group") or 0

async def topic_of(uid):
    async with db.execute("SELECT topic_id FROM users WHERE user_id=?",(uid,)) as c:
        r=await c.fetchone()
    return r[0] if r and r[0] else 0

async def set_topic(uid,tid):
    await db.execute("UPDATE users SET topic_id=? WHERE user_id=?",(tid,uid)); await db.commit()

async def topic_customer(tid):
    async with db.execute("SELECT user_id FROM users WHERE topic_id=?",(tid,)) as c:
        r=await c.fetchone()
    return r[0] if r else None

async def to_topic(bot,user,card,send=None,note=""):
    """پیام مشتری را در تاپیکِ خودش در گروه پشتیبانی می‌گذارد.

    تاپیک اولین بار ساخته می‌شود و کارت شناخت مشتری اولش می‌نشیند؛ بعد از آن
    فقط send(gid,tid) (مثلاً فوروارد پیام) و یادداشت کوتاه note. تاپیکی که تیم
    پاک کرده یک‌بار از نو ساخته می‌شود. False یعنی گروه نیست یا نرسید — آن وقت
    کارت مثل قبل به چت خصوصی مدیرها می‌رود.
    """
    gid=support_group()
    if not gid: return False
    for _ in range(2):
        tid=await topic_of(user.id); new=not tid
        try:
            if new:
                name=" ".join(x for x in (user.first_name,f"@{user.username}" if user.username else "") if x)
                t=await bot.create_forum_topic(gid,_fit(name or f"مشتری {user.id}",120))      # شناسه در کارت اول هست؛ اسم کوتاه خواناتر
                tid=t.message_thread_id; await set_topic(user.id,tid)
                await bot.send_message(gid,await topic_head(user),parse_mode="HTML",message_thread_id=tid)
            if send: await send(gid,tid)
            if note and not new:          # تاپیکِ تازه همین را در کارت اولش دارد
                await bot.send_message(gid,note,parse_mode="HTML",message_thread_id=tid)
            return True
        except BadRequest as e:
            err=str(e).lower()
            if "closed" in err:          # تاپیکِ بسته‌شده با پیام تازه‌ی مشتری دوباره باز می‌شود
                try: await bot.reopen_forum_topic(gid,tid); continue
                except Exception: pass
            if not new and ("thread" in err or "topic" in err):
                await set_topic(user.id,0); continue      # تیم تاپیک را پاک کرده
            logger.error(f"topic {user.id}: {e}"); return False
        except Exception as e:
            logger.error(f"topic {user.id}: {e}"); return False
    return False

# ── رونوشت گفت‌وگو در تاپیک: هر پیام مشتری یک خط کوتاه — ساعت، سؤال، و این‌که ربات چه جواب داد یا به شما سپرد
# (به خواست صاحب پیج، ۲۷ آبان ۱۴۰۵). هر چیزی که ربات تا چند ثانیه بعد برای همان مشتری می‌فرستد (متن، کارت آدرس،
# عکس، …) از راه TxBot._post جمع می‌شود و بعد از پایان پردازش یک‌جا در تاپیک می‌نشیند.
TX_WINDOW = 90          # ثانیه: پیام ربات تا این مدت بعد از پیام مشتری «جواب همان» حساب می‌شود
_tx: dict = {}          # uid ← {"q", "ts", "replies": [], "urgent": ""}
_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"(https?://|www\.|t\.me/)\S+")
_SENT_LABEL = {"sendLocation":"📍 موقعیت روی نقشه","sendDocument":"📎 فایل","sendMediaGroup":"🖼 چند عکس",
               "sendVoice":"🎤 پیام صوتی","sendContact":"📞 کارت تماس","sendVideo":"🎬 ویدیو","sendPhoto":"🖼 عکس",
               "sendAnimation":"🎞 تصویر متحرک","sendSticker":"🙂 استیکر"}

def transcript_on():
    """کارت «مشتری نوشت / ربات جواب داد» با کلید «رونوشت برای مدیر». با گروه پشتیبانی در تاپیک مشتری؛
    بی گروه (ربات بله، که تاپیک ندارد) همان کارت در چت خصوصی مدیرها (۱ آذر ۱۴۰۵)."""
    return bool(get_setting("ai_cc_admin"))

def tx_start(uid,text):
    if transcript_on(): _tx[uid]={"q":text,"ts":time.time(),"replies":[],"urgent":""}

def _plain(t,limit=260,lines=False):
    """متن کوتاه و خوانا: بی برچسب HTML، بی لینک‌های بلند، بی خط خالی و خط جداکننده (━━)؛ lines: خط‌ها حفظ شوند."""
    t=html.unescape(_TAG_RE.sub("",str(t or "")))
    t=_URL_RE.sub("🔗",t)
    rows=[x.strip() for x in t.splitlines() if x.strip() and not set(x.strip())<=set("━─—-_=·•. ")]
    t=("\n" if lines else " ").join(rows)
    return t if len(t)<=limit else t[:limit].rsplit(" ",1)[0]+" …"

def tx_capture(chat_id,text):
    t=_tx.get(chat_id)
    if t and text and time.time()-t["ts"]<TX_WINDOW:
        if not t["replies"]: note_latency(time.time()-t["ts"])
        t["replies"].append(str(text))

def tx_active(uid):
    t=_tx.get(uid); return bool(t and time.time()-t["ts"]<TX_WINDOW)

def _hhmm(ts=None):
    return to_fa(datetime.fromtimestamp(ts or time.time(),IRAN_TZ).strftime("%H:%M"))

def _src_label(src):
    src=(src or "").lower()
    for k,v in SOURCE_LABELS.items():
        if src==k or src.startswith(k+"_") or src.startswith(k+"-"): return v
    return ""

async def topic_head(user):
    """کارت اول تاپیک: فقط کیست، از کجا آمد و کِی."""
    src=""
    try:
        async with db.execute("SELECT source FROM users WHERE user_id=?",(user.id,)) as c:
            r=await c.fetchone(); src=_src_label(r[0] if r else "")
    except Exception: pass
    uname=f" · @{esc(user.username)}" if user.username else ""
    return (f"🙋‍♂️ <b>مشتری تازه در {HERE}</b>\n"
            f"👤 <b>{esc(user.first_name or '—')}</b>{uname}\n🆔 <code>{user.id}</code>\n"
            +(f"🚪 اولین ورود: {src}\n" if src else "")+f"🕐 {_hhmm()}\n"
            "<i>✍️ جواب شما همین‌جا برای مشتری می‌رود · یادداشت داخلی با !</i>")

_last_q: dict = {}       # uid ← (سؤالی که ربات جوابش را نداد، زمان)
_tx_fix: dict = {}       # نشانه ← {"q","uid","intent","ts"} برای «جواب درست نبود» زیر کارت تاپیک
_recent: dict = {}       # uid ← چند پیام اخیر گفتگو [("مشتری"|"ربات", متن)] برای زمینه‌ی مغز مرکزی
_learn_offers: dict = {} # نشانه ← {"q","a","uid","ts"}

def learn_offer_kb(tok):
    return InlineKeyboardMarkup([[InlineKeyboardButton("🧠 یاد بگیر",callback_data=f"lrnq_{tok}"),
                                  InlineKeyboardButton("✖️ نه",callback_data=f"lrnx_{tok}")]])

async def learn_from_reply(q,a):
    """سؤال مشتری + جواب همکار ← نیت تازه (همان کاری که پنل «نیت بساز» می‌کند). خروجی: نیت یا None."""
    words=brain.content_words(q,3)
    if not words or not a.strip(): return None
    keys=[" ".join(words[:2])] if len(words)>=2 else words
    it={"id":new_btn_id(),"button":"💬 "+_fit(" ".join(words) or q,24),"keys":keys,"examples":[q.strip()[:200]],
        "answer":a.strip()[:1500],"action":"","enabled":True,"hits":0}
    faq.append(it)
    learn_data["log"].insert(0,{"id":new_btn_id(),"text":q.strip()[:200],"intent":it["id"],
                                "src":"admin-reply","ts":gregorian_now()})
    del learn_data["log"][300:]
    await save_faq(); await save_learn()
    reg_add([(q.strip()[:200],it["id"])])
    try: await unmatched_remove(q)
    except Exception: pass
    return it

# ── مشتری داغ (۲۸ آبان ۱۴۰۵): کسی که در ۲۴ ساعت هم محصول یا قیمت را دیده، هم سراغ شرایط خرید یا آمدن رفته
HOT_BUY = {"ai:i_install","ai:i_order","ai:i_payment","ai:i_snapppay","ai:i_discount","ai:i_tradein","rsv"}
HOT_VISIT = {"vis","ai:i_address","ai:i_hours","ai:i_phone","ai:i_shipping","5","wh_page"}
HOT_LOOK = {"ai:i_price","ai:i_stock","ai:i_compare","ai:i_advisor"}
_hot_at: dict = {}      # uid ← آخرین هشدار

async def hot_signals(uid):
    since=(datetime.now(IRAN_TZ)-timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    async with db.execute("SELECT DISTINCT key FROM events WHERE user_id=? AND ts>=?",(uid,since)) as c:
        keys={r[0] for r in await c.fetchall()}
    try:
        async with db.execute("SELECT q FROM searches WHERE user_id=? AND ts>=? ORDER BY ts DESC LIMIT 1",(uid,since)) as c:
            q=await c.fetchone()
    except Exception: q=None
    look=bool(keys & HOT_LOOK) or bool(q)
    return {"look":look,"buy":bool(keys & HOT_BUY),"visit":bool(keys & HOT_VISIT),"product":(q[0] if q else "")}

async def hot_check(bot,user):
    """اگر مشتری داغ شده و در ۲۴ ساعت اخیر خبر نداده‌ایم: یک خط در تاپیکش و یک پیام به مالک."""
    if time.time()-_hot_at.get(user.id,0)<24*3600: return False
    g=await hot_signals(user.id)
    if sum((g["look"],g["buy"],g["visit"]))<2 or not (g["buy"] or g["visit"]): return False
    _hot_at[user.id]=time.time()
    try: await record_event(user.id,EV_HOT)
    except Exception: pass
    why="، ".join(x for x,ok in (("قیمت و محصول را دید",g["look"]),("شرایط خرید را پرسید",g["buy"]),
                                 ("آدرس، ساعت یا تماس را خواست",g["visit"])) if ok)
    text=(f"🔥 <b>مشتری داغ</b> · {HERE} — {esc(user.first_name or '—')}"+(f" · @{esc(user.username)}" if user.username else "")
          +(f"\n📱 {esc(g['product'])}" if g["product"] else "")+f"\n{esc(why)}\n<i>الان بهترین وقت برای یک پیام شخصی است.</i>")
    gid=support_group(); tid=await topic_of(user.id) if gid else 0
    try:
        if tid: await bot.send_message(gid,text,parse_mode="HTML",message_thread_id=tid)
        await bot.send_message(OWNER_ID,text+f"\n🆔 <code>{user.id}</code>",parse_mode="HTML")
    except Exception as e: logger.debug(f"hot: {e}")
    return True

_UNSURE = ("متوجه نشدم","مطمئن نیستم","منظورتون","بازتر بنویسید")

async def tx_flush(bot,user):
    """یک کارت کوتاه در تاپیک: وضعیت با رنگ (🟢 جواب داده شد / 🟡 ربات مطمئن نبود / 🔴 منتظر شما)، ساعت،
    سؤال مشتری درشت، و جواب ربات در یک نقل‌قول جمع‌شونده (سه خط؛ با لمس باز می‌شود)."""
    t=_tx.pop(user.id,None)
    if not t: return
    replies=[_plain(r,700,lines=True) for r in t["replies"] if _plain(r)]
    if not replies or any(w in replies[0] for w in _UNSURE):
        _last_q[user.id]=(t["q"],time.time())       # تا جواب همکار پیشنهاد «یاد بگیر» بگیرد
    menu_tap=any(m.get("label")==t["q"] for m in menu_cfg)
    r=_recent.setdefault(user.id,[]); r.append(("مشتری",_plain(t["q"],500)))
    if replies: r.append(("ربات",_plain(" ".join(replies[:2]),500)))
    del r[:-10]
    if len(_recent)>3000: _recent.pop(next(iter(_recent)))
    kb=None
    if menu_tap and replies and not t["urgent"]:
        # دکمه‌ی منو: یک خط کم‌رنگ، نه کارت «سؤال و جواب» (متن بخش همان متن ثابت منوست)
        text=f"👆 <i>{_hhmm(t['ts'])}</i>  مشتری از منو <b>«{esc(_plain(t['q'],60))}»</b> را باز کرد"
    else:
        if not replies: badge="🔴 <b>منتظر جواب شما</b>"
        elif any(w in replies[0] for w in _UNSURE): badge="🟡 <b>ربات مطمئن نبود — نگاهی بیندازید</b>"
        else: badge="🟢 <b>ربات جواب داد</b>"
        if t["urgent"]: badge="🚨 <b>فوری</b> · "+badge
        lines=[f"{badge}   <i>{_hhmm(t['ts'])}</i>","",
               ("👆 <b>مشتری از منو زد:</b>" if menu_tap else "👤 <b>مشتری نوشت:</b>"),
               f"<b>«{esc(_plain(t['q'],300))}»</b>"]
        if replies:
            c=brain_ctx.get(user.id) or {}
            it=faq_item(c.get("intent")) if c.get("ts",0)>=t["ts"]-1 else None
            lines += ["",f"🤖 <b>ربات جواب داد</b>"+(f" <i>(موضوع: {esc(faq_title(it))})</i>" if it else "")+":",
                      "<blockquote expandable>"+esc("\n\n".join(replies[:3]))+"</blockquote>"]
            if not menu_tap:      # جواب اشتباه؟ همین‌جا اصلاح
                tok=secrets.token_hex(4)
                _tx_fix[tok]={"q":t["q"],"uid":user.id,"intent":(it or {}).get("id"),"ts":time.time()}
                if len(_tx_fix)>500:
                    for k in sorted(_tx_fix,key=lambda k:_tx_fix[k]["ts"])[:100]: _tx_fix.pop(k,None)
                kb=InlineKeyboardMarkup([[InlineKeyboardButton("✏️ جواب درست نبود، اصلاحش کنم",callback_data=f"txfix_{tok}")]])
        text="\n".join(lines)
    waiting=not replies or any(w in replies[0] for w in _UNSURE)
    if support_group() and not menu_tap and waiting:      # منتظر شما یا نامطمئن: جواب آماده همین‌جا، یک لمس
        kb=InlineKeyboardMarkup((await quick_rows(user.id,t["q"]))[:2]+(list(kb.inline_keyboard) if kb else []))
    async def post(gid,tid):      # فقط چیزی که به شما کار دارد صدا می‌دهد
        await bot.send_message(gid,text,parse_mode="HTML",message_thread_id=tid,reply_markup=kb,disable_notification=not (waiting or t["urgent"]))
    in_topic=False
    try: in_topic=await to_topic(bot,user,None,post)
    except Exception as e: logger.error(f"transcript {user.id}: {e}")
    if not in_topic and not menu_tap:
        # بی تاپیک: همان کارت در چت خصوصی مدیرها، با نام مشتری؛ ریپلای روی کارت = جواب به مشتری
        head=(f"{HERE}  ·  👤 <b>{esc(user.first_name or '—')}</b>"+(f" · @{esc(user.username)}" if user.username else "")+
              f" · <code>{user.id}</code>\n")
        rows=(list(kb.inline_keyboard) if kb else [])+list(reply_kb(user.id).inline_keyboard)
        for aid in await card_targets(user.id):
            try:
                m=await bot.send_message(aid,head+text+"\n"+REPLY_HINT,parse_mode="HTML",reply_markup=InlineKeyboardMarkup(rows))
                await link_thread(aid,m.message_id,user.id)
            except Exception as e: logger.error(f"transcript dm → {aid}: {e}")
    try: await hot_check(bot,user)
    except Exception as e: logger.debug(f"hot check: {e}")

async def tx_fix_callback(query,ctx,tok):
    """«جواب درست نبود» زیر کارت تاپیک: سؤال به فهرست بی‌پاسخ می‌رود (اگر به اشتباه به نیتی یاد داده شده بود،
    از آن نیت برداشته می‌شود) و کارت اصلاح در چت خصوصی مدیر می‌آید؛ نوشتن در تاپیک برای مشتری می‌رفت."""
    f=_tx_fix.get(tok)
    if not f: return await query.answer("منقضی شده؛ از ‎/review‎ اصلاح کنید",show_alert=True)
    q=f["q"].strip()[:_UNM_MAX]
    wrong=faq_item(f.get("intent")) if f.get("intent") else None
    if wrong and q in (wrong.get("examples") or []):
        wrong["examples"]=[x for x in wrong["examples"] if x!=q]; await save_faq()
    u=unmatched_find(q)
    if not u:
        u={"id":new_btn_id(),"text":q,"count":1,"last":gregorian_now(),"uid":f["uid"],"srcs":[MY_SRC],
           "who":"","who_src":MY_SRC,"ext_uid":None,"wrong":f.get("intent")}
        unmatched.insert(0,u); del unmatched[UNMATCHED_MAX:]; await save_unmatched()
    txt,kb=await unm_card(u)
    if wrong: txt+=f"\n\n❌ ربات به اشتباه «{esc(faq_title(wrong))}» جواب داده بود."
    try:
        await ctx.bot.send_message(query.from_user.id,txt,parse_mode="HTML",reply_markup=kb,disable_web_page_preview=True)
        await query.answer("✏️ کارت اصلاح در چت خصوصی ربات برایتان آمد",show_alert=True)
    except Exception:
        await query.answer("اول ربات را در چت خصوصی استارت کنید",show_alert=True)

async def transcript_flush(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """گروه ۵: بعد از text_handler (و همه‌ی جواب‌هایش) اجرا می‌شود."""
    u=update.effective_user
    if u and update.effective_chat and update.effective_chat.type=="private" and u.id in _tx:
        await asyncio.sleep(1.5)      # جواب‌هایی که پشت‌سرهم و کمی دیرتر می‌روند هم برسند
        await tx_flush(ctx.bot,u)

from telegram.ext import ExtBot as _ExtBot
_A_RE = re.compile(r'<a\s+href="([^"]*)"[^>]*>(.*?)</a>',re.S|re.I)

def bale_plain(t):
    """بله برچسب‌های HTML تلگرام را نمی‌فهمد و <b> را عیناً نشان می‌داد (۲۹ آبان ۱۴۰۵):
    متن ساده می‌شود؛ لینک‌ها «متن (نشانی)»."""
    t=str(t or "")
    t=_A_RE.sub(lambda m: m.group(2) if html.unescape(m.group(1)) in (m.group(2),"") or m.group(1).startswith("tg:")
                else f"{m.group(2)} ({html.unescape(m.group(1))})",t)
    t=re.sub(r"<br\s*/?>","\n",t,flags=re.I)
    return html.unescape(_TAG_RE.sub("",t))

class TxBot(_ExtBot):
    """هر چیزی که ربات به چت خصوصی مشتری‌ای که همین الان پیام داده می‌فرستد (متن، عکس، کارت آدرس، …)
    در رونوشت تاپیک هم می‌آید. «در حال نوشتن…» و ویرایش‌ها شمرده نمی‌شوند."""
    async def _post(self,endpoint,data=None,*a,**k):
        if IS_BALE and isinstance(data,dict) and data.get("parse_mode"):
            data=dict(data); pm=str(data.pop("parse_mode")).upper()
            if pm=="HTML":
                for key in ("text","caption"):
                    if isinstance(data.get(key),str): data[key]=bale_plain(data[key])
        r=await super()._post(endpoint,data,*a,**k)
        try:
            cid=(data or {}).get("chat_id")
            if isinstance(cid,int) and cid>0 and cid in _tx and endpoint.startswith("send") and endpoint!="sendChatAction":
                d=data or {}
                if endpoint=="sendVenue": label=f"📍 {d.get('title','')} — {d.get('address','')}"
                else: label=d.get("text") or d.get("caption") or _SENT_LABEL.get(endpoint,"")
                tx_capture(cid,label)
        except Exception: pass
        return r

# ── کارت شناخت مشتری
async def customer_card(uid):
    """چند خط که مدیر را در جریان می‌گذارد طرف کیست.

    هیچ هوش مصنوعی‌ای در کار نیست — فقط همان چیزی که ربات دیده: کِی آمد،
    چند بار نوشت، از کجا آمد، و پیش از نوشتن چه خواند. وقتی بدانی مشتری
    صفحه‌ی اقساط را خوانده و بعد «سلام» نوشته، جوابت با یک تازه‌وارد فرق می‌کند.
    """
    if not get_setting("track_visits"): return ""
    async with db.execute(
        "SELECT joined_at,source FROM users WHERE user_id=?",(uid,)) as c:
        row=await c.fetchone()
    lines=[]
    src=(row[1] if row else "") or ""
    first=(row[0] if row else "") or ""
    head=[]
    if src: head.append("🚪 اولین ورود: "+SOURCE_LABELS.get(src,f"🎯 {src}"))
    if first:
        a=ago_text(first)
        # تازه‌وارد یعنی همین امروز رسیده — «از ۳ دقیقه پیش اینجاست» بی‌معنی است
        head.append("🆕 تازه‌وارد" if ("دقیقه" in a or a=="همین الان" or "ساعت" in a)
                    else f"از {a} اینجاست")
    if head: lines.append(" · ".join(head))
    try:
        rid=await ref_of(uid); nref=await ref_count(uid)
        if rid or nref:
            lines.append("  ·  ".join(([f"👥 معرف: {await user_label(rid)} ({rid})"] if rid else [])+
                                      ([f"🎁 {to_fa(nref)} نفر رو دعوت کرده"] if nref else [])))
    except Exception as e: logger.debug(f"ref card: {e}")

    async with db.execute(
        "SELECT COUNT(*) FROM events WHERE user_id=? AND key=?",(uid,EV_MSG)) as c:
        nmsg=(await c.fetchone())[0]
    async with db.execute(
        "SELECT ts FROM events WHERE user_id=? AND key=? ORDER BY ts DESC LIMIT 1 OFFSET 1",
        (uid,EV_MSG)) as c:
        prev=await c.fetchone()
    part=[]
    if nmsg>1:   part.append(f"💬 {to_fa(nmsg)}اُمین پیامش")
    elif nmsg==1: part.append("💬 اولین پیامش")
    if prev: part.append(f"آخرین تماس {ago_text(prev[0])}")
    if part: lines.append("  ·  ".join(part))

    # چه بخش‌هایی را پیش از نوشتن دیده — بدون تکرار، تازه‌ترین اول
    async with db.execute(
        "SELECT key,MAX(ts) t FROM events WHERE user_id=? AND key NOT IN (?,?,?) AND key NOT LIKE '!_%' ESCAPE '!' AND key NOT LIKE 'v:%' "
        "GROUP BY key ORDER BY t DESC LIMIT 4",(uid,EV_MSG,EV_ABUSE,EV_MISS)) as c:
        seen=[r[0] for r in await c.fetchall()]
    if seen:
        labels=[event_label(k) for k in seen]
        lines.append("👀 دیده: "+"، ".join(labels))
    async with db.execute(
        "SELECT COUNT(*) FROM events WHERE user_id=? AND key=?",(uid,EV_ABUSE)) as c:
        nab=(await c.fetchone())[0]
    if nab: lines.append(f"⚠️ {to_fa(nab)} بار پیام توهین‌آمیز")
    return "\n".join(esc(x) for x in lines)

# ── پیام‌های بی‌جواب
async def mark_open(uid):
    """اولین پیام بی‌جواب زمانش ثبت می‌شود و تا پاسخ دست‌نخورده می‌ماند،
    وگرنه هر پیام تازه سن انتظار را صفر می‌کرد."""
    await db.execute(
        "UPDATE users SET open_msg_at=? WHERE user_id=? AND COALESCE(open_msg_at,'')=''",
        (gregorian_now(),uid))
    await db.commit()
    global _desk_dirty; _desk_dirty=True

async def mark_answered(uid,staff=None):
    """staff: مدیری که جواب داد — زمان انتظار مشتری برای گزارش عملکرد تیم ثبت می‌شود."""
    if staff:
        try:
            async with db.execute("SELECT open_msg_at FROM users WHERE user_id=?",(uid,)) as c:
                r=await c.fetchone()
            wait=None
            if r and r[0]:
                t=datetime.strptime(r[0],"%Y-%m-%d %H:%M:%S")      # ساعت ایران، بی منطقه (pytz با replace غلط می‌شود)
                wait=max(0,int((datetime.now(IRAN_TZ).replace(tzinfo=None)-t).total_seconds()))
            await db.execute("INSERT INTO staff_replies(admin_id,user_id,wait_sec,ts) VALUES(?,?,?,?)",
                             (staff,uid,wait,gregorian_now()))
        except Exception as e: logger.debug(f"staff log: {e}")
    await db.execute("UPDATE users SET open_msg_at='',reminded=0 WHERE user_id=?",(uid,))
    await db.commit()
    global _desk_dirty; _desk_dirty=True

async def open_count():
    return await _cnt("SELECT COUNT(*) FROM users WHERE COALESCE(open_msg_at,'')<>''")

async def open_list(limit=15):
    async with db.execute(
        "SELECT user_id,first_name,username,open_msg_at FROM users "
        "WHERE COALESCE(open_msg_at,'')<>'' ORDER BY open_msg_at LIMIT ?",(limit,)) as c:
        return await c.fetchall()

async def open_stale(hours=2):
    """بی‌جواب‌هایی که وقتشان گذشته و هنوز یادآوری نشده‌اند."""
    async with db.execute(
        "SELECT user_id,first_name FROM users WHERE COALESCE(open_msg_at,'')<>'' "
        "AND reminded=0 AND open_msg_at<?",
        ((datetime.now(IRAN_TZ)-timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S"),)) as c:
        return await c.fetchall()

def ago_text(ts):
    """«۳ ساعت پیش» — بدون تاریخ کامل، چون فقط سنِ انتظار مهم است."""
    try: t=datetime.strptime(ts,"%Y-%m-%d %H:%M:%S")
    except Exception: return "—"
    mins=int((datetime.now(IRAN_TZ).replace(tzinfo=None)-t).total_seconds()//60)
    if mins<1:  return "همین الان"
    if mins<60: return f"{to_fa(mins)} دقیقه پیش"
    if mins<1440: return f"{to_fa(mins//60)} ساعت پیش"
    return f"{to_fa(mins//1440)} روز پیش"

async def prune_threads(days=60):
    """رشته‌های خیلی قدیمی به درد نمی‌خورند — کسی روی پیام دو ماه پیش ریپلای نمی‌زند."""
    await db.execute("DELETE FROM threads WHERE ts<datetime('now',?,'localtime')",(f"-{days} days",))
    await db.commit()

# برچسب‌های خوانا برای منبع ورود (پارامتر deep-link)
SOURCE_LABELS = {"ref":"👥 دعوت دوست","insta":"📸 از لینک اینستاگرام","instagram":"📸 از لینک اینستاگرام","tg":"✈️ تلگرام",
                 "telegram":"✈️ تلگرام","bale":"💬 بله","ble":"💬 بله","site":"🌐 سایت",
                 "web":"🌐 سایت","card":"🪧 کارت ویزیت","qr":"🔳 کد QR","shop":"🏪 حضوری"}
_SRC_RE = __import__("re").compile(r"^[A-Za-z0-9_-]{1,32}$")

async def set_source(uid,src):
    """منبع ورود فقط یک‌بار ثبت می‌شود — اولین راهی که کاربر از آن آمده."""
    if not src or not _SRC_RE.match(src): return
    await db.execute(
        "UPDATE users SET source=? WHERE user_id=? AND (source IS NULL OR source='')",
        (src.lower(),uid))
    await db.commit()

async def source_stats():
    async with db.execute(
        "SELECT COALESCE(NULLIF(source,''),'—') s,COUNT(*) c FROM users "
        "GROUP BY s ORDER BY c DESC") as c:
        return await c.fetchall()

_block_cache: dict = {}   # uid → (is_blocked: bool, expires: float)
_BLOCK_CACHE_TTL = 60     # ثانیه — بعد از این مدت مجدداً از DB خوانده می‌شود

async def is_blocked(uid):
    now=time.time()
    cached=_block_cache.get(uid)
    if cached and cached[1]>now: return cached[0]
    async with db.execute("SELECT is_blocked FROM users WHERE user_id=?",(uid,)) as c:
        r=await c.fetchone()
    result=bool(r and r[0])
    _block_cache[uid]=(result,now+_BLOCK_CACHE_TTL)
    return result

async def set_block(uid,v):
    await db.execute("UPDATE users SET is_blocked=? WHERE user_id=?",(v,uid)); await db.commit()
    _block_cache[uid]=(bool(v),time.time()+_BLOCK_CACHE_TTL)  # فوری cache را آپدیت کن

async def search_users(q):
    q_like=f"%{q}%"
    async with db.execute(
        "SELECT user_id,first_name,username,last_seen,is_blocked FROM users WHERE first_name LIKE ? OR username LIKE ? OR CAST(user_id AS TEXT) LIKE ? ORDER BY last_seen DESC LIMIT 15",
        (q_like,q_like,q_like)) as c: return await c.fetchall()

async def get_users_page(offset,limit=15,ft="all"):
    flt={"today":"WHERE DATE(last_seen)=DATE('now','localtime')","week":"WHERE last_seen>=datetime('now','-7 days','localtime')","blocked":"WHERE is_blocked=1"}
    async with db.execute(f"SELECT user_id,first_name,username,last_seen,is_blocked FROM users {flt.get(ft,'')} ORDER BY last_seen DESC LIMIT {limit} OFFSET {offset}") as c: return await c.fetchall()

async def _cnt(sql,args=()):
    async with db.execute(sql,args) as c: return(await c.fetchone())[0]

async def total_users(): return await _cnt("SELECT COUNT(*) FROM users")
async def today_users(): return await _cnt("SELECT COUNT(*) FROM users WHERE DATE(last_seen)=DATE('now','localtime')")
async def week_users():  return await _cnt("SELECT COUNT(*) FROM users WHERE last_seen>=datetime('now','-7 days','localtime')")
async def month_users(): return await _cnt("SELECT COUNT(*) FROM users WHERE last_seen>=datetime('now','-30 days','localtime')")
async def new_today():   return await _cnt("SELECT COUNT(*) FROM users WHERE DATE(joined_at)=DATE('now','localtime')")
async def blk_count():   return await _cnt("SELECT COUNT(*) FROM users WHERE is_blocked=1")

# ── anti-spam (سیستم سبک — sliding window، بدون DB query، بدون lock)
_rate:       dict = {}   # uid → [timestamps]
_warned:     dict = {}   # uid → زمان اولین هشدار
_hard_block: dict = {}   # uid → blocked_until timestamp
_RATE_MAX   = 8          # حداکثر کلیک مجاز در پنجره
_RATE_WIN   = 10.0       # پنجره زمانی (ثانیه)
_HARD_BLOCK = 10.0       # مدت بلاک سخت (ثانیه)

async def _spam_cleanup_loop():
    """هر ۶ ساعت دیکشنری‌های anti-spam را از کاربران منقضی پاک می‌کند.
    صفر تاثیر روی سرعت — فقط در زمان idle اجرا می‌شود."""
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            now = time.time()
            stale = [uid for uid, ts in list(_rate.items())
                     if not ts or now - max(ts) > _RATE_WIN * 6]
            for uid in stale:
                _rate.pop(uid, None); _warned.pop(uid, None)
            for uid in [u for u, t in list(_hard_block.items()) if t < now]:
                del _hard_block[uid]
            for uid in [u for u,(v,exp) in list(_block_cache.items()) if exp<now]:
                del _block_cache[uid]
            for uid in [u for u,ts in list(_seen_uids.items()) if now-ts>_SEEN_TTL*3]:
                del _seen_uids[uid]
            if stale: logger.debug(f"spam_cleanup: {len(stale)} رکورد منقضی پاک شد")
            await prune_threads(); await prune_events()
        except Exception as e: logger.error(f"spam_cleanup: {e}")

def spam_check(uid: int) -> str:
    """کاملاً sync — بدون await، بدون DB، صفر overhead.
    بازگشتی: 'ok' | 'warn' | 'block'
      ok    → درخواست معمولی، ادامه بده
      warn  → اولین بار اسپم شناسایی شد — popup هشدار نشان بده، ریپلای نده
      block → کاربر بعد از هشدار ادامه داد — ۱۰ ثانیه بی‌صدا بلاک"""
    if is_admin(uid): return 'ok'
    now = time.time()
    # بلاک سخت فعال است؟
    if _hard_block.get(uid, 0) > now: return 'block'
    # پنجره نرخ — فقط timestamps داخل _RATE_WIN ثانیه اخیر
    ts = [t for t in _rate.get(uid, ()) if now - t < _RATE_WIN]
    if len(ts) >= _RATE_MAX:
        _rate[uid] = ts
        if uid in _warned:        # هشدار قبلاً داده شده → بلاک سخت ۱۰ ثانیه
            del _warned[uid]
            _hard_block[uid] = now + _HARD_BLOCK
            return 'block'
        _warned[uid] = now        # اولین تخطی → هشدار
        return 'warn'
    ts.append(now); _rate[uid] = ts
    _warned.pop(uid, None)        # کاربر آرام گرفت → هشدار ریست شود
    return 'ok'

# ════════════════════════════════════════════════
#  KEYBOARDS
# ════════════════════════════════════════════════
_menu_kb_cache = None      # کیبورد منو در هر پیام از نو ساخته می‌شد

def invalidate_menu_cache():
    global _menu_kb_cache
    _menu_kb_cache = None

# متن کم‌رنگِ داخل جعبه‌ی تایپ — جایی که مشتری دقیقاً همان لحظه نگاه می‌کند.
# هر بار یکی، تا حس «یک دستیار زنده» بدهد و نشان دهد چه چیزهایی می‌شود پرسید.
# (سقف تلگرام ۶۴ نویسه است)
ASSIST_HINTS = ("🤖 بپرسید… مثلاً: آیفون ۱۳ چنده؟",
                "🤖 بپرسید… مثلاً: قسطی با چک میشه؟",
                "🤖 بپرسید… مثلاً: گوشیمو معاوضه می‌کنید؟",
                "🤖 بپرسید… مثلاً: رجیستر شده دارید؟",
                "🤖 بپرسید… مثلاً: گارانتی دارن؟",
                "🤖 بپرسید… مثلاً: کجایید؟ تا کی بازید؟",
                "🤖 بپرسید… مثلاً: ۱۳ با ۱۴ چه فرقی داره؟",
                "🤖 بنویسید: کمکم کن انتخاب کنم 🎯")

def main_menu():
    global _menu_kb_cache
    if chat_mode(): return ReplyKeyboardRemove()     # صفحه‌ی چتِ خالی، بدون منو
    if _menu_kb_cache is None: _menu_kb_cache = _build_main_menu()
    if not get_setting("assistant"): return _menu_kb_cache
    return ReplyKeyboardMarkup(_menu_kb_cache.keyboard,resize_keyboard=True,
                               input_field_placeholder=random.choice(ASSIST_HINTS))

def _build_main_menu():
    # به ترتیب order، با احترام به عرض هر دکمه:
    #   full → یک ردیف کامل | half → کنار دکمه half بعدی
    # نکته RTL: تلگرام لیست را چپ‌به‌راست می‌چیند، پس برای اینکه
    # دکمه اولِ هر جفت سمت راست بیفتد، ترتیب لیست را معکوس می‌کنیم.
    items=[m for m in menu_sorted() if m.get("enabled",True)]
    rows=[]; pending=None
    for m in items:
        if m.get("width","half")=="full":
            if pending: rows.append([pending]); pending=None
            rows.append([m["label"]])
        else:
            if pending:
                rows.append([m["label"],pending]); pending=None  # دومی چپ، اولی(pending) راست
            else:
                pending=m["label"]
    if pending: rows.append([pending])
    if not rows: rows=[["🏠 منو"]]
    return ReplyKeyboardMarkup(rows,resize_keyboard=True)

def cancel_menu(): return ReplyKeyboardMarkup([["❌ لغو عملیات"]],resize_keyboard=True)

# یکپارچه برای تمام بخش‌ها — support_kb حذف شد (تکراری بود)
def section_links(key):
    """لینک‌های نهایی یک بخش: دکمه‌های دستیِ ادمین + لینک‌های خودِ متن.

    لینک داخل متن خودکار دکمه می‌شود — نه لینک آبیِ خام در پیام. ادمین
    لازم نیست کاری بکند؛ فقط لینک را در متن بنویسد.
    """
    out=[]; seen=set()
    sec=get_sec_btns(key)
    if sec.get("enabled",True):
        for it in sec.get("items",[]):
            u=(it.get("url") or "").strip()
            if not u or u.rstrip("/").lower() in seen: continue
            seen.add(u.rstrip("/").lower()); out.append((it.get("title") or "🔗 لینک",u))
    for title,u in extract_links(responses.get(key,"") if responses else ""):
        if u.rstrip("/").lower() in seen: continue
        seen.add(u.rstrip("/").lower()); out.append((title,u))
    return out

def link_button(title,url):
    """دکمه‌ی لینک. لینک سایتِ خودِ فروشگاه به‌صورت «مینی‌اپ» باز می‌شود:
    سایت داخل خود تلگرام می‌آید، نه در مرورگر — مشتری از ربات جدا نمی‌شود.
    شرط تلگرام: فقط HTTPS و فقط در چت خصوصی."""
    if (not IS_BALE and get_setting("miniapp") and url.lower().startswith("https://")
            and SHOP_SITE.lower() in url.lower()):
        try: return InlineKeyboardButton(title,web_app=WebAppInfo(url=url))
        except Exception: pass
    return InlineKeyboardButton(title,url=url)

def user_sec_kb(key,home=False):
    links=section_links(key)
    btns=[]; row=[]
    for i,(title,url) in enumerate(links):
        row.append(link_button(title,url))
        # لینک‌های کوتاه دوتایی، بلندها تک‌ردیفه — چیدمان تمیزتر
        if len(row)==2 or len(title)>18 or i==len(links)-1:
            btns.append(row); row=[]
    if row: btns.append(row)
    return InlineKeyboardMarkup(btns) if btns else None

# ── admin keyboards
def backup_text():
    last=settings.get("last_auto_backup") or ""
    if last:
        try:
            j=jdatetime.date.fromgregorian(date=datetime.strptime(last,"%Y-%m-%d").date())
            last=f"{to_fa(j.day)} {MONTH_FA[j.month]}"
        except Exception: pass
    return ("💾 پشتیبان‌گیری و بازیابی\n"+"─"*20+
            "\n🗓 بکاپ خودکار: هفته‌ای یک‌بار، جمعه ۳ بامداد"+
            (f"\n✅ آخرین بکاپ خودکار: {last}" if last else "\n⏳ هنوز بکاپ خودکاری نرفته")+
            f"\n📦 {to_fa(len(_backup_registry))} نسخه‌ی اخیر نگه داشته می‌شود"
            "\n\nهر وقت خواستید، «دریافت پشتیبان» فوری هم می‌گیرد.")

def backup_kb():
    rows=[
        [InlineKeyboardButton("💾 دریافت پشتیبان",callback_data="backup_get"),
         InlineKeyboardButton("📥 بارگذاری فایل",callback_data="backup_import")]
    ]
    if _backup_registry:
        rows.append([InlineKeyboardButton("──── بکاپ‌های هفتگی ────",callback_data="noop")])
        for i,b in enumerate(reversed(_backup_registry)):
            rows.append([InlineKeyboardButton(f"♻️ {b['date']}",callback_data=f"backup_auto_{i}")])
    rows.extend(_nav(back="settings_menu"))
    return InlineKeyboardMarkup(rows)

# ════════════════════════════════════════════════
#  پنل ادمین — صفحه اصلی زنده
# ════════════════════════════════════════════════
HOME_CB = "adm_home"

def _nav(*extra, home=True, back=None):
    """ردیف ناوبری استاندارد ته هر صفحه — همه‌جا یکسان."""
    row=[]
    if back: row.append(InlineKeyboardButton("🔙 بازگشت",callback_data=back))
    if home: row.append(InlineKeyboardButton("🏠 پنل اصلی",callback_data=HOME_CB))
    rows=[list(e) for e in extra]
    if row: rows.append(row)
    return rows

async def admin_home_text():
    """وضعیت لحظه‌ای فروشگاه — مهم‌ترین اعداد بدون نیاز به باز کردن چیزی."""
    t,d,nt,op = await asyncio.gather(total_users(), today_users(), new_today(), open_count())
    opened=is_open()
    sep="─"*20
    lines=[f"👑 پنل مدیریت — {shamsi_now()}", sep]
    if SHARED_FILES:
        lines.append("🧠 دانش با تلگرام و اینستاگرام مشترک است: سؤال‌های آماده، متن بخش‌ها و یادگرفته‌های اینجا به همه می‌رسد. "
                     "ساعت کاری، منو، دکمه‌ها و آدرس را در ربات تلگرام ویرایش کنید.")
    if not get_setting("store_open"):
        lines.append("🔴 فروشگاه دستی بسته شده است")
    else:
        lines.append("🟢 فروشگاه باز است" if opened else "🔴 خارج از ساعت کاری")
    wh=workhours.get("schedule",{}).get(
        str(jdatetime.datetime.fromgregorian(datetime=datetime.now(IRAN_TZ)).weekday()),{})
    if wh.get("open") and wh.get("shifts"):
        sh=" و ".join(f"{to_fa(x['from'])}–{to_fa(x['to'])}" for x in wh["shifts"])
        lines.append(f"🕐 امروز: {sh}")
    elif workhours.get("enabled",True):
        lines.append("🕐 امروز تعطیل است")
    lines += [sep,
              f"👥 {to_fa(t)} کاربر  ·  🆕 {to_fa(nt)} امروز  ·  📅 {to_fa(d)} فعال امروز"]
    if op:
        lines.append(f"💬 {to_fa(op)} پیام بی‌جواب — برای پاسخ در همین چت ریپلای بزنید")
    if _bc_job:
        n=len(_bc_job["queue"])
        if _bc_job["status"]=="pending" and _bc_job.get("run_at"):
            lines.append(f"⏰ پخش زمان‌بندی‌شده برای {bc_when_text(_bc_job['run_at'])} · {to_fa(n)} نفر")
        else:
            lines.append(f"📢 پخش در حال اجرا — {to_fa(_bc_job['i'])}/{to_fa(n)}")
    if len(_admins)>1:
        lines.append(f"👮 {to_fa(len(_admins))} مدیر")
    return "\n".join(lines)

def admin_home_kb(open_msgs=0):
    shop=("🔴 بستن فروشگاه" if get_setting("store_open") else "🟢 باز کردن فروشگاه")
    rows=[]
    if open_msgs:
        rows.append([InlineKeyboardButton(f"💬 {to_fa(open_msgs)} پیام بی‌جواب",
                                          callback_data="pending")])
    return InlineKeyboardMarkup(rows+[
        [InlineKeyboardButton("👥 کاربران",callback_data="users_menu"),
         InlineKeyboardButton("📊 آمار",callback_data="adm_stats")],
        [InlineKeyboardButton("✏️ محتوای ربات",callback_data="adm_content"),
         InlineKeyboardButton("🕐 ساعت کاری",callback_data="wh_menu")],
        [InlineKeyboardButton("📣 پیام همگانی",callback_data="broadcast"),
         InlineKeyboardButton("⚙️ تنظیمات",callback_data="settings_menu")],
        [InlineKeyboardButton(shop,callback_data="stg_store_open")],
    ])

async def show_home(msg, edit=True):
    txt=await admin_home_text(); kb=admin_home_kb(await open_count())
    if edit: await safe_edit(msg,txt,reply_markup=kb)
    else:    await msg.reply_text(txt,reply_markup=kb)

def settings_text():
    return ("⚙️ تنظیمات\n"+"─"*20+
            "\nبا زدن هر گزینه، روشن/خاموش می‌شود."
            "\n\n💡 پاسخ خودکار: سؤال آماده‌ای که کلیدواژه‌اش در پیام مشتری باشد"
            "\n#️⃣ میان‌بر: هنگام پاسخ، #کلیدواژه را می‌نویسید و جواب آماده می‌رود"
            "\n❓ سؤال‌های بی‌پاسخ: پرسش‌هایی که هیچ جوابی برایشان نبود"
            "\n👤 حافظه‌ی رفتار: کارت شناخت مشتری روی پیام‌ها و آمار ساعت‌های شلوغ"
            "\n📊 گزارش هفتگی: خلاصه‌ی هفته، جمعه‌ها کنار بکاپ"
            f"\n🪟 سایت داخل تلگرام: لینک‌های {SHOP_SITE} به‌جای مرورگر، داخل خود تلگرام"
            "\n🧠 دستیار: گفت‌وگوی طبیعی با مشتری از روی نیت‌ها (بدون API)"
            "\n📋 رونوشت: پیام‌هایی که دستیار جواب داد هم برای مدیرها فرستاده شود"
            "\n🛡 توهین: به پیام بی‌ادبانه تذکر می‌دهد؛ بار سوم گفتگو یک ساعت متوقف می‌شود"
            " (کلمه‌ی تازه: /badword)"
            "\n💬 حالت چت: مشتری منو و دکمه نمی‌بیند؛ فقط می‌نویسد و دستیار راهنمایی می‌کند"
            " (تغییر دکمه‌ی Menu تلگرام بعد از ری‌استارت)")

def stats_kb():
    return InlineKeyboardMarkup(_nav(
        [InlineKeyboardButton("🗑 صفر کردن آمار بازدید",callback_data="stats_reset")],
        [InlineKeyboardButton("🔄 بروزرسانی",callback_data="adm_stats")],
    ))

async def stats_text():
    """داشبورد و آمار بخش‌ها در یک صفحه — قبلاً دو صفحه جدا بود."""
    t,d,w,m,nt,bl,lf = await asyncio.gather(
        total_users(),today_users(),week_users(),month_users(),new_today(),
        blk_count(),left_count())
    sep="─"*20
    out=[f"📊 آمار — {shamsi_now()}",sep,
         f"👥 کل کاربران: {to_fa(t)}",
         f"✅ فعال: {to_fa(t-lf-bl)}   🚪 ترک‌کرده: {to_fa(lf)}   🚫 بلاک: {to_fa(bl)}",
         sep,
         f"🆕 عضو امروز:  {to_fa(nt)}",
         f"📅 فعال امروز: {to_fa(d)}  {progress_bar(d,t)}",
         f"📆 فعال هفته:  {to_fa(w)}  {progress_bar(w,t)}",
         f"🗓 فعال ماه:   {to_fa(m)}  {progress_bar(m,t)}"]
    srcs=[r for r in await source_stats() if r[0]!="—"]
    if srcs:
        out += [sep,"🎯 مشتری‌ها از کجا آمده‌اند"]
        out += [f"• {SOURCE_LABELS.get(r[0],r[0])}: {to_fa(r[1])}" for r in srcs[:8]]
    try:
        buckets,peak,total_msg=await busy_hours()
    except Exception as e:
        logger.debug(f"busy_hours: {e}"); buckets,peak,total_msg=[],None,0
    if total_msg:
        out += [sep,f"🕘 پیام مشتری‌ها در ۳۰ روز اخیر ({to_fa(total_msg)} پیام)"]
        top=max(n for _,n in buckets) or 1
        out += [f"{progress_bar(n,top)} {to_fa(n):>3}  {lbl}" for lbl,n in buckets if n]
        if peak is not None:
            out.append(f"⏰ شلوغ‌ترین ساعت: {to_fa(f'{peak:02d}')}:۰۰")
    labels=dict(SECTION_NAMES); labels["wh_page"]="🕐 ساعت کاری"
    rows=sorted(((labels.get(k,k),v) for k,v in stats.items() if v),key=lambda r:-r[1])
    out += [sep,"📈 بازدید بخش‌ها"]
    if not rows:
        out.append("هنوز بازدیدی ثبت نشده است.")
    else:
        top=rows[0][1]
        out += [f"{progress_bar(v,top)} {to_fa(v)}  {name}" for name,v in rows[:12]]
        out.append(f"مجموع: {to_fa(sum(v for _,v in rows))} بازدید")
    txt="\n".join(out)
    return txt[:3990]+"…" if len(txt)>4000 else txt

async def topics_text():
    out=["<b>🔔 موضوع‌های اطلاع‌رسانی</b>",HR,
         "کاربر خودش انتخاب می‌کند از چه چیزی خبردار شود. بعد در «پیام همگانی» "
         "می‌توانید فقط به مشترک‌های یک موضوع پیام بدهید — نه به همه.",HR]
    if not topics: out.append("هنوز موضوعی تعریف نشده.")
    for t in topics:
        out.append(f"• {esc(t['title'])} — {to_fa(await sub_count(t['id']))} مشترک")
    return _fit("\n".join(out),TEXT_LIMIT)

def topics_kb():
    rows=[[InlineKeyboardButton("➕ موضوع تازه",callback_data="tp_add")]]
    for t in topics:
        rows.append([InlineKeyboardButton(f"🗑 {_fit(t['title'],26)}",
                                          callback_data=f"tp_dl_{t['id']}")])
    return InlineKeyboardMarkup(_nav(*rows,back="adm_content"))

def content_kb():
    return InlineKeyboardMarkup(_nav(
        [InlineKeyboardButton("🧩 دکمه‌های منوی اصلی",callback_data="menu_mgr")],
        [InlineKeyboardButton("📝 متن، بنر و لینک بخش‌ها",callback_data="sections")],
        [InlineKeyboardButton(f"🧠 دستیار هوشمند · {to_fa(len(faq))} نیت",callback_data="faq_menu")],
        [InlineKeyboardButton(f"🔔 موضوع‌های اطلاع‌رسانی · {to_fa(len(topics))}",
                              callback_data="tp_menu")],
    ))

# ── سؤال‌های آماده
# مدیرهایی که دارند مثل مشتری با دستیار حرف می‌زنند (در حافظه؛ ری‌استارت خاموشش می‌کند)
test_mode: set = set()

TEST_HELP = ("🧪 <b>حالت آزمایش روشن شد</b>\n"+HR+
             "\nحالا مثل یک مشتری بنویسید؛ دستیار دقیقاً همان جوابی را می‌دهد که "
             "مشتری می‌گیرد. هیچ چیزی ثبت، شمرده یا برای همکارها فرستاده نمی‌شود."
             "\n\nچند نمونه:\n• سلام، آیفون ۱۳ چنده؟\n• واسه ۱۴ چی؟\n• قسطی میدید؟"
             "\n• کجایید؟\n• گوشیمو میخرید؟\n• رجیستر شده دارید؟"
             "\n\nبرای خاموشی دوباره <code>/test</code> را بزنید.")

def faq_menu_text():
    on=sum(1 for x in faq if x.get("enabled",True))
    hits=sum(x.get("hits",0) for x in faq)
    state=("🟢 روشن" if get_setting("assistant") else "⚫️ خاموش (فقط تطبیق ساده‌ی کلیدواژه)")
    return ("<b>🧠 دستیار هوشمند</b>  ·  "+state+"\n"+HR+
            "\nمشتری مثل یک گفت‌وگوی عادی می‌نویسد؛ دستیار می‌فهمد درباره‌ی کدام "
            "«نیت» است و جواب می‌دهد — با هم‌معنی‌ها، غلط تایپی و ادامه‌ی بحث. "
            "اگر نفهمد، حدس نمی‌زند و پیام را به شما می‌سپارد."
            "\n\n<b>هر نیت:</b> کلیدواژه‌ها + جمله‌های نمونه + متن پاسخ + یک «کار» "
            "(نمایش بخش، ساعت کاری، لیست قیمت، سپردن به همکار)."
            "\n\n🧪 <b>امتحان مثل مشتری:</b> «حالت آزمایش» را روشن کنید و هر چه "
            "می‌خواهید بنویسید — جوابِ دستیار را همان‌طور که مشتری می‌بیند می‌گیرید "
            "(چیزی ثبت یا برای کسی فرستاده نمی‌شود). یا یک جمله: "
            "<code>/ask میشه قسطی بخرم؟</code>"
            f"\n\n📊 {to_fa(on)} نیت فعال از {to_fa(len(faq))}  ·  "
            f"{to_fa(hits)} بار جواب داده")

def faq_menu_kb(uid=None):
    t="🧪 حالت آزمایش: روشن — برای خاموشی بزنید" if uid in test_mode else "🧪 امتحان مثل مشتری"
    rows=[[InlineKeyboardButton(t,callback_data="faq_test")],
          [InlineKeyboardButton(f"🎓 یادگیری · {to_fa(len(learn_data['log']))}",callback_data="lrn_menu"),
           InlineKeyboardButton("🔔 منتظرهای مدل",callback_data="wait_menu")],
          [InlineKeyboardButton("➕ نیت تازه",callback_data="faq_add")]]
    if get_setting("log_unmatched") and unmatched:
        rows.append([InlineKeyboardButton(
            f"❓ سؤال‌های بی‌پاسخ · {to_fa(len(unmatched))}",callback_data="unm_menu")])
    for it in faq:
        mark="🟢" if it.get("enabled",True) else "⚫️"
        h=it.get("hits",0)
        rows.append([InlineKeyboardButton(
            f"{mark} {_fit(faq_title(it),24)}"+(f" · {to_fa(h)}" if h else ""),
            callback_data=f"faq_v_{it['id']}")])
    return InlineKeyboardMarkup(_nav(*rows,back="adm_content"))

def faq_view_text(it):
    pic=""
    if it.get("photo"):
        pic=f"\n🖼 عکس دارد  ·  {faq_photo_stamp(it) or '—'}"
    k1=(it.get("keys") or [None])[0]
    act=it.get("action") or ""
    ex=it.get("examples") or []
    sug=[faq_title(faq_item(i)) for i in it.get("suggest") or [] if faq_item(i)]
    ans=it.get("answer","")
    if not ans.strip() and act.startswith("section:"):
        ans=f"(متن از خودِ بخش «{SECTION_NAMES.get(act[8:],act[8:])}» خوانده می‌شود)"
    nvar=len([x for x in brain.VARIANT_SEP.split(it.get("answer","")) if x.strip()])
    return _fit(f"<b>🧠 {esc(faq_title(it))}</b>  ·  "
                +("🟢 فعال" if it.get("enabled",True) else "⚫️ خاموش")+"\n"+HR+
                "\n🔑 کلیدواژه‌ها: "+esc("، ".join(it.get("keys",[]) or ["—"]))+
                (f"\n🗣 جمله‌های نمونه: {to_fa(len(ex))}" if ex else "")+
                f"\n⚙️ کار: {esc(action_label(act))}"+
                (f"\n👉 پیشنهاد بعدی: {esc('، '.join(sug))}" if sug else "")+
                (f"\n🎲 {to_fa(nvar)} شکلِ متفاوت از پاسخ" if nvar>1 else "")+
                f"\n📊 {to_fa(it.get('hits',0))} بار جواب داده"+pic+
                (f"\n\n♻️ برای عوض‌کردن سریع عکس، همین‌جا عکس را با کپشن "
                 f"<code>#{esc(k1)}</code> بفرستید." if k1 else "")+
                f"\n{HR}\n"+esc(ans)+
                "\n\n<i>راهنما: چند شکل پاسخ را با خطی که فقط «---» دارد جدا کنید. "
                "جای‌نگهدارها: {name} {product} {status} {hours}</i>",TEXT_LIMIT)

def faq_view_kb(it):
    pic=([InlineKeyboardButton("🖼 تغییر عکس",callback_data=f"faq_ep_{it['id']}"),
          InlineKeyboardButton("🗑 حذف عکس",callback_data=f"faq_dp_{it['id']}")]
         if it.get("photo") else
         [InlineKeyboardButton("🖼 افزودن عکس",callback_data=f"faq_ep_{it['id']}")])
    return InlineKeyboardMarkup(_nav(
        [InlineKeyboardButton("🔑 کلیدواژه‌ها",callback_data=f"faq_ek_{it['id']}"),
         InlineKeyboardButton("📝 پاسخ",callback_data=f"faq_ea_{it['id']}")],
        [InlineKeyboardButton("⚙️ کار دستیار",callback_data=f"faq_ac_{it['id']}")],
        pic,
        [InlineKeyboardButton("⚫️ غیرفعال کن" if it.get("enabled",True) else "🟢 فعال کن",
                              callback_data=f"faq_tg_{it['id']}"),
         InlineKeyboardButton("🗑 حذف",callback_data=f"faq_dl_{it['id']}")],
        back="faq_menu"))

def faq_by_key(word):
    """پیدا کردن سؤال آماده از روی یک کلیدواژه‌ی دقیق — برای میان‌بر #."""
    w=faq_norm(word).strip()
    if len(w)<2: return None
    for it in faq:
        if any(faq_norm(k).strip()==w for k in it.get("keys",[])): return it
    return None

# ── پیام‌های بی‌جواب
async def pending_text():
    rows=await open_list()
    if not rows:
        return "<b>💬 پیام‌های بی‌جواب</b>\n"+HR+"\n✅ همه‌ی پیام‌ها جواب داده شده‌اند."
    out=["<b>💬 پیام‌های بی‌جواب</b>",HR]
    for uid,fn,un,ts in rows:
        out.append(f"• {esc(fn or '—')}"+(f" · @{esc(un)}" if un else "")+
                   f"\n  🆔 <code>{uid}</code> · {esc(ago_text(ts))}")
    out += [HR,"برای پاسخ، در همین چت روی پیام مشتری ریپلای بزنید.",
            "دکمه‌ی زیر پیام‌ها را برایتان بالا می‌آورد."]
    return _fit("\n".join(out),TEXT_LIMIT)

def pending_kb(has_rows=True):
    rows=[]
    if has_rows: rows.append([InlineKeyboardButton("🔔 نشانم بده در چت",callback_data="pend_ping")])
    rows.append([InlineKeyboardButton("🔄 بروزرسانی",callback_data="pending")])
    return InlineKeyboardMarkup(_nav(*rows))

async def ping_open(bot,admin_id):
    """هر پیام بی‌جواب را به‌صورت ریپلای بالا می‌آورد — یک تپ و مدیر
    دقیقاً روی همان پیام مشتری است و همان‌جا جواب می‌دهد."""
    sent=0
    for uid,fn,un,ts in await open_list():
        mid=await thread_last_msg(admin_id,uid)
        try:
            await bot.send_message(admin_id,
                f"⏳ بی‌جواب از {ago_text(ts)} — {fn or uid}",
                reply_to_message_id=mid)
            sent+=1
        except Exception as e:
            logger.debug(f"ping_open {admin_id}/{uid}: {e}")
    return sent

async def _pending_loop(bot):
    """هر نیم‌ساعت: پیامی که بیش از ۲ ساعت بی‌جواب مانده یک‌بار یادآوری می‌شود."""
    await asyncio.sleep(120)
    while True:
        try:
            for uid,fn in await open_stale(2):
                tid=await topic_of(uid)
                if tid and support_group():
                    try:
                        await bot.send_message(support_group(),
                            f"⏰ پیام {fn or uid} بیش از ۲ ساعت بی‌جواب مانده.",message_thread_id=tid)
                    except Exception as e: logger.debug(f"reminder topic {uid}: {e}")
                for aid in ([] if tid and support_group() else admin_ids()):
                    mid=await thread_last_msg(aid,uid)
                    if mid is None: continue
                    try:
                        await bot.send_message(aid,
                            f"⏰ پیام {fn or uid} بیش از ۲ ساعت بی‌جواب مانده.",
                            reply_to_message_id=mid)
                    except Exception as e: logger.debug(f"reminder {aid}: {e}")
                await db.execute("UPDATE users SET reminded=1 WHERE user_id=?",(uid,))
            await db.commit()
        except Exception as e: logger.error(f"pending_loop: {e}")
        await asyncio.sleep(1800)

# ترتیب نمایش بخش‌ها — دقیقاً مطابق منوی کاربر
SECTION_ORDER = ["welcome","1","2","3","4","5","workhours","notify","6","7"]

def section_order():
    """ترتیب نمایش در پنل: بخش‌های پایه، بعد بخش‌های سفارشی."""
    return SECTION_ORDER + [p["key"] for p in pages]

def pages_hint():
    return ("\n\n📄 بخش‌های سفارشی: هر تعداد که بخواهید بسازید. هرکدام متن، "
            "بنر، لینک و لوکیشن خودش را دارد و می‌تواند به منوی اصلی برود.")

def sections_kb():
    btns=[]; row=[]
    for key in section_order():
        if key not in SECTION_NAMES: continue
        name=SECTION_NAMES[key]
        cont=responses.get(key,"") if responses else ""
        b=get_banner(key); sec=get_sec_btns(key)
        mark=""
        if cont and cont not in("تنظیم نشده",""): mark+="📝"
        if b.get("active") and b.get("file_id"): mark+="🖼"
        if sec.get("enabled") and sec.get("items"): mark+="🔗"
        label=f"{name}  {mark}" if mark else name
        row.append(InlineKeyboardButton(label,callback_data=f"sec_{key}"))
        if len(row)==2: btns.append(row); row=[]
    if row: btns.append(row)
    btns.append([InlineKeyboardButton("➕ بخش تازه",callback_data="page_add")])
    btns.extend(_nav(back="adm_content"))
    return InlineKeyboardMarkup(btns)

def section_kb(key):
    b=get_banner(key)
    ban_lbl="🖼 بنر  🟢 فعال" if(b.get("active") and b.get("file_id")) else("🖼 بنر  ⏸ آپلود‌شده" if b.get("file_id") else"🖼 بنر  ➕ ندارد")
    sec=get_sec_btns(key); n=len(sec.get("items",[])); en=sec.get("enabled")
    btn_lbl=f"🔗 دکمه‌ها  {'🟢' if en else '🔴'}  ({to_fa(n)} عدد)"
    rows=[[InlineKeyboardButton("✏️ ویرایش متن",callback_data=f"sec_text_{key}")]]
    rows.append([InlineKeyboardButton(ban_lbl,callback_data=f"sec_ban_{key}")])
    rows.append([InlineKeyboardButton(btn_lbl,callback_data=f"sec_btns_{key}")])
    pl=places.get(key) or {}
    if pl.get("lat") is not None:
        loc_lbl=f"📍 لوکیشن  {'🟢 فعال' if pl.get('active') else '🔴 غیرفعال'}"
    else:
        loc_lbl="📍 لوکیشن  ➕ ندارد"
    rows.append([InlineKeyboardButton(loc_lbl,callback_data=f"sec_loc_{key}")])
    if key not in ("welcome",):
        rows.append([InlineKeyboardButton("🔗 لینک مستقیم این بخش",
                                          callback_data=f"sec_link_{key}")])
    if is_custom(key):
        m=menu_item(key)
        on=bool(m and m.get("enabled",True))
        rows.append([InlineKeyboardButton(f"🧩 در منوی اصلی  {'🟢' if on else '⚫️'}",
                                          callback_data=f"page_menu_{key}"),
                     InlineKeyboardButton("🗑 حذف بخش",callback_data=f"page_dl_{key}")])
    rows.append([InlineKeyboardButton("🔙 بازگشت",callback_data="sections")])
    return InlineKeyboardMarkup(rows)

def place_text(key):
    pl=places.get(key) or {}
    name=SECTION_NAMES.get(key,key)
    out=[f"📍 لوکیشن: {name}","─"*20]
    if pl.get("lat") is None:
        out += ["❌ هنوز لوکیشنی ثبت نشده است.","",
                "با «📤 ثبت لوکیشن» و سپس فرستادن موقعیت از منوی 📎 تلگرام،",
                "نقشه داخل خودِ تلگرام برای کاربران باز می‌شود — بدون لینک بیرونی."]
    else:
        out += ["🟢 به کاربران نمایش داده می‌شود" if pl.get("active")
                else "⚫️ ذخیره شده ولی نمایش داده نمی‌شود",
                f"🏷 {pl.get('title') or SHOP_NAME}"]
        if pl.get("address"): out.append(f"🗺 {pl['address']}")
        out.append(f"🧭 {pl['lat']:.6f}, {pl['lon']:.6f}")
        if pl.get("active"):
            out += ["","📌 تا وقتی این لوکیشن فعال است، کاربر **فقط همین کارت**"
                       " را می‌بیند: نقشه + نام + آدرس + دکمه‌های بخش.",
                    "متن و بنر این بخش نمایش داده نمی‌شوند (تلگرام اجازه نمی‌دهد"
                    " نقشه با عکس یا متن در یک پیام باشد).",
                    "با غیرفعال‌کردن لوکیشن، متن و بنر برمی‌گردند."]
    return "\n".join(out)

def place_kb(key):
    pl=places.get(key) or {}
    rows=[[InlineKeyboardButton("📤 ثبت لوکیشن" if pl.get("lat") is None else "🔄 تغییر لوکیشن",
                                callback_data=f"loc_up_{key}")]]
    if pl.get("lat") is not None:
        rows.append([InlineKeyboardButton("🔴 غیرفعال‌سازی" if pl.get("active") else "🟢 فعال‌سازی",
                                          callback_data=f"loc_tg_{key}")])
        rows.append([InlineKeyboardButton("✏️ عنوان و آدرس",callback_data=f"loc_ed_{key}")])
        rows.append([InlineKeyboardButton("🗑 حذف لوکیشن",callback_data=f"loc_dl_{key}")])
    rows.extend(_nav(back=f"sec_{key}"))
    return InlineKeyboardMarkup(rows)

def banner_kb(key):
    b=get_banner(key); tg="🔴 غیرفعال‌سازی" if b.get("active") else "🟢 فعال‌سازی"
    btns=[[InlineKeyboardButton("📤 آپلود تصویر",callback_data=f"ban_up_{key}")],
          [InlineKeyboardButton(tg,callback_data=f"ban_tg_{key}")]]
    if b.get("file_id"): btns.append([InlineKeyboardButton("🗑 حذف تصویر",callback_data=f"ban_dl_{key}")])
    btns.extend(_nav(back=f"sec_{key}")); return InlineKeyboardMarkup(btns)

def banner_text(key):
    b=get_banner(key); name=SECTION_NAMES.get(key,key)
    lines=[f"🖼 بنر: {name}","─"*20]
    if not b.get("file_id"):
        lines.append("❌ هنوز تصویری ثبت نشده است.")
    else:
        lines.append("🟢 فعال — به کاربران نمایش داده می‌شود" if b.get("active")
                     else "⚫️ غیرفعال — ذخیره شده ولی نمایش داده نمی‌شود")
        if b.get("w"): lines.append(f"📐 {to_fa(b['w'])}×{to_fa(b.get('h',0))}")
        lines.append("♻️ روی سرور تلگرام ذخیره است — بدون آپلود مجدد ارسال می‌شود.")
    return "\n".join(lines)

def sec_btns_kb(key):
    sec=get_sec_btns(key); tg="🔴 غیرفعال‌سازی" if sec.get("enabled") else "🟢 فعال‌سازی"
    btns=[[InlineKeyboardButton(tg,callback_data=f"btn_tg_{key}")]]
    for it in sec.get("items",[]):
        btns.append([InlineKeyboardButton(f"🔗 {it['title']}",callback_data=f"btn_ed_{key}_{it['id']}"),
                     InlineKeyboardButton("🗑 حذف",callback_data=f"btn_dl_{key}_{it['id']}")])
    btns.append([InlineKeyboardButton("➕ افزودن دکمه",callback_data=f"btn_add_{key}")])
    if extract_links(responses.get(key,"") if responses else ""):
        btns.append([InlineKeyboardButton("✨ ساخت دکمه از لینک‌های متن",
                                          callback_data=f"btn_auto_{key}")])
    btns.extend(_nav(back=f"sec_{key}"))
    return InlineKeyboardMarkup(btns)

def wh_kb():
    en=workhours.get("enabled",True)
    tg="🔴 غیرفعال‌سازی" if en else "🟢 فعال‌سازی"
    btns=[[InlineKeyboardButton(tg,callback_data="wh_toggle")]]
    day_list=list(DAY_FA.items())
    for i in range(0,len(day_list),2):
        row=[]
        for k,name in day_list[i:i+2]:
            day=workhours.get("schedule",{}).get(k,{})
            row.append(InlineKeyboardButton(f"{'✅' if day.get('open') else '❌'} {name}",callback_data=f"wh_day_{k}"))
        btns.append(row)
    btns+=[[InlineKeyboardButton("✏️ پیام باز",callback_data="wh_mop"),
            InlineKeyboardButton("✏️ پیام بسته",callback_data="wh_mcl")],
           ]+_nav()
    return InlineKeyboardMarkup(btns)

def wh_day_kb(dk):
    day=workhours.get("schedule",{}).get(dk,{})
    tg="🔴 تعطیل" if day.get("open") else "🟢 باز کردن"
    return InlineKeyboardMarkup([[InlineKeyboardButton(tg,callback_data=f"wh_dtg_{dk}")],
        [InlineKeyboardButton("✏️ ساعت‌ها",callback_data=f"wh_sh_{dk}")],
        [InlineKeyboardButton("🔙",callback_data="wh_menu")]])

def menu_mgr_kb():
    """لیست دکمه‌های منو با وضعیت، برای مدیریت."""
    btns=[]
    items=menu_sorted()
    for idx,m in enumerate(items):
        status="🟢" if m.get("enabled",True) else "⚫️"
        btns.append([InlineKeyboardButton(f"{status} {m['label']}",callback_data=f"mi_{m['key']}")])
    btns.append([InlineKeyboardButton("♻️ بازگردانی به حالت پیش‌فرض",callback_data="menu_reset")])
    btns.extend(_nav(back="adm_content"))
    return InlineKeyboardMarkup(btns)

def menu_item_kb(key):
    """تنظیمات یک دکمه: روشن/خاموش، تغییر نام، جابجایی بالا/پایین."""
    m=menu_item(key)
    if not m: return menu_mgr_kb()
    items=menu_sorted()
    idx=next((i for i,x in enumerate(items) if x["key"]==key),0)
    en=m.get("enabled",True)
    w=m.get("width","half")
    w_lbl="📐 عرض: تمام‌صفحه" if w=="full" else "📐 عرض: نصف‌صفحه"
    rows=[
        [InlineKeyboardButton("🔴 خاموش کردن" if en else "🟢 روشن کردن",callback_data=f"mtg_{key}")],
        [InlineKeyboardButton("✏️ تغییر نام",callback_data=f"mnm_{key}")],
        [InlineKeyboardButton(w_lbl,callback_data=f"mw_{key}")],
    ]
    move=[]
    if idx>0: move.append(InlineKeyboardButton("⬆️ بالا",callback_data=f"mup_{key}"))
    if idx<len(items)-1: move.append(InlineKeyboardButton("⬇️ پایین",callback_data=f"mdn_{key}"))
    if move: rows.append(move)
    # جابجایی چپ/راست فقط وقتی این نیم‌دکمه با دکمه دیگری هم‌ردیف باشد
    if w=="half" and menu_row_partner(key):
        rows.append([InlineKeyboardButton("↔️ جابجایی چپ و راست",callback_data=f"msw_{key}")])
    rows.append([InlineKeyboardButton("🔙 بازگشت",callback_data="menu_mgr")])
    return InlineKeyboardMarkup(rows)

def _dot(k): return "🟢" if get_setting(k) else "⚫️"

def settings_kb(owner=False):
    notif="🟢" if get_setting("notify_new_user") else "⚫️"
    fwd="🟢" if get_setting("forward_user_msgs") else "⚫️"
    shop="🟢" if get_setting("store_open") else "🔴"
    auto="🟢" if get_setting("faq_auto") else "⚫️"
    scut="🟢" if get_setting("faq_shortcut") else "⚫️"
    unm ="🟢" if get_setting("log_unmatched") else "⚫️"
    trk ="🟢" if get_setting("track_visits") else "⚫️"
    dig ="🟢" if get_setting("weekly_digest") else "⚫️"
    ast ="🟢" if get_setting("assistant") else "⚫️"
    typ ="🟢" if get_setting("typing_delay") else "⚫️"
    ccad="🟢" if get_setting("ai_cc_admin") else "⚫️"
    mini="🟢" if get_setting("miniapp") else "⚫️"
    prof="🟢" if get_setting("profanity_filter") else "⚫️"
    chm="🟢" if get_setting("chat_mode") else "⚫️"
    rows=[[InlineKeyboardButton(f"{shop} فروشگاه باز است",callback_data="stg_store_open")],
          [InlineKeyboardButton(f"{notif} اعلان عضو جدید",callback_data="stg_notify_new_user")],
          [InlineKeyboardButton(f"{fwd} دریافت پیام کاربران",callback_data="stg_forward_user_msgs")],
          [InlineKeyboardButton(f"{auto} پاسخ خودکار سؤال‌ها",callback_data="stg_faq_auto")],
          [InlineKeyboardButton(f"{scut} میان‌بر #کلیدواژه",callback_data="stg_faq_shortcut")],
          [InlineKeyboardButton(f"{unm} ثبت سؤال‌های بی‌پاسخ",callback_data="stg_log_unmatched")],
          [InlineKeyboardButton(f"{trk} حافظه‌ی رفتار مشتری",callback_data="stg_track_visits")],
          [InlineKeyboardButton(f"{dig} گزارش هفتگی",callback_data="stg_weekly_digest")],
          [InlineKeyboardButton(f"{mini} سایت داخل تلگرام",callback_data="stg_miniapp")],
          [InlineKeyboardButton(f"{_dot('followup')} پیشنهاد پیگیری مشتری داغ",callback_data="stg_followup")],
          [InlineKeyboardButton(f"{ast} دستیار هوشمند",callback_data="stg_assistant")],
          [InlineKeyboardButton(f"{typ} «در حال نوشتن…»",callback_data="stg_typing_delay"),
           InlineKeyboardButton(f"{ccad} رونوشت برای مدیر",callback_data="stg_ai_cc_admin")],
          [InlineKeyboardButton(f"{prof} تذکر به توهین و فحش",callback_data="stg_profanity_filter")],
          [InlineKeyboardButton(f"{chm} حالت چت (بدون منو و دکمه)",callback_data="stg_chat_mode")],
          [InlineKeyboardButton(f"{_dot('visits')} رزرو بازدید",callback_data="stg_visits"),
           InlineKeyboardButton(f"{_dot('vision')} فهم عکس (با کلید AI)",callback_data="stg_vision")],
          [InlineKeyboardButton(f"{_dot('morning_brief')} گزارش صبح",callback_data="stg_morning_brief"),
           InlineKeyboardButton(f"{_dot('aftersale')} پیگیری بعد از خرید",callback_data="stg_aftersale")],
          [InlineKeyboardButton(f"{_dot('voice')} فهم ویس (آزمایشی)",callback_data="stg_voice"),
           InlineKeyboardButton(f"{_dot('price_drop')} خبر افت قیمت",callback_data="stg_price_drop")],
          [InlineKeyboardButton(f"{_dot('demand_weekly')} گزارش تقاضای هفتگی",callback_data="stg_demand_weekly")]]
    # مدیریت مدیرها و بازگردانی بک‌آپ فقط دستِ مالک است
    if owner:
        rows.append([InlineKeyboardButton(f"👮 مدیران ربات · {to_fa(len(_admins))}",
                                          callback_data="adm_admins")])
        rows.append([InlineKeyboardButton("💾 پشتیبان‌گیری و بازیابی",callback_data="backup")])
    return InlineKeyboardMarkup(_nav(*rows))

# ── مدیریت مدیرها (فقط مالک)
async def user_label(uid):
    async with db.execute("SELECT first_name,username FROM users WHERE user_id=?",(uid,)) as c:
        r=await c.fetchone()
    if not r: return "—"
    return (r[0] or "—")+(f" · @{r[1]}" if r[1] else "")

async def admin_label(aid):
    """مدیری که هنوز ربات را استارت نکرده نامی در دیتابیس ندارد — آیدی‌اش را نشان بده."""
    l=await user_label(aid)
    return str(aid) if l=="—" else l

async def admins_text():
    lines=["<b>👮 مدیران ربات</b>",HR]
    for aid in admin_ids():
        if aid==OWNER_ID:      tag="👑 مالک"
        elif aid in _ADMIN_ENV: tag="🔒 ثابت (از فایل .env)"
        else:                   tag="👤 مدیر"
        lines.append(f"{tag} — {esc(await user_label(aid))}\n🆔 <code>{aid}</code>")
    lines += [HR,
              "هر مدیر پیام‌های مشتری‌ها را می‌گیرد و به پنل دسترسی دارد.",
              "بک‌آپ، بازگردانی و همین صفحه فقط برای مالک باز است."]
    return "\n".join(lines)

def admins_kb():
    rows=[[InlineKeyboardButton("➕ افزودن مدیر",callback_data="adm_add")]]
    for aid in admin_ids():
        if aid in _ADMIN_ENV: continue   # مالک و مدیرهای .env از پنل حذف نمی‌شوند
        rows.append([InlineKeyboardButton(f"🗑 حذف {aid}",callback_data=f"adm_del_{aid}")])
    return InlineKeyboardMarkup(_nav(*rows,back="settings_menu"))

def users_menu_kb(): return InlineKeyboardMarkup(_nav(
    [InlineKeyboardButton("🔍 جستجوی کاربر",callback_data="users_search")],
    [InlineKeyboardButton("👥 همه کاربران",callback_data="ul_all_0"),
     InlineKeyboardButton("🆕 امروز",callback_data="ul_today_0")],
    [InlineKeyboardButton("📆 این هفته",callback_data="ul_week_0"),
     InlineKeyboardButton("🚫 بلاک‌شده‌ها",callback_data="ul_blocked_0")],
))

def users_list_kb(rows,off,ft,total):
    btns=[[InlineKeyboardButton(f"{'🚫 ' if r[4] else ''}{r[1] or '—'} | {r[0]}",callback_data=f"uv_{r[0]}")] for r in rows]
    nav=[]
    if off>0: nav.append(InlineKeyboardButton("◀️",callback_data=f"ul_{ft}_{off-15}"))
    if off+15<total: nav.append(InlineKeyboardButton("▶️",callback_data=f"ul_{ft}_{off+15}"))
    if nav: btns.append(nav)
    btns.append([InlineKeyboardButton("🔙",callback_data="users_menu")]); return InlineKeyboardMarkup(btns)

# پاسخ به مشتری فقط از راه چت خود تلگرام است (ریپلای روی پیام فوروارد‌شده)،
# پس اینجا دکمه‌ی «پیام به کاربر» نداریم.
def udetail_kb(uid,is_bl): return InlineKeyboardMarkup([
    [InlineKeyboardButton("✅ رفع بلاک" if is_bl else "🚫 بلاک",callback_data=f"utog_{uid}")],
    [InlineKeyboardButton("🔙",callback_data="users_menu")]])


# ── send with banner
# ── عکس‌ها ───────────────────────────────────────
# تلگرام هر عکس را در چند اندازه نگه می‌دارد و برای هرکدام یک file_id می‌دهد.
# با ذخیره‌ی file_id، عکس فقط یک‌بار آپلود می‌شود و برای همیشه بازاستفاده
# می‌گردد. انتخاب نسخه‌ی مناسب (نه بزرگ‌ترین) یعنی کاربران حجم کمتری دانلود
# می‌کنند — بدون نیاز به هیچ کتابخانه‌ی پردازش تصویر.
BANNER_MAX_W = 1280      # عرض هدف برای بنر
THUMB_MAX_W  = 320       # عرض هدف برای پیش‌نمایش پنل

def _area(p): return (getattr(p,"width",0) or 0)*(getattr(p,"height",0) or 0)

def pick_photo(sizes,max_w=BANNER_MAX_W):
    """سبک‌ترین نسخه‌ای که هنوز کیفیت کافی دارد (عرض ≤ max_w)."""
    if not sizes: return None
    ordered=sorted(sizes,key=_area)
    fit=[p for p in ordered if (getattr(p,"width",0) or 0)<=max_w]
    return fit[-1] if fit else ordered[0]

def human_kb(n):
    try: n=int(n or 0)
    except Exception: return "؟"
    return f"{to_fa(round(n/1024))} کیلوبایت" if n else "؟"

SHOP_NAME = "استوک لند"

# ── حذف لینک نقشه وقتی کارت لوکیشن جایگزینش می‌شود ─────────
_MAP_URL_RE = re.compile(
    r"https?://\S*(?:maps\.app\.goo\.gl|goo\.gl/maps|google\.[a-z.]+/maps|maps\.google"
    r"|neshan\.org|nshn\.ir|balad\.ir|waze\.com|openstreetmap\.org|osm\.org)\S*",
    re.IGNORECASE)
_ARROWS = "👇⬇↓👉➡️⬅"
# واژه‌هایی که نشان می‌دهند یک خط فقط برای اشاره به لینک نقشه نوشته شده
_MAP_WORDS = ("گوگل","مپ","map","نقشه","لینک","link","مسیریاب","مسیر یاب",
              "لوکیشن","موقعیت","نشان","بلد","waze","google")

def _rstrip_arrows(t):
    while t and (t[-1] in _ARROWS or t[-1] in " \u200c\ufe0f"):
        t=t[:-1]
    return t.rstrip()

def _strip_urls(text,url_re):
    """لینک‌های منطبق و هر چیزی که فقط به آن‌ها اشاره می‌کرد را برمی‌دارد."""
    if not text or not url_re.search(text): return text

    def _is_label(t):
        """برچسب کوتاهی که فقط نام لینک بوده — نه یک جمله‌ی واقعی."""
        return len(t)<=22 and not t.rstrip().endswith((".","،","!","؟",":"))

    out=[]
    for line in text.splitlines():
        had_url=bool(url_re.search(line))
        cleaned=url_re.sub("",line).strip()
        # خطی که جز لینک چیزی نداشت (یا فقط «🔗» از آن مانده)
        if had_url and (not cleaned or not any(ch.isalnum() for ch in cleaned)):
            # برچسبِ بالای آن («📸 Instagram») هم مرجعی ندارد — نام روی
            # خودِ دکمه نوشته شده است.
            if out and _is_label(out[-1]): out.pop()
            continue
        if not cleaned: continue
        low=cleaned.lower()
        if any(a in cleaned for a in _ARROWS) and any(w in low for w in _MAP_WORDS):
            continue                                    # اشاره‌گرِ بی‌مرجع
        if had_url:
            bare=cleaned.rstrip(" :：-–—»>|،,").strip()
            if not bare or (len(cleaned)<=25 and cleaned[-1] in ":：-–—»>|"):
                continue                                # برچسب معلق
        cleaned=_rstrip_arrows(cleaned)
        if cleaned: out.append(cleaned)
    res=[]
    for line in out:
        if not line and (not res or not res[-1]): continue
        res.append(line)
    return "\n".join(res).strip()

def strip_map_links(text):
    """لینک نقشه را برمی‌دارد چون کارت نقشه جایش را گرفته.
    غیرمخرب — متن اصلی در data.json دست‌نخورده می‌ماند."""
    return _strip_urls(text,_MAP_URL_RE)

# ── لینک‌های شبکه‌های اجتماعی → دکمه ─────────────────────
SHOP_SITE = "stland.ir"      # دامنه‌ی خود فروشگاه — برای نام‌گذاری دکمه
_ANY_URL_RE = re.compile(
    r"https?://\S+"
    r"|(?<![\w@./])(?:www\.)?[\w-]+\.(?:ir|com|net|org|me|ai|io|co)(?:/\S*)?",
    re.IGNORECASE)
_LINK_LABELS = (
    ("instagram.","📸 اینستاگرام"), ("t.me","✈️ تلگرام"), ("telegram.","✈️ تلگرام"),
    ("ble.ir","💬 بله"), ("bale.ai","💬 بله"), ("eitaa.","📱 ایتا"),
    ("rubika.","🟣 روبیکا"), ("rubino.","🟣 روبینو"), ("wa.me","💚 واتساپ"),
    ("whatsapp.","💚 واتساپ"), ("aparat.","🎬 آپارات"), ("youtube.","▶️ یوتیوب"),
    ("youtu.be","▶️ یوتیوب"), ("linkedin.","💼 لینکدین"), ("twitter.","✖️ ایکس"),
    ("x.com","✖️ ایکس"), ("facebook.","📘 فیس‌بوک"), ("divar.","🔷 دیوار"),
)

def label_for_url(url):
    low=url.lower()
    for frag,lbl in _LINK_LABELS:
        if frag in low: return lbl
    host=re.sub(r"^https?://","",low).split("/")[0].replace("www.","")
    if host and SHOP_SITE in host: return "🌐 وب‌سایت فروشگاه"
    return f"🔗 {host}" if host else "🔗 لینک"

def extract_links(text):
    """(عنوان، لینک) برای هر لینک متن — بدون تکرار، به ترتیب ظهور."""
    out=[]; seen=set()
    for m in _ANY_URL_RE.finditer(text or ""):
        u=normalize_url(m.group(0).rstrip(".،,؛;"))
        if not u or u in seen: continue
        seen.add(u); out.append((label_for_url(u),u))
    return out

# ════════════════════════════════════════════════
#  FAQ — پاسخ خودکار به سؤال‌های تکراری
# ════════════════════════════════════════════════
# هیچ دکمه‌ای به منوی مشتری اضافه نمی‌شود: مشتری سؤالش را مثل همیشه
# می‌نویسد، اگر با کلیدواژه‌های ادمین جور بود همان‌جا جواب می‌گیرد، و
# پیامش باز هم برای مدیرها فوروارد می‌شود تا اگر ناقص بود کاملش کنند.
faq: list = []

# ی/ك عربی → فارسی، حذف نیم‌فاصله و علائم، تا نوشتار مشتری مانع تطبیق نشود
_AR_FIX = str.maketrans("يكةۀأإآؤ", "یکههاااو")
_PUNCT_RE = re.compile(r"[\u200c\u200f\u200e?؟!.,،؛;:\-_()\[\]{}\"'«»]+")

def faq_norm(t):
    t=(t or "").translate(_AR_FIX).translate(FA_DIGITS).lower()
    t=_PUNCT_RE.sub(" ",t)
    return " "+re.sub(r"\s+"," ",t).strip()+" "

def faq_match(text):
    """اولین سؤال آماده‌ای که کلیدواژه‌اش در متن مشتری هست.

    تطبیق فقط با کلیدواژه‌های خودِ ادمین است — هیچ حدسی در کار نیست.
    اگر مطمئن نباشیم چیزی نمی‌گوییم؛ جواب غلط از جواب ندادن بدتر است.
    بلندترین کلیدواژه برنده است تا «گارانتی طلایی» بر «گارانتی» بچربد.
    """
    if not text: return None
    n=faq_norm(text)
    best=None; best_len=0
    for item in faq:
        if not item.get("enabled",True) or not item.get("answer"): continue
        for k in item.get("keys",[]):
            kn=faq_norm(k).strip()
            if len(kn)<2 or kn not in n: continue
            if len(kn)>best_len: best,best_len=item,len(kn)
    return best

def faq_title(item):
    """نام خوانا — برچسب دکمه، یا اولین کلیدواژه، یا ابتدای پاسخ."""
    if item.get("button"): return item["button"]
    ks=item.get("keys") or []
    return ks[0] if ks else _fit(item.get("answer",""),30)

def faq_photo_stamp(item):
    """«لیست ۲۱ مرداد» — تاریخِ عکس روی خودِ جواب، تا اگر روزی آپدیت
    نشد مشتری خودش بفهمد و بپرسد."""
    ts=item.get("photo_at")
    if not ts: return ""
    try: d=datetime.strptime(ts,"%Y-%m-%d %H:%M:%S")
    except Exception: return ""
    j=jdatetime.datetime.fromgregorian(datetime=d)
    return f"🗓 {to_fa(j.day)} {MONTH_FA[j.month]}"

async def send_faq(msg,item,footer=True,chat=False,lead="",values=None,extra_rows=None):
    """پاسخ آماده — اگر عکس داشته باشد با عکس، وگرنه متنی.

    chat=True یعنی لحن گفت‌وگو: بدون قاب و سرتیتر، مثل پیام یک آدم.
    پاسخ‌های چندشکلی («---») و جای‌نگهدارها ({name}، {product}…) فقط
    همین‌جا پر می‌شوند تا هیچ‌وقت خام به مشتری نرسند."""
    kb=merge_kb(faq_kb_for(item),extra_rows)
    raw=brain.pick_variant(item.get("answer","")) if chat else item.get("answer","")
    if values is not None or chat: raw=brain.fill(raw,**(values or {}))
    body=strip_text_links(raw) if faq_kb_for(item) else raw
    stamp=faq_photo_stamp(item)
    if chat:
        parts=[esc(x) for x in (lead,body) if x and x.strip()]
        if stamp and item.get("photo"): parts.append(f"<i>{esc(stamp)}</i>")
        txt="\n\n".join(parts) or "👇"
    else:
        head=f"<b>💡 {esc(faq_title(item))}</b>"
        if stamp: head += f"  ·  {esc(stamp)}"
        tail=("\n\n<i>اگر پاسخ کامل نبود نگران نباشید — همکاران ما هم پیام شما را "
              "دیدند و جواب می‌دهند.</i>") if footer else ""
        txt=f"{head}\n{HR}\n{esc(body)}{tail}"
    if item.get("photo"):
        await msg.reply_photo(photo=item["photo"],caption=_fit(txt,CAP_LIMIT),
                              parse_mode="HTML",reply_markup=kb)
    else:
        await msg.reply_text(_fit(txt,TEXT_LIMIT),parse_mode="HTML",
                             reply_markup=kb or main_menu(),disable_web_page_preview=True)

def faq_kb_for(item):
    """لینک‌های داخل پاسخ → دکمه، مثل بقیه‌ی بخش‌ها."""
    links=extract_links(item.get("answer",""))
    btns=[]; row=[]
    for i,(title,url) in enumerate(links):
        row.append(link_button(title,url))
        if len(row)==2 or len(title)>18 or i==len(links)-1:
            btns.append(row); row=[]
    if row: btns.append(row)
    return InlineKeyboardMarkup(btns) if btns else None

# نشانه‌ی متن نمونه‌ای که هنوز ادمین ننوشته (نسخه‌های قبلی چنین نمونه‌هایی
# می‌ساختند؛ هنگام کاشت نیت‌های پیش‌فرض با نسخه‌ی کامل جایگزین می‌شوند)
PLACEHOLDER_MARK = "را اینجا بنویسید"

# ── سؤال‌های بی‌پاسخ: چیزی که مشتری پرسید و هیچ جوابی برایش نبود.
# فهرستِ سؤال‌های آماده را به‌جای حدسِ ادمین، از خودِ مشتری‌ها می‌سازد.
unmatched: list = []      # [{"text","count","last","uid"}]
UNMATCHED_MAX = 200
_UNM_MIN, _UNM_MAX = 3, 200   # کوتاه‌تر از این حرف نیست، بلندتر از این متن است

# یک مغز (۲۹ آبان ۱۴۰۵): سؤال نفهمیده‌ی هر سه پلتفرم در همین یک فهرست جمع می‌شود (بله و اینستاگرام از صف پنل)؛
# بازبینی هفتگی، خوشه‌ها و «یاد بگیر» روی همه کار می‌کند و یادگرفته در دانش مشترک به هر سه می‌رسد.
SRC_ICON = {"tg":"✈️","bale":"💬","ig":"📸"}
MY_SRC = "bale" if IS_BALE else "tg"
HERE = "💬 بله" if IS_BALE else "✈️ تلگرام"      # کانالی که پیام واقعاً در آن نوشته شده (خط اول هر کارت مشتری)

def unm_src(it):
    """نشان پلتفرم‌هایی که این سؤال از آن‌ها آمده؛ برای سؤال فقط تلگرام خالی (مثل قبل)."""
    ss=it.get("srcs") or ["tg"]
    return "" if ss==["tg"] else " "+"".join(SRC_ICON.get(x,"") for x in ss)

def _who(user):
    if not user: return ""
    return ((getattr(user,"first_name","") or "")+(f" @{user.username}" if getattr(user,"username",None) else "")).strip()[:60]

async def log_unmatched(text,user=None,src=None,who="",ext_uid=None):
    """who/ext_uid: چه کسی پرسید (برای کارت جزئیات در بازبینی). uid فقط برای مشتری همین ربات تلگرام است
    تا «فرستادن جواب» هرگز به آیدی پلتفرم دیگری نرود؛ آیدی بله و نام کاربری اینستاگرام در ext_uid/who."""
    if not get_setting("log_unmatched"): return
    t=(text or "").strip()
    if not (_UNM_MIN <= len(t) <= _UNM_MAX): return
    src=src if src in SRC_ICON else MY_SRC
    who=who or _who(user)
    if SHARED_FILES:          # ربات بله: به فهرست مشترک در ربات تلگرام
        try: shared_queue({"op":"unmatched_add","text":t,"src":src,"who":who,"ext_uid":getattr(user,"id",None)})
        except OSError as e: logger.error(f"shared unmatched: {e}")
    else:
        n=faq_norm(t)
        for it in unmatched:
            if faq_norm(it["text"])==n:
                it["count"]=it.get("count",1)+1; it["last"]=gregorian_now()
                if src not in (it.get("srcs") or ["tg"]): it["srcs"]=list(it.get("srcs") or ["tg"])+[src]
                if user and src=="tg": it["uid"]=user.id            # آخرین پرسنده
                if who: it["who"]=who; it["who_src"]=src
                if ext_uid: it["ext_uid"]=ext_uid
                break
        else:
            unmatched.insert(0,{"id":new_btn_id(),"text":t,"count":1,"last":gregorian_now(),
                                "uid":getattr(user,"id",None) if src=="tg" else None,"srcs":[src],
                                "who":who,"who_src":src,"ext_uid":ext_uid})
            del unmatched[UNMATCHED_MAX:]
        await save_unmatched()
    if getattr(user,"id",None):
        try: await record_event(user.id,EV_MISS)
        except Exception as e: logger.debug(f"record miss: {e}")

async def load_unmatched():
    global unmatched
    d=await _rj(UNMATCHED_FILE,list)
    unmatched=[x for x in d if isinstance(x,dict) and x.get("text")][:UNMATCHED_MAX] \
              if isinstance(d,list) else []

async def save_unmatched(): return await _wj(UNMATCHED_FILE,unmatched)

def unmatched_text():
    if not get_setting("log_unmatched"):
        return ("<b>❓ سؤال‌های بی‌پاسخ</b>\n"+HR+
                "\n⚫️ این قابلیت از «تنظیمات» خاموش شده است.")
    if not unmatched:
        return ("<b>❓ سؤال‌های بی‌پاسخ</b>\n"+HR+
                "\nهنوز سؤالی بدون جواب نمانده.")
    top=unmatched_sorted()
    out=["<b>❓ سؤال‌های بی‌پاسخ</b>",HR,
         "پرسش‌هایی که هیچ سؤال آماده‌ای جوابشان را نداشت، از هر سه پلتفرم (📸 اینستاگرام، 💬 بله) — "
         "پرتکرارها اول. روی هرکدام بزنید تا از رویش سؤال آماده بسازید.",HR]
    for it in top[:20]:
        c=it.get("count",1)
        out.append(f"• {esc(_fit(it['text'],70))}"+(f"  ×{to_fa(c)}" if c>1 else "")+unm_src(it))
    return _fit("\n".join(out),TEXT_LIMIT)

def unmatched_kb():
    rows=[]
    for it in unmatched_sorted()[:10]:
        c=it.get("count",1)
        # شناسه‌ی ثابت، نه شماره‌ی ردیف: اگر بین نمایش و تپ سؤال تازه‌ای
        # برسد، ترتیب عوض می‌شود و ردیف اشتباه باز می‌شد
        rows.append([InlineKeyboardButton(
            f"➕ {_fit(it['text'],28)}"+(f" ×{to_fa(c)}" if c>1 else ""),
            callback_data=f"unm_v_{it.get('id','?')}")])
    if unmatched:
        rows.append([InlineKeyboardButton("🗑 پاک کردن فهرست",callback_data="unm_clear")])
    return InlineKeyboardMarkup(_nav(*rows,back="faq_menu"))

def unmatched_sorted():
    """پرتکرارها اول؛ در تساوی، تازه‌ترها بالاتر."""
    by_date=sorted(unmatched,key=lambda x:x.get("last",""),reverse=True)
    return sorted(by_date,key=lambda x:-x.get("count",1))

def unmatched_by_id(uid):
    return next((x for x in unmatched if x.get("id")==uid),None)

async def load_faq():
    global faq
    data=await _rj(FAQ_FILE,list)
    faq=[x for x in data if isinstance(x,dict) and (x.get("answer") or x.get("action"))] \
        if isinstance(data,list) else []
    if FAQ_FILE in SHARED_FILES: _shared_snap["faq"]={x.get("id"):_fsig(x) for x in faq}
    await seed_intents()
    if FAQ_FILE in SHARED_FILES: _shared_snap["faq"]={x.get("id"):_fsig(x) for x in faq}
    logger.info(f"faq: {len(faq)} نیت/سؤال آماده")

async def save_faq():
    if FAQ_FILE in SHARED_FILES: return shared_push_faq()
    return await _wj(FAQ_FILE,faq)

# ── ربات بله: هر چه در بله یاد گرفته یا اضافه شود، از صف پنل به ربات تلگرام می‌رود تا در دانش مشترک ثبت شود
_shared_snap: dict = {"faq":{},"data":{}}
_FSIG_KEYS = ("keys","examples","answer","action","enabled")

def _fsig(x): return json.dumps({k:x.get(k) for k in _FSIG_KEYS},ensure_ascii=False,sort_keys=True)

def shared_queue(op):
    d=os.path.join(KNOWLEDGE_DIR,"inbox"); os.makedirs(d,exist_ok=True)
    name=f"{time.time_ns()}-{secrets.token_hex(3)}.json"; tmp=os.path.join(d,name+".tmp")
    with open(tmp,"w",encoding="utf-8") as f: json.dump(op,f,ensure_ascii=False)
    os.replace(tmp,os.path.join(d,name))

def shared_push_faq():
    """تفاوت faq در حافظه با آخرین نسخه‌ی خوانده‌شده ← تغییرهای صف (شمارنده‌ی بازدید حساب نیست).
    کلیدواژه و جمله‌ی نمونه «افزودنی» فرستاده می‌شوند تا یادگرفته‌های هم‌زمان تلگرام پاک نشوند."""
    old=_shared_snap["faq"]; now={x.get("id"):x for x in faq if x.get("id")}
    try:
        for iid,x in now.items():
            if old.get(iid)!=_fsig(x):
                shared_queue({"op":"intent_upsert","merge":True,
                              "item":{"id":iid,**{k:x.get(k) for k in _FSIG_KEYS if x.get(k) is not None}}})
        for iid in set(old)-set(now):
            if iid: shared_queue({"op":"intent_delete","id":iid})
    except OSError as e:
        logger.error(f"shared push: {e}"); return False
    _shared_snap["faq"]={iid:_fsig(x) for iid,x in now.items()}
    return True

def faq_item(fid): return next((x for x in faq if x.get("id")==fid),None)

def price_item():
    """نیت جستجوی قیمت و موجودی. اگر صاحب فروشگاه برای «قیمت» سؤال آماده‌ی خودش را ساخته باشد، نیت پیش‌فرض کاشته
    نمی‌شود (seed_intents)؛ جستجوی کالا نباید با آن خاموش شود («xs»، «زیر ۸۰»، «لیست» روی سرور بی‌جواب می‌ماند، ۱ دی ۱۴۰۵)."""
    it=faq_item("i_price")
    if it: return it
    d=next(x for x in DEFAULT_INTENTS if x["id"]=="i_price")
    return {**d,"enabled":True,"suggest":[i for i in d.get("suggest",[]) if faq_item(i)]}

def strip_button_links(text,key):
    """هر لینکی که دکمه شده از متن پنهان می‌شود — دکمه جای لینک آبی را
    گرفته و نگه داشتن هر دو فقط شلوغی است. غیرمخرب: متن اصلی می‌ماند."""
    return _strip_link_list(text,[u for _,u in section_links(key)])

def strip_text_links(text):
    """فقط لینک‌های خودِ متن — برای جاهایی که بخش (key) در کار نیست، مثل FAQ."""
    return _strip_link_list(text,[])

def _strip_link_list(text,urls):
    # لینک‌هایی که در خود متن بودند هم باید بروند حتی اگر شکل کوتاه نوشته شده‌اند
    urls=list(urls)+[m.group(0) for m in _ANY_URL_RE.finditer(text or "")]
    if not urls: return text
    parts=[]
    for u in urls:
        parts.append(re.escape(u.rstrip("/")))
        parts.append(re.escape(re.sub(r"^https?://(?:www\.)?","",u).rstrip("/")))
    rx=re.compile(r"(?:https?://)?(?:www\.)?(?:"+"|".join(parts)+r")/?",re.IGNORECASE)
    return _strip_urls(text,rx)

def place_active(key):
    pl=places.get(key) or {}
    return bool(pl.get("active") and pl.get("lat") is not None and pl.get("lon") is not None)

async def send_place(msg,key,kb=None):
    """کارت نقشه‌ی بومی تلگرام برای این بخش.

    sendVenue نه caption می‌پذیرد نه photo (محدودیت Bot API)، ولی reply_markup
    می‌پذیرد — پس دکمه‌های خود بخش زیر همین کارت می‌نشینند و همه‌چیز در یک
    پیام واحد جمع می‌شود: نقشه + نام + آدرس + دکمه‌ها.
    """
    if not place_active(key): return False
    pl=places[key]
    try:
        await msg.reply_venue(latitude=float(pl["lat"]),longitude=float(pl["lon"]),
                              title=pl.get("title") or SHOP_NAME,
                              address=pl.get("address") or "",
                              reply_markup=kb)
        return True
    except Exception as e:
        logger.error(f"venue[{key}]: {e}")
        try:
            await msg.reply_location(latitude=float(pl["lat"]),longitude=float(pl["lon"]),
                                     reply_markup=kb)
            return True
        except Exception as e2:
            logger.error(f"location[{key}]: {e2}")
            return False

async def send_place_preview(msg,key):
    pl=places.get(key) or {}
    if pl.get("lat") is None: return
    await msg.reply_venue(latitude=float(pl["lat"]),longitude=float(pl["lon"]),
                          title=pl.get("title") or SHOP_NAME,
                          address=pl.get("address") or "")

async def typing(msg,photo=False):
    """نشانگر «در حال نوشتن» — پاسخ زنده‌تر حس می‌شود."""
    try: await msg.chat.send_action("upload_photo" if photo else "typing")
    except Exception: pass

async def send_banner(msg,text,key,kb=None):
    b=get_banner(key)
    await typing(msg,photo=bool(b.get("active") and b.get("file_id")))
    if b.get("active") and b.get("file_id"):
        try:
            await msg.reply_photo(photo=b["file_id"],caption=_fit(text,CAP_LIMIT),
                                  parse_mode="HTML",reply_markup=kb)
            return
        except Exception as e: logger.error(f"banner[{key}]: {e}")
    await msg.reply_text(_fit(text,TEXT_LIMIT),parse_mode="HTML",
                         reply_markup=kb,disable_web_page_preview=True)

# ════════════════════════════════════════════════
#  BROADCAST — مقاوم در برابر ری‌استارت، زمان‌بندی‌شده، مخاطب‌محور
# ════════════════════════════════════════════════
# کار پخش روی دیسک (broadcast.json) ذخیره می‌شود و پس از هر ۲۰ ارسال
# به‌روزرسانی می‌گردد؛ اگر ربات وسط پخش ری‌استارت شود، از همان نفر بعدی
# ادامه می‌دهد و هیچ‌کس دو بار پیام نمی‌گیرد.
_bc_job: dict = None     # کار جاری
_bc_task = None          # asyncio.Task در حال ارسال
_bc_cancel = False

BC_AUDIENCE = {
    "all":      ("👥 همه‌ی کاربران",   ""),
    "active30": ("🔥 فعال‌های ۳۰ روز",  "AND last_seen>=datetime('now','-30 days','localtime')"),
    "new7":     ("🆕 تازه‌واردهای هفته","AND joined_at>=datetime('now','-7 days','localtime')"),
    "cold90":   ("💤 غایب‌های ۹۰ روز+", "AND last_seen<datetime('now','-90 days','localtime')"),
}

_bc_interest: dict = {}      # شماره ← عبارت جست‌وجو (داده‌ی دکمه کوتاه بماند)

async def bc_interest_top(limit=5):
    """پرتقاضاترین جست‌وجوهای ۳۰ روز اخیر: [(شماره، عبارت، تعداد نفر)]."""
    since=(datetime.now(IRAN_TZ)-timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    async with db.execute("SELECT q,COUNT(DISTINCT user_id) n FROM searches WHERE ts>=? GROUP BY q "
                          "HAVING n>=2 ORDER BY n DESC LIMIT ?",(since,limit)) as c:
        rows=await c.fetchall()
    _bc_interest.clear()
    out=[]
    for i,(q,n) in enumerate(rows):
        _bc_interest[str(i)]=q; out.append((str(i),q,n))
    return out

async def bc_uids(aud):
    """فهرست مقصد. بلاک‌شده‌ها، کسانی که ربات را حذف کرده‌اند و خودِ مدیرها
    همیشه بیرون‌اند (مدیر پیش‌نمایش را دیده، لازم نیست دوباره بگیرد)."""
    if aud.startswith("sub:"):
        tid=aud[4:]
        if not topic_item(tid): return []
        async with db.execute(
            "SELECT s.user_id FROM subs s JOIN users u ON u.user_id=s.user_id "
            "WHERE s.topic=? AND u.is_blocked=0 AND u.has_left=0",(tid,)) as c:
            rows=await c.fetchall()
        return [r[0] for r in rows if not is_admin(r[0])]
    if aud.startswith("int:"):
        # علاقه‌مندان یک محصول: کسانی که در ۳۰ روز اخیر همان را جست‌وجو کرده‌اند (پیام هدفمند، نه به همه)
        q=_bc_interest.get(aud[4:])
        if not q: return []
        since=(datetime.now(IRAN_TZ)-timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        async with db.execute(
            "SELECT DISTINCT s.user_id FROM searches s JOIN users u ON u.user_id=s.user_id "
            "WHERE s.q=? AND s.ts>=? AND u.is_blocked=0 AND u.has_left=0",(q,since)) as c:
            rows=await c.fetchall()
        return [r[0] for r in rows if not is_admin(r[0])]
    if aud.startswith("src:"):
        src=aud[4:]
        if not _SRC_RE.match(src): return []
        async with db.execute(
            "SELECT user_id FROM users WHERE is_blocked=0 AND has_left=0 AND source=?",(src,)) as c:
            rows=await c.fetchall()
    else:
        cond=BC_AUDIENCE.get(aud,BC_AUDIENCE["all"])[1]
        async with db.execute(
            f"SELECT user_id FROM users WHERE is_blocked=0 AND has_left=0 {cond}") as c:
            rows=await c.fetchall()
    return [r[0] for r in rows if not is_admin(r[0])]

def bc_label(aud):
    if aud.startswith("sub:"):
        t=topic_item(aud[4:]); return "🔔 "+(t["title"] if t else aud[4:])
    if aud.startswith("int:"): return "🔎 علاقه‌مندان «"+_bc_interest.get(aud[4:],"؟")+"»"
    if aud.startswith("src:"): return "🎯 "+SOURCE_LABELS.get(aud[4:],aud[4:])
    return BC_AUDIENCE.get(aud,BC_AUDIENCE["all"])[0]

async def bc_save():
    if _bc_job is None:
        try: os.unlink(BROADCAST_FILE)
        except FileNotFoundError: pass
        except Exception as e: logger.error(f"bc unlink: {e}")
        return True
    return await _wj(BROADCAST_FILE,_bc_job)

async def bc_load():
    global _bc_job
    d=await _rj(BROADCAST_FILE,lambda:None)
    if isinstance(d,dict) and isinstance(d.get("queue"),list) and d.get("status") in ("pending","running"):
        _bc_job=d
        logger.info(f"broadcast: کار نیمه‌تمام بازیابی شد — {d.get('i',0)}/{len(d['queue'])}")
    else:
        _bc_job=None

def bc_when_text(ts):
    t=datetime.fromtimestamp(ts,IRAN_TZ)
    j=jdatetime.datetime.fromgregorian(datetime=t)
    return f"{to_fa(j.day)} {MONTH_FA[j.month]} ساعت {to_fa(t.strftime('%H:%M'))}"

def bc_status_text():
    """خلاصه‌ی کار جاری برای صفحه‌ی پخش."""
    j=_bc_job
    if not j: return None
    n=len(j["queue"])
    if j["status"]=="pending" and j.get("run_at"):
        return (f"<b>⏰ پخش زمان‌بندی‌شده</b>\n{HR}\n"
                f"🎯 {esc(bc_label(j['audience']))} — {to_fa(n)} نفر\n"
                f"🕐 ارسال در {esc(bc_when_text(j['run_at']))}\n\n"
                f"{esc(_fit(j['text'] or '🖼 (تصویر)',300))}")
    return (f"<b>📢 پخش در حال اجرا</b>\n{HR}\n"
            f"🎯 {esc(bc_label(j['audience']))}\n"
            f"✔️ {to_fa(j['ok'])}  ❌ {to_fa(j['fail'])}  ·  {to_fa(j['i'])}/{to_fa(n)}")

def bc_status_kb():
    j=_bc_job
    if not j: return InlineKeyboardMarkup(_nav())
    cb="bc_kill" if j["status"]=="pending" else "bc_stop"
    lbl="🗑 لغو پخش زمان‌بندی‌شده" if j["status"]=="pending" else "🛑 توقف پخش"
    return InlineKeyboardMarkup(_nav([InlineKeyboardButton(lbl,callback_data=cb)],
                                     [InlineKeyboardButton("🔄 بروزرسانی",callback_data="broadcast")]))

async def bc_aud_kb():
    """انتخاب مخاطب — تعداد هر گروه کنار نامش."""
    rows=[]
    for k,(lbl,_) in BC_AUDIENCE.items():
        rows.append([InlineKeyboardButton(f"{lbl} · {to_fa(len(await bc_uids(k)))}",
                                          callback_data=f"bc_aud_{k}")])
    for t in topics:
        n=await sub_count(t["id"])
        if n: rows.append([InlineKeyboardButton(
            f"🔔 {t['title']} · {to_fa(n)}",callback_data=f"bc_aud_sub:{t['id']}")])
    for i,q,_ in await bc_interest_top():
        n=len(await bc_uids("int:"+i))
        if n: rows.append([InlineKeyboardButton(f"🔎 علاقه‌مندان {_fit(q,26)} · {to_fa(n)}",
                                                callback_data=f"bc_aud_int:{i}")])
    for src,cnt in await source_stats():
        if src and src!="—" and cnt:
            n=len(await bc_uids("src:"+src))
            if n: rows.append([InlineKeyboardButton(
                f"🎯 {SOURCE_LABELS.get(src,src)} · {to_fa(n)}",callback_data=f"bc_aud_src:{src}")])
    return InlineKeyboardMarkup(_nav(*rows))

def bc_confirm_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ ارسال فوری",callback_data="bc_go")],
        [InlineKeyboardButton("⏰ زمان‌بندی",callback_data="bc_when")],
        [InlineKeyboardButton("↩️ انصراف",callback_data="bc_no")]])

def bc_when_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏰ ۱ ساعت دیگر",callback_data="bc_in_60"),
         InlineKeyboardButton("⏰ ۳ ساعت دیگر",callback_data="bc_in_180")],
        [InlineKeyboardButton("🌅 فردا ساعت ۱۰:۰۰",callback_data="bc_in_t10"),
         InlineKeyboardButton("🕐 ساعت دلخواه",callback_data="bc_in_ask")],
        [InlineKeyboardButton("↩️ انصراف",callback_data="bc_no")]])

def bc_next_at(hh,mm):
    """نزدیک‌ترین رخداد بعدیِ این ساعت به وقت تهران."""
    now=datetime.now(IRAN_TZ)
    t=now.replace(hour=hh,minute=mm,second=0,microsecond=0)
    if t<=now: t+=timedelta(days=1)
    return t.timestamp()

async def bc_create(ctx,by,run_at=None):
    """ساخت کار پخش از پیش‌نویسِ داخل user_data."""
    global _bc_job
    aud=ctx.user_data.get("bc_aud","all")
    queue=await bc_uids(aud)
    _bc_job={"id":secrets.token_hex(4),"text":ctx.user_data.get("bc_text","") or "",
             "photo":ctx.user_data.get("bc_photo"),"audience":aud,"queue":queue,
             "i":0,"ok":0,"fail":0,"gone":0,"by":by,"run_at":run_at,
             "status":"pending" if run_at else "running",
             "created":gregorian_now(),"msg_id":None}
    for k in ("bc_aud","bc_text","bc_photo"): ctx.user_data.pop(k,None)
    await bc_save()
    return _bc_job

def bc_start(bot):
    global _bc_task
    if _bc_task is None or _bc_task.done():
        _bc_task=asyncio.ensure_future(bc_run(bot))

async def bc_run(bot):
    """ارسال از همان نفری که مانده بود. تنها جایی که _bc_job پاک می‌شود."""
    global _bc_job,_bc_cancel
    job=_bc_job
    if not job: return
    job["status"]="running"; _bc_cancel=False
    q=job["queue"]; total=len(q)
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("🛑 توقف پخش",callback_data="bc_stop")]])

    async def status(txt,markup=kb):
        try:
            if job.get("msg_id"):
                await bot.edit_message_text(txt,chat_id=job["by"],
                                            message_id=job["msg_id"],reply_markup=markup)
            else:
                m=await bot.send_message(job["by"],txt,reply_markup=markup)
                job["msg_id"]=m.message_id
        except Exception: pass

    async def send_one(uid):
        if job["photo"]:
            await bot.send_photo(uid,photo=job["photo"],caption=job["text"] or None)
        else:
            await bot.send_message(uid,job["text"])

    await status(f"📢 در حال ارسال به {to_fa(total)} نفر…")
    try:
        while job["i"]<total:
            if _bc_cancel:
                job["status"]="canceled"
                _bc_job=None; _bc_cancel=False; await bc_save()
                await status(f"🛑 پخش متوقف شد\n✔️ {to_fa(job['ok'])}  ❌ {to_fa(job['fail'])}",None)
                return
            uid=q[job["i"]]
            try:
                await send_one(uid); job["ok"]+=1
            except Forbidden:
                # ربات را بلاک/حذف کرده — علامت بزن تا پخش‌های بعدی وقت تلف نکنند
                job["gone"]+=1; job["fail"]+=1
                await mark_left(uid)
            except Exception as e:
                retry=getattr(e,"retry_after",None)
                if retry:
                    await asyncio.sleep(float(retry)+1)
                    try: await send_one(uid); job["ok"]+=1
                    except Exception: job["fail"]+=1
                else: job["fail"]+=1
            job["i"]+=1
            await asyncio.sleep(0.05)   # همیشه — وگرنه زنجیره‌ی خطا API را می‌کوبد
            if job["i"]%20==0 or job["i"]==total:
                await bc_save()
                await status(f"📢 {to_fa(job['ok'])}✔️ {to_fa(job['fail'])}❌  "
                             f"{to_fa(job['i'])}/{to_fa(total)}",
                             kb if job["i"]<total else None)
    except asyncio.CancelledError:
        await bc_save(); raise
    except Exception as e:
        # کار پاک نمی‌شود تا حلقه‌ی زمان‌بند دوباره از همین‌جا ادامه دهد
        logger.error(f"broadcast: {e}",exc_info=True)
        await bc_save()
        await status(f"⚠️ پخش موقتاً متوقف شد ({to_fa(job['i'])}/{to_fa(total)}) — "
                     f"خودکار ادامه پیدا می‌کند.",None)
        return
    job["status"]="done"
    summary=(f"✅ پخش تمام شد\n"
             f"🎯 {bc_label(job['audience'])}\n"
             f"✔️ رسید: {to_fa(job['ok'])}   ❌ نرسید: {to_fa(job['fail'])}")
    if job["gone"]:
        summary+=(f"\n🚪 {to_fa(job['gone'])} نفر ربات را بلاک/حذف کرده بودند — "
                  f"از فهرست پخش کنار گذاشته شدند.")
    _bc_job=None; _bc_cancel=False; await bc_save()
    await status(summary,None)

_BC_MAX_TRIES = 5   # سقف تلاش برای یک کار — جلوگیری از حلقه‌ی بی‌پایان

async def _bc_loop(bot):
    """هر ۲۰ ثانیه: کارِ نیمه‌تمام را از سر بگیر، کارِ زمان‌بندی‌شده را سر وقت اجرا کن."""
    global _bc_job
    await asyncio.sleep(8)          # بگذار راه‌اندازی کامل شود
    announced=set(); tries={}
    while True:
        try:
            job=_bc_job
            if job and (_bc_task is None or _bc_task.done()):
                if not job.get("run_at") or time.time()>=job["run_at"]:
                    n=tries[job["id"]]=tries.get(job["id"],0)+1
                    if n>_BC_MAX_TRIES:
                        # کاری که پشت‌سرهم می‌ترکد نباید تا ابد تلاش کند
                        logger.error(f"broadcast {job['id']}: بعد از {n-1} تلاش رها شد")
                        left=len(job["queue"])-job["i"]
                        by=job["by"]; _bc_job=None; await bc_save()
                        try: await bot.send_message(by,
                            f"⚠️ پخش بعد از چند تلاش ناموفق رها شد — "
                            f"{to_fa(left)} نفر باقی مانده بودند. لطفاً دوباره امتحان کنید.")
                        except Exception: pass
                        continue
                    if job["i"]>0 and job["id"] not in announced:
                        announced.add(job["id"])
                        try: await bot.send_message(job["by"],
                            f"♻️ پخش نیمه‌تمام از سر گرفته شد "
                            f"({to_fa(job['i'])}/{to_fa(len(job['queue']))}).")
                        except Exception: pass
                    job["msg_id"]=None
                    bc_start(bot)
        except Exception as e: logger.error(f"bc_loop: {e}")
        await asyncio.sleep(20)

# ── backup
_backup_registry: list = []  # [{"msg_id": int, "file_id": str, "date": str}]
MAX_BACKUPS = 5

async def load_backup_registry():
    """لیست بکاپ‌های خودکار باید ری‌استارت را دوام بیاورد — وگرنه دقیقاً وقتی
    به بازگردانی نیاز دارید (بعد از کرش) لیست خالی است."""
    global _backup_registry
    data = await _rj(BACKUPS_FILE, list)
    if isinstance(data, list): _backup_registry = data
    logger.info(f"backups: {len(_backup_registry)} بکاپ خودکار بارگذاری شد")

async def save_backup_registry(): await _wj(BACKUPS_FILE, _backup_registry)

def _db_snapshot_bytes() -> bytes:
    """کپی سازگار پایگاه داده (با تغییرهای فایل WAL) از راه sqlite backup API؛ کپی بایت‌به‌بایت فایل زنده ناقص یا خراب می‌شد."""
    import sqlite3, tempfile
    with tempfile.TemporaryDirectory() as d:
        dst_path = os.path.join(d, "users.db")
        src, dst = sqlite3.connect(DB_FILE), sqlite3.connect(dst_path)
        try: src.backup(dst)
        finally: src.close(); dst.close()
        with open(dst_path, "rb") as f: return f.read()

async def send_backup(bot,label="بک‌آپ"):
    global _backup_registry
    ts=shamsi_now().replace(" ","_").replace("—","-").replace(":","-")
    buf=io.BytesIO()
    files=[(DATA_FILE,"data.json"),(BANNER_FILE,"banner.json"),(WORKHOURS_FILE,"workhours.json"),
           (BUTTONS_FILE,"buttons.json"),(SETTINGS_FILE,"settings.json"),(STATS_FILE,"stats.json"),
           (MENU_FILE,"menu.json"),(PLACES_FILE,"places.json"),(ADMINS_FILE,"admins.json"),
           (FAQ_FILE,"faq.json"),(UNMATCHED_FILE,"unmatched.json"),
           (PAGES_FILE,"pages.json"),(TOPICS_FILE,"topics.json"),(LEARN_FILE,"learn.json"),
           (DB_FILE,"users.db")]
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as zf:
        for fp,name in files:
            try:
                if fp == DB_FILE: zf.writestr(name, _db_snapshot_bytes())   # کپی سازگار با WAL، نه بایت‌به‌بایت
                else:
                    async with aiofiles.open(fp,"rb") as f: zf.writestr(name,await f.read())
            except Exception as e: logger.warning(f"backup skip {fp}: {e}")
    buf.seek(0)
    msg=await bot.send_document(OWNER_ID,document=buf,filename=f"backup_{ts}.zip",
                                caption=f"💾 {label} — {shamsi_now()}")
    _backup_registry.append({"msg_id":msg.message_id,"file_id":msg.document.file_id,"date":shamsi_now()})
    # اگر بیشتر از MAX_BACKUPS داریم، قدیمی‌ترین را حذف کن
    while len(_backup_registry)>MAX_BACKUPS:
        old=_backup_registry.pop(0)
        try: await bot.delete_message(OWNER_ID,old["msg_id"])
        except Exception as e: logger.debug(f"backup delete old: {e}")
    await save_backup_registry()

BACKUP_WEEKDAY = 6       # جمعه (در jdatetime: ۰=شنبه … ۶=جمعه)
BACKUP_HOUR    = 3       # ۳ بامداد به وقت تهران
BACKUP_MAX_GAP = 7       # اگر ربات جمعه خاموش بود، بیشتر از این تعداد روز نگذرد

def _backup_due(now):
    """آیا وقت بکاپ هفتگی است؟

    تاریخِ آخرین بکاپ در settings.json می‌ماند، پس ری‌استارت باعث نمی‌شود
    دوباره بکاپ بیاید — قبلاً این حالت در حافظه بود و هر ری‌استارت بعد از
    ساعت هدف، یک بکاپ تکراری می‌فرستاد.
    """
    today=now.strftime("%Y-%m-%d")
    last=settings.get("last_auto_backup") or ""
    if last==today: return False,today
    j=jdatetime.datetime.fromgregorian(datetime=now)
    if j.weekday()==BACKUP_WEEKDAY and now.hour>=BACKUP_HOUR: return True,today
    # اگر ربات روز مقرر خاموش بوده، بکاپ نباید بی‌نهایت عقب بیفتد
    try:
        if not last: return True,today
        gap=(now.date()-datetime.strptime(last,"%Y-%m-%d").date()).days
        if gap>=BACKUP_MAX_GAP: return True,today
    except Exception:
        return True,today
    return False,today

async def weekly_digest():
    """خلاصه‌ی هفته برای مالک — کنار بکاپ جمعه می‌رود.

    رسیدنش خودش یعنی ربات زنده است؛ و آن خط آخر مستقیم می‌گوید سؤال
    آماده‌ی بعدی را درباره‌ی چه بنویسی.
    """
    since="-7 days"
    newu=await _cnt("SELECT COUNT(*) FROM users WHERE joined_at>=datetime('now',?,'localtime')",(since,))
    act =await _cnt("SELECT COUNT(*) FROM users WHERE last_seen>=datetime('now',?,'localtime')",(since,))
    msgs=await _cnt("SELECT COUNT(*) FROM events WHERE key=? AND ts>=datetime('now',?,'localtime')",
                    (EV_MSG,since))
    openn=await open_count()
    out=[f"<b>📊 هفته‌ی گذشته — {esc(shamsi_now().split('—')[0].strip())}</b>",HR,
         f"🆕 {to_fa(newu)} مشتری جدید  ·  📅 {to_fa(act)} فعال  ·  💬 {to_fa(msgs)} پیام"]
    if openn: out.append(f"⏳ {to_fa(openn)} پیام هنوز بی‌جواب")
    async with db.execute(
        "SELECT key,COUNT(*) c FROM events WHERE key NOT IN (?,?,?) AND key NOT LIKE '!_%' ESCAPE '!' AND key NOT LIKE 'v:%' AND ts>=datetime('now',?,'localtime') "
        "GROUP BY key ORDER BY c DESC LIMIT 3",(EV_MSG,EV_ABUSE,EV_MISS,since)) as c:
        tops=await c.fetchall()
    if tops:
        out.append("👀 پربازدید: "+"، ".join(
            f"{event_label(k)} ({to_fa(n)})"
            for k,n in tops))
    srcs=[r for r in await source_stats() if r[0]!="—"]
    if srcs: out.append("🎯 بیشترین ورودی: "+SOURCE_LABELS.get(srcs[0][0],srcs[0][0]))
    if topics:
        subs=[(t["title"],await sub_count(t["id"])) for t in topics]
        subs=[x for x in subs if x[1]]
        if subs:
            out.append("🔔 مشترک‌ها: "+"، ".join(f"{t} ({to_fa(n)})" for t,n in subs))
    nl=learned_this_week()
    if nl: out.append(f"🎓 دستیار این هفته {to_fa(nl)} جمله‌ی تازه یاد گرفت")
    try:
        ab=await ab_report()
        if ab: out += [HR,"🧪 <b>آزمایش متن جواب‌ها</b> (بعد از کدام متن، مشتری بیشتر سراغ خرید رفت؛ ۱۴ روز):"]+ab
    except Exception as e: logger.debug(f"digest ab: {e}")
    try:
        st=await staff_report(7)
        if st: out += [HR,"👥 <b>عملکرد تیم</b>"]+staff_lines(st)
    except Exception as e: logger.debug(f"digest staff: {e}")
    try:
        top=await ref_top(7,3)
        if top: out.append("👥 دعوت دوستان: "+esc("، ".join(f"{name or '—'} ({to_fa(n)})" for _,name,n in top)))
    except Exception as e: logger.debug(f"digest ref: {e}")
    # ایده‌ی محتوا برای اینستاگرام: موضوع‌هایی که مشتری‌ها واقعاً بیشتر پرسیدند
    try:
        async with db.execute("SELECT key,COUNT(DISTINCT user_id) n FROM events WHERE key LIKE 'ai:%' "
                              "AND ts>=datetime('now',?,'localtime') GROUP BY key ORDER BY n DESC LIMIT 3",(since,)) as c:
            hot_topics=[(faq_item(k[3:]),n) for k,n in await c.fetchall()]
        ideas=[f"«{faq_title(it)}» ({to_fa(n)} نفر)" for it,n in hot_topics if it and n>=3]
        if ideas: out += [HR,"💡 ایده‌ی ریلز و استوری (پرسیده‌ترین موضوع‌های هفته): "+esc("، ".join(ideas))]
    except Exception as e: logger.debug(f"digest ideas: {e}")
    try:
        dem=await demand_text(7)
        if "هنوز جستجویی" not in dem: out += [HR]+dem.split("\n")[2:]
    except Exception as e: logger.debug(f"digest demand: {e}")
    hot=[u for u in unmatched_sorted() if u.get("count",1)>1][:1]
    if hot:
        out += [HR,f"❓ پرتکرارترین سؤال بی‌پاسخ: «{esc(_fit(hot[0]['text'],60))}» "
                   f"×{to_fa(hot[0].get('count',1))}",
                "برایش یک سؤال آماده بنویسید تا از این به بعد خودکار جواب بگیرد."]
    return _fit("\n".join(out),TEXT_LIMIT)

async def ab_report(days=14):
    """آزمایش متن‌ها: برای هر موضوعی که چند شکل جواب دارد، هر شکل به چند نفر رفت و چند نفرشان تا ۴۸ ساعت بعد
    نشانه‌ی خرید داشتند (اقساط، سفارش، رزرو، پرداخت، مشتری داغ). فقط گزارش؛ تصمیم با صاحب پیج."""
    since=(datetime.now(IRAN_TZ)-timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    buy=tuple(HOT_BUY)+(EV_HOT,)
    ph=",".join("?"*len(buy))
    async with db.execute(
        f"SELECT v.key, COUNT(DISTINCT v.user_id), COUNT(DISTINCT CASE WHEN EXISTS (SELECT 1 FROM events b WHERE "
        f"b.user_id=v.user_id AND b.key IN ({ph}) AND b.ts>v.ts AND b.ts<=datetime(v.ts,'+2 days')) THEN v.user_id END) "
        f"FROM events v WHERE v.key LIKE 'v:%' AND v.ts>=? GROUP BY v.key",(*buy,since)) as c:
        rows=await c.fetchall()
    by={}
    for key,n,won in rows:
        _,iid,idx=key.split(":",2)
        by.setdefault(iid,[]).append((int(idx) if idx.isdigit() else 0,n,won))
    out=[]
    for iid,vs in by.items():
        it=faq_item(iid)
        if not it or sum(n for _,n,_ in vs)<10: continue          # کمتر از ۱۰ نفر: هنوز قضاوت زود است
        vs.sort()
        parts=[f"متن {to_fa(i+1)}: {to_fa(won)}/{to_fa(n)} ({to_fa(round(100*won/n))}٪)" for i,n,won in vs if n]
        out.append(f"• «{esc(faq_title(it))}»: "+" · ".join(parts))
    return out

def unmatched_clusters(min_people=3):
    """سؤال‌های نفهمیده‌ی هم‌موضوع کنار هم («۹ نفر درباره‌ی بیمه پرسیدند»).
    خروجی: [{"label","count","items"}] — پرجمعیت‌ها اول؛ فقط خوشه‌های دست‌کم دو جمله‌ای با min_people نفر."""
    sigs=[(u,{brain.stem(w) for w in brain.content_words(u["text"],6)}) for u in unmatched]
    clusters=[]
    for u,sg in sigs:
        if not sg: continue
        for cl in clusters:
            if any(len(sg & o)/len(sg | o)>=0.34 for o in cl["sigs"]):
                cl["items"].append(u); cl["sigs"].append(sg); break
        else:
            clusters.append({"items":[u],"sigs":[sg]})
    out=[]
    for cl in clusters:
        n=sum(x.get("count",1) for x in cl["items"])
        if len(cl["items"])<2 or n<min_people: continue
        words={}
        for x in cl["items"]:                 # برچسب از خود کلمه‌ها، نه ریشه («بیمه»، نه «بیم»)
            for w in brain.content_words(x["text"],6): words[w]=words.get(w,0)+1
        label=max(words,key=lambda w:(words[w],len(w)))
        out.append({"label":label,"count":n,"items":sorted(cl["items"],key=lambda x:-x.get("count",1))})
    return sorted(out,key=lambda c:-c["count"])

async def weekly_review():
    """گزارش «سؤال‌های نفهمیده»: درصد فهم هفته و پرتکرارترین سؤال‌های بی‌جواب، هر کدام با پیشنهاد آماده
    («یعنی همان اقساط؟») که با یک لمس تأیید می‌شود. خروجی: (متن، دکمه‌ها)."""
    since="-7 days"
    msgs=await _cnt("SELECT COUNT(*) FROM events WHERE key=? AND ts>=datetime('now',?,'localtime')",(EV_MSG,since))
    miss=await _cnt("SELECT COUNT(*) FROM events WHERE key=? AND ts>=datetime('now',?,'localtime')",(EV_MISS,since))
    pct=round(100*(1-miss/msgs)) if msgs else None
    out=["<b>🧠 گزارش فهم ربات — هفته‌ی گذشته</b>",HR]
    if pct is not None:
        bar="🟩"*(pct//10)+"⬜️"*(10-pct//10)
        out.append(f"{bar}  <b>{to_fa(pct)}٪</b>\n💬 {to_fa(msgs)} پیام · ✅ خودش جواب داد · ❓ {to_fa(miss)} بار نفهمید")
    try:
        _,rok,rtot=reg_check()
        if rtot: out.append(f"🧪 آزمون یادگرفته‌ها: {to_fa(rok)} از {to_fa(rtot)} درست"+(" ✅" if rok==rtot else " — جمله‌های عوض‌شده را در «سؤال‌های بی‌پاسخ» دوباره وصل کنید"))
    except Exception as e: logger.debug(f"reg in review: {e}")
    rows=[]
    clusters=unmatched_clusters()[:3]
    if clusters:
        out += ["","<b>🧩 موضوع‌های تازه‌ای که مشتری‌ها پرسیدند</b>:"]
        for k,cl in enumerate(clusters,1):
            ex="، ".join(f"«{esc(_fit(x['text'],40))}»" for x in cl["items"][:2])
            out.append(f"🧩 {to_fa(cl['count'])} نفر درباره‌ی «{esc(cl['label'])}» ({to_fa(len(cl['items']))} جمله‌ی مختلف): {ex}")
            rep=next((x for x in cl["items"] if x.get("reply")),None)
            rows.append([InlineKeyboardButton(f"✨ موضوع «{_fit(cl['label'],14)}» از جواب شما",callback_data=f"unm_mk_{rep['id']}")
                         if rep else InlineKeyboardButton(f"🆕 موضوع تازه «{_fit(cl['label'],16)}»",
                                                          callback_data=f"unm_w_{cl['items'][0]['id']}")])
    items=unmatched_sorted()[:8]
    if not items:
        out.append("🎉 سؤال نفهمیده‌ای نمانده.")
    else:
        out += ["","<b>سؤال‌هایی که نفهمید</b> (پرتکرارها اول):"]
        intents=brain_intents()
        for i,u in enumerate(items,1):
            near=brain.near(u["text"],intents,limit=1)
            sug=near[0][0] if near else None
            out.append(f"{to_fa(i)}. «{esc(_fit(u['text'],70))}» ×{to_fa(u.get('count',1))}{unm_src(u)}"
                       +(f"\n    💡 شاید یعنی «{esc(faq_title(sug))}»" if sug else ""))
            row=[]
            if sug: row.append(InlineKeyboardButton(f"✅ {to_fa(i)} یعنی {_fit(faq_title(sug),18)}",
                                                    callback_data=f"unm_at_{u['id']}_{sug['id']}"))
            row.append(InlineKeyboardButton(f"🔎 {to_fa(i)} باز کن",callback_data=f"unm_v_{u['id']}"))
            rows.append(row)
        out += ["","✅ = تأیید پیشنهاد · 🔎 = دیدن کامل سؤال و گفتگو، نوشتن جواب استاندارد یا نوشتن استاندارد سؤال."]
    return _fit("\n".join(out),TEXT_LIMIT),(InlineKeyboardMarkup(rows) if rows else None)

# ── کارت جزئیات سؤال نفهمیده (۳۰ آبان ۱۴۰۵، به خواست صاحب پیج): متن کامل، پرسنده و لینک گفتگو،
# «جواب استاندارد بنویسم» (نیت تازه با همین سؤال)، «سؤال را استاندارد بنویسم» (جمله‌ی روشن؛ اگر ربات با آن
# فهمید، هر دو جمله به همان نیت یاد داده می‌شوند، وگرنه نوبت جواب)، «یعنی موضوع موجود»، «مهم نیست».
def _topic_link(tid):
    g=str(support_group() or "")
    return f"https://t.me/c/{g[4:]}/{tid}" if g.startswith("-100") and tid else ""

async def unm_card(u):
    """(متن، دکمه‌ها) برای یک سؤال نفهمیده."""
    srcs="، ".join({"tg":"✈️ تلگرام","bale":"💬 بله","ig":"📸 اینستاگرام"}.get(x,x) for x in (u.get("srcs") or ["tg"]))
    lines=[f"<b>❓ سؤال مشتری</b>",HR,esc(u["text"]),HR,
           f"🔁 {to_fa(u.get('count',1))} بار · {srcs}"+(f" · آخرین بار {esc(ago_text(u['last']))}" if u.get("last") else "")]
    link=""; uid=u.get("uid")
    if uid:
        lines.append(f"👤 {esc(await user_label(uid))} · <code>{uid}</code>")
        tid=await topic_of(uid); link=_topic_link(tid)
        tl=trail_line(uid)
        if tl: lines.append(esc(tl))
    elif u.get("who") or u.get("ext_uid"):
        src={"ig":"📸","bale":"💬"}.get(u.get("who_src"),"👤")
        lines.append(f"{src} {esc(u.get('who') or '')}"+(f" · <code>{esc(u.get('ext_uid'))}</code>" if u.get("ext_uid") else ""))
        un=re.search(r"@([A-Za-z0-9_.]{1,30})",u.get("who") or "")
        if u.get("who_src")=="ig" and un: link=f"https://ig.me/m/{un.group(1)}"
    if u.get("reply"): lines.append(f"💬 جواب همکار: «{esc(_fit(u['reply'],200))}»")
    rows=[[InlineKeyboardButton("✍️ جواب استاندارد بنویسم",callback_data=f"unm_w_{u['id']}")],
          [InlineKeyboardButton("📝 سؤال را استاندارد بنویسم",callback_data=f"unm_q_{u['id']}")],
          [InlineKeyboardButton("🔗 یعنی یکی از موضوع‌های موجود",callback_data=f"unm_{u['id']}")]]
    if u.get("reply"):
        rows.insert(0,[InlineKeyboardButton("✨ همان جواب همکار، جواب استاندارد شود",callback_data=f"unm_mk_{u['id']}")])
    if link: rows.append([InlineKeyboardButton("💬 دیدن گفتگو",url=link)])
    rows.append([InlineKeyboardButton("🗑 مهم نیست، پاکش کن",callback_data=f"unm_x_{u['id']}")])
    return "\n".join(lines),InlineKeyboardMarkup(rows)

def unm_group(u):
    """سؤال‌های هم‌خوشه با u (برای «جواب برای همه‌ی این دسته»)؛ تنها، خودش."""
    for cl in unmatched_clusters():
        if any(x.get("id")==u.get("id") for x in cl["items"]): return cl["items"]
    return [u]

# ── آزمون یادگرفته‌ها (۵ آذر ۱۴۰۵): هر چیزی که صاحب فروشگاه یاد می‌دهد («این جمله یعنی این موضوع») ثبت می‌شود و
# بعد از هر یادگیری تازه دوباره سنجیده می‌شود؛ اگر یادگیری تازه جواب درست قبلی را عوض کرد، همان لحظه هشدار.
REG_FILE = "regression.json"
REG_MAX = 1500
regression: list = []     # [{"q","iid","ok","ts"}]

async def load_reg():
    global regression
    d=await _rj(REG_FILE,list)
    regression=[x for x in d if isinstance(x,dict) and x.get("q") and x.get("iid")] if isinstance(d,list) else []

def reg_add(pairs):
    """(جمله، شناسه‌ی موضوع) های تأییدشده به آزمون؛ جمله‌ی تکراری با موضوع تازه جایگزین می‌شود."""
    changed=False
    for q,iid in pairs:
        q=(q or "").strip()[:200]
        if not q or not iid: continue
        n=faq_norm(q)
        regression[:]=[x for x in regression if faq_norm(x["q"])!=n]
        regression.append({"q":q,"iid":iid,"ok":True,"ts":gregorian_now()}); changed=True
    del regression[:-REG_MAX]
    if changed: _bg(_wj(REG_FILE,regression),"save regression")

def reg_check():
    """(تازه‌خراب‌شده‌ها [(جمله، موضوع درست، موضوع فعلی)], درست, کل) — موضوع حذف‌شده شمرده نمی‌شود."""
    broke=[]; ok=total=0; its=brain_intents()
    for x in regression:
        want=faq_item(x["iid"])
        if not want or not want.get("enabled",True): continue
        total+=1
        got,_=brain.match(x["q"],its)
        good=bool(got) and got.get("id")==x["iid"]
        if good: ok+=1
        elif x.get("ok",True): broke.append((x["q"],faq_title(want),faq_title(got) if got else "نفهمید"))
        x["ok"]=good
    if broke: _bg(_wj(REG_FILE,regression),"save regression")
    return broke,ok,total

def reg_warn():
    """متن هشدار اگر یادگیری تازه جواب درست قبلی را عوض کرده باشد؛ وگرنه خالی."""
    broke,_,_=reg_check()
    if not broke: return ""
    lines=[f"• «{_fit(q,50)}» قبلاً «{w}» بود، حالا «{g}»" for q,w,g in broke[:4]]
    return ("\n\n⚠️ این یادگیری جواب درست قبلی را عوض کرد:\n"+"\n".join(lines)+
            "\nاگر درست نیست، از ‎/review‎ همان جمله را دوباره به موضوع درست وصل کنید.")

# ── پیشنهادهای بازبینی شبانه‌ی مغز مرکزی (app/review.py): برای صاحب فروشگاه با تأیید یک‌لمسی
def review_store(op):
    items=[]
    for i,x in enumerate(op.get("items") or []):
        if not isinstance(x,dict) or not x.get("q"): continue
        if x.get("kind")=="example" and not faq_item(str(x.get("iid") or "")): continue
        if x.get("kind")=="new_answer" and not str(x.get("answer") or "").strip(): continue
        items.append({"id":f"{int(time.time())%100000}{i}","q":str(x["q"])[:200],"kind":x["kind"],
                      "iid":str(x.get("iid") or ""),"answer":str(x.get("answer") or "")[:700],
                      "why":str(x.get("why") or "")[:200],"st":"new"})
    settings["ai_review"]={"at":op.get("at"),"summary":str(op.get("summary") or "")[:800],"items":items[:15],
                           "leads":[x for x in (op.get("leads") or []) if isinstance(x,dict)][:5],
                           "gaps":[str(g)[:200] for g in (op.get("gaps") or [])][:5]}
    return settings["ai_review"]

def review_text(r):
    out=["<b>🌙 بازبینی شبانه‌ی مغز مرکزی</b>",HR]
    if r.get("summary"): out.append(esc(r["summary"]))
    pend=[x for x in r["items"] if x["st"]=="new"]
    if pend:
        out += ["","<b>💡 پیشنهاد برای هر سه پلتفرم</b> (تأیید = از امروز همین را جواب می‌دهد):"]
        for k,x in enumerate(pend,1):
            if x["kind"]=="example":
                it=faq_item(x["iid"])
                out.append(f"{to_fa(k)}. «{esc(_fit(x['q'],70))}» ← یعنی «{esc(faq_title(it) if it else '?')}»")
            else:
                out.append(f"{to_fa(k)}. «{esc(_fit(x['q'],70))}» ← جواب تازه:\n    «{esc(_fit(x['answer'],200))}»")
            if x.get("why"): out.append(f"    <i>{esc(_fit(x['why'],90))}</i>")
    done=[x for x in r["items"] if x["st"]!="new"]
    if done: out.append(f"\n✔️ {to_fa(len(done))} پیشنهاد بررسی شد")
    if r.get("leads"):
        out += ["","<b>🔥 مشتری‌هایی که آماده‌ی خرید بودند و رها شدند</b>:"]
        out += [f"• {esc(x.get('who') or '—')} ({esc(x.get('channel') or '')}): {esc(_fit(x.get('why') or '',90))}" for x in r["leads"]]
    if r.get("gaps"):
        out += ["","<b>📭 اطلاعاتی که مشتری‌ها خواستند و ثبت نیست</b>:"]+[f"• {esc(g)}" for g in r["gaps"]]
    out += ["","<i>پیشنهادها را هوش مصنوعی داده؛ پیش از تأیید بخوانید.</i>"]
    return _fit("\n".join(out),TEXT_LIMIT)

def review_kb(r):
    pend=[x for x in r["items"] if x["st"]=="new"]
    rows=[[InlineKeyboardButton(f"✅ {to_fa(k)}",callback_data=f"sg_ok_{x['id']}"),
           InlineKeyboardButton(f"✖️ {to_fa(k)}",callback_data=f"sg_no_{x['id']}")] for k,x in enumerate(pend,1)]
    if len(pend)>1: rows.append([InlineKeyboardButton("✅ تأیید همه",callback_data="sg_all")])
    return InlineKeyboardMarkup(rows) if rows else None

async def review_apply(x):
    """یک پیشنهاد تأییدشده را اعمال می‌کند. خروجی: متن کوتاه نتیجه."""
    if x["kind"]=="ignore":          # آموزش یک‌باره: «سؤال نیست» ← فقط از صف نفهمیده‌ها پاک می‌شود
        try: await unmatched_remove(x["q"])
        except Exception: pass
        return "از فهرست نفهمیده‌ها پاک شد"
    if x["kind"]=="examples":        # آموزش یک‌باره: چند شکل تازه از سؤال‌های یک موضوع
        it=faq_item(x["iid"])
        if not it: return "موضوع دیگر وجود ندارد"
        new=[e for e in x.get("examples") or [] if e not in (it.get("examples") or [])]
        it.setdefault("examples",[]).extend(new)
        await save_faq()
        reg_add([(e,it["id"]) for e in new])
        return f"{to_fa(len(new))} جمله به «{faq_title(it)}» اضافه شد"
    if x["kind"]=="example":
        it=faq_item(x["iid"])
        if not it: return "موضوع دیگر وجود ندارد"
        if x["q"] not in (it.get("examples") or []): it.setdefault("examples",[]).append(x["q"])
        await save_faq()
        try: await unmatched_remove(x["q"])
        except Exception: pass
        reg_add([(x["q"],it["id"])])
        return f"یاد گرفت: یعنی «{faq_title(it)}»"
    it=await unm_make_intent([x["q"]],x["answer"])
    return "جواب تازه ساخته شد"

# ── آموزش یک‌باره (app/teach.py، ۱۲ آذر ۱۴۰۵): صفحه‌های ۱۰تایی پیشنهاد، هر صفحه یک پیام با ✅ / ✖️ / تأیید همه
TEACH_KEEP = 40

def teach_store(op):
    items=[]
    for i,x in enumerate(op.get("items") or []):
        if not isinstance(x,dict) or not x.get("q"): continue
        k=x.get("kind")
        if k in ("example","examples") and not faq_item(str(x.get("iid") or "")): continue
        if k=="new_answer" and not str(x.get("answer") or "").strip(): continue
        if k not in ("example","examples","new_answer","ignore"): continue
        items.append({"id":f"{i}","q":str(x["q"])[:200],"kind":k,"iid":str(x.get("iid") or ""),
                      "answer":str(x.get("answer") or "")[:700],"why":str(x.get("why") or "")[:200],
                      "examples":[str(e)[:120] for e in (x.get("examples") or [])][:40],"st":"new"})
    if not items: return None,None
    pages=settings.setdefault("ai_teach",{})
    tok=secrets.token_hex(3)
    pages[tok]={"title":str(op.get("title") or "")[:80],"page":op.get("page"),"pages":op.get("pages"),"items":items}
    for k in list(pages)[:-TEACH_KEEP]: pages.pop(k,None)
    return tok,pages[tok]

def teach_text(p):
    head=f"<b>{esc(p['title'] or '🎓 آموزش ربات')}</b>"
    if p.get("pages"): head+=f"  ·  صفحه‌ی {to_fa(p.get('page') or 1)} از {to_fa(p['pages'])}"
    out=[head,HR]
    for k,x in enumerate(p["items"],1):
        mark={"ok":"✅ ","no":"✖️ "}.get(x["st"],"")
        if x["kind"]=="example":
            it=faq_item(x["iid"]); out.append(f"{mark}{to_fa(k)}. «{esc(_fit(x['q'],70))}» ← یعنی «{esc(faq_title(it) if it else '?')}»")
        elif x["kind"]=="examples":
            it=faq_item(x["iid"])
            out.append(f"{mark}{to_fa(k)}. «{esc(faq_title(it) if it else '?')}»: {to_fa(len(x['examples']))} جمله‌ی تازه، مثل "
                       +"، ".join(f"«{esc(_fit(e,40))}»" for e in x["examples"][:3]))
        elif x["kind"]=="ignore":
            out.append(f"{mark}{to_fa(k)}. «{esc(_fit(x['q'],70))}» ← 🗑 سؤال نیست، از فهرست پاک شود")
        else:
            out.append(f"{mark}{to_fa(k)}. «{esc(_fit(x['q'],70))}» ← جواب تازه:\n    «{esc(_fit(x['answer'],200))}»")
        if x.get("why") and x["kind"]!="examples": out.append(f"    <i>{esc(_fit(x['why'],90))}</i>")
    out += ["","<i>پیشنهادها را هوش مصنوعی داده؛ پیش از تأیید بخوانید.</i>"]
    return _fit("\n".join(out),TEXT_LIMIT)

def teach_kb(tok,p):
    pend=[(k,x) for k,x in enumerate(p["items"],1) if x["st"]=="new"]
    rows=[[InlineKeyboardButton(f"✅ {to_fa(k)}",callback_data=f"tc_ok_{tok}_{x['id']}"),
           InlineKeyboardButton(f"✖️ {to_fa(k)}",callback_data=f"tc_no_{tok}_{x['id']}")] for k,x in pend]
    if len(pend)>1: rows.append([InlineKeyboardButton("✅ تأیید همه‌ی این صفحه",callback_data=f"tc_all_{tok}")])
    return InlineKeyboardMarkup(rows) if rows else None

async def teach_callback(query,data):
    parts=data.split("_")            # tc ok|no|all tok [id]
    p=(settings.get("ai_teach") or {}).get(parts[2] if len(parts)>2 else "")
    if not p: return await query.answer("این صفحه دیگر نیست",show_alert=True)
    if parts[1]=="all": sel=[x for x in p["items"] if x["st"]=="new"]
    else: sel=[x for x in p["items"] if len(parts)>3 and x["id"]==parts[3] and x["st"]=="new"]
    if not sel: return await query.answer("قبلاً بررسی شده")
    res=[]
    for x in sel:
        if parts[1]=="no": x["st"]="no"; res.append("رد شد")
        else: res.append(await review_apply(x)); x["st"]="ok"
    await save_settings()
    warn=reg_warn() if parts[1]!="no" else ""
    await query.answer(("✅ "+"؛ ".join(res[:3]))[:190] if parts[1]!="no" else "✖️ رد شد",show_alert=bool(warn))
    try: await query.message.edit_text(teach_text(p)+(esc(warn) if warn else ""),parse_mode="HTML",reply_markup=teach_kb(parts[2],p))
    except Exception as e: logger.debug(f"teach edit: {e}")

async def review_callback(query,data):
    r=settings.get("ai_review")
    if not r: return await query.answer("پیشنهادی نمانده",show_alert=True)
    if data=="sg_all": sel=[x for x in r["items"] if x["st"]=="new"]
    else:
        sel=[x for x in r["items"] if x["id"]==data[6:] and x["st"]=="new"]
    if not sel: return await query.answer("قبلاً بررسی شده")
    res=[]
    for x in sel:
        if data.startswith("sg_no_"): x["st"]="no"; res.append("رد شد")
        else:
            res.append(await review_apply(x)); x["st"]="ok"
    await save_settings()
    warn=reg_warn() if not data.startswith("sg_no_") else ""
    await query.answer(("✅ "+"؛ ".join(res[:3]))[:190],show_alert=bool(warn))
    try: await query.message.edit_text(review_text(r)+(esc(warn) if warn else ""),parse_mode="HTML",reply_markup=review_kb(r))
    except Exception as e: logger.debug(f"review edit: {e}")

async def unm_make_intent(texts,answer,uid_list=()):
    """نیت تازه از جمله‌های مشتری و جواب مدیر؛ جمله‌ها از فهرست بی‌پاسخ برداشته می‌شوند."""
    texts=[t for i,t in enumerate(texts) if t and t not in texts[:i]]
    words=brain.content_words(texts[0],3)
    keys=[" ".join(words[:2])] if len(words)>=2 else words
    it={"id":new_btn_id(),"button":"💬 "+_fit(" ".join(words) or texts[0],24),"keys":keys,
        "examples":texts[:20],"answer":answer[:4000],"action":"","enabled":True,"hits":0}
    faq.append(it)
    norms={faq_norm(t) for t in texts}
    unmatched[:]=[x for x in unmatched if faq_norm(x["text"]) not in norms]
    for t in texts:
        learn_data["log"].insert(0,{"id":new_btn_id(),"text":t,"intent":it["id"],"src":"admin-review","ts":gregorian_now()})
    del learn_data["log"][300:]
    await save_faq(); await save_unmatched(); await save_learn()
    reg_add([(t,it["id"]) for t in texts])
    return it

async def unm_typed(update,ctx,mode,text):
    """متن مدیر در دو حالت کارت جزئیات. True یعنی همین‌جا رسیدگی شد."""
    msg=update.message
    u=unmatched_by_id(ctx.user_data.get("unm_id",""))
    if not u:
        ctx.user_data.pop("mode",None)
        await msg.reply_text("❌ این سؤال دیگر در فهرست نیست.",reply_markup=main_menu()); return True
    if mode=="unm_std":
        std=text.strip()[:200]
        it,sc=brain.match(std,brain_intents())
        if it is not None and sc>=1.0:
            for t in (u["text"],std):
                if t not in (it.get("examples") or []): it.setdefault("examples",[]).append(t)
            unmatched[:]=[x for x in unmatched if x.get("id")!=u["id"]]
            await save_faq(); await save_unmatched()
            reg_add([(u["text"],it["id"]),(std,it["id"])])
            ctx.user_data.pop("mode",None); ctx.user_data.pop("unm_id",None)
            await msg.reply_text(f"✅ با این جمله فهمیدم: یعنی «{faq_title(it)}».\n"
                                 f"هر دو جمله («{_fit(u['text'],50)}» و «{_fit(std,50)}») را یاد گرفتم؛ از این به بعد خودم جواب می‌دهم."
                                 +reg_warn(),reply_markup=main_menu())
            return True
        ctx.user_data.update({"mode":"unm_ans","unm_std":std})
        await msg.reply_text(f"📝 «{std}»\nبا این جمله هم موضوع آماده‌ای پیدا نکردم.\n\n✍️ حالا جواب استاندارد را بنویسید "
                             "(همان که می‌خواهید ربات از این به بعد بدهد):",reply_markup=cancel_menu())
        return True
    if mode=="unm_ans":
        group=[unmatched_by_id(i) for i in ctx.user_data.get("unm_group") or []]
        texts=[u["text"]]+[ctx.user_data.get("unm_std","")]+[x["text"] for x in group if x]
        it=await unm_make_intent(texts,text.strip())
        for k in ("mode","unm_id","unm_std","unm_group"): ctx.user_data.pop(k,None)
        await msg.reply_text("✅ نیت تازه ساخته شد؛ از این به بعد ربات در تلگرام، بله و اینستاگرام همین را جواب می‌دهد.\n"
                             "کلیدواژه‌ها را اگر خواستید از همین کارت ویرایش کنید 👇"+reg_warn(),reply_markup=main_menu())
        kb=faq_view_kb(it)
        if u.get("uid"):
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("📤 همین جواب را برای همان مشتری هم بفرست",
                                                           callback_data=f"unm_send_{it['id']}_{u['uid']}")]]+list(kb.inline_keyboard))
        await msg.reply_text(faq_view_text(it),parse_mode="HTML",reply_markup=kb)
        return True
    return False

def self_check(now=None):
    """خودآزمایی: چیزهایی که اگر خراب باشند ربات بی‌صدا بد جواب می‌دهد. خروجی: فهرست هشدارها."""
    now=now or time.time(); out=[]
    if not catalog.items: out.append("لیست کالای سایت خالی است؛ ربات قیمت و موجودی ندارد")
    elif now-catalog.updated>6*3600:
        out.append(f"لیست کالا {to_fa(int((now-catalog.updated)//3600))} ساعت است از سایت به‌روز نشده")
    if sitepages.updated and now-sitepages.updated>3*86400: out.append("صفحه‌های سایت چند روز است به‌روز نشده‌اند")
    live=[x for x in faq if x.get("enabled",True)]
    empty=[faq_title(x) for x in live if not (x.get("answer") or "").strip() and not x.get("action")]
    if empty: out.append("جواب خالی: "+"، ".join(empty[:4]))
    if len(live)<10: out.append(f"فقط {to_fa(len(live))} موضوع فعال است")
    if not os.path.exists(INTERNAL_KEY_FILE): out.append("ارتباط با هسته (سفارش، هوش مصنوعی، ویس) برقرار نیست")
    return out

async def morning_brief():
    """گزارش صبحگاهی مالک: دیروز چه شد و امروز سراغ چه کسی برویم."""
    d="-1 day"
    q=lambda key: _cnt("SELECT COUNT(*) FROM events WHERE key=? AND ts>=datetime('now',?,'localtime')",(key,d))
    newu=await _cnt("SELECT COUNT(*) FROM users WHERE joined_at>=datetime('now',?,'localtime')",(d,))
    msgs,miss,hot=await q(EV_MSG),await q(EV_MISS),await q(EV_HOT)
    openn=await open_count()
    since=(datetime.now(IRAN_TZ)-timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    learned=sum(1 for x in learn_data["log"] if x.get("ts","")>=since)
    out=[f"<b>☀️ صبح بخیر — گزارش ۲۴ ساعت گذشته</b>",HR,
         f"🆕 {to_fa(newu)} مشتری تازه  ·  💬 {to_fa(msgs)} پیام"]
    if msgs: out.append(f"🧠 ربات {to_fa(round(100*(1-miss/msgs)))}٪ را خودش جواب داد"+(f" · ❓ {to_fa(miss)} نفهمید (/review)" if miss else ""))
    if hot:
        async with db.execute("SELECT u.user_id,u.first_name,u.username FROM events e JOIN users u ON u.user_id=e.user_id "
                              "WHERE e.key=? AND e.ts>=datetime('now',?,'localtime') GROUP BY u.user_id LIMIT 5",(EV_HOT,d)) as c:
            names=[(r[1] or "—")+(f" (@{r[2]})" if r[2] else "") for r in await c.fetchall()]
        out.append(f"🔥 {to_fa(hot)} مشتری داغ: "+esc("، ".join(names)))
    if openn: out.append(f"⏳ {to_fa(openn)} پیام منتظر جواب شما")
    ls=latency_stats()
    if ls: out.append(f"⚡️ زمان جواب ربات: معمولاً {to_fa(round(ls['median'],1))} ثانیه"
                      +(f" (کندترین‌ها {to_fa(round(ls['p90'],1))} ثانیه)" if ls['p90']>=3 else ""))
    try:
        vt=await visits_today()
        if vt: out.append("🗓 بازدید امروز: "+esc("، ".join(f"{to_fa(a[11:])} {n or '—'}" for a,n in vt)))
    except Exception: pass
    if learned: out.append(f"🎓 ربات {to_fa(learned)} چیز تازه یاد گرفت")
    try:
        async with db.execute("SELECT q,COUNT(DISTINCT user_id) n FROM searches WHERE found=0 AND ts>=? GROUP BY q ORDER BY n DESC LIMIT 3",(since,)) as c:
            lack=await c.fetchall()
        if lack: out.append("📦 خواستند و نداشتیم: "+esc("، ".join(f"{q} ({to_fa(n)})" for q,n in lack)))
    except Exception: pass
    if len(out)==3 and not msgs and not newu: out.append("روز آرامی بود 🙂")
    try:
        bad=self_check()
        out += [HR]+[f"⚠️ {esc(x)}" for x in bad] if bad else [HR,"✅ خودآزمایی ربات: همه‌چیز سالم"]
    except Exception as e: logger.debug(f"self check: {e}")
    return "\n".join(out)

# ── پیگیری بعد از خرید (فقط تلگرام؛ اینستاگرام بعد از ۲۴ ساعت اجازه نمی‌دهد): یک هفته بعد از «تحویل شد»
AFTERSALE_DAYS = 7
CORE_DB = os.path.join("..","bot.db")        # پایگاه داده‌ی هسته، فقط خواندنی
AFTERSALE_TEXT = ("سلام {name} 🌸 یک هفته از خریدتون از استوک‌لند گذشته؛ از {product} راضی هستید؟\n"
                  "اگه سؤالی یا مشکلی بود همین‌جا بنویسید، کنارتونیم 🙏")

def aftersale_due(now=None,path=None):
    """سفارش‌های تلگرام که ۷ تا ۱۰ روز پیش «تحویل شد» شده‌اند و هنوز پیگیری نگرفته‌اند: [(id, user_id, name, product)]."""
    import sqlite3
    now=now or time.time(); done=set(settings.get("aftersale_done") or [])
    try:
        with sqlite3.connect(f"file:{path or CORE_DB}?mode=ro",uri=True,timeout=3) as c:
            rows=c.execute("SELECT id,user_id,name,product FROM orders WHERE channel=? AND status='done' "
                           "AND updated_at BETWEEN ? AND ?",(ORDER_CHANNEL,now-10*86400,now-AFTERSALE_DAYS*86400)).fetchall()
    except Exception: return []
    return [r for r in rows if r[0] not in done and str(r[1]).isdigit()]

async def _aftersale_loop(bot):
    await asyncio.sleep(120)
    while True:
        try:
            h=datetime.now(IRAN_TZ).hour
            if get_setting("aftersale") and 11<=h<20:            # فقط در ساعت‌های روز
                for oid,uid,name,product in aftersale_due()[:5]:
                    settings.setdefault("aftersale_done",[]).append(oid)
                    settings["aftersale_done"]=settings["aftersale_done"][-500:]; await save_settings()
                    try:
                        await bot.send_message(int(uid),AFTERSALE_TEXT.format(name=(name or "").split(" ")[0] or "دوست عزیز",
                                                                             product=product or "خریدتون"),reply_markup=main_menu())
                        await topic_note(bot,int(uid),f"💌 پیگیری بعد از خرید (سفارش #{oid}) برای مشتری رفت.")
                    except Forbidden: await mark_left(int(uid))
                    except Exception as e: logger.warning(f"aftersale → {uid}: {e}")
                    await asyncio.sleep(5)
        except Exception as e: logger.error(f"aftersale: {e}")
        await asyncio.sleep(3600)

BRIEF_HOUR = 9

async def _morning_loop(bot):
    await asyncio.sleep(90)
    while True:
        try:
            now=datetime.now(IRAN_TZ); today=now.strftime("%Y-%m-%d")
            if get_setting("morning_brief") and now.hour>=BRIEF_HOUR and settings.get("last_brief")!=today:
                settings["last_brief"]=today; await save_settings()
                if now.hour<BRIEF_HOUR+3:          # ربات اگر ظهر بالا آمد، گزارش صبح دیر را نمی‌فرستد
                    await bot.send_message(OWNER_ID,await morning_brief(),parse_mode="HTML")
        except Exception as e: logger.error(f"morning brief: {e}")
        await asyncio.sleep(900)

async def cmd_brief(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    await update.message.reply_text(await morning_brief(),parse_mode="HTML")

async def cmd_review(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/review — همین حالا گزارش سؤال‌های نفهمیده."""
    if not is_admin(update.effective_user.id): return
    txt,kb=await weekly_review()
    await update.message.reply_text(txt,parse_mode="HTML",reply_markup=kb)

async def _auto_backup_loop(bot):
    """هفته‌ای یک‌بار — جمعه ساعت ۳ بامداد به وقت تهران."""
    await asyncio.sleep(60)          # بگذار راه‌اندازی تمام شود
    while True:
        try:
            due,today=_backup_due(datetime.now(IRAN_TZ))
            if due:
                await send_backup(bot,label="بک‌آپ هفتگی")
                settings["last_auto_backup"]=today; await save_settings()
                logger.info("✅ بکاپ هفتگی ارسال شد")
                if get_setting("weekly_digest"):
                    try:
                        await bot.send_message(OWNER_ID,await weekly_digest(),
                                               parse_mode="HTML")
                    except Exception as e: logger.error(f"digest: {e}")
                    try:
                        txt,kb=await weekly_review()
                        await bot.send_message(OWNER_ID,txt,parse_mode="HTML",reply_markup=kb)
                    except Exception as e: logger.error(f"review: {e}")
                if get_setting("demand_weekly"):
                    try: await bot.send_message(OWNER_ID,await demand_text(7),parse_mode="HTML")
                    except Exception as e: logger.error(f"demand weekly: {e}")
        except Exception as e:
            logger.error(f"auto_backup: {e}")
        await asyncio.sleep(1800)

BACKUP_MAP = {"data.json":DATA_FILE,"banner.json":BANNER_FILE,"workhours.json":WORKHOURS_FILE,
              "buttons.json":BUTTONS_FILE,"settings.json":SETTINGS_FILE,"stats.json":STATS_FILE,
              "menu.json":MENU_FILE,"places.json":PLACES_FILE,"admins.json":ADMINS_FILE,
              "faq.json":FAQ_FILE,"unmatched.json":UNMATCHED_FILE,
              "pages.json":PAGES_FILE,"topics.json":TOPICS_FILE,"learn.json":LEARN_FILE,
              "users.db":DB_FILE}
SQLITE_MAGIC = b"SQLite format 3\x00"
MAX_RESTORE_BYTES = 200 * 1024 * 1024   # سقف ایمنی برای فایل‌های داخل ZIP

async def _safety_snapshot():
    """قبل از بازگردانی، وضعیت فعلی را کنار می‌گذارد تا اگر بکاپ خراب بود برگردیم."""
    path = os.path.join(os.path.dirname(os.path.abspath(DB_FILE)), "pre_restore.zip")
    try:
        with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as zf:
            for name,fp in BACKUP_MAP.items():
                if not os.path.exists(fp): continue
                if fp == DB_FILE: zf.writestr(name, _db_snapshot_bytes())
                else: zf.write(fp,name)
        return path
    except Exception as e:
        logger.warning(f"safety snapshot ناموفق: {e}"); return None

async def restore_backup(bot,file_id):
    """بازگردانی بکاپ.

    نکته حیاتی: users.db در حالت WAL باز است. اگر فایل را زیر پای اتصالِ باز
    عوض کنیم، فایل‌های users.db-wal / -shm قدیمی روی داده‌ی تازه اعمال می‌شوند
    و بازگردانی عملاً بی‌اثر می‌ماند. پس باید اتصال بسته، WAL پاک، و دوباره
    باز شود.
    """
    global db, _seen_uids, _block_cache
    try:
        f=await bot.get_file(file_id); buf=io.BytesIO()
        await f.download_to_memory(buf); buf.seek(0)
        with zipfile.ZipFile(buf,"r") as zf:
            members=[i for i in zf.infolist() if i.filename in BACKUP_MAP]
            if not members:
                return False,"این فایل ZIP هیچ‌کدام از فایل‌های بکاپ را ندارد."
            total=sum(i.file_size for i in members)
            if total>MAX_RESTORE_BYTES:
                return False,f"حجم بکاپ غیرعادی است ({total//1024//1024} مگابایت) — بازگردانی انجام نشد."
            payload={i.filename:zf.read(i.filename) for i in members}

        # اعتبارسنجی پیش از دست‌زدن به هر فایلی
        if "users.db" in payload and not payload["users.db"].startswith(SQLITE_MAGIC):
            return False,"فایل users.db داخل ZIP یک دیتابیس معتبر نیست."
        for name in ("data.json","banner.json","workhours.json","buttons.json","settings.json","stats.json","menu.json","places.json"):
            if name in payload:
                try: json.loads(payload[name].decode("utf-8"))
                except Exception: return False,f"فایل {name} داخل ZIP خراب است."

        snapshot=await _safety_snapshot()

        # اتصال را ببند تا جایگزینی users.db امن باشد
        if "users.db" in payload and db is not None:
            try: await db.close()
            except Exception as e: logger.warning(f"بستن دیتابیس: {e}")
            db=None

        restored=[]
        for name,data_bytes in payload.items():
            async with aiofiles.open(BACKUP_MAP[name],"wb") as out: await out.write(data_bytes)
            restored.append(name)

        if "users.db" in payload:
            # WAL/SHM قدیمی متعلق به دیتابیس قبلی‌اند و باید بروند
            for suffix in ("-wal","-shm"):
                try: os.remove(DB_FILE+suffix)
                except FileNotFoundError: pass
                except Exception as e: logger.warning(f"حذف {DB_FILE+suffix}: {e}")
            _seen_uids={}; _block_cache={}
            await init_db()

        await load_pages(); await load_topics()
        await load_data(); await load_banners(); await load_workhours()
        await load_buttons(); await load_settings(); await load_stats(); await load_menu(); await load_places()
        # از فایل‌های تازه دوباره خوانده شوند
        await load_admins(); await load_faq(); await load_unmatched(); await load_learn()
        # نرمال‌سازی فرمت فایل‌ها روی دیسک (جلوگیری از مشکل فرمت قدیمی بعد از restart)
        await save_banners(); await save_buttons()
        if snapshot: logger.info(f"بکاپ ایمنی پیش از بازگردانی: {snapshot}")
        return True,restored
    except Exception as e:
        logger.error(f"restore: {e}",exc_info=True)
        # اگر اتصال بسته مانده، دوباره بازش کن تا ربات فلج نشود
        if db is None:
            try: await init_db()
            except Exception as e2: logger.error(f"بازگشایی دیتابیس ناموفق: {e2}")
        return False,str(e)

# ════════════════════════════════════════════════
#  HANDLERS — cmd_start / cmd_admin
# ════════════════════════════════════════════════
def merge_kb(kb,rows):
    """دکمه‌های لینکِ بخش + دکمه‌های پیشنهادیِ دستیار در یک کیبورد.
    تلگرام به هر پیام فقط یک کیبورد inline می‌دهد، پس باید یکی شوند."""
    rows=[r for r in (rows or []) if r]
    if not rows: return kb
    base=[list(r) for r in kb.inline_keyboard] if kb else []
    return InlineKeyboardMarkup(base+rows)

async def send_section(msg,key,title=None,uid=None,extra_rows=None):
    """کارت یک بخش — از منو، از لینک مستقیم، یا از دستیار؛ همه همین‌جا."""
    await record_stat(key,uid)
    title=title or SECTION_NAMES.get(key,key)
    # ساعت کاری کنار آدرس می‌نشیند (منطقی‌تر و منو خلوت‌تر)
    if key=="5" and workhours.get("enabled",True):
        # دکمه‌ی پیشنهادیِ «ساعت کاری» (از نیت آدرس) جایش را به همین دکمه می‌دهد تا دوتا نشود
        extra_rows=[[b for b in r if b.callback_data!="ai_i_hours"] for r in (extra_rows or [])]
        extra_rows=[r for r in extra_rows if r]+[[InlineKeyboardButton("🕐 ساعت کاری",callback_data="wh_today")]]
    kb=merge_kb(user_sec_kb(key),extra_rows)
    # لوکیشن فعال → یک کارت واحد: نقشه + نام + آدرس + دکمه‌های بخش.
    # (تلگرام اجازه نمی‌دهد venue همراه عکس یا caption باشد، پس همین کارت
    #  جای متن و بنر را می‌گیرد.)
    if place_active(key) and await send_place(msg,key,kb=kb):
        return
    content=strip_button_links(responses.get(key,"") or "",key)
    if not content.strip() and section_links(key):
        content="از دکمه‌های زیر استفاده کنید 👇"
    await send_banner(msg,build_msg(title,content,key),key,kb=kb)

async def notify_kb(uid):
    mine=await user_subs(uid)
    rows=[[InlineKeyboardButton(("✅ " if t["id"] in mine else "➕ ")+t["title"],
                                callback_data=f"sub_{t['id']}")] for t in topics]
    return InlineKeyboardMarkup(rows) if rows else None

async def send_notify(msg,uid,title=None):
    """صفحه‌ی اطلاع‌رسانی — کاربر خودش انتخاب می‌کند از چه چیزی خبردار شود."""
    await record_stat("notify",uid)
    kb=await notify_kb(uid)
    if not kb:
        await msg.reply_text("فعلاً موضوعی برای اطلاع‌رسانی تنظیم نشده.",
                             reply_markup=main_menu()); return
    body=strip_button_links(responses.get("notify","") or "","notify")
    if not body.strip():
        body=("از چه چیزی خبردار شوید؟ روی هرکدام بزنید تا روشن یا خاموش شود.\n"
              "هر وقت خواستید می‌توانید لغوش کنید — و ما فقط درباره‌ی همین‌ها "
              "پیام می‌دهیم، نه بیشتر.")
    await send_banner(msg,build_msg(title or SECTION_NAMES["notify"],body,"notify"),
                      "notify",kb=kb)

# ── لینک‌های ورودی
BOT_USERNAME = ""        # در post_init پر می‌شود

def deep_link(src="",section=""):
    u=BOT_USERNAME or "<نام‌ربات>"
    arg=(src or "")+(f"-{section}" if section else "")
    return f"https://{LINK_HOST}/{u}?start={arg}" if arg else f"https://{LINK_HOST}/{u}"

def parse_start_arg(arg):
    """«insta» → فقط منبع.  «insta-3» → منبع + بخشی که باید باز شود.

    کلیدِ بخش‌های سفارشی «p_xxxx» است و خط تیره ندارد، پس اولین «-» مرز
    امنی بین منبع و بخش است.
    """
    src,_,sec=(arg or "").partition("-")
    if sec not in SECTION_NAMES or sec in ("welcome",): sec=""
    return src,sec

async def cmd_start(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    user=update.effective_user; is_new=False
    async with db.execute("SELECT user_id FROM users WHERE user_id=?",(user.id,)) as c: is_new=(await c.fetchone()) is None
    await save_user(user)
    await mark_left(user.id,0)   # اگر قبلاً ربات را بلاک کرده بود و برگشته، دوباره فعالش کن
    # t.me/<bot>?start=insta      → می‌فهمیم مشتری از کجا آمده
    # t.me/<bot>?start=insta-3     → علاوه بر منبع، مستقیم همان بخش باز می‌شود
    deep_sec=""; ref=None
    if getattr(ctx,"args",None):
        src,deep_sec=parse_start_arg(ctx.args[0])
        ref=await ref_record(ctx.bot,user,src) if is_new else None
        if ref: src="ref"
        if src: await set_source(user.id,src)
    if get_setting("notify_new_user") and is_new:
        await notify_admins(ctx.bot,
            f"🆕 کاربر جدید!\n👤 {user.first_name or'—'}\n"
            f"{'@'+user.username if user.username else'—'}\n🆔 {user.id}"
            +(f"\n👥 معرف: {await user_label(ref)} ({ref})" if is_new and getattr(ctx,"args",None) and ref else ""))
    name=(user.first_name or "").strip()
    if chat_mode():
        await chat_welcome(update.message,ctx.bot,user,is_new,deep_sec)
        return
    # ── یک پیام، کوتاه: سلام · وضعیت · «از منو انتخاب کنید یا بنویسید»
    # (قبلاً دو پیام بود — بنر + کارت دستیار با ۶ دکمه‌ی تکراریِ منو — که
    #  هم شلوغ بود و هم حرف هم را نقض می‌کرد)
    smart=bool(get_setting("assistant") and get_setting("faq_auto"))
    wt=strip_button_links(responses.get("welcome","") or "","welcome").strip()
    if _is_stock_welcome(wt): wt=""          # متن پیش‌فرض قدیمی، همان سلامِ تکراری
    mem=await recall(user.id) if (smart and not is_new and not deep_sec) else None
    head=f"<b>سلام{(' '+esc(name[:20])+' جان') if name else ''} 👋</b>"
    lines=[head,"خوش برگشتید 🙂" if mem else f"به <b>{esc(SHOP_NAME)}</b> خوش اومدید."]
    st=status_line()
    if st: lines.append(st)
    if wt: lines += ["",esc(wt)]
    if mem:
        lines += ["",esc(memory_text(mem,"").replace("خوش برگشتید 🙂\n",""))]
    elif smart:
        lines += ["","از منوی پایین انتخاب کنید، یا هر سؤالی دارید همین‌جا بنویسید 💬",
                  "<i>مثلاً: «قیمت آیفون ۱۳ پرو چنده؟»</i>"]
    else:
        lines += ["","از منوی پایین انتخاب کنید 👇"]
    await send_banner(update.message,_fit("\n".join(lines),CAP_LIMIT),"welcome",kb=main_menu())
    if mem:
        brain_ctx[user.id]={"intent":mem["intent"],"ts":time.time(),"product":mem["product"],
                            "offer":mem["intent"],"offer_ts":time.time(),
                            "offer_product":mem["product"]}
        await mark_recalled(user.id)
    links=user_sec_kb("welcome")
    if links:
        await update.message.reply_text("🔗 دسترسی سریع:",reply_markup=links)
    # لینک استوری اینستاگرام درباره‌ی اقساط بود؟ همان کارت را باز کن،
    # نه اینکه مشتری دنبال دکمه‌اش بگردد.
    if deep_sec=="notify":
        await send_notify(update.message,user.id)
    elif deep_sec:
        await send_section(update.message,deep_sec,uid=user.id)

# متنِ خوش‌آمدِ پیش‌فرضِ نسخه‌های قبلی («… خوش آمدی 🤗 گزینه مد نظرتون رو انتخاب
# کنید») — سلام و راهنمای منو را خودمان می‌نویسیم، تکرارش شلوغ و متناقض است
_STOCK_WELCOME = ("گزینه مد نظرتون رو انتخاب کنید","گزینه مورد نظرتون رو انتخاب کنید",
                  "از منوی پایین انتخاب کنید")

def _is_stock_welcome(t):
    t=(t or "").strip()
    return not t or (len(t)<90 and any(x in t for x in _STOCK_WELCOME))

# ── خوش‌آمد در حالت چت: یک پیام، بدون منو و دکمه — «هر چی بنویسید، راهنماییتون می‌کنم»
CHAT_WELCOME = ("{greet}\nبه <b>{shop}</b> خوش اومدید 🌸\n\n"
                "من دستیار هوشمند فروشگاهم 🤖 لازم نیست دنبال گزینه بگردید؛ "
                "<b>هر سؤالی دارید همین‌جا بنویسید</b>، مثل چت با یک آدم — خودم راهنماییتون می‌کنم:\n\n"
                "💬 <i>«قیمت آیفون ۱۳ پرو چنده؟»</i>\n"
                "💬 <i>«قسطی با چک میشه خرید؟»</i>\n"
                "💬 <i>«۱۳ با ۱۴ چه فرقی داره؟»</i>\n"
                "💬 <i>«نمی‌دونم چی بخرم، کمکم کن»</i>\n\n"
                "{status}هر جا لازم باشه، همکارهام هم همین‌جا جوابتون رو می‌دن 🙋‍♂️")

async def chat_welcome(msg,bot,user,is_new,deep_sec=""):
    name=(user.first_name or "").strip()[:20]
    greet=f"<b>سلام{(' '+esc(name)+' جان') if name else ''} 👋</b>"
    if deep_sec:
        # از لینک مستقیمِ یک بخش آمده (مثلاً استوری اقساط): سلام کوتاه + همان بخش
        await msg.reply_text(f"{greet}\nاینم چیزی که دنبالش بودید 👇 هر سؤالی هم داشتید همین‌جا بنویسید.",
                             parse_mode="HTML",reply_markup=ReplyKeyboardRemove())
        if deep_sec=="notify": await send_notify(msg,user.id)
        else: await send_section(msg,deep_sec,uid=user.id)
        return
    await _typing(bot,msg.chat_id,200)
    mem=await recall(user.id) if not is_new else None
    if mem:
        await msg.reply_text(f"{greet}\n"+esc(memory_text(mem,"")),parse_mode="HTML",
                             reply_markup=ReplyKeyboardRemove())
        brain_ctx[user.id]={"intent":mem["intent"],"ts":time.time(),"product":mem["product"],
                            "offer":mem["intent"],"offer_ts":time.time(),
                            "offer_product":mem["product"]}
        await mark_recalled(user.id)
        return
    st=status_line()
    await send_banner(msg,CHAT_WELCOME.format(greet=greet,shop=esc(SHOP_NAME),
                                              status=(esc(st)+"\n") if st else ""),
                      "welcome",kb=ReplyKeyboardRemove())

# کارت معرفی دستیار — بعد از خوش‌آمد. مشتری باید از همان اول بفهمد لازم نیست
# دنبال دکمه بگردد: می‌تواند مثل چت با یک آدم بنویسد.
ASSIST_INTRO = ("🤖 <b>دستیار هوشمند {shop}</b>\n{hr}\n"
                "سلام! من دستیار هوشمند فروشگاهم و هر ساعتی از شبانه‌روز جوابتون رو "
                "می‌دم ⚡️\n\n"
                "لازم نیست دنبال دکمه بگردید؛ سؤالتون رو <b>همین پایین تایپ کنید</b>، "
                "مثل چت با یک آدم:\n\n"
                "💬 <i>«سلام، آیفون ۱۳ پرو قیمتش چنده؟»</i>\n"
                "💬 <i>«قسطی با چک میشه خرید؟»</i>\n"
                "💬 <i>«۱۳ پرو با ۱۴ چه فرقی داره؟»</i>\n\n"
                "نمی‌دونید چی بخرید؟ بگید «کمکم کن انتخاب کنم» 🎯\n\n"
                "هر جا لازم باشه، همکارهام همین‌جا وارد گفتگو می‌شن 🙋‍♂️\n\n"
                "یا یکی از این‌ها رو بزنید 👇")
INTRO_QUICK = (("💰 قیمت‌های امروز","i_price"),("💳 شرایط اقساط","i_install"),
               ("🎯 کمکم کن انتخاب کنم","i_advisor"),("⚖️ مقایسه‌ی مدل‌ها","i_compare"),
               ("🔄 معاوضه","i_tradein"),("📍 آدرس و ساعت","i_address"))

async def send_assistant_intro(msg,bot):
    btns=[InlineKeyboardButton(t,callback_data=f"ai_{i}") for t,i in INTRO_QUICK
          if (it:=faq_item(i)) and it.get("enabled",True)]
    rows=[btns[i:i+2] for i in range(0,len(btns),2)]
    await _typing(bot,msg.chat_id,200)
    try:
        await msg.reply_text(ASSIST_INTRO.format(shop=esc(SHOP_NAME),hr=HR),parse_mode="HTML",
                             reply_markup=InlineKeyboardMarkup(rows) if rows else main_menu())
    except Exception as e: logger.warning(f"assistant intro: {e}")

async def cmd_help(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    st=status_line()
    body=[]
    if st: body += [st,""]
    if chat_mode():
        it=faq_item("i_help")
        await update.message.reply_text(
            brain.pick_variant(it["answer"]) if it else "هر سؤالی دارید همین‌جا بنویسید 🙂",
            reply_markup=main_menu())
        return
    if get_setting("assistant") and get_setting("faq_auto"):
        body += ["🤖 <b>دستیار هوشمند</b>",
                 "سؤالتون رو مثل چت با یک آدم همین‌جا تایپ کنید — قیمت، اقساط، "
                 "گارانتی، رجیستری، معاوضه، ارسال، آدرس و… دستیار همون لحظه جواب "
                 "می‌ده و هر جا لازم باشه همکارهامون وارد گفتگو می‌شن.","",
                 "📎 عکس و ویس هم مستقیم به همکاران ما می‌رسد.",""]
    else:
        body += ["از منوی پایین صفحه، بخش موردنظرتان را انتخاب کنید.","",
                 "💬 <b>سؤالی دارید؟</b>",
                 "همین‌جا بنویسید — متن، عکس یا ویس. پیام شما مستقیم به همکاران ما "
                 "می‌رسد و پاسخ را در همین گفتگو می‌گیرید.",""]
    body += [
             "🔄 /start — نمایش دوباره‌ی منو"]
    await update.message.reply_text(
        _fit(f"<b>ℹ️ راهنمای {esc(SHOP_NAME)}</b>\n{HR}\n"+"\n".join(body),TEXT_LIMIT),
        parse_mode="HTML",reply_markup=main_menu(),disable_web_page_preview=True)

async def cmd_badword(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/badword — فهرست کلمه‌هایی که مدیر خودش اضافه کرده
    /badword کلمه — افزودن  ·  /badword - کلمه — حذف"""
    if not is_admin(update.effective_user.id): return
    extra=settings.setdefault("bad_words_extra",[])
    args=list(getattr(ctx,"args",None) or [])
    if not args:
        lst="\n".join(f"• {esc(w)}" for w in extra) or "— هنوز چیزی اضافه نکرده‌اید"
        return await update.message.reply_text(
            f"<b>🛡 کلمه‌های توهین‌آمیزِ افزوده</b>\n{HR}\n"
            f"فهرست اصلی (صدها کلمه و عبارت فارسی، فینگلیش و انگلیسی) داخل ربات است؛ "
            f"اینجا فقط چیزهایی است که خودتان اضافه کرده‌اید.\n\n{lst}\n\n"
            "➕ <code>/badword کلمه</code>\n➖ <code>/badword - کلمه</code>",parse_mode="HTML")
    remove=args[0] in ("-","حذف")
    word=" ".join(args[1:] if remove else args).strip()
    if not word: return await update.message.reply_text("کلمه را بعد از دستور بنویسید.")
    if remove:
        if word in extra: extra.remove(word); await save_settings()
        return await update.message.reply_text(f"➖ «{word}» برداشته شد.")
    if word not in extra: extra.append(word); await save_settings()
    await update.message.reply_text(f"➕ «{word}» اضافه شد — از این به بعد تذکر می‌گیرد.")

async def cmd_setgroup(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/setgroup — داخل گروه پشتیبانی (با Topics روشن) بزنید تا هر مشتری تاپیک
    خودش را بگیرد. در چت خصوصی: وضعیت؛ «/setgroup off» یعنی برگشت به چت خصوصی."""
    user=update.effective_user; chat=update.effective_chat; msg=update.message
    if msg is None: return
    logger.info(f"/setgroup از {user.id if user else '—'} در {chat.type} {chat.id}")
    if not user or not is_admin(user.id):
        # بی‌صدا نماند: مدیر ناشناس گروه یا حساب دیگر، علت را همین‌جا ببیند
        anon=" — به نظر می‌رسد «ناشناس» (Remain anonymous) پیام می‌دهید" if msg.sender_chat else ""
        return await msg.reply_text(f"⛔ فقط مدیر ربات می‌تواند گروه را تنظیم کند.\n"
                                    f"آیدی فرستنده: {user.id if user else '—'}{anon}")
    if chat.type=="private":
        if (getattr(ctx,"args",None) or [""])[0]=="off" and support_group():
            settings.pop("support_group",None); await save_settings()
            return await msg.reply_text("✅ گروه پشتیبانی برداشته شد؛ پیام مشتری‌ها دوباره به همین چت می‌آید.")
        return await msg.reply_text(
            ("🟢 گروه پشتیبانی فعال است.\nبرداشتن:  /setgroup off" if support_group() else
             "⚫️ گروه پشتیبانی تنظیم نشده.\n\n"
             "۱) یک گروه بسازید و در تنظیماتش Topics را روشن کنید.\n"
             "۲) ربات را عضو و ادمین گروه کنید (با دسترسی مدیریت تاپیک‌ها).\n"
             "۳) داخل همان گروه بنویسید:  /setgroup"))
    if not getattr(chat,"is_forum",False):
        return await msg.reply_text("❌ Topics در این گروه روشن نیست. از تنظیمات گروه روشنش کنید و دوباره /setgroup بزنید.")
    try:      # آزمایش واقعی: اگر ربات نتواند تاپیک بسازد، همین حالا بگوییم نه وقت پیام مشتری
        t=await ctx.bot.create_forum_topic(chat.id,"✅ آزمایش ربات")
        await ctx.bot.delete_forum_topic(chat.id,t.message_thread_id)
    except Exception as e:
        return await msg.reply_text(f"❌ ربات نمی‌تواند تاپیک بسازد. ربات را ادمین گروه کنید و "
                                    f"دسترسی «مدیریت تاپیک‌ها» بدهید، بعد دوباره /setgroup.\n({e})")
    if support_group()!=chat.id:
        settings["support_group"]=chat.id; await save_settings()
        await db.execute("UPDATE users SET topic_id=0"); await db.commit()  # تاپیک‌های گروه قبلی به کار نمی‌آیند
    await msg.reply_text("✅ این گروه، گروه پشتیبانی شد.\nاز این به بعد هر مشتری که پیام بدهد "
                         "تاپیک خودش را اینجا می‌گیرد؛ داخل تاپیک عادی بنویسید تا برایش برود.",
                         reply_markup=ReplyKeyboardRemove())   # منوی مشتری که قبلاً در گروه مانده پاک شود

async def cmd_test(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/test — مدیر مثل مشتری با دستیار حرف بزند (روشن/خاموش)."""
    uid=update.effective_user.id
    if not is_admin(uid): return
    if uid in test_mode:
        test_mode.discard(uid)
        return await update.message.reply_text(
            "🧪 حالت آزمایش خاموش شد. برگشتید به حالت مدیر.",reply_markup=main_menu())
    test_mode.add(uid)
    await update.message.reply_text(TEST_HELP,parse_mode="HTML",reply_markup=main_menu())

ASK_MOODS = {"complaint":"🔴 ناراضی/شکایت","wait":"🔴 منتظر جواب","issue":"🟠 مشکل دستگاه"}

async def cmd_ask(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/ask <جمله> — مدیر ببیند دستیار یک جمله را چطور می‌فهمد، بی‌آنکه چیزی
    ثبت یا برای کسی فرستاده شود."""
    user=update.effective_user
    if not is_admin(user.id): return
    text=" ".join(getattr(ctx,"args",None) or []).strip()
    if not text:
        return await update.message.reply_text(
            "مثال:\n/ask سلام، آیفون ۱۳ قسطی میشه؟\n/ask کجایید؟\n/ask واسه ۱۴ چی؟")
    a=brain.analyze(text,brain_intents())
    it=a["intent"]
    dbg=(f"🔎 فهم دستیار\n"
         f"• نیت: {faq_title(it) if it else '— (به همکار سپرده می‌شود)'}"
         +(f" · امتیاز {a['score']:.2f}" if it else "")+
         (f"\n• محصول: {a['product']}" if a["product"] else "")+
         (f"\n• روزمره: {'، '.join(sorted(a['tags']))}" if a["tags"] else "")+
         ("\n• ادامه‌ی بحث قبلی" if a["followup"] else "")+
         (f"\n• چند سؤال: {'، '.join(faq_title(x[0]) for x in brain.match_all(text,brain_intents()))}"
          if brain.match_all(text,brain_intents()) else "")+
         (f"\n• حال مشتری: {ASK_MOODS[brain.mood(text)]}" if brain.mood(text) else "")+
         (f"\n• مدل‌ها: {'، '.join(specs.name_of(k) for k in specs.find_models(text))}"
          if specs.find_models(text) else "")+
         (f"\n• نزدیک: {'، '.join(faq_title(x[0]) for x in brain.near(text,brain_intents()))}"
          if not it and brain.near(text,brain_intents()) else "")+
         "\n━━━━━━━━━━━━━━━\nجوابی که مشتری می‌گیرد 👇")
    await update.message.reply_text(dbg)
    await assistant_reply(update,ctx,text,user,dry=True)

async def cmd_admin(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await update.message.reply_text("⛔ دسترسی ندارید")
    await show_home(update.message,edit=False)

# ════════════════════════════════════════════════
#  USER CALLBACKS
# ════════════════════════════════════════════════
async def user_cb(query,ctx):
    data=query.data
    if data.startswith("cat_"): return await cat_cb(query,ctx)
    if data.startswith(("yt_ok_","yt_no_")): return await youtube_cb(query)
    if data.startswith("fb_"): return await feedback_cb(query,ctx)

    if data=="wh_today":
        await record_stat("wh_page",query.from_user.id)
        wh=wh_today_block()
        if not wh:
            try: await query.answer("ساعت کاری تنظیم نشده.")
            except Exception: pass
            return
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("📆 برنامه‌ی هفتگی",callback_data="wh_weekly")]])
        await send_banner(query.message,build_msg("🕐 ساعت کاری",wh,"workhours"),"workhours",kb=kb); return

    if data=="wh_weekly":
        table=wh_full_table(); sep="━"*15
        msg=f"{sep}\n📆 ساعت کار هفتگی مجموعه\n{sep}\n{table}\n{sep}"
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت",callback_data="wh_back_today")]])
        await query.message.reply_text(msg,reply_markup=kb); return

    if data.startswith("sub_"):
        tid=data[4:]; t=topic_item(tid)
        if not t: return
        on=await sub_toggle(query.from_user.id,tid)
        try:
            await query.message.edit_reply_markup(
                reply_markup=await notify_kb(query.from_user.id))
        except Exception: pass
        try: await query.answer("🔔 خبرتان می‌کنیم" if on else "🔕 دیگر خبر نمی‌دهیم")
        except Exception: pass
        return

    if data.startswith("ai_"):
        it=faq_item(data[3:]); u=query.from_user
        if not it or not it.get("enabled",True): return
        dry=is_admin(u.id)
        if not dry: await implicit_vote(u.id,it["id"])
        c=brain_ctx.get(u.id) or {}
        prod=c.get("offer_product") or c.get("product","") if now_fresh(c) else ""
        await _typing(ctx.bot,query.message.chat_id)
        await run_intent(query.message,it,u,ctx.bot,product=prod,dry=dry)
        if (it.get("action") or "")=="human" and not dry:
            await notify_handoff(ctx.bot,u)
        return

    # «منظورتون کدومه؟» — انتخاب مشتری هم جواب است، هم درس
    if data.startswith("dym_"):
        u=query.from_user; c=brain_ctx.get(u.id) or {}; d=c.get("dym")
        if not d or time.time()-d["ts"]>DYM_TTL:
            try: await query.answer("این سؤال قدیمی شده؛ لطفاً دوباره بنویسید 🙏",show_alert=True)
            except Exception: pass
            return
        c.pop("dym",None); c.pop("unk",None)
        try: await query.message.edit_reply_markup(reply_markup=None)
        except Exception: pass
        shim=_StoredMsg(query.message,d["chat"],d["mid"],d["text"])
        upd=types.SimpleNamespace(message=shim,effective_user=u,effective_message=shim)
        if data=="dym_x":
            if d.get("dry"):
                await query.message.reply_text("🧪 (حالت آزمایش: پیام برای همکار فرستاده می‌شد)")
                return
            await forward_to_admin(upd,ctx,count=False,
                                   ack_lead="چشم 🙏 سؤالتون رو به همکارم دادم.")
            return
        try: i=int(data[4:])
        except ValueError: return
        it=faq_item(d["ids"][i]) if 0<=i<len(d["ids"]) else None
        if not it: return
        await _typing(ctx.bot,query.message.chat_id)
        await run_intent(query.message,it,u,ctx.bot,dry=d.get("dry",False),text=d["text"],
                         product=brain.product(d["text"]))
        if not d.get("dry"):
            if await learn_vote(d["text"],it["id"],u.id,"dym"):
                await unmatched_remove(d["text"])
            if (it.get("action") or "")=="human":
                await forward_to_admin(upd,ctx,ack=False,count=False)
            elif get_setting("ai_cc_admin"):
                _bg(forward_to_admin(upd,ctx,auto=it,count=False),"cc admin")
        return

    if data.startswith("vis_"):
        try: await query.answer()
        except Exception: pass
        await visit_callback(query,ctx.bot,data)
        return
    # مشاور خرید
    if data.startswith("ti_"):
        try: await query.answer()
        except Exception: pass
        if data=="ti_go":
            ti_state[query.from_user.id]={"ts":time.time(),"step":0,"a":[]}
            await query.message.reply_text(TI_STEPS[0][1],reply_markup=main_menu())
        elif data.startswith("ti_c") and query.from_user.id in ti_state:
            st=ti_state[query.from_user.id]
            if st["step"]==2 and data[4:].isdigit() and int(data[4:])<len(TI_COND):
                try: await query.message.edit_reply_markup(reply_markup=None)
                except Exception: pass
                await ti_answer(query.message,query.from_user,ctx.bot,st,TI_COND[int(data[4:])])
        return
    if data.startswith("adv_"):
        parts=data.split("_")
        if len(parts)!=3: return
        try: idx=int(parts[2])
        except ValueError: return
        try: await query.message.edit_reply_markup(reply_markup=None)
        except Exception: pass
        await adv_step(query.message,query.from_user,ctx.bot,step=parts[1],idx=idx)
        return

    if data=="pd_off":       # مشتری دیگر خبر افت قیمت نمی‌خواهد: همه‌ی یادداشت‌هایش بسته می‌شود
        u=query.from_user
        await db.execute("UPDATE watch SET notified=1 WHERE user_id=?",(u.id,)); await db.commit()
        pd_off.add(u.id); settings["pd_off"]=sorted(pd_off)[-5000:]; await save_settings()
        try: await query.answer("🔕 باشه، دیگه خبر افت قیمت نمی‌فرستم",show_alert=True)
        except Exception: pass
        try: await query.message.edit_reply_markup(reply_markup=None)
        except Exception: pass
        return

    # لیست انتظار یک مدل
    if data=="wl_add":
        u=query.from_user; c=brain_ctx.get(u.id) or {}
        p=c.get("wl") or c.get("product","")
        if not p:
            try: await query.answer("کدوم مدل؟ اسمش رو بنویسید و بگید «خبرم کن» 🙏",show_alert=True)
            except Exception: pass
            return
        if not is_admin(u.id): await wl_add(u.id,p)
        try: await query.answer(f"🔔 هر وقت {p} رسید خبرتون می‌کنم",show_alert=True)
        except Exception: pass
        try: await query.message.edit_reply_markup(reply_markup=None)
        except Exception: pass
        return

    # حافظه: «خوش برگشتید… هنوز دنبالشید؟»
    if data in ("mem_yes","mem_new"):
        u=query.from_user
        try: await query.message.edit_reply_markup(reply_markup=None)
        except Exception: pass
        if data=="mem_new":
            brain_ctx.pop(u.id,None)
            await query.message.reply_text("بفرمایید 🙂 سؤالتون رو بنویسید، در خدمتم.",
                                           reply_markup=main_menu())
            return
        mem=await recall(u.id,any_age=True)
        it=faq_item(mem["intent"]) if mem else None
        if not it:
            await query.message.reply_text("بفرمایید 🙂 سؤالتون رو بنویسید.",reply_markup=main_menu())
            return
        await _typing(ctx.bot,query.message.chat_id)
        await run_intent(query.message,it,u,ctx.bot,product=mem["product"],dry=is_admin(u.id))
        return

    if data=="wh_back_today":
        wh=wh_today_block() or""
        msg=f"🕐 ساعت کاری استوک لند\n{wh}"
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("📆 ساعت کار هفتگی مجموعه",callback_data="wh_weekly")]])
        await safe_edit(query.message,msg,reply_markup=kb); return

# ════════════════════════════════════════════════
#  MAIN CALLBACK DISPATCHER
# ════════════════════════════════════════════════
# پیشوندهایی که هم ادمین هم کاربر دسترسی دارد
_USER_CB_PREFIXES = ("wh_today","wh_weekly","wh_back_today","sub_","ai_","dym_","adv_","wl_add","mem_","cat_","fb_","pd_off","yt_ok_","yt_no_")

async def callbacks(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    global _bc_job,_bc_cancel
    query=update.callback_query
    data=query.data; uid=query.from_user.id
    if data.startswith(("tobot_","tohuman_")) and query.message \
            and query.message.chat.id==support_group() and support_group():
        cu=int(data.split("_")[1])
        try: await query.message.edit_reply_markup(None)
        except Exception: pass
        if data.startswith("tobot_"):
            await release_human(cu,ctx.bot,"🤖 گفتگو به ربات برگشت — دستیار دوباره جواب می‌دهد.")
            await query.answer("🤖 برگشت به ربات")
        else:
            human_until.pop(cu,None); set_human(cu,ctx.bot)   # pop تا خبرِ ورود در تاپیک بیاید
            await query.answer("🧑‍💼 گفتگو دست شماست")
        return
    if data.startswith(("qa_","qdone_","qbot_")) and query.message:
        if (support_group() and query.message.chat.id==support_group()) or is_admin(uid): await desk_cb(query,ctx)
        return
    if data.startswith(("fus_","fun_")) and query.message:
        if (support_group() and query.message.chat.id==support_group()) or is_admin(uid): await followup_cb(query,ctx)
        return
    if data.startswith("tc_") and is_admin(uid):
        await teach_callback(query,data); return
    if data.startswith("sg_") and is_admin(uid):
        await review_callback(query,data); return
    if data.startswith("txfix_") and is_admin(uid):
        await tx_fix_callback(query,ctx,data[6:]); return
    if data.startswith(("lrnq_","lrnx_")) and query.message and support_group() \
            and query.message.chat.id==support_group():
        o=_learn_offers.pop(data[5:],None)
        if data.startswith("lrnx_") or not o:
            await query.answer("باشه، یاد نگرفتم" if o or data.startswith("lrnx_") else "منقضی شده")
            try: await query.message.delete()
            except Exception: pass
            return
        it=await learn_from_reply(o["q"],o["a"])
        await query.answer("🧠 یاد گرفتم" if it else "یاد گرفته نشد",show_alert=not it)
        await safe_edit(query.message,(f"🧠 یاد گرفتم: «{_fit(o['q'],60)}»\nاز این به بعد خودم جواب می‌دهم. "
                                       "(پس‌گرفتن: پنل دستیار ← 🎓 یادگیری)") if it else "❌ یاد گرفته نشد")
        return

    # ── محافظت اسپم
    if not is_admin(uid):
        _s=spam_check(uid)
        if _s=='block':
            await query.answer(); return
        if _s=='warn':
            await query.answer("🐢 لطفاً کمی آرام‌تر کلیک کنید.",show_alert=True); return
    if not is_admin(uid):
        if await is_blocked(uid):
            await query.answer("⛔ دسترسی شما مسدود شده است."); return

    # ── مسیریابی کاربران — answer یکبار اینجا فراخوانی می‌شه
    if data.startswith(_USER_CB_PREFIXES) or not is_admin(uid):
        # sub_ خودش answer می‌زند تا بازخوردش («خبرتان می‌کنیم») دیده شود؛
        # بقیه همین‌جا یک‌بار answer می‌گیرند.
        if not data.startswith("sub_"): await query.answer()
        try: await user_cb(query,ctx)
        except Exception as e:
            logger.error(f"user_cb uid={uid} data={data}: {e}",exc_info=True)
            try: await query.answer()
            except Exception: pass
            try: await query.message.reply_text("❌ خطا. دوباره امتحان کنید.")
            except Exception: pass
        return

    # ════ ADMIN — هر handler خودش answer می‌زنه تا show_alert درست کار کنه
    try:
        if data in (HOME_CB,"back_to_admin"):
            await query.answer()
            await show_home(query.message)

        elif data=="pending":
            await query.answer()
            rows=await open_list()
            await safe_edit(query.message,await pending_text(),
                            reply_markup=pending_kb(bool(rows)),parse_mode="HTML")

        elif data.startswith("chat_"):
            if data=="chat_end":
                ctx.user_data.pop("chat_with",None)
                await query.answer("🔚 گفتگو بسته شد.")
                try: await query.message.edit_reply_markup(None)
                except Exception: pass
                return
            cu=int(data[5:]); ctx.user_data["chat_with"]=cu
            await query.answer()
            m=await query.message.reply_text(
                f"💬 <b>گفتگو با {esc(await user_label(cu))}</b>\n"
                "از الان هر پیامی (متن، عکس، ویس…) بفرستید مستقیم برای همین مشتری می‌رود.",
                parse_mode="HTML",reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("🔚 پایان گفتگو",callback_data="chat_end")]]))
            await link_thread(uid,m.message_id,cu)

        elif data.startswith("asg_"):
            cu=int(data[4:]); cur=await get_assignee(cu)
            rows=[[InlineKeyboardButton(("✅ " if a==cur else "")+await admin_label(a),
                                        callback_data=f"asgto_{cu}_{a}")] for a in admin_ids()]
            rows.append([InlineKeyboardButton(("✅ " if not cur else "")+"👥 همه‌ی مدیرها",
                                              callback_data=f"asgto_{cu}_0")])
            await query.answer("این گفتگو را به کدام مدیر بسپارم؟")
            await query.message.edit_reply_markup(InlineKeyboardMarkup(rows))

        elif data.startswith("asgto_"):
            cu,aid=(int(x) for x in data[6:].split("_"))
            if aid and aid not in _admins: await query.answer("این مدیر دیگر نیست.",show_alert=True); return
            await set_assignee(cu,aid)
            who=await admin_label(aid) if aid else "همه‌ی مدیرها"
            await query.answer(f"👮 سپرده شد به {who}",show_alert=True)
            try: await query.message.edit_reply_markup(reply_kb(cu))
            except Exception: pass
            if aid and aid!=uid:
                try:
                    m=await ctx.bot.send_message(aid,
                        f"<b>👮 یک گفتگو به شما سپرده شد</b>\n{HR}\n"
                        f"👤 {esc(await user_label(cu))}\n🆔 <code>{cu}</code>\n"
                        f"سپرده‌شده توسط: {esc(await admin_label(uid))}\n"
                        "از این به بعد پیام‌های این مشتری فقط برای شما می‌آید.\n"+REPLY_HINT,
                        parse_mode="HTML",reply_markup=reply_kb(cu))
                    await link_thread(aid,m.message_id,cu)
                except Exception as e:
                    logger.error(f"assign → {aid}: {e}")
                    await query.message.reply_text("⚠️ پیام به آن مدیر نرسید (شاید ربات را استارت نکرده).")

        elif data=="pend_ping":
            n=await ping_open(ctx.bot,uid)
            await query.answer(f"{to_fa(n)} پیام در چت بالا آمد." if n
                               else "پیام بی‌جوابی نیست.",show_alert=True)

        elif data=="tp_menu":
            await query.answer()
            await safe_edit(query.message,await topics_text(),
                            reply_markup=topics_kb(),parse_mode="HTML")

        elif data=="tp_add":
            await query.answer()
            ctx.user_data["mode"]="tp_add"
            await query.message.reply_text(
                "🔔 نام موضوع را بنویسید — همان چیزی که کاربر می‌بیند.\n\n"
                "مثال:  💰 لیست قیمت تازه",reply_markup=cancel_menu())

        elif data.startswith("tp_dl_"):
            tid=data[6:]; t=topic_item(tid)
            if not t: await query.answer("یافت نشد!",show_alert=True); return
            topics[:] = [x for x in topics if x["id"]!=tid]
            await db.execute("DELETE FROM subs WHERE topic=?",(tid,)); await db.commit()
            await save_topics()
            await query.answer("🗑 موضوع و مشترک‌هایش حذف شد.",show_alert=True)
            await safe_edit(query.message,await topics_text(),
                            reply_markup=topics_kb(),parse_mode="HTML")

        elif data=="faq_test":
            on=uid not in test_mode
            (test_mode.add if on else test_mode.discard)(uid)
            await query.answer("🧪 روشن شد — مثل مشتری بنویسید" if on else "🧪 خاموش شد")
            await safe_edit(query.message,faq_menu_text(),
                            reply_markup=faq_menu_kb(uid),parse_mode="HTML")
            if on: await query.message.reply_text(TEST_HELP,parse_mode="HTML",reply_markup=main_menu())

        elif data=="faq_menu":
            await query.answer()
            await safe_edit(query.message,faq_menu_text(),
                            reply_markup=faq_menu_kb(uid),parse_mode="HTML")

        elif data=="faq_add":
            await query.answer()
            ctx.user_data.update({"mode":"faq_keys","faq_id":None})
            await query.message.reply_text(
                "🔑 کلیدواژه‌ها را با کاما بنویسید — هر کدام در پیام مشتری باشد، "
                "این پاسخ می‌رود.\n\nمثال:  گارانتی، ضمانت، وارانتی",
                reply_markup=cancel_menu())

        elif data.startswith("faq_v_"):
            it=faq_item(data[6:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            await safe_edit(query.message,faq_view_text(it),
                            reply_markup=faq_view_kb(it),parse_mode="HTML")

        elif data.startswith("faq_ek_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"faq_keys","faq_id":it["id"]})
            await query.message.reply_text(
                f"🔑 کلیدواژه‌های فعلی: {'، '.join(it.get('keys',[]))}\n\nکلیدواژه‌های جدید:",
                reply_markup=cancel_menu())

        elif data.startswith("faq_ea_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"faq_ans","faq_id":it["id"]})
            await query.message.reply_text("📝 پاسخ جدید:",reply_markup=cancel_menu())

        elif data.startswith("faq_ep_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"faq_photo","faq_id":it["id"]})
            k1=(it.get("keys") or [None])[0]
            await query.message.reply_text(
                "🖼 عکس را بفرستید (مثلاً لیست قیمت امروز).\n"
                + (f"\n♻️ دفعه‌ی بعد لازم نیست از پنل بیایید — کافی است عکس را با "
                   f"کپشن #{k1} بفرستید." if k1 else ""),
                reply_markup=cancel_menu())

        elif data.startswith("faq_dp_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            it.pop("photo",None); it.pop("photo_at",None); await save_faq()
            await query.answer("🗑 عکس حذف شد.",show_alert=True)
            await safe_edit(query.message,faq_view_text(it),
                            reply_markup=faq_view_kb(it),parse_mode="HTML")

        elif data=="unm_menu":
            await query.answer()
            await safe_edit(query.message,unmatched_text(),
                            reply_markup=unmatched_kb(),parse_mode="HTML")

        elif data=="unm_clear":
            unmatched.clear(); await save_unmatched()
            await query.answer("🗑 فهرست پاک شد.",show_alert=True)
            await safe_edit(query.message,unmatched_text(),
                            reply_markup=unmatched_kb(),parse_mode="HTML")

        elif data=="lrn_menu":
            await query.answer()
            txt,kb=learn_view()
            await safe_edit(query.message,txt,parse_mode="HTML",reply_markup=kb)

        elif data.startswith("lrn_undo_"):
            lid=data[9:]
            x=next((e for e in learn_data["log"] if e.get("id")==lid),None)
            if not x: await query.answer("یافت نشد!",show_alert=True); return
            it=faq_item(x["intent"])
            if x["intent"]=="cat":
                learn_data.get("aliases",{}).pop(x.get("alias",""),None)
            elif it and x.get("src")=="admin-reply" and (it.get("examples") or [None])[0]==x["text"]:
                faq[:]=[f for f in faq if f is not it]; await save_faq()     # نیتی که از جواب همکار ساخته شد
            elif it:
                it["examples"]=[e for e in it.get("examples") or [] if e!=x["text"]]
                await save_faq()
            learn_data["log"]=[e for e in learn_data["log"] if e.get("id")!=lid]
            await save_learn()
            await query.answer("↩️ پس گرفته شد",show_alert=True)
            txt,kb=learn_view()
            await safe_edit(query.message,txt,parse_mode="HTML",reply_markup=kb)

        elif data=="wait_menu":
            await query.answer()
            groups=await wl_groups()
            lines=["<b>🔔 منتظرهای مدل</b>",HR,
                   "مشتری‌هایی که گفته‌اند «هر وقت این مدل رسید خبرم کن». وقتی رسید، "
                   "روی همان مدل بزنید تا به همه‌شان خبر برود."]
            if not groups: lines += ["","هنوز کسی منتظر مدلی نیست."]
            rows=[[InlineKeyboardButton(f"📣 {_fit(p,26)} · {to_fa(n)} نفر",
                                        callback_data=f"wait_go_{_ph(p)}")] for p,n in groups[:20]]
            await safe_edit(query.message,"\n".join(lines),parse_mode="HTML",
                            reply_markup=InlineKeyboardMarkup(_nav(*rows,back="faq_menu")))

        elif data.startswith("wait_go_") or data.startswith("wait_ok_"):
            h=data[8:]
            p=next((g for g,_ in await wl_groups() if _ph(g)==h),None)
            if not p: await query.answer("این فهرست دیگر نیست.",show_alert=True); return
            if data.startswith("wait_go_"):
                n=len(await wl_users(p))
                await query.answer()
                await safe_edit(query.message,
                    f"📣 به <b>{to_fa(n)}</b> نفر خبر بدهم که <b>{esc(p)}</b> رسید؟\n"
                    "پیام: «🔔 خبر خوب! … رسید ✨» با دکمه‌های قیمت و رزرو.",parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ بفرست",callback_data=f"wait_ok_{h}")],
                                                       [InlineKeyboardButton("🔙 برگشت",callback_data="wait_menu")]]))
                return
            await query.answer("⏳ در حال ارسال…")
            n=await wl_announce(ctx.bot,p)
            await safe_edit(query.message,f"✅ به {to_fa(n)} نفر خبر داده شد که «{esc(p)}» رسید.",
                            parse_mode="HTML",
                            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت",callback_data="wait_menu")]]))

        elif data.startswith("unm_v_"):
            u=unmatched_by_id(data[6:])
            if not u: await query.answer("این سؤال دیگر در فهرست نیست",show_alert=True); return
            await query.answer()
            txt,kb=await unm_card(u)
            await query.message.reply_text(txt,parse_mode="HTML",reply_markup=kb,disable_web_page_preview=True)

        elif data.startswith(("unm_w_","unm_q_")):
            u=unmatched_by_id(data[6:])
            if not u: await query.answer("این سؤال دیگر در فهرست نیست",show_alert=True); return
            await query.answer()
            grp=[x["id"] for x in unm_group(u) if x.get("id")!=u["id"]] if data.startswith("unm_w_") else []
            ctx.user_data.update({"mode":"unm_ans" if data.startswith("unm_w_") else "unm_std","unm_id":u["id"],
                                  "unm_group":grp,"unm_std":""})
            more=f"\n(همراه {to_fa(len(grp))} جمله‌ی هم‌موضوع دیگر)" if grp else ""
            ask=("✍️ جواب استاندارد را بنویسید — همان که می‌خواهید ربات از این به بعد به این سؤال بدهد:"
                 if data.startswith("unm_w_") else
                 "📝 همین سؤال را روشن و استاندارد بنویسید (مثلاً «قیمت آیفون ۱۳ پرو چنده؟»):")
            await query.message.reply_text(f"❓ «{u['text']}»{more}\n\n{ask}",reply_markup=cancel_menu())

        elif data.startswith("unm_x_"):
            u=unmatched_by_id(data[6:])
            if u: unmatched[:]=[x for x in unmatched if x.get("id")!=u["id"]]; await save_unmatched()
            await query.answer("🗑 پاک شد")
            try: await query.message.delete()
            except Exception: pass

        elif data.startswith("unm_send_"):
            iid,_,tu=data[9:].rpartition("_")
            it=faq_item(iid)
            if not it or not tu.isdigit(): await query.answer("یافت نشد!",show_alert=True); return
            try:
                await send_faq(_ProxyChat(ctx.bot,int(tu)),it,footer=False)
                await mark_answered(int(tu),staff=uid)
                await query.answer("📤 برای مشتری فرستاده شد",show_alert=True)
            except Forbidden:
                await mark_left(int(tu)); await query.answer("🚪 مشتری ربات را بسته؛ نرسید",show_alert=True)
            except Exception as e:
                await query.answer(f"❌ نرسید: {_fit(str(e),80)}",show_alert=True)

        elif data.startswith("unm_mk_"):
            # سؤالِ مشتری + جوابی که مدیر داده = یک نیت تازه، با یک تپ
            u=unmatched_by_id(data[7:])
            if not u or not u.get("reply"): await query.answer("یافت نشد!",show_alert=True); return
            words=brain.content_words(u["text"],3)
            # یک کلیدواژه‌ی چندکلمه‌ای (همه باید باشند) — کلمه‌ی تنها مثل «رسمی»
            # جمله‌های بی‌ربط را هم می‌گرفت؛ جمله‌ی نمونه بقیه را پوشش می‌دهد
            keys=[" ".join(words[:2])] if len(words)>=2 else words
            it={"id":new_btn_id(),"button":"💬 "+_fit(" ".join(words) or u["text"],24),"keys":keys,
                "examples":[u["text"]],"answer":u["reply"],"action":"","enabled":True,"hits":0}
            faq.append(it)
            unmatched[:] = [x for x in unmatched if x.get("id")!=u["id"]]
            learn_data["log"].insert(0,{"id":new_btn_id(),"text":u["text"],"intent":it["id"],
                                        "src":"admin-reply","ts":gregorian_now()})
            await save_faq(); await save_unmatched(); await save_learn()
            await query.answer("✨ نیت ساخته شد — کلیدواژه‌ها را اگر خواستید ویرایش کنید",show_alert=True)
            await safe_edit(query.message,faq_view_text(it),reply_markup=faq_view_kb(it),parse_mode="HTML")

        elif data.startswith("unm_at_"):
            # «این سؤال یعنی همان نیت» — با یک تپ، دستیار از این به بعد می‌فهمدش
            uid_,_,iid=data[7:].partition("_")
            u=unmatched_by_id(uid_); it=faq_item(iid)
            if not u or not it: await query.answer("یافت نشد!",show_alert=True); return
            it.setdefault("examples",[])
            if u["text"] not in it["examples"]: it["examples"].append(u["text"])
            unmatched[:] = [x for x in unmatched if x.get("id")!=uid_]
            await save_faq(); await save_unmatched()
            reg_add([(u["text"],it["id"])])
            warn=reg_warn()
            await query.answer((f"✅ یاد گرفت: این یعنی «{faq_title(it)}»"+(" — ⚠️ یک جواب قبلی عوض شد؛ گزارش ‎/review‎" if warn else ""))[:190],show_alert=True)
            await safe_edit(query.message,unmatched_text(),
                            reply_markup=unmatched_kb(),parse_mode="HTML")

        elif data.startswith("unm_new_"):
            # قبلاً سؤال مشتری در نیت تازه نمی‌نشست و در فهرست می‌ماند؛ حالا همان «جواب استاندارد بنویسم»
            u=unmatched_by_id(data[8:])
            if not u: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"unm_ans","unm_id":u["id"],"unm_group":[],"unm_std":""})
            await query.message.reply_text(f"❓ «{u['text']}»\n\n✍️ جواب استاندارد را بنویسید:",reply_markup=cancel_menu())

        elif data.startswith("unm_"):
            u=unmatched_by_id(data[4:])
            if not u: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            rows=[[InlineKeyboardButton(f"➕ یعنی {_fit(faq_title(x),22)}",
                                        callback_data=f"unm_at_{u['id']}_{x['id']}")]
                  for x in faq if x.get("enabled",True)][:14]
            if u.get("reply"):
                rows.insert(0,[InlineKeyboardButton("✨ نیت بساز از همین سؤال و جوابِ شما",
                                                    callback_data=f"unm_mk_{u['id']}")])
            rows.append([InlineKeyboardButton("🆕 نیت تازه بساز",callback_data=f"unm_new_{u['id']}")])
            await safe_edit(query.message,
                f"❓ سؤال مشتری:\n«{esc(u['text'])}»\n"
                +(f"💬 جواب شما: «{esc(_fit(u['reply'],200))}»\n" if u.get("reply") else "")+
                f"{HR}\n"
                "این سؤال یعنی کدام نیت؟ با یک تپ، دستیار از این به بعد جمله‌های "
                "شبیه این را هم می‌فهمد.",parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(_nav(*rows,back="unm_menu")))

        elif data.startswith("faq_ac_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            opts=[("n","")]+[(c,c) for c in ("hours","prices","notify","human",
                                             "compare","specs","advisor")]
            opts+=[(f"s:{k}",f"section:{k}") for k in section_order()
                   if k not in ("welcome","workhours","notify")]
            rows=[[InlineKeyboardButton(("✅ " if (it.get("action") or "")==a else "")+action_label(a),
                                        callback_data=f"faq_as_{it['id']}_{c}")] for c,a in opts]
            await safe_edit(query.message,
                f"⚙️ دستیار بعد از متنِ «{esc(faq_title(it))}» چه کاری انجام دهد؟",
                parse_mode="HTML",reply_markup=InlineKeyboardMarkup(_nav(*rows,back=f"faq_v_{it['id']}")))

        elif data.startswith("faq_as_"):
            # کلید بخش‌های سفارشی هم ممکن است «_» داشته باشد؛ پس «_s:» اول
            if "_s:" in data: iid,_,code=data[7:].partition("_s:"); code="s:"+code
            else: iid,_,code=data[7:].rpartition("_")
            it=faq_item(iid)
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            a={"n":""}.get(code,code)
            if a.startswith("s:"): a="section:"+a[2:]
            it["action"]=a; await save_faq()
            await query.answer("✅ "+action_label(a),show_alert=True)
            await safe_edit(query.message,faq_view_text(it),
                            reply_markup=faq_view_kb(it),parse_mode="HTML")

        elif data.startswith("faq_tg_"):
            it=faq_item(data[7:])
            if not it: await query.answer("یافت نشد!",show_alert=True); return
            it["enabled"]=not it.get("enabled",True); await save_faq()
            await query.answer("🟢 فعال شد" if it["enabled"] else "⚫️ غیرفعال شد",show_alert=True)
            await safe_edit(query.message,faq_view_text(it),
                            reply_markup=faq_view_kb(it),parse_mode="HTML")

        elif data.startswith("faq_dl_"):
            fid=data[7:]
            faq[:] = [x for x in faq if x.get("id")!=fid]; await save_faq()
            await query.answer("🗑 حذف شد.",show_alert=True)
            await safe_edit(query.message,faq_menu_text(),
                            reply_markup=faq_menu_kb(uid),parse_mode="HTML")

        elif data=="adm_content":
            await query.answer()
            n_btn=sum(len(get_sec_btns(k).get("items",[])) for k in SECTION_NAMES)
            n_ban=sum(1 for k in SECTION_NAMES if get_banner(k).get("file_id"))
            en=sum(1 for m in menu_cfg if m.get("enabled",True))
            await safe_edit(query.message,
                "✏️ محتوای ربات\n"+"─"*20+
                f"\n🧩 {to_fa(en)} دکمه در منوی اصلی فعال است"
                f"\n📝 {to_fa(len(SECTION_NAMES))} بخش  ·  🖼 {to_fa(n_ban)} بنر  ·  🔗 {to_fa(n_btn)} لینک",
                reply_markup=content_kb())

        elif data in ("adm_stats","dash","stats_page"):
            await query.answer()
            await safe_edit(query.message,await stats_text(),reply_markup=stats_kb())

        elif data=="stats_reset":
            stats.clear(); await save_stats()
            await query.answer("✅ آمار صفر شد",show_alert=True)
            await safe_edit(query.message,await stats_text(),reply_markup=stats_kb())

        elif data=="broadcast":
            await query.answer()
            if _bc_job:
                await safe_edit(query.message,bc_status_text(),
                                reply_markup=bc_status_kb(),parse_mode="HTML")
            else:
                await safe_edit(query.message,
                    "<b>📣 پیام همگانی</b>\n"+HR+
                    "\nاول انتخاب کنید پیام به چه کسانی برسد:",
                    reply_markup=await bc_aud_kb(),parse_mode="HTML")

        elif data.startswith("bc_aud_"):
            aud=data[7:]
            n=len(await bc_uids(aud))
            if not n:
                await query.answer("این گروه الان کاربری ندارد.",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"broadcast","bc_aud":aud})
            await query.message.reply_text(
                f"🎯 مخاطب: {bc_label(aud)} — {to_fa(n)} نفر\n\n"
                f"حالا پیام را بفرستید (متن یا عکس با کپشن):",
                reply_markup=cancel_menu())

        elif data=="bc_go":
            await query.answer()
            if not ctx.user_data.get("bc_text") and not ctx.user_data.get("bc_photo"):
                await safe_edit(query.message,"⏳ این پیش‌نویس دیگر معتبر نیست. از نو شروع کنید.",
                                reply_markup=None); return
            if _bc_job:
                await safe_edit(query.message,"⚠️ یک پخش دیگر در جریان است — اول آن را تمام یا لغو کنید.",
                                reply_markup=None); return
            job=await bc_create(ctx,uid)
            await safe_edit(query.message,
                f"🚀 پخش شروع شد — {to_fa(len(job['queue']))} نفر.",reply_markup=None)
            bc_start(ctx.bot)

        elif data=="bc_when":
            await query.answer()
            await safe_edit(query.message,"⏰ چه زمانی ارسال شود؟",reply_markup=bc_when_kb())

        elif data in ("bc_in_60","bc_in_180","bc_in_t10"):
            await query.answer()
            if not ctx.user_data.get("bc_text") and not ctx.user_data.get("bc_photo"):
                await safe_edit(query.message,"⏳ این پیش‌نویس دیگر معتبر نیست. از نو شروع کنید.",
                                reply_markup=None); return
            if _bc_job:
                await safe_edit(query.message,"⚠️ یک پخش دیگر در جریان است.",reply_markup=None); return
            run_at=(bc_next_at(10,0) if data=="bc_in_t10"
                    else time.time()+(60 if data=="bc_in_60" else 180)*60)
            job=await bc_create(ctx,uid,run_at=run_at)
            await safe_edit(query.message,
                f"⏰ زمان‌بندی شد — {bc_when_text(run_at)}\n"
                f"🎯 {bc_label(job['audience'])} · {to_fa(len(job['queue']))} نفر\n\n"
                f"تا آن لحظه می‌توانید از «📣 پیام همگانی» لغوش کنید.",reply_markup=None)

        elif data=="bc_in_ask":
            await query.answer()
            ctx.user_data["mode"]="bc_time"
            await query.message.reply_text(
                "🕐 ساعت ارسال را به شکل ۲۴ساعته بنویسید — مثلاً 09:30 یا 21:00\n"
                "(اگر از الان گذشته باشد، فردا همان ساعت ارسال می‌شود.)",
                reply_markup=cancel_menu())

        elif data=="bc_no":
            await query.answer("انصراف داده شد.")
            for k in ("mode","bc_aud","bc_text","bc_photo"): ctx.user_data.pop(k,None)
            await safe_edit(query.message,"↩️ پخش لغو شد.",reply_markup=None)

        elif data=="bc_stop":
            _bc_cancel=True
            await query.answer("🛑 در حال توقف پخش…",show_alert=True)

        elif data=="bc_kill":
            if _bc_job and _bc_job["status"]=="pending":
                _bc_job=None; await bc_save()
                await query.answer("🗑 پخش زمان‌بندی‌شده لغو شد.",show_alert=True)
                await show_home(query.message)
            else:
                await query.answer("این پخش دیگر قابل لغو نیست.",show_alert=True)

        elif data.startswith("backup") and not is_owner(uid):
            await query.answer("⛔ بک‌آپ و بازگردانی فقط دستِ مالک ربات است.",show_alert=True)

        elif data=="backup":
            await query.answer()
            await safe_edit(query.message,backup_text(),reply_markup=backup_kb())

        elif data=="backup_get":
            await query.answer()
            await safe_edit(query.message,"💾 در حال تهیه...",reply_markup=None)
            await send_backup(ctx.bot)
            await safe_edit(query.message,"✅ بک‌آپ ارسال شد.\n\n"+backup_text(),
                            reply_markup=backup_kb())

        elif data.startswith("backup_auto_"):
            # فقط تأیید — بازگردانی کل کاربران و تنظیمات را جایگزین می‌کند
            idx=int(data[12:])
            registry_rev=list(reversed(_backup_registry))
            if idx>=len(registry_rev):
                await query.answer("❌ بکاپ یافت نشد.",show_alert=True); return
            entry=registry_rev[idx]
            await query.answer()
            await safe_edit(query.message,
                f"⚠️ بازگردانی از بکاپ {entry['date']}\n"+"─"*18+
                "\n\nتمام کاربران، متن‌ها و تنظیمات فعلی با نسخه‌ی این "
                "بکاپ جایگزین می‌شوند.\n\n"
                "(از وضعیت فعلی یک نسخه‌ی ایمنی در pre_restore.zip نگه داشته می‌شود.)",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ بله، بازگردان",callback_data=f"backup_do_{idx}")],
                    [InlineKeyboardButton("↩️ انصراف",callback_data="backup")]]))

        elif data.startswith("backup_do_"):
            idx=int(data[10:])
            registry_rev=list(reversed(_backup_registry))
            if idx>=len(registry_rev):
                await query.answer("❌ بکاپ یافت نشد.",show_alert=True); return
            entry=registry_rev[idx]
            await query.answer()
            await safe_edit(query.message,f"⏳ در حال بازگردانی از {entry['date']}...",reply_markup=None)
            ok,result=await restore_backup(ctx.bot,entry["file_id"])
            if ok:
                await safe_edit(query.message,f"✅ بازگردانی شد.\nفایل‌ها: {', '.join(result)}",reply_markup=backup_kb())
            else:
                await safe_edit(query.message,f"❌ خطا: {result}",reply_markup=backup_kb())

        elif data=="backup_import":
            await query.answer()
            ctx.user_data["mode"]="backup_restore"
            await query.message.reply_text(
                "📥 فایل ZIP بک‌آپ را ارسال کنید.\n\n"
                "⚠️ محتوای فایل جایگزین کاربران، متن‌ها و تنظیمات فعلی می‌شود.",
                reply_markup=cancel_menu())

        # ── مدیریت بخش‌ها — یکپارچه برای تمام بخش‌ها
        elif data=="sections":
            await query.answer()
            await safe_edit(query.message,"📋 مدیریت بخش‌ها"+pages_hint(),
                            reply_markup=sections_kb())

        # ── مدیریت منوی اصلی ──
        elif data=="menu_mgr":
            await query.answer()
            en=sum(1 for m in menu_cfg if m.get("enabled",True))
            await safe_edit(query.message,
                f"🎛 مدیریت منوی اصلی\n{'─'*18}\n"
                f"دکمه فعال: {to_fa(en)} از {to_fa(len(menu_cfg))}\n\n"
                f"روی هر دکمه بزنید تا تنظیمش کنید:",
                reply_markup=menu_mgr_kb())

        elif data.startswith("mi_"):
            await query.answer()
            key=data[3:]; m=menu_item(key)
            if not m: return
            st="🟢 فعال" if m.get("enabled",True) else "⚫️ غیرفعال"
            w_txt="تمام‌صفحه" if m.get("width","half")=="full" else "نصف‌صفحه"
            await safe_edit(query.message,
                f"🎛 دکمه: {m['label']}\n{'─'*18}\nوضعیت: {st}\nعرض: {w_txt}",
                reply_markup=menu_item_kb(key))

        elif data.startswith("mtg_"):
            key=data[4:]; m=menu_item(key)
            if not m: return
            m["enabled"]=not m.get("enabled",True); await save_menu()
            await query.answer("🟢 روشن شد" if m["enabled"] else "⚫️ خاموش شد",show_alert=True)
            st="🟢 فعال" if m["enabled"] else "⚫️ غیرفعال"
            await safe_edit(query.message,f"🎛 دکمه: {m['label']}\n{'─'*18}\nوضعیت: {st}",reply_markup=menu_item_kb(key))

        elif data.startswith("mw_"):
            key=data[3:]; m=menu_item(key)
            if not m: return
            m["width"]="full" if m.get("width","half")=="half" else "half"; await save_menu()
            await query.answer("📐 تمام‌صفحه شد" if m["width"]=="full" else "📐 نصف‌صفحه شد",show_alert=True)
            w_txt="تمام‌صفحه" if m["width"]=="full" else "نصف‌صفحه"
            st="🟢 فعال" if m.get("enabled",True) else "⚫️ غیرفعال"
            await safe_edit(query.message,f"🎛 دکمه: {m['label']}\n{'─'*18}\nوضعیت: {st}\nعرض: {w_txt}",reply_markup=menu_item_kb(key))

        elif data.startswith("mnm_"):
            await query.answer()
            key=data[4:]; m=menu_item(key)
            if not m: return
            ctx.user_data.update({"mode":"menu_rename","menu_key":key})
            await query.message.reply_text(
                f"✏️ نام فعلی: {m['label']}\n\nنام جدید را بفرستید (با ایموجی دلخواه):",
                reply_markup=cancel_menu())

        elif data.startswith("mup_") or data.startswith("mdn_"):
            key=data[4:]; up=data.startswith("mup_")
            items=menu_sorted()
            idx=next((i for i,x in enumerate(items) if x["key"]==key),None)
            if idx is None: return
            swap=idx-1 if up else idx+1
            if 0<=swap<len(items):
                items[idx]["order"],items[swap]["order"]=items[swap]["order"],items[idx]["order"]
                await save_menu()
            await query.answer("⬆️ بالا رفت" if up else "⬇️ پایین رفت")
            await safe_edit(query.message,"🎛 مدیریت منوی اصلی\nترتیب بروزرسانی شد:",reply_markup=menu_mgr_kb())

        elif data.startswith("msw_"):
            key=data[4:]; partner=menu_row_partner(key)
            if not partner:
                await query.answer("این دکمه جفت ندارد",show_alert=True); return
            m=menu_item(key); p=menu_item(partner)
            m["order"],p["order"]=p["order"],m["order"]; await save_menu()
            await query.answer("↔️ جای دو دکمه عوض شد",show_alert=True)
            st="🟢 فعال" if m.get("enabled",True) else "⚫️ غیرفعال"
            w_txt="تمام‌صفحه" if m.get("width","half")=="full" else "نصف‌صفحه"
            await safe_edit(query.message,f"🎛 دکمه: {m['label']}\n{'─'*18}\nوضعیت: {st}\nعرض: {w_txt}",reply_markup=menu_item_kb(key))

        elif data=="menu_reset":
            await query.answer()
            await safe_edit(query.message,
                "♻️ بازگردانی منو به حالت پیش‌فرض\n\n"
                "نام، ترتیب و عرض همه دکمه‌ها به حالت اولیه برمی‌گردد.\nمطمئن هستید؟",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("♻️ بله، بازگردانی کن",callback_data="menu_reset_ok")],
                    [InlineKeyboardButton("↩️ انصراف",callback_data="menu_mgr")]]))

        elif data=="menu_reset_ok":
            await reset_menu()
            await query.answer("♻️ منو به حالت پیش‌فرض برگشت",show_alert=True)
            en=sum(1 for m in menu_cfg if m.get("enabled",True))
            await safe_edit(query.message,
                f"🎛 مدیریت منوی اصلی\n{'─'*18}\nدکمه فعال: {to_fa(en)} از {to_fa(len(menu_cfg))}\n\n✅ به حالت پیش‌فرض بازگشت.",
                reply_markup=menu_mgr_kb())

        elif data.startswith("sec_link_"):
            key=data[9:]
            if key not in SECTION_NAMES:
                await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            rows=[(lbl,deep_link(src,key)) for src,lbl in
                  (("insta","📸 اینستاگرام"),("site","🌐 سایت"),
                   ("qr","🔳 QR مغازه"),("card","🪧 کارت ویزیت"))]
            body="\n\n".join(f"{lbl}\n<code>{esc(u)}</code>" for lbl,u in rows)
            await safe_edit(query.message,
                f"🔗 لینک مستقیم «{esc(SECTION_NAMES.get(key,key))}»\n{HR}\n"
                f"هرکدام را در جای خودش بگذارید: با یک تپ، مشتری مستقیم همین "
                f"بخش را می‌بیند و منبع ورودش هم ثبت می‌شود.\n\n{body}",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(_nav(back=f"sec_{key}")))

        elif data.startswith("sec_") and not any(data.startswith(p) for p in["sec_text_","sec_ban_","sec_btns_","sec_loc_","sec_link_"]):
            await query.answer()
            key=data[4:]
            from telegram.error import BadRequest
            txt_ok="✅" if responses.get(key,"") not in ("","تنظیم نشده") else "❌"
            ban_ok="✅ فعال" if get_banner(key).get("active") and get_banner(key).get("file_id") else "❌"
            btn_ok=f"{len(get_sec_btns(key).get('items',[]))} {'✅' if get_sec_btns(key).get('enabled') else '❌'}"
            try: await safe_edit(query.message,
                f"📋 بخش: {SECTION_NAMES.get(key,key)}\n{'─'*14}"
                f"\n✏️ متن: {txt_ok}\n🖼 بنر: {ban_ok}\n🔘 دکمه: {btn_ok}",
                reply_markup=section_kb(key))
            except BadRequest: await query.message.reply_text(f"📋 {SECTION_NAMES.get(key,key)}",reply_markup=section_kb(key))

        elif data=="page_add":
            await query.answer()
            ctx.user_data["mode"]="page_add"
            await query.message.reply_text(
                "📄 نام بخش تازه را بنویسید — همان چیزی که روی دکمه‌ی منو دیده می‌شود.\n\n"
                "مثال:  🛍 محصولات",reply_markup=cancel_menu())

        elif data.startswith("page_dl_"):
            key=data[8:]; pg=page_item(key)
            if not pg: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            await safe_edit(query.message,
                f"🗑 حذف بخش «{esc(pg['title'])}»؟\n{HR}\n"
                "متن، بنر، دکمه‌ها و لوکیشن این بخش هم پاک می‌شوند و از منو "
                "برداشته می‌شود. بخش‌های دیگر دست‌نخورده می‌مانند.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🗑 بله، حذف کن",callback_data=f"page_dok_{key}")],
                    [InlineKeyboardButton("↩️ انصراف",callback_data=f"sec_{key}")]]))

        elif data.startswith("page_dok_"):
            key=data[9:]; pg=page_item(key)
            if not pg: await query.answer("یافت نشد!",show_alert=True); return
            pages[:] = [x for x in pages if x["key"]!=key]
            for store,saver in ((responses,save_data),(banners,save_banners),
                                (buttons,save_buttons),(places,save_places)):
                if store is not None and key in store:
                    store.pop(key,None); await saver()
            stats.pop(key,None); await save_stats()
            menu_cfg[:] = [m for m in menu_cfg if m.get("key")!=key]
            await save_menu(); await save_pages()
            await query.answer("🗑 بخش حذف شد.",show_alert=True)
            await safe_edit(query.message,"📝 بخش‌های ربات"+pages_hint(),
                            reply_markup=sections_kb())

        elif data.startswith("page_menu_"):
            key=data[10:]; pg=page_item(key)
            if not pg: await query.answer("یافت نشد!",show_alert=True); return
            m=menu_item(key)
            if m:
                m["enabled"]=not m.get("enabled",True)
            else:
                nxt=max([x.get("order",0) for x in menu_cfg] or [0])+1
                menu_cfg.append({"key":key,"label":pg["title"],"order":nxt,
                                 "enabled":True,"width":"half"})
                m=menu_item(key)
            await save_menu()
            await query.answer("✅ به منو اضافه شد" if m.get("enabled",True)
                               else "⚫️ از منو برداشته شد",show_alert=True)
            await safe_edit(query.message,f"📋 بخش: {SECTION_NAMES.get(key,key)}\n{'─'*14}",
                            reply_markup=section_kb(key))

        elif data.startswith("sec_text_"):
            key=data[9:]
            await query.answer()
            ctx.user_data.update({"mode":"edit_text","edit_key":key})
            await query.message.reply_text(f"✏️ متن فعلی:\n\n{responses.get(key,'تنظیم نشده')}\n\nمتن جدید:",reply_markup=cancel_menu())

        elif data.startswith("sec_loc_"):
            await query.answer()
            key=data[8:]
            await safe_edit(query.message,place_text(key),reply_markup=place_kb(key))
            pl=places.get(key) or {}
            if pl.get("lat") is not None:
                try: await send_place_preview(query.message,key)
                except Exception as e: logger.debug(f"place preview: {e}")

        elif data.startswith("loc_up_"):
            await query.answer()
            key=data[7:]; ctx.user_data.update({"mode":"loc_up","loc_key":key})
            await query.message.reply_text(
                "📍 حالا موقعیت را بفرستید:\n\n"
                "۱) روی 📎 (گیره) کنار فیلد تایپ بزنید\n"
                "۲) گزینه‌ی «Location / موقعیت مکانی» را انتخاب کنید\n"
                "۳) پین را دقیقاً روی فروشگاه بگذارید و بفرستید\n\n"
                "می‌توانید لوکیشن فوروارد‌شده از جای دیگر را هم بفرستید.",
                reply_markup=cancel_menu())

        elif data.startswith("loc_tg_"):
            key=data[7:]; pl=get_place(key)
            pl["active"]=not pl.get("active",False); await save_places()
            await query.answer("🟢 فعال شد" if pl["active"] else "⚫️ غیرفعال شد",show_alert=True)
            await safe_edit(query.message,place_text(key),reply_markup=place_kb(key))

        elif data.startswith("loc_ed_"):
            await query.answer()
            key=data[7:]; ctx.user_data.update({"mode":"loc_ed","loc_key":key})
            pl=get_place(key)
            await query.message.reply_text(
                f"✏️ عنوان و آدرس نقشه را در یک خط بنویسید، با «|» جدا شده:\n\n"
                f"مثال:\n{SHOP_NAME} | قم، عمار یاسر، بازار سلام، طبقه اول واحد F11\n\n"
                f"فعلی: {pl.get('title') or SHOP_NAME} | {pl.get('address') or '—'}",
                reply_markup=cancel_menu())

        elif data.startswith("loc_dl_"):
            key=data[7:]; places.pop(key,None); await save_places()
            await query.answer("🗑 حذف شد",show_alert=True)
            await safe_edit(query.message,place_text(key),reply_markup=place_kb(key))

        elif data.startswith("sec_ban_"):
            await query.answer()
            key=data[8:]; b=get_banner(key)
            await safe_edit(query.message,banner_text(key),reply_markup=banner_kb(key))
            # پیش‌نمایش با نسخه‌ی کوچک — سریع و کم‌حجم
            th=b.get("thumb_id") or b.get("file_id")
            if th:
                try: await query.message.reply_photo(photo=th,caption=f"👁 پیش‌نمایش بنر «{SECTION_NAMES.get(key,key)}»")
                except Exception as e: logger.debug(f"thumb preview: {e}")

        elif data.startswith("ban_up_"):
            await query.answer()
            key=data[7:]; ctx.user_data.update({"mode":"ban_up","ban_key":key})
            await query.message.reply_text(f"📤 عکس بنر «{SECTION_NAMES.get(key,key)}» را ارسال کنید:",reply_markup=cancel_menu())

        elif data.startswith("ban_tg_"):
            key=data[7:]; b=get_banner(key)
            if not b.get("file_id"): await query.answer("ابتدا عکس آپلود کنید!",show_alert=True); return
            b["active"]=not b.get("active",False); await save_banners()
            await query.answer("✅ فعال شد" if b["active"] else"⚫️ غیرفعال شد",show_alert=True)
            await safe_edit(query.message,banner_text(key),reply_markup=banner_kb(key))

        elif data.startswith("ban_dl_"):
            key=data[7:]; banners[key]={"file_id":None,"active":False}; await save_banners()
            await query.answer("🗑 حذف شد.",show_alert=True)
            await safe_edit(query.message,banner_text(key),reply_markup=banner_kb(key))

        elif data.startswith("sec_btns_"):
            key=data[9:]
            await query.answer()
            sec=get_sec_btns(key)
            await safe_edit(query.message,
                f"🔘 دکمه‌های {SECTION_NAMES.get(key,key)}\n"
                f"{'✅ فعال' if sec.get('enabled') else '❌ غیرفعال'} | {to_fa(len(sec.get('items',[])))} عدد",
                reply_markup=sec_btns_kb(key))

        elif data.startswith("btn_tg_"):
            key=data[7:]
            sec=get_sec_btns(key); sec["enabled"]=not sec.get("enabled",False); await save_buttons()
            await query.answer("✅ فعال" if sec["enabled"] else"❌ غیرفعال",show_alert=True)
            await safe_edit(query.message,f"🔘 {SECTION_NAMES.get(key,key)} | {'✅' if sec['enabled'] else '❌'}",reply_markup=sec_btns_kb(key))

        elif data.startswith("btn_auto_"):
            key=data[9:]
            sec=get_sec_btns(key)
            have={(x.get("url") or "").rstrip("/").lower() for x in sec.get("items",[])}
            added=[]
            for title,url in extract_links(responses.get(key,"")):
                if url.rstrip("/").lower() in have: continue
                sec["items"].append({"id":new_btn_id(),"title":title,"url":url})
                have.add(url.rstrip("/").lower()); added.append(title)
            if not added:
                await query.answer("همه‌ی لینک‌های این متن از قبل دکمه دارند.",show_alert=True); return
            sec["enabled"]=True
            await save_buttons()
            await query.answer(f"✅ {to_fa(len(added))} دکمه ساخته شد",show_alert=True)
            await safe_edit(query.message,
                "✨ دکمه‌های زیر از روی لینک‌های متن ساخته شدند:\n"+"─"*20+
                "\n"+"\n".join(f"• {t}" for t in added)+
                "\n\n🧹 این لینک‌ها دیگر به‌صورت متن آبی نمایش داده نمی‌شوند —"
                " دکمه جایشان را گرفته. (متن اصلی دست‌نخورده است.)",
                reply_markup=sec_btns_kb(key))

        elif data.startswith("btn_add_"):
            key=data[8:]
            await query.answer()
            ctx.user_data.update({"mode":"btn_add_t","btn_key":key})
            await query.message.reply_text(f"➕ دکمه جدید برای «{SECTION_NAMES.get(key,key)}»\nعنوان:",reply_markup=cancel_menu())

        elif data.startswith("btn_ed_"):
            parts=data[7:].split("_",1); key,bid=parts[0],parts[1]
            sec=get_sec_btns(key); item=next((x for x in sec.get("items",[]) if x["id"]==bid),None)
            if not item: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            ctx.user_data.update({"mode":"btn_ed_t","btn_key":key,"btn_id":bid})
            await query.message.reply_text(f"✏️ «{item['title']}»\nعنوان جدید (یا . بدون تغییر):",reply_markup=cancel_menu())

        elif data.startswith("btn_dl_"):
            parts=data[7:].split("_",1); key,bid=parts[0],parts[1]
            sec=get_sec_btns(key); sec["items"]=[x for x in sec.get("items",[]) if x["id"]!=bid]; await save_buttons()
            await query.answer("🗑 حذف شد.",show_alert=True)
            await safe_edit(query.message,f"🔘 {SECTION_NAMES.get(key,key)}",reply_markup=sec_btns_kb(key))

        elif data=="noop": await query.answer()

        # ── ساعت کاری
        elif data=="wh_menu":
            await query.answer()
            en="✅ فعال" if workhours.get("enabled") else"❌ غیرفعال"
            await safe_edit(query.message,f"🕐 ساعت کاری — {en}\n\n{wh_full_table()}",reply_markup=wh_kb())

        elif data=="wh_toggle":
            workhours["enabled"]=not workhours.get("enabled",True); await save_workhours()
            await query.answer("✅ فعال" if workhours["enabled"] else"❌ غیرفعال",show_alert=True)
            await safe_edit(query.message,f"🕐 ساعت کاری\n{wh_full_table()}",reply_markup=wh_kb())

        elif data.startswith("wh_day_"):
            await query.answer()
            dk=data[7:]; day=workhours["schedule"].get(dk,{"open":False,"shifts":[]})
            st2="\n".join(f"  • {to_fa(s['from'])} تا {to_fa(s['to'])}" for s in day.get("shifts",[])) or"  ندارد"
            await safe_edit(query.message,f"🕐 {DAY_FA.get(dk,dk)}\n{'✅ باز' if day.get('open') else '❌ تعطیل'}\n{st2}",reply_markup=wh_day_kb(dk))

        elif data.startswith("wh_dtg_"):
            dk=data[7:]; day=workhours["schedule"].get(dk,{"open":False,"shifts":[]})
            day["open"]=not day.get("open",False); workhours["schedule"][dk]=day; await save_workhours()
            await query.answer("✅ باز" if day["open"] else"❌ تعطیل",show_alert=True)
            await safe_edit(query.message,f"🕐 {DAY_FA.get(dk,dk)} | {'✅ باز' if day['open'] else '❌ تعطیل'}",reply_markup=wh_day_kb(dk))

        elif data.startswith("wh_sh_"):
            await query.answer()
            dk=data[6:]; ctx.user_data.update({"mode":"wh_shifts","wh_day":dk})
            await query.message.reply_text(f"🕐 {DAY_FA.get(dk,dk)}:\nمثال: 11:00-14:00,17:00-23:00",reply_markup=cancel_menu())

        elif data=="wh_mop":
            await query.answer()
            ctx.user_data["mode"]="wh_mop"
            await query.message.reply_text(f"✏️ پیام باز:\n\n{workhours.get('msg_open','')}\n\nپیام جدید:",reply_markup=cancel_menu())

        elif data=="wh_mcl":
            await query.answer()
            ctx.user_data["mode"]="wh_mcl"
            await query.message.reply_text(f"✏️ پیام بسته:\n\n{workhours.get('msg_closed','')}\n\nپیام جدید:",reply_markup=cancel_menu())

        # ── تنظیمات
        elif data=="settings_menu":
            await query.answer()
            await safe_edit(query.message,settings_text(),reply_markup=settings_kb(is_owner(uid)))

        elif data=="adm_admins":
            if not is_owner(uid):
                await query.answer("⛔ فقط مالک ربات به این بخش دسترسی دارد.",show_alert=True); return
            await query.answer()
            await safe_edit(query.message,await admins_text(),
                            reply_markup=admins_kb(),parse_mode="HTML")

        elif data=="adm_add":
            if not is_owner(uid):
                await query.answer("⛔ فقط مالک ربات می‌تواند مدیر اضافه کند.",show_alert=True); return
            await query.answer()
            ctx.user_data["mode"]="adm_add"
            await query.message.reply_text(
                "➕ افزودن مدیر\n"
                "یکی از این دو کار را بکنید:\n"
                "• آیدی عددی او را بفرستید (از @userinfobot)\n"
                "• یا یکی از پیام‌های <b>متنی</b>‌اش را برای من فوروارد کنید\n\n"
                "او باید حداقل یک‌بار ربات را استارت کرده باشد.",parse_mode="HTML",
                reply_markup=cancel_menu())

        elif data.startswith("adm_del_"):
            if not is_owner(uid):
                await query.answer("⛔ فقط مالک ربات می‌تواند مدیر حذف کند.",show_alert=True); return
            try: tgt=int(data[8:])
            except ValueError:
                await query.answer("آیدی نامعتبر.",show_alert=True); return
            ok=await del_admin(tgt)
            await query.answer("🗑 حذف شد." if ok else "این مدیر از پنل حذف نمی‌شود.",show_alert=True)
            await safe_edit(query.message,await admins_text(),
                            reply_markup=admins_kb(),parse_mode="HTML")

        elif data.startswith("stg_"):
            key=data[4:]; settings[key]=not get_setting(key); await save_settings()
            on=get_setting(key)
            if key=="store_open":
                await query.answer("🟢 فروشگاه باز شد" if on else "🔴 فروشگاه بسته شد",show_alert=True)
            else:
                await query.answer("✅ فعال شد" if on else "⚫️ غیرفعال شد",show_alert=True)
            # از هر صفحه‌ای آمده، همان‌جا بماند
            if "⚙️ تنظیمات" in (query.message.text or ""):
                await safe_edit(query.message,settings_text(),reply_markup=settings_kb(is_owner(uid)))
            else:
                await show_home(query.message)

        # ── کاربران
        elif data=="users_menu":
            await query.answer()
            t=await total_users(); bl=await blk_count()
            await safe_edit(query.message,f"👥 کاربران\nکل: {to_fa(t)} | بلاک: {to_fa(bl)}",reply_markup=users_menu_kb())

        elif data=="users_search":
            await query.answer()
            ctx.user_data["mode"]="users_search"
            await query.message.reply_text("🔍 نام، آیدی یا یوزرنیم:",reply_markup=cancel_menu())

        elif data.startswith("ul_"):
            await query.answer()
            parts=data.split("_"); ft=parts[1]; off=int(parts[2])
            flt={"today":"WHERE DATE(last_seen)=DATE('now','localtime')","week":"WHERE last_seen>=datetime('now','-7 days','localtime')","blocked":"WHERE is_blocked=1"}
            total=await _cnt(f"SELECT COUNT(*) FROM users {flt.get(ft,'')}")
            rows=await get_users_page(off,15,ft)
            label={"all":"همه","today":"امروز","week":"هفته","blocked":"بلاک"}.get(ft,"")
            await safe_edit(query.message,f"👥 {label}\n{to_fa(off+1)} تا {to_fa(min(off+15,total))} از {to_fa(total)}:",reply_markup=users_list_kb(rows,off,ft,total))

        elif data.startswith("uv_"):
            uid2=int(data[3:])
            async with db.execute("SELECT user_id,first_name,username,joined_at,last_seen,is_blocked,has_left FROM users WHERE user_id=?",(uid2,)) as c: row=await c.fetchone()
            if not row: await query.answer("یافت نشد!",show_alert=True); return
            await query.answer()
            sep="─"*20
            status="🚫 بلاک‌شده توسط شما" if row[5] else ("🚪 ربات را بلاک/حذف کرده" if row[6] else "✅ فعال")
            utxt=(f"👤 {row[1] or'—'}"
                  f"\n{'@'+row[2] if row[2] else'بدون یوزرنیم'}"
                  f"\n🆔 {row[0]}"
                  f"\n{sep}"
                  f"\n📅 عضویت: {row[3]}"
                  f"\n🕐 آخرین فعالیت: {row[4]}"
                  f"\n{sep}"
                  f"\n{status}")
            await safe_edit(query.message,utxt,reply_markup=udetail_kb(uid2,bool(row[5])))

        elif data.startswith("utog_"):
            uid2=int(data[5:])
            async with db.execute("SELECT is_blocked FROM users WHERE user_id=?",(uid2,)) as c: row=await c.fetchone()
            if not row: return
            await set_block(uid2,0 if row[0] else 1)
            await query.answer("✅ رفع بلاک" if row[0] else"🚫 بلاک شد",show_alert=True)
            async with db.execute("SELECT user_id,first_name,username,joined_at,last_seen,is_blocked FROM users WHERE user_id=?",(uid2,)) as c: row=await c.fetchone()
            await safe_edit(query.message,f"👤 {row[1] or'—'}\n🆔 {row[0]}\n{'🚫 بلاک' if row[5] else '✅ فعال'}",reply_markup=udetail_kb(uid2,bool(row[5])))

        else:
            await query.answer()

    except Exception as e:
        logger.error(f"admin callback error data={data}: {e}",exc_info=True)
        try: await query.answer()
        except Exception: pass
        try: await query.message.reply_text("❌ خطا در پردازش درخواست.")
        except Exception: pass

# ════════════════════════════════════════════════
#  TEXT HANDLER
# ════════════════════════════════════════════════
# دستور مدیر که تلگرام دستور نشناخته (۳۰ آبان ۱۴۰۵): با کیبورد فارسی گوشی، پیش از «/review» نشان نامرئی جهت
# متن (RLM و…) می‌نشیند و تلگرام آن را متن عادی می‌فرستد؛ دستیار هم جوابش را مثل پیام مشتری می‌داد.
_INVIS_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
ADMIN_TEXT_CMDS = {"review":"cmd_review","brief":"cmd_brief","staff":"cmd_staff","sla":"cmd_sla","demand":"cmd_demand",
                   "refreward":"cmd_refreward","admin":"cmd_admin","test":"cmd_test","ask":"cmd_ask",
                   "installment":"cmd_installment","setgroup":"cmd_setgroup","badword":"cmd_badword","tradein":"cmd_tradein"}

def text_command(text):
    """«‏/review ۲» ← ("review", ["۲"])؛ متن عادی ← None."""
    t=_INVIS_RE.sub("",text or "").strip()
    m=re.match(r"^/([A-Za-z_]+)(?:@\w+)?(?:\s+(.*))?$",t,re.S)
    return (m.group(1).lower(),(m.group(2) or "").split()) if m else None

async def text_handler(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    user=update.effective_user; text=update.message.text.strip()
    if is_admin(user.id):
        tc=text_command(text)
        if tc and tc[0] in ADMIN_TEXT_CMDS:
            ctx.args=tc[1]
            return await globals()[ADMIN_TEXT_CMDS[tc[0]]](update,ctx)
    await save_user(user)
    if not is_admin(user.id):
        _s=spam_check(user.id)
        if _s=='block': return
        if _s=='warn': return await update.message.reply_text("🐢 لطفاً آرام‌تر پیام دهید.")
        if await is_blocked(user.id): return
        if update.effective_chat.type=="private":
            tx_start(user.id,text); _bg(core_touch(user,text),"crm touch")
    if text=="❌ لغو عملیات":
        ctx.user_data.clear(); return await update.message.reply_text("❌ لغو شد.",reply_markup=main_menu())
    mode=ctx.user_data.get("mode")

    # ════ ADMIN ════
    if is_admin(user.id):
        if mode=="edit_text":
            key=ctx.user_data.pop("edit_key",None); ctx.user_data.pop("mode",None)
            saved=True
            if key:
                responses[key]=text; saved=await save_data()
            await update.message.reply_text(
                "✅ ذخیره شد." if saved else
                "⚠️ متن در حافظه اعمال شد ولی روی دیسک ذخیره نشد!\n"
                "فضای دیسک یا دسترسی نوشتن سرور را بررسی کنید — با ری‌استارت از بین می‌رود.",
                reply_markup=main_menu()); return
        if mode=="menu_rename":
            key=ctx.user_data.pop("menu_key",None); ctx.user_data.pop("mode",None)
            m=menu_item(key)
            if m and text:
                m["label"]=text
                # بخش سفارشی: نامش هم باید همراه دکمه عوض شود، وگرنه پنل و
                # منو دو اسم متفاوت نشان می‌دهند
                pg=page_item(key)
                if pg: pg["title"]=text; await save_pages()
                await save_menu()
                await update.message.reply_text(f"✅ نام دکمه به «{text}» تغییر کرد.",reply_markup=main_menu())
                await update.message.reply_text(f"🎛 دکمه: {m['label']}",reply_markup=menu_item_kb(key))
            else:
                await update.message.reply_text("✅ ذخیره شد.",reply_markup=main_menu())
            return
        if mode=="broadcast":
            ctx.user_data.pop("mode",None)
            ctx.user_data["bc_text"]=text; ctx.user_data.pop("bc_photo",None)
            aud=ctx.user_data.get("bc_aud","all"); n=len(await bc_uids(aud))
            await update.message.reply_text("👁 پیش‌نمایش پیام:",reply_markup=main_menu())
            await update.message.reply_text(text)
            await update.message.reply_text(
                f"🎯 {bc_label(aud)} — {to_fa(n)} نفر\nچه کار کنم؟",
                reply_markup=bc_confirm_kb())
            return
        if mode=="tp_add":
            ctx.user_data.pop("mode",None)
            title=text.strip()[:40]
            if len(title)<2:
                ctx.user_data["mode"]="tp_add"
                await update.message.reply_text("❌ نام کوتاه است. دوباره بنویسید:",
                                                reply_markup=cancel_menu()); return
            if any(t["title"]==title for t in topics):
                await update.message.reply_text("❌ موضوعی با همین نام هست.",
                                                reply_markup=main_menu()); return
            topics.append({"id":new_topic_id(),"title":title}); await save_topics()
            await update.message.reply_text(f"✅ موضوع «{title}» اضافه شد.",
                                            reply_markup=main_menu())
            await update.message.reply_text(await topics_text(),parse_mode="HTML",
                                            reply_markup=topics_kb()); return

        if mode=="page_add":
            ctx.user_data.pop("mode",None)
            title=text.strip()[:40]
            if len(title)<2:
                ctx.user_data["mode"]="page_add"
                await update.message.reply_text("❌ نام کوتاه است. دوباره بنویسید:",
                                                reply_markup=cancel_menu()); return
            if any(p["title"]==title for p in pages) or title in BASE_SECTIONS.values():
                await update.message.reply_text("❌ بخشی با همین نام وجود دارد.",
                                                reply_markup=main_menu()); return
            key=new_page_key()
            pages.append({"key":key,"title":title})
            responses[key]=""
            nxt=max([x.get("order",0) for x in menu_cfg] or [0])+1
            menu_cfg.append({"key":key,"label":title,"order":nxt,
                             "enabled":True,"width":"half"})
            await save_pages(); await save_data(); await save_menu()
            await update.message.reply_text(
                f"✅ بخش «{title}» ساخته شد و به منو اضافه شد.\n"
                f"حالا متن، بنر و لینک‌هایش را بگذارید 👇",reply_markup=main_menu())
            await update.message.reply_text(f"📋 بخش: {title}\n{'─'*14}",
                                            reply_markup=section_kb(key)); return

        if mode in ("unm_ans","unm_std"):
            if await unm_typed(update,ctx,mode,text): return

        if mode=="faq_keys":
            fid=ctx.user_data.get("faq_id")
            keys=[k.strip() for k in text.replace("،",",").split(",") if k.strip()]
            keys=[k for k in keys if len(faq_norm(k).strip())>=2]
            if not keys:
                await update.message.reply_text(
                    "❌ حداقل یک کلیدواژه‌ی ۲ حرفی یا بیشتر لازم است.\n"
                    "مثال:  گارانتی، ضمانت",reply_markup=cancel_menu()); return
            if fid:
                it=faq_item(fid); ctx.user_data.pop("mode",None); ctx.user_data.pop("faq_id",None)
                if not it:
                    await update.message.reply_text("❌ یافت نشد.",reply_markup=main_menu()); return
                it["keys"]=keys; await save_faq()
                await update.message.reply_text("✅ کلیدواژه‌ها ذخیره شد.",reply_markup=main_menu())
                await update.message.reply_text(faq_view_text(it),parse_mode="HTML",
                                                reply_markup=faq_view_kb(it)); return
            # سؤال جدید — حالا نوبت پاسخ
            ctx.user_data.update({"mode":"faq_ans","faq_keys":keys})
            await update.message.reply_text(
                f"🔑 {'، '.join(keys)}\n\n📝 حالا پاسخ را بنویسید.\n"
                f"لینک بنویسید، خودش دکمه می‌شود.",reply_markup=cancel_menu()); return

        if mode=="faq_ans":
            fid=ctx.user_data.pop("faq_id",None)
            keys=ctx.user_data.pop("faq_keys",None)
            ctx.user_data.pop("mode",None)
            if fid:
                it=faq_item(fid)
                if not it:
                    await update.message.reply_text("❌ یافت نشد.",reply_markup=main_menu()); return
                it["answer"]=text
            else:
                it={"id":new_btn_id(),"keys":keys or [],"answer":text,"enabled":True,"hits":0}
                faq.append(it)
            await save_faq()
            await update.message.reply_text("✅ ذخیره شد.",reply_markup=main_menu())
            await update.message.reply_text(faq_view_text(it),parse_mode="HTML",
                                            reply_markup=faq_view_kb(it)); return

        if mode=="adm_add":
            ctx.user_data.pop("mode",None)
            if not is_owner(user.id):
                await update.message.reply_text("⛔ فقط مالک ربات می‌تواند مدیر اضافه کند.",
                                                reply_markup=main_menu()); return
            tgt=None
            fo=getattr(update.message,"forward_origin",None)
            su=getattr(fo,"sender_user",None) if fo else None
            if su: tgt=su.id
            else:
                d=text.translate(FA_DIGITS).strip()
                if d.isdigit(): tgt=int(d)
            if not tgt:
                await update.message.reply_text(
                    "❌ آیدی عددی پیدا نشد.\n"
                    "اگر پیام را فوروارد کردید و جواب نداد، یعنی حریم خصوصی طرف "
                    "بسته است — آیدی عددی‌اش را دستی بفرستید.",reply_markup=main_menu()); return
            known=await user_label(tgt)
            if not await add_admin(tgt):
                await update.message.reply_text("ℹ️ این شخص از قبل مدیر است.",
                                                reply_markup=main_menu()); return
            note="" if known!="—" else ("\n⚠️ این کاربر هنوز ربات را استارت نکرده — "
                                        "تا وقتی /start نزند پیامی از ربات نمی‌گیرد.")
            await update.message.reply_text(
                f"✅ مدیر جدید اضافه شد.\n👤 {known}\n🆔 {tgt}{note}",reply_markup=main_menu())
            try:
                await ctx.bot.send_message(tgt,
                    f"👮 شما به‌عنوان مدیر {SHOP_NAME} اضافه شدید.\n"
                    f"برای باز کردن پنل، دستور /admin را بزنید.")
            except Exception: pass
            return
        if mode=="bc_time":
            ctx.user_data.pop("mode",None)
            hhmm=text.translate(FA_DIGITS).replace(".",":").replace("،",":").strip()
            if not HHMM_RE.match(hhmm):
                ctx.user_data["mode"]="bc_time"
                await update.message.reply_text(
                    "❌ ساعت را به شکل ۲۴ساعته بنویسید — مثلاً 09:30",
                    reply_markup=cancel_menu()); return
            if not ctx.user_data.get("bc_text") and not ctx.user_data.get("bc_photo"):
                await update.message.reply_text("⏳ پیش‌نویس منقضی شده. از نو شروع کنید.",
                                                reply_markup=main_menu()); return
            if _bc_job:
                await update.message.reply_text("⚠️ یک پخش دیگر در جریان است.",
                                                reply_markup=main_menu()); return
            h,m=[int(x) for x in hhmm.split(":")]
            run_at=bc_next_at(h,m)
            job=await bc_create(ctx,user.id,run_at=run_at)
            await update.message.reply_text(
                f"⏰ زمان‌بندی شد — {bc_when_text(run_at)}\n"
                f"🎯 {bc_label(job['audience'])} · {to_fa(len(job['queue']))} نفر",
                reply_markup=main_menu()); return
        if mode=="users_search":
            ctx.user_data.pop("mode",None); rows=await search_users(text)
            if not rows: await update.message.reply_text("❌ یافت نشد.",reply_markup=main_menu()); return
            lines=[f"{'🚫 ' if r[4] else ''}{r[1] or'—'} | {r[0]} | {'@'+r[2] if r[2] else'—'}" for r in rows]
            await update.message.reply_text("🔍 نتایج:\n\n"+"\n".join(lines),reply_markup=main_menu()); return
        if mode=="btn_add_t":
            ctx.user_data.update({"btn_title":text,"mode":"btn_add_u"})
            await update.message.reply_text("🔗 لینک:",reply_markup=cancel_menu()); return
        if mode=="btn_add_u":
            url=normalize_url(text)
            if not url:
                # حالت را نگه می‌داریم تا ادمین دوباره وارد کند — لینک نامعتبر
                # کل بخش را برای همه کاربران خراب می‌کند
                await update.message.reply_text(
                    "❌ لینک معتبر نیست.\nمثال: https://instagram.com/stockland یا t.me/Stlandd_bot",
                    reply_markup=cancel_menu()); return
            key=ctx.user_data.pop("btn_key",None); title=ctx.user_data.pop("btn_title","دکمه"); ctx.user_data.pop("mode",None)
            sec=get_sec_btns(key); sec["items"].append({"id":new_btn_id(),"title":title,"url":url})
            if not sec.get("enabled"): sec["enabled"]=True
            await save_buttons()
            await update.message.reply_text(f"✅ «{title}» اضافه شد.",reply_markup=sec_btns_kb(key)); return
        if mode=="btn_ed_t":
            ctx.user_data.update({"btn_new_t":None if text=="." else text,"mode":"btn_ed_u"})
            await update.message.reply_text("🔗 لینک جدید (یا . بدون تغییر):",reply_markup=cancel_menu()); return
        if mode=="btn_ed_u":
            key=ctx.user_data.pop("btn_key",None); bid=ctx.user_data.pop("btn_id",None)
            nt=ctx.user_data.pop("btn_new_t",None); ctx.user_data.pop("mode",None)
            sec=get_sec_btns(key)
            for it in sec.get("items",[]):
                if it["id"]==bid:
                    if nt: it["title"]=nt
                    if text!=".": it["url"]=text if text.startswith("http") else f"https://{text}"
            await save_buttons(); await update.message.reply_text("✅ ویرایش شد.",reply_markup=main_menu()); return
        if mode=="loc_ed":
            key=ctx.user_data.pop("loc_key",None); ctx.user_data.pop("mode",None)
            pl=get_place(key) if key else None
            if pl is None:
                await update.message.reply_text("❌ خطا.",reply_markup=main_menu()); return
            parts=[x.strip() for x in text.split("|",1)]
            pl["title"]=parts[0] or SHOP_NAME
            pl["address"]=parts[1] if len(parts)>1 else ""
            await save_places()
            await update.message.reply_text("✅ ذخیره شد.",reply_markup=main_menu())
            await update.message.reply_text(place_text(key),reply_markup=place_kb(key)); return

        if mode=="wh_shifts":
            dk=ctx.user_data.get("wh_day")
            bad="❌ فرمت اشتباه!\nساعت‌ها باید به شکل HH:MM باشند.\nمثال: 11:00-14:00,17:00-23:00"
            try:
                parts=[p.strip() for p in text.translate(FA_DIGITS).split(",") if p.strip()]
                sh=[{"from":p.split("-")[0].strip(),"to":p.split("-")[1].strip()} for p in parts]
            except Exception:
                await update.message.reply_text(bad,reply_markup=cancel_menu()); return
            if not sh or not all(valid_shift(x) for x in sh):
                # حالت را نگه می‌داریم تا ادمین بتواند دوباره تلاش کند
                await update.message.reply_text(bad,reply_markup=cancel_menu()); return
            if dk not in workhours.get("schedule",{}):
                ctx.user_data.pop("mode",None); ctx.user_data.pop("wh_day",None)
                await update.message.reply_text("❌ روز نامعتبر.",reply_markup=main_menu()); return
            ctx.user_data.pop("mode",None); ctx.user_data.pop("wh_day",None)
            workhours["schedule"][dk]["shifts"]=sh; await save_workhours()
            note="\n\n🌙 شیفت نیمه‌شب‌گذر ثبت شد." if any(x["from"]>x["to"] for x in sh) else ""
            await update.message.reply_text(f"✅ ذخیره شد.{note}",reply_markup=main_menu())
            return
        if mode=="wh_mop":
            ctx.user_data.pop("mode",None); workhours["msg_open"]=text; await save_workhours()
            await update.message.reply_text("✅",reply_markup=main_menu()); return
        if mode=="wh_mcl":
            ctx.user_data.pop("mode",None); workhours["msg_closed"]=text; await save_workhours()
            await update.message.reply_text("✅",reply_markup=main_menu()); return

    # ════ user menu ════
    # تشخیص دکمه از روی label (که ممکن است ادمین تغییرش داده باشد)
    pressed = next((m for m in menu_cfg if m["label"]==text and m.get("enabled",True)), None)
    mkey = pressed["key"] if pressed else None
    if mkey and not is_admin(user.id):
        si=section_intent(mkey)
        if si: await implicit_vote(user.id,si["id"])

    if mkey=="workhours":
        await record_stat("wh_page",user.id)
        if not workhours.get("enabled",True): await update.message.reply_text("🕐 ساعت کاری تنظیم نشده.",reply_markup=main_menu()); return
        wh=wh_today_block() or ""
        msg=build_msg(text,wh,"workhours")
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("📆 برنامه‌ی هفتگی",callback_data="wh_weekly")]])
        await send_banner(update.message,msg,"workhours",kb=kb); return

    if mkey=="notify":
        await send_notify(update.message,user.id,text); return

    # بخش‌های متنی — پایه (۱ تا ۷) و سفارشی (p_...)
    if mkey and (mkey in MENU_ITEMS or is_custom(mkey)):
        await send_section(update.message,mkey,text,user.id); return

    # پیام آزاد کاربر — اول ببینیم سؤال آماده‌ای جوابش را دارد یا نه.
    # متنِ آزادِ خودِ مدیر از این مسیر کنار می‌رود: نه پاسخ خودکار می‌گیرد،
    # نه فهرست «سؤال‌های بی‌پاسخ» را با پیام‌های داخلی آلوده می‌کند.
    if is_admin(user.id):
        if user.id in test_mode:
            # حالت آزمایش: همان جوابِ مشتری، بی‌آنکه چیزی ثبت یا فرستاده شود
            if await check_abuse(update,ctx,text,user,dry=True): return
            if get_setting("assistant") and get_setting("faq_auto"):
                await assistant_reply(update,ctx,text,user,dry=True)
            else:
                await update.message.reply_text("⚫️ دستیار هوشمند در تنظیمات خاموش است.")
            return
        await update.message.reply_text(
            "پیامِ مدیر به دستیار نمی‌رود — دستیار فقط به مشتری‌ها جواب می‌دهد.\n"
            "🧪 برای امتحانش مثل یک مشتری: /test\n"
            "/admin برای پنل · /start برای منو",
            reply_markup=main_menu())
        return
    if await check_abuse(update,ctx,text,user): return
    st=adv_state.get(user.id)
    if st and st.get("await")=="budget" and time.time()-st["ts"]<ADV_TTL:
        await adv_step(update.message,user,ctx.bot,typed=text); return
    # گفت‌وگو دستِ همکار است؟ دستیار کنار می‌کشد و پیام مستقیم به او می‌رسد
    if await human_active(user.id,ctx.bot):
        if await forward_to_admin(update,ctx,ack=False): return
    # گفتگوی سفارش (نام، شماره، شهر، آدرس…) یا «ثبت سفارش» — در هسته، مثل اینستاگرام
    r=await core_order(user,text=text,hint=(brain_ctx.get(user.id) or {}).get("product",""))
    if r and r.get("reply"):
        await update.message.reply_text(r["reply"],reply_markup=main_menu())
        if r.get("order_id") and not r.get("receipt"): await order_done(ctx.bot,user,r["order_id"])
        return
    if get_setting("assistant") and get_setting("faq_auto"):
        if await assistant_reply(update,ctx,text,user): return
        await update.message.reply_text(
            ("متوجه نشدم 🙏 سؤالتون رو جور دیگه بنویسید."
             if chat_mode() else "متوجه نشدم 🙏 سؤالتون رو جور دیگه بنویسید یا از منوی پایین انتخاب کنید."),
            reply_markup=main_menu())
        return
    hit=faq_match(text) if get_setting("faq_auto") else None
    if hit:
        hit["hits"]=hit.get("hits",0)+1; await save_faq()
        await send_faq(update.message,hit)
        await forward_to_admin(update,ctx,auto=hit)
        return
    await log_unmatched(text,user)
    if await forward_to_admin(update,ctx): return
    await update.message.reply_text(
        "لطفاً یکی از گزینه‌های منوی زیر را انتخاب کنید 👇",reply_markup=main_menu())

URGENT_LABELS = {"complaint":"🔴 فوری — مشتری ناراضی است","wait":"🔴 فوری — مشتری منتظر جواب است"}

async def forward_to_admin(update:Update,ctx:ContextTypes.DEFAULT_TYPE,kind="",auto=None,
                           ack=True,ack_lead="",count=True,urgent=""):
    """پیام مشتری (هر نوعی) را برای ادمین فوروارد و به مشتری تأیید می‌دهد.

    فوروارد برای همه‌ی انواع پیام کار می‌کند — متن، عکس، ویس، ویدیو، فایل،
    مخاطب. قبلاً فقط متن وصل بود و بقیه بی‌صدا دور ریخته می‌شد.
    """
    user=update.effective_user
    if is_admin(user.id) or not get_setting("forward_user_msgs"): return False
    msg=update.message
    if msg is None: return False
    in_tx=bool(getattr(msg,"text",None)) and tx_active(user.id)   # پیش از هر انتظار: رونوشت ممکن است زود بسته شود
    if count:      # دستیار خودش یک‌بار شمرده؛ دوباره‌شماری آمار را دو برابر می‌کرد
        try: await record_event(user.id,EV_MSG)
        except Exception as e: logger.debug(f"record_event msg: {e}")
    uname=f"@{user.username}" if user.username else "—"
    head=f"{HERE} · "+(URGENT_LABELS.get(urgent) or f"{kind or 'پیام'} از مشتری")
    card=(f"<b>{esc(head)}</b>\n{HR}\n"
          f"👤 {esc(user.first_name or '—')}  ·  {esc(uname)}\n🆔 <code>{user.id}</code>")
    if getattr(msg,"text",None):
        last_text[user.id]=(msg.text,time.time())
    tl=trail_line(user.id)
    if tl: card+=f"\n{esc(tl)}"
    prof=await profile_of(user.id)
    if prof: card+=f"\n🎯 {esc(prof)}"
    ctx_card=""
    try: ctx_card=await customer_card(user.id)
    except Exception as e: logger.debug(f"customer_card: {e}")
    if ctx_card: card += f"\n{HR}\n{ctx_card}"
    if auto:
        # مدیر باید بداند مشتری همین حالا یک جواب گرفته — تا جواب تکراری ندهد
        card += f"\n✅ پاسخ خودکار داده شد: «{esc(faq_title(auto))}»"
    async def fwd_topic(gid,tid):
        await ctx.bot.forward_message(gid,msg.chat_id,msg.message_id,message_thread_id=tid)
    note=""
    if auto: note=f"✅ پاسخ خودکار داده شد: «{esc(faq_title(auto))}»"
    elif urgent: note=f"<b>{esc(head)}</b>"
    if in_tx:
        # رونوشت گفت‌وگو همین پیام را با جواب ربات در تاپیک می‌گذارد؛ فوروارد و یادداشت جدا تکراری می‌شد
        if urgent and user.id in _tx: _tx[user.id]["urgent"]=head
        delivered=1
    else:
        delivered=1 if await to_topic(ctx.bot,user,card,fwd_topic,note) else 0
    asg=await get_assignee(user.id)
    if asg: card += f"\n👮 مسئول: {esc(await admin_label(asg))}"
    card += "\n"+REPLY_HINT
    # به همه‌ی مدیرها (یا فقط مدیرِ مسئول) می‌رود تا هرکس زودتر دید جواب بدهد؛
    # خطای یکی نباید جلوی بقیه را بگیرد.
    for aid in ([] if delivered else await card_targets(user.id)):
        try:
            fwd=await ctx.bot.forward_message(aid,msg.chat_id,msg.message_id)
            note=await ctx.bot.send_message(aid,card,parse_mode="HTML",
                                            reply_to_message_id=fwd.message_id,
                                            reply_markup=reply_kb(user.id))
            # ریپلای روی هرکدام از این دو پیام باید کار کند
            await link_thread(aid,fwd.message_id,user.id)
            await link_thread(aid,note.message_id,user.id)
            delivered+=1
        except Exception as e:
            logger.error(f"forward user msg → {aid}: {e}")
    if not delivered: return False
    if auto:
        # مشتری همین الان پاسخ گرفت — نه تأیید اضافه لازم دارد، نه باید در
        # صف «بی‌جواب» بنشیند و دو ساعت بعد یادآوری بی‌مورد بفرستد.
        return True
    await mark_open(user.id)
    # وسط گفت‌وگوی زنده با همکار، «پیام شما دریافت شد» بعد از هر جمله فقط مزاحم است
    if not ack: return True
    if ack_lead:
        # لحن دستیار: یک پیام کوتاه و انسانی، نه کارت رسمی
        tail=("پیامتون رسید و همکارم به‌زودی همین‌جا جواب می‌ده." if is_open() else
              f"الان خارج از ساعت کاری هستیم؛ همکارم {next_open_text() or 'به‌محض بازگشایی'} "
              "همین‌جا جوابتون رو می‌ده.")
        try: await msg.reply_text(f"{ack_lead}\n{tail}",reply_markup=main_menu())
        except Exception as e: logger.error(f"ack to user: {e}")
        return True
    # تأیید آگاه از ساعت کاری — «به‌زودی پاسخ می‌دهیم» ساعت ۳ بامداد دروغ است
    if is_open():
        body="همکاران ما به‌زودی پاسخ می‌دهند. 🙏"
    else:
        nx=next_open_text()
        body=("🔴 الان خارج از ساعت کاری هستیم.\n"
              + (f"پاسخ شما {nx} ارسال می‌شود. 🙏" if nx
                 else "به‌محض شروع ساعت کاری پاسخ می‌دهیم. 🙏"))
    try:
        await msg.reply_text(f"<b>✅ پیام شما دریافت شد</b>\n{HR}\n{body}",
                             parse_mode="HTML",reply_markup=main_menu())
    except Exception as e:
        logger.error(f"ack to user: {e}")
    return True

class _ProxyChat:
    """کمترین چیزی که send_faq لازم دارد تا به‌جای «پاسخ در همین چت»،
    برای چتِ مشتری بفرستد."""
    def __init__(self,bot,chat_id): self.bot=bot; self.chat_id=chat_id
    async def reply_text(self,text,**kw):  return await self.bot.send_message(self.chat_id,text,**kw)
    async def reply_photo(self,photo,**kw): return await self.bot.send_photo(self.chat_id,photo=photo,**kw)
    async def reply_venue(self,**kw): return await self.bot.send_venue(self.chat_id,**kw)
    async def reply_location(self,**kw): return await self.bot.send_location(self.chat_id,**kw)
    @property
    def chat(self): return self
    async def send_action(self,action,**kw): return await self.bot.send_chat_action(self.chat_id,action)

def _replied_text(src,target):
    """متنِ سؤالی که مدیر رویش جواب داد: اگر روی خودِ پیامِ فورواردشده
    ریپلای کرده، همان؛ وگرنه آخرین پیام متنی همان مشتری (تا ۲۴ ساعت)."""
    if getattr(src,"forward_origin",None) and getattr(src,"text",None):
        return (src.text,time.time())
    lt=last_text.get(target)
    return lt if lt and time.time()-lt[1]<24*3600 else None

async def _ok_mark(bot,msg,fallback="✅ ارسال شد"):
    """تأیید بی‌سروصدا با ری‌اکشن؛ اگر نشد، یک پیام کوتاه."""
    try:
        await bot.set_message_reaction(chat_id=msg.chat_id,message_id=msg.message_id,
                                       reaction="👍")
    except Exception:
        try: await msg.reply_text(fallback)
        except Exception: pass

async def reply_relay(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """پاسخ مدیر با همان کار طبیعی تلگرام: ریپلای روی پیام مشتری.

    هیچ پنل یا حالت جداگانه‌ای در کار نیست — مدیر در چت خودش با ربات
    روی پیام فوروارد‌شده ریپلای می‌زند و همان پیام (متن، عکس، ویس، فایل…)
    عیناً برای مشتری می‌رود. اگر ریپلای به رشته‌ی شناخته‌شده‌ای نباشد،
    این هندلر کاری نمی‌کند و پیام مسیر عادی خودش را می‌رود.
    """
    msg=update.message; user=update.effective_user
    if msg is None or user is None or not is_admin(user.id): return
    src=msg.reply_to_message
    target=await thread_user(user.id,src.message_id) if src else None
    if target is None:
        # حالت گفتگو (دکمه‌ی «✍️ پاسخ»): هر پیام مدیر برای همان مشتری می‌رود،
        # جز دکمه‌های منو و وقتی مدیر وسط کار دیگری در پنل است
        target=ctx.user_data.get("chat_with")
        if (target is None or ctx.user_data.get("mode")
                or (msg.text or "").strip() in _menu_texts()): return
    await deliver_reply(ctx,msg,target,src)

async def topic_relay(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """پیام تیم داخل تاپیکِ یک مشتری در گروه پشتیبانی → برای همان مشتری.

    گروه خصوصیِ خود تیم است، پس هر عضوی که آنجا بنویسد جواب می‌دهد. هیچ پیام
    گروهی به مسیرهای مشتری (دستیار، منو) نمی‌رسد — وگرنه ربات وسط گروه جواب می‌داد.
    """
    msg=update.message
    if msg is None or msg.chat.type=="private": return
    if msg.chat_id==support_group() and getattr(msg,"forum_topic_closed",None):
        cu=await topic_customer(msg.message_thread_id)
        if cu and in_human_mode(cu): await release_human(cu,ctx.bot,"")
        raise ApplicationHandlerStop
    if msg.chat_id!=support_group() or not msg.is_topic_message or not msg.from_user \
            or msg.from_user.is_bot or not (msg.text or msg.effective_attachment):
        # پیام‌های سیستمی تاپیک (ساخت، بستن، سنجاق…) محتوایی برای مشتری ندارند
        raise ApplicationHandlerStop
    body=(msg.text or msg.caption or "").lstrip()
    if body.startswith(("!","@")): raise ApplicationHandlerStop   # یادداشت داخلی تیم
    target=await topic_customer(msg.message_thread_id)
    if target is None: raise ApplicationHandlerStop
    await deliver_reply(ctx,msg,target,msg.reply_to_message)
    raise ApplicationHandlerStop

STAFF_PAIRS_FILE = "staff_pairs.json"

async def staff_pair_add(q,a):
    """سؤال مشتری + جواب متنی همکار (۳۰۰ تای آخر)؛ بازبینی شبانه از آن جواب استاندارد عمومی پیشنهاد می‌دهد."""
    d=await _rj(STAFF_PAIRS_FILE,list)
    d.append({"q":str(q)[:300],"a":str(a)[:600],"ts":time.time()})
    await _wj(STAFF_PAIRS_FILE,d[-300:])

async def deliver_reply(ctx,msg,target,src):
    """پاسخ تیم (از چت خصوصی یا تاپیک) را برای مشتری می‌فرستد."""
    # میان‌بر: به‌جای تایپ دوباره‌ی متن، فقط #کلیدواژه — همان جواب آماده می‌رود.
    # با دو مدیر یعنی جواب‌ها یکدست هم می‌مانند.
    body=(msg.text or "").strip()
    if get_setting("faq_shortcut") and body.startswith("#") and len(body.split())==1:
        it=faq_by_key(body[1:])
        if not it:
            await msg.reply_text(
                f"❌ سؤال آماده‌ای با کلیدواژه‌ی «{body[1:]}» نیست. "
                f"فهرست: پنل ← محتوای ربات ← سؤال‌های آماده")
            raise ApplicationHandlerStop
        try:
            await send_faq(_ProxyChat(ctx.bot,target),it,footer=False)
        except Forbidden:
            await mark_left(target)
            await msg.reply_text("🚪 این مشتری ربات را بلاک یا حذف کرده — پیام به او نمی‌رسد.")
            raise ApplicationHandlerStop
        except Exception as e:
            logger.error(f"faq shortcut → {target}: {e}")
            await msg.reply_text(f"❌ ارسال نشد: {e}"); raise ApplicationHandlerStop
        it["hits"]=it.get("hits",0)+1; await save_faq()
        await link_thread(msg.chat_id,msg.message_id,target)
        await mark_answered(target,staff=getattr(msg.from_user,'id',None)); set_human(target,ctx.bot); await wait_card_done(ctx.bot,target)
        await _ok_mark(ctx.bot,msg,f"✅ «{faq_title(it)}» ارسال شد")
        # جواب # یعنی «این سؤال همان نیت است» — دستیار همین را یاد می‌گیرد
        lt=_replied_text(src,target)
        if lt and get_setting("assistant"):
            try:
                if await learn_example(lt[0],it["id"],"admin"):
                    await unmatched_remove(lt[0])
                    await msg.reply_text(f"🎓 یاد گرفتم: «{_fit(lt[0],60)}» یعنی «{faq_title(it)}»\n"
                                         "از این به بعد خودم جوابش رو می‌دم. (پس‌گرفتن: پنل دستیار ← 🎓 یادگیری)")
            except Exception as e: logger.debug(f"learn #: {e}")
        raise ApplicationHandlerStop
    try:
        # copy_message یعنی پیام بدون برچسب «فوروارد از» می‌رسد — انگار
        # خودِ فروشگاه نوشته. همه‌ی انواع پیام را هم پشتیبانی می‌کند.
        await ctx.bot.copy_message(chat_id=target,from_chat_id=msg.chat_id,
                                   message_id=msg.message_id)
    except Forbidden:
        await mark_left(target)
        await msg.reply_text("🚪 این مشتری ربات را بلاک یا حذف کرده — پیام به او نمی‌رسد.")
        raise ApplicationHandlerStop
    except Exception as e:
        logger.error(f"relay → {target}: {e}")
        await msg.reply_text(f"❌ ارسال نشد: {e}")
        raise ApplicationHandlerStop
    # پاسخ خودِ مدیر هم به همین مشتری گره می‌خورد تا رشته ادامه پیدا کند
    await link_thread(msg.chat_id,msg.message_id,target)
    await mark_answered(target,staff=getattr(msg.from_user,'id',None)); set_human(target,ctx.bot); await wait_card_done(ctx.bot,target)
    await _ok_mark(ctx.bot,msg)
    # جوابِ متنیِ مدیر به سؤالی که دستیار نفهمیده بود، کنار همان سؤال
    # می‌نشیند تا در پنل با یک تپ «نیت» شود
    lt=_replied_text(src,target)
    if lt and msg.text:
        u=unmatched_find(lt[0])
        if u and not u.get("reply"):
            u["reply"]=msg.text[:500]; await save_unmatched()
    if msg.text and not KNOWLEDGE_DIR:      # برای بازبینی شبانه: جواب همکار ← پیشنهاد جواب استاندارد (۱۲ آذر ۱۴۰۵)
        q=(lt or _last_q.get(target) or (None,))[0]
        if q: _bg(staff_pair_add(q,msg.text),"staff pair")
    # جواب همکار به سؤالی که ربات نتوانست: «🧠 یاد بگیر» تا از این به بعد خود ربات جواب بدهد
    lq=_last_q.get(target)
    if msg.text and lq and time.time()-lq[1]<6*3600 and get_setting("assistant") and _learnable(lq[0]):
        tok=secrets.token_hex(4)
        _learn_offers[tok]={"q":lq[0],"a":msg.text,"uid":target,"ts":time.time()}
        for k in sorted(_learn_offers,key=lambda k:_learn_offers[k]["ts"])[:-200]: _learn_offers.pop(k,None)
        _last_q.pop(target,None)
        try: await msg.reply_text(f"🧠 این جواب را یاد بگیرم؟\nسؤال: «{_fit(lq[0],80)}»\n"
                                  "از این به بعد خودم همین را جواب می‌دهم.",reply_markup=learn_offer_kb(tok))
        except Exception as e: logger.debug(f"learn offer: {e}")
    raise ApplicationHandlerStop


# ════════════════════════════════════════════════
#  دستیار هوشمند — گفت‌وگوی طبیعی بدون API
# ════════════════════════════════════════════════
# فهمِ پیام در brain.py است؛ اینجا فقط تصمیم می‌گیریم چه بفرستیم.
# دستیار فقط از داده‌ی خودِ ربات حرف می‌زند (متن بخش‌ها، نیت‌ها، ساعت کاری،
# لیست قیمت) و اگر نفهمد، حدس نمی‌زند: پیام را به همکار می‌سپارد.

# «کار»ی که هر نیت انجام می‌دهد، علاوه بر متنش
ACTIONS = {"":       "💬 فقط متن پاسخ",
           "hours":  "🕐 ساعت کاری امروز",
           "prices": "💰 لیست قیمت (عکس تاریخ‌دار)",
           "notify": "🔔 صفحه‌ی اطلاع‌رسانی",
           "human":  "🧑‍💼 سپردن به همکار",
           "compare":"⚖️ مقایسه‌ی مدل‌ها (جدول مشخصات)",
           "specs":  "📱 مشخصات فنی مدل",
           "advisor":"🎯 مشاور خرید (چند سؤال + کارت برای فروشنده)"}

def action_label(a):
    a=a or ""
    if a.startswith("section:"):
        return "📋 نمایش بخش «"+SECTION_NAMES.get(a[8:],a[8:])+"»"
    return ACTIONS.get(a,a)

# نیت‌های پیش‌فرض استوک‌لند — با اطلاعات واقعی فروشگاه. هرکدام که «کار»ش
# نمایش یک بخش است، متنش را از همان بخش پنل می‌خواند (اقساط، آدرس، شبکه‌ها،
# سایت، پشتیبانی)؛ پس اگر متن بخش را در پنل عوض کنید، جواب دستیار هم عوض
# می‌شود. هر نیت را می‌شود از پنل ویرایش، خاموش یا حذف کرد.
_SHOP_LINE = ("آیفون (هم آک، نو و پلمب با گارانتی شرکتی؛ هم کارکرده‌ی تمیز با ۷ روز "
              "مهلت تست)، لوازم جانبی، اپل‌آیدی و خدمات نرم‌افزاری.")
# محصولاتی که فعلاً نداریم — سؤال درباره‌شان جواب «فعلاً نداریم» می‌گیرد
# (نیت i_other). وقتی برگشتند، کافی است آن نیت از پنل خاموش شود.
INACTIVE_BRANDS = ("آیپد","مک‌بوک","اپل‌واچ","ایرپاد")
DEFAULT_INTENTS = [
  {"id":"i_price","button":"💰 لیست قیمت","action":"prices",
   "keys":["قیمت","لیست قیمت","چند تومن","چند تومنه","نرخ روز","قیمتا","چقدر","چنده"],
   "examples":["قیمت گوشیاتون چنده","لیست قیمتتون رو بفرستید","قیمت امروز چنده"],
   "answer":"قیمت روز {product} 👇\n---\nلیست قیمت امروز {product} 👇\n---\nاینم قیمت‌های امروز 👇",
   "suggest":["i_install","i_registry","i_human"]},
  {"id":"i_stock","button":"📦 موجودی","action":"",
   "keys":["موجودی","موجود","موجوده","دارید","دارین"],
   "examples":["الان موجود دارید","این مدل رو دارید"],
   "answer":"موجودی {product} لحظه‌ای عوض می‌شه 🙂 تو سایت و پیج به‌روزش می‌کنیم.\n---\n"
            "موجودی {product} رو تو سایت و پیج به‌روز نگه می‌داریم 🙂",
   "suggest":["i_site","i_social"],
   "offer":"بدم همکارم همین الان موجودی رو براتون چک کنه؟","offer_to":"i_human"},
  {"id":"i_products","button":"🍏 محصولات ما","action":"",
   "keys":["محصولات","چه محصولاتی","چی میفروشید","چیا دارید","چه مدل هایی"],
   "examples":["چه گوشی هایی دارید","چیا میفروشید","فقط ایفون دارید"],
   "answer":"محصولات فعلی استوک‌لند 🍏\n\n"
            "📱 آیفون — هم آک (نو و پلمب) با گارانتی شرکتی، هم کارکرده‌ی تمیز با ۷ روز مهلت تست\n"
            "🎧 لوازم جانبی\n🆔 اپل‌آیدی\n🛠 خدمات نرم‌افزاری (نصب برنامه، انتقال اطلاعات)",
   "suggest":["i_price","i_software"]},
  {"id":"i_android","button":"🤖 گوشی غیر اپل","action":"",
   "keys":["سامسونگ","شیائومی","اندروید","گلکسی","هواوی","پوکو","ناتینگ"],
   "answer":"ما تخصصی آیفون کار می‌کنیم 🍏 به‌همراه لوازم جانبی، اپل‌آیدی و خدمات نرم‌افزاری.",
   "suggest":["i_products","i_price"]},
  {"id":"i_other","button":"🍏 سایر محصولات اپل","action":"",
   "keys":["ایپد","ای پد","تبلت","مکبوک","مک بوک","لپتاپ","لپ تاپ","اپل واچ","ساعت هوشمند","ایرپاد","ایرپادز"],
   "examples":["ایپد دارید","قیمت مکبوک چنده","ایرپاد پرو دارید"],
   "answer":"تمرکز فروش ما آیفونه 🍏\n"
            "اپل‌واچ، ایرپاد و آیپد رو هر وقت موجود داشته باشیم اطلاع‌رسانی می‌کنیم.",
   "suggest":["i_products","i_price"],
   "offer":"بخواید هر وقت موجود شد خبرتون کنیم؟","offer_to":"i_notify"},
  {"id":"i_accessory","button":"🎧 لوازم جانبی","action":"",
   "keys":["لوازم جانبی","قاب","گلس","شارژر","کابل","هندزفری","محافظ صفحه","کلگی"],
   "answer":"لوازم جانبی اپل هم داریم 👌 شارژر، کابل، قاب، گلس و…\n"
            "برای مدل و موجودی، همکارم دقیق راهنمایی‌تون می‌کنه.",
   "suggest":["i_human"],
   "offer":"بدم به همکارم که موجودی رو بگه؟","offer_to":"i_human"},
  {"id":"i_condition","button":"✨ آک یا کارکرده","action":"",
   "keys":["اک","پلمب","استوک","کارکرده","دست دوم","کار کرده","نو"],
   "examples":["گوشیاتون نو هستن","استوک تمیز دارید","فرق اک با استوک چیه"],
   "answer":"هر دو رو داریم 🙂\n\n📦 آک: نو و پلمب، با گارانتی شرکتی خودش\n"
            "🔍 کارکرده (استوک): تمیز و بررسی‌شده، با ۷ روز مهلت تست",
   "suggest":["i_price","i_warranty"]},
  {"id":"i_registry","button":"📶 رجیستری","action":"",
   "keys":["رجیستر","رجیستری","رجیستر شده","ریجستر","رجستر"],
   "examples":["ایفوناتون رجیستر شدن","رجیستر نشده دارید"],
   "answer":"هر دو نوع رو داریم: رجیستر شده و رجیستر نشده 📶\n"
            "قیمت هر کدوم تو لیست قیمت جدا مشخص شده.",
   "suggest":["i_human"],
   "offer":"لیست قیمت امروز رو بفرستم؟","offer_to":"i_price"},
  {"id":"i_install","button":"💳 خرید اقساطی","action":"section:3",
   "keys":["قسط","اقساط","چک","طلا","شرایط خرید","پیش پرداخت","بدون ضامن","وام","از دم قسط","چک صیادی","سود"],
   "examples":["با چک میشه خرید","شرایط قسطی چطوره","طلا میگیرید","اگه بخوام قسطی بخرم چقدر پیش باید بدم",
               "از دم قسط میشه","چقدر باید پیش پرداخت بدیم","سودش چقدره","مبلغ هر قسط چقدر میشه",
               "حتما باید چک بیارم","وام شرایطش چیه"],
   "answer":"","suggest":["i_payment","i_human"],
   "offer":"لیست قیمت امروز رو هم ببینید؟","offer_to":"i_price"},
  {"id":"i_payment","button":"💳 روش پرداخت","action":"",
   "keys":["پرداخت","کارتخوان","کارت خوان","کارت به کارت","نقدی","نقد","درگاه","پوز","روش پرداخت",
           "شماره کارت","شماره حساب"],
   "examples":["چطوری پول رو بدم","با کارت میشه حساب کرد"],
   "answer":"پرداخت به چند روش ممکنه 💳\n\n• درگاه آنلاین سایت (سپ سامان و زرین‌پال)\n"
            "• کارتخوان و پرداخت حضوری در فروشگاه\n• کارت به کارت یا شبا، بعد از هماهنگی\n"
            "• دیجی‌پی\n• اقساطی با چک یا طلا",
   "suggest":["i_install","i_site"]},
  # صاحب پیج ۲ دی ۱۴۰۵: خرید اعتباری با دیجی‌پی است، نه اسنپ‌پی. شناسه عوض نشده تا نیت روی سرور همان بماند
  {"id":"i_snapppay","button":"🟢 خرید با دیجی‌پی","action":"",
   "keys":["دیجی پی","دیجیپی","digipay","digi pay","اسنپ پی","اسنپپی","snapp pay","snapppay","snap pay","snappay","اسنپ‌پی"],
   "examples":["با دیجی پی میشه پرداخت کرد","دیجی پی قبول میکنید","با اسنپ پی میشه پرداخت کرد","اسنپ پی قبول میکنید"],
   "answer":"خرید اعتباری فعلاً با دیجی‌پی انجام می‌شه 🙂\nبرای جزئیات و مدارک، با واحد اقساط فروشگاه تماس بگیرید.",
   "suggest":["i_phone","i_install"]},
  {"id":"i_warranty","button":"🛡 گارانتی","action":"",
   "keys":["گارانتی","گارانتی شرکتی","ضمانت سلامت"],
   "examples":["گوشیاتون گارانتی دارن","کارکرده ها ضمانت دارن"],
   "answer":"آک‌ها گارانتی شرکتی دارن، کارکرده‌ها ۷ روز مهلت تست. ایراد فنی داشت، بهمون بگید پیگیری می‌کنیم. "
            "اصالتش هم تضمینیه ✅",
   "suggest":["i_return","i_human"]},
  {"id":"i_return","button":"↩️ مهلت تست و مرجوعی","action":"",
   "keys":["مرجوع","مرجوعی","پس بدم","پس دادن","برگردونم","عودت","مهلت تست","تست"],
   "examples":["اگه خراب بود میتونم پس بدم","چند روز وقت دارم تست کنم"],
   "answer":"گوشی‌های کارکرده ۷ روز مهلت تست دارن 🙂 اگه تو این مدت ایراد فنی دیدید، با همکارم هماهنگ "
            "کنید تا بررسی بشه.",
   "suggest":["i_warranty","i_human"]},
  {"id":"i_shipping","button":"🚚 ارسال","action":"",
   "keys":["ارسال","شهرستان","شهر دیگه","ارسال رایگان","ارسال دارید","میفرستید","میفرستین",
           "پس کرایه","پسکرایه","پرداخت در محل","تیپاکس","پست میکنید"],
   "examples":["به شهرستان هم میفرستید","برای تهران میفرستید","میتونید بفرستید برام",
               "پس کرایه میشه","چند روزه میرسه دستم"],
   "answer":"به سراسر ایران با پست و تیپاکس ارسال داریم 🚚 داخل قم هم پیک ویژه داریم.\n"
            "هزینه‌ی ارسال به مقصد و روش ارسال بستگی داره؛ همکارم دقیق راهنمایی‌تون می‌کنه.",
   "suggest":["i_payment"],
   "offer":"بدم به همکارم که هماهنگ کنه؟","offer_to":"i_human"},
  {"id":"i_tradein","button":"🔄 معاوضه و فروش گوشی","action":"",
   "keys":["تعویض","معاوضه","میخرید","بفروشم","خرید کارکرده","عوض کنم","برمیدارید","بر میدارید","برمیداری",
           "روش بذارم","روش بزارم","قیمت گذاری","امانی","ارتقا بدم","خرید هم دارید"],
   "examples":["گوشی خودمو بیارم شما میخرید","گوشی قدیمیمو میخرید",
               "گوشیمو با ایفون جدید عوض میکنید","۱۳ نرمال دارم میتونم ۵۰ تومن روش بذارم",
               "گوشی من رو چند برمیدارید","گوشیمو امانی میفروشید","خرید هم دارید",
               "میخوام ارتقا بدم","گوشیمو قیمت گذاری میکنید"],
   "answer":"بله، برمی‌داریم 👌 مدل، حافظه، درصد باتری و وضعیت ظاهرش رو بگید. "
            "قیمت نهایی بعد از کارشناسی مشخص می‌شه.",
   "suggest":["i_address","i_human"]},
  {"id":"i_software","button":"🛠 خدمات نرم‌افزاری","action":"section:4",
   "keys":["ایکلود","icloud","نصب برنامه","انتقال اطلاعات","نرم افزار","نصب"],
   "examples":["برنامه نصب میکنید","اطلاعات گوشی قبلیمو منتقل میکنید"],
   "answer":"خدمات نرم‌افزاری هم داریم 🛠\n\n• نصب برنامه\n• انتقال اطلاعات از گوشی قبلی\n\n"
            "🆔 اپل‌آیدی رو هم از ربات اصلی استوک‌لند می‌تونید بخرید (بنویسید «اپل آیدی»).\n\nبرای هماهنگی 👇",
   "suggest":["i_human"]},
  {"id":"i_appleid","button":"🆔 خرید اپل‌آیدی","action":"appleid",
   "keys":["اپل ایدی","اپلایدی","اپل اید","apple id","appleid","خرید اپل ایدی","ساخت اپل ایدی"],
   "examples":["اپل ایدی دارید","اپل ایدی میخوام","اپل ایدی میسازید","چطوری اپل ایدی بخرم"],
   "answer":"برای خرید اپل‌آیدی، ربات اصلی استوک‌لند در خدمتتونه 🆔\n"
            "از لینک زیر وارد بشید؛ همون‌جا می‌تونید اپل‌آیدی بخرید 👇",
   "suggest":["i_software"]},
  {"id":"i_address","button":"📍 آدرس و مسیر","action":"section:5",
   "keys":["ادرس","لوکیشن","کجا","مسیر","نقشه","حضوری","مغازه","فروشگاه کجاست",
           "چطوری بیام","چجوری بیام","کجا بیام"],
   "answer":"","suggest":["i_hours"]},
  {"id":"i_hours","button":"🕐 ساعت کاری","action":"hours",
   "examples":["کی تشریف دارید بیام","بعد ظهر چه ساعتی باز میکنید","کی میتونم بیام مغازه"],
   "keys":["ساعت کاری","ساعت کار","ساعت چند","تا ساعت","از ساعت چند","تا کی","کی تشریف دارید",
           "چه ساعتی","باز","بسته","تعطیل","جمعه","جمعه ها","پنجشنبه","روز تعطیل","تعطیلی"],
   "answer":"","suggest":["i_address"],
   "offer":"آدرس و مسیر مغازه رو هم براتون بفرستم؟","offer_to":"i_address"},
  {"id":"i_site","button":"🌐 سایت","action":"section:2",
   "keys":["سایت","ادرس سایت","خرید انلاین","سفارش انلاین"],"answer":""},
  {"id":"i_social","button":"📸 اینستاگرام و کانال","action":"section:1",
   "keys":["اینستاگرام","کانال","شبکه اجتماعی","شبکه های اجتماعی","بله","روبیکا"],"answer":""},
  {"id":"i_about","button":"🏬 درباره‌ی استوک‌لند","action":"",
   "keys":["درباره استوک لند"],
   "examples":["استوک لند چیه","شما کی هستید","چیکار میکنید","کارتون چیه"],
   "answer":"استوک‌لند فروشگاه تخصصی محصولات اپل در قمه 🍏\n"+_SHOP_LINE+
            "\nفروش نقدی و اقساطی (چک و طلا) و ارسال به سراسر ایران.",
   "suggest":["i_address","i_social"]},
  {"id":"i_trust","button":"🤝 اعتماد و خرید از راه دور","action":"",
   "keys":["معتبر","معتبرید","معتبرین","معتبر هستید","اعتماد کنم","قابل اعتماد"],
   "examples":["من شهرستانم چطور اعتماد کنم","از کجا مطمئن باشم"],
   "answer":"حق دارید بپرسید 🙏 فروشگاهمون تو قمه و می‌تونید حضوری هم بیاید. "
            "به سراسر ایران با پست و تیپاکس می‌فرستیم و کارکرده‌ها ۷ روز مهلت تست دارن.",
   "suggest":["i_address","i_shipping"]},
  {"id":"i_owner","button":"👤 مدیر و مؤسس","action":"",
   "keys":["مدیر","مدیرتون","موسس","مؤسس","بنیانگذار","صاحب مغازه","صاحب فروشگاه","مالک فروشگاه",
           "مالک مغازه","ایازی","فیروز ایازی"],
   "examples":["مدیرتون کیه","موسس استوک لند کیه","صاحب مغازه کیه","مدیر مجموعه کیه"],
   "answer":"مدیر و مؤسس مجموعه‌ی استوک‌لند، فیروز ایازی هستن 🙏",
   "suggest":["i_about","i_human"],
   "offer":"اگه با خودشون کار دارید، پیامتون رو برسونم؟","offer_to":"i_human"},
  {"id":"i_compare","button":"⚖️ مقایسه‌ی مدل‌ها","action":"compare",
   "keys":["فرق","تفاوت","مقایسه","کدوم بهتره","بهتره یا","فرقش","فرقشون","مقایسه کنید"],
   "examples":["۱۳ با ۱۴ چه فرقی داره","کدوم بهتره ۱۳ پرو یا ۱۴"],
   "answer":"","suggest":["i_price","i_advisor"],
   "offer":"قیمت امروزشون رو هم ببینید؟","offer_to":"i_price"},
  {"id":"i_specs","button":"📱 مشخصات فنی","action":"specs",
   "keys":["مشخصات","مشخصات فنی","سخت افزار","پردازنده","چیپ","تراشه","چیپست","سایز صفحه",
           "اندازه صفحه","چند اینچ","دوربین","دوربینش","چند مگاپیکسل","هرتز"],
   "examples":["دوربین ۱۵ پرو چطوره","۱۶ پرو مکس چند اینچه"],
   "answer":"","suggest":["i_compare","i_advisor"],
   "offer":"قیمت امروزش رو هم ببینید؟","offer_to":"i_price"},
  {"id":"i_advisor","button":"🎯 کمکم کن انتخاب کنم","action":"advisor",
   "keys":["مشاوره","مشاوره خرید","چی بخرم","کدوم بخرم","کدومو بخرم","نمیدونم چی بخرم",
           "پیشنهاد","پیشنهادتون","راهنمایی خرید","انتخاب کنم","بودجه","بودجم"],
   "examples":["با این بودجه چی پیشنهاد میدید","یه گوشی خوب میخوام","کمکم کنید انتخاب کنم",
               "کدومش ارزش خرید داره","برای بازی کدوم خوبه","باتری کدوم مدل بیشتر میکشه",
               "برای عکاسی چی بخرم","من گوشی میخواستم","ارزش خرید داره"],
   "answer":""},
  {"id":"i_help","button":"🧭 چه کمکی می‌تونم بکنم","action":"",
   "keys":["منو","راهنما","راهنمایی","چه کمکی","چیکار میتونی","چیکار میکنی","گزینه","گزینه ها",
           "چی بپرسم","چه سوالی","چه سوالایی"],
   "examples":["چه کارایی میتونی انجام بدی","چه سوالایی میشه ازت پرسید","چطوری باهات کار کنم"],
   "answer":"هر سؤالی درباره‌ی خرید دارید همین‌جا بنویسید 🙂 مثلاً:\n\n"
            "💰 «قیمت آیفون ۱۳ پرو چنده؟»\n💳 «قسطی با چک میشه؟»\n"
            "⚖️ «۱۳ با ۱۴ چه فرقی داره؟»\n🎯 «نمی‌دونم چی بخرم، کمکم کن»\n"
            "🔄 «گوشیمو معاوضه می‌کنید؟»\n🛡 «گارانتی دارن؟»\n📍 «آدرستون کجاست؟ تا کی بازید؟»\n\n"
            "هر جا لازم باشه، همکارم هم همین‌جا جوابتون رو می‌ده 🙋‍♂️"},
  {"id":"i_notify","button":"🔔 خبرم کن","action":"notify",
   "keys":["خبرم کنید","خبرم کن","اطلاع بدید","جشنواره","هر وقت اومد","وقتی اومد",
           "اومد خبرم","رسید خبرم","موجود شد خبر"],
   "answer":"حتماً 🙂 هر موضوعی که می‌خواید خبرش رو بگیرید انتخاب کنید 👇"},
  {"id":"i_order","button":"🛒 روند خرید","action":"",
   "keys":["روند خرید","نحوه خرید","چطوری خرید کنم","چجوری خرید کنم","چطور خرید کنم","مراحل خرید",
           "ثبت سفارش","سفارش بدم","خرید کنم"],
   "examples":["چطوری میتونم ازتون خرید کنم","میخوام سفارش بدم","میخوام بخرم چیکار کنم"],
   "answer":"خرید از استوک‌لند سادس 🙂\n\n"
            "🛍 حضوری در فروشگاه\n🌐 آنلاین از سایت، با ارسال به سراسر ایران\n"
            "💳 پرداخت با کارتخوان، کارت به کارت، درگاه سایت یا اقساطی با چک و طلا\n\n"
            "مدلی که می‌خواید رو بگید تا موجودی و قیمت امروزش رو بفرستم 👌",
   "suggest":["i_price","i_install","i_address"]},
  {"id":"i_discount","button":"🏷 تخفیف و قیمت نهایی","action":"human",
   "keys":["تخفیف","تخفیف میدید","اخرش چند","اخرش چنده","قیمت اخر","کمتر نمیشه","کمترش","اخرین قیمت",
           "تخفیف دارید"],
   "examples":["آخرش چند میدی","کمتر نمیشه حساب کنید","تخفیف هم میدید"],
   "answer":"قیمت‌هامون منصفانه‌ست عزیز 🙏 گوشی‌ها قبل فروش بررسی می‌شن و کارکرده‌ها ۷ روز مهلت تست دارن. "
            "به همکارم گفتم شرایط خرید نقدی رو بهتون بگه."},
  {"id":"i_genuine","button":"✅ اصالت و سلامت گوشی","action":"",
   "keys":["اصل","اصله","اورجینال","تعمیری","تعمیر شده","قطعه تعویض","قطعه عوض","باز شده","دست خورده",
           "فیک","درصد باتری","سلامت باتری"],
   "examples":["گوشیاتون اصل هستن","تعمیر شده نیست","قطعه ای عوض نشده","باتریش چند درصده"],
   "answer":"📦 گوشی‌های آک نو و پلمب هستن، با گارانتی شرکتی خودشون.\n"
            "🔍 کارکرده‌ها قبل از فروش بررسی می‌شن و ۷ روز مهلت تست دارید.\n"
            "🔋 درصد سلامت باتری هر گوشی کارکرده کنار قیمتش تو لیست هست.\n\n"
            "درباره‌ی سلامت یه گوشی خاص، مدلش رو بگید تا همکارم دقیق بگه 🙏",
   "suggest":["i_warranty","i_return"]},
  {"id":"i_phone","button":"📞 شماره تماس","action":"section:4",
   "keys":["شماره","شماره تماس","تلفن","زنگ","تماس","پشتیبانی","شمارتون","تلفن مغازه","شماره مغازه"],
   "answer":"","suggest":["i_human"]},
  {"id":"i_photo","button":"📸 عکس و فیلم گوشی","action":"human",
   "keys":["عکس","عکس بده","عکس بفرست","عکس بفرستید","عکس واقعی","فیلم","فیلم بفرستید","عکس گوشی"],
   "examples":["میشه عکس گوشی رو بفرستید","یه عکس ازش بدید ببینم"],
   "answer":"حتماً 📸 به همکارم گفتم عکس و فیلم واقعی همون گوشی رو همین‌جا براتون بفرسته.",
   "suggest":[]},
  {"id":"i_invite","button":"🎁 دعوت از دوستان","action":"invite",
   "keys":["لینک دعوت","باشگاه مشتری","کد معرف","معرفی دوست","دعوت دوست","لینک معرفی"],
   "examples":["چطوری دوستمو معرفی کنم","لینک دعوت میخوام","باشگاه مشتریان دارید","کد معرف من چیه"],
   "answer":"","suggest":[]},
  {"id":"i_human","button":"🧑‍💼 صحبت با همکار","action":"human",
   "keys":["همکار","صحبت کنم","کسی هست","حرف بزنم","ادم واقعی"],
   "examples":["میخوام با یکی حرف بزنم","یکی جواب بده","با خود فروشنده کار دارم"],
   "answer":"حتماً 🙏 پیامتون رو به همکارم دادم و خودش همین‌جا جوابتون رو می‌ده.\n---\n"
            "چشم 🙏 به همکارم خبر دادم؛ به‌زودی همین‌جا جوابتون رو می‌ده."},
]
QUICK_INTENTS = ["i_price","i_install","i_advisor","i_human"]   # زیر سلام و احوال‌پرسی

# ── به‌روزرسانی نیت‌های پیش‌فرض بدون دست زدن به کارِ ادمین
# هر نیت پیش‌فرض یک «عکس» از نسخه‌ای که کاشته شده نگه می‌دارد (_seed). در
# نسخه‌ی تازه، هر فیلدی که ادمین دست نزده (هنوز برابر همان عکس است) به‌روز
# می‌شود؛ هر فیلدی که خودش نوشته دست‌نخورده می‌ماند. در کلیدواژه‌ها و
# جمله‌های نمونه، فقط موردهای تازه اضافه می‌شوند — چیزی که ادمین پاک کرده
# برنمی‌گردد. نیتی که ادمین حذف کرده هم دوباره ساخته نمی‌شود.
SEED_VERSION = 22
LOST_MIN = 10      # این‌قدر نیت پیش‌فرض یک‌جا غایب باشد، حذف دستی نیست؛ گم شده‌اند

# ── گسترش معنایی نیت‌ها (۲۷ آبان ۱۴۰۵): همان موضوع با کلمه‌های دیگر («چند میگیرین» = قیمت، «کم کم بدم» = اقساط).
# فقط کلیدواژه و جمله‌ی نمونه؛ متن جواب‌ها دست نمی‌خورد. با SEED_VERSION تازه به faq.json سرور هم می‌رسد.
INTENT_EXTRA = {
    "i_price": {"keys": ["چند میفروشید", "چند میگیرید", "چند میگیرین", "چند حساب میکنید", "چند میدید", "هزینه", "هزینش", "چند درمیاد"],
                "examples": ["این گوشی رو چند حساب میکنید", "هزینه خریدش چقدر میشه", "چند در میاد برام"]},
    "i_discount": {"keys": ["ارزونتر", "ارزون تر", "کمتر حساب", "تخفیف بده", "راه بیا"],
                   "examples": ["یکم ارزونتر حساب کن", "یه کم راه بیا باهام", "کمترش نمیکنی"]},
    "i_stock": {"examples": ["الان چیزی تو مغازه هست", "الان چی تو مغازه دارید", "جنس جدید اومده"]},
    "i_address": {"keys": ["بیام پیشتون", "بیام مغازه", "کجای شهر", "مسیریابی"],
                  "examples": ["چطوری بیام پیشتون", "مغازتون کجای شهره", "میخوام حضوری بیام"]},
    "i_hours": {"keys": ["تا شب", "امروز بازید", "امروز باز", "امروز بازه", "امروز هستید", "تا کی هستید", "تعطیلی", "جمعه ها"],
                "examples": ["امروز میشه بیام مغازه", "تا شب هستین", "ساعت چند میرید"]},
    "i_install": {"keys": ["ماهیانه", "ماهانه", "کم کم", "نصفشو", "بقیشو", "قسط بندی", "اقساطی"],
                  "examples": ["میتونم ماهیانه پرداخت کنم", "پولشو کم کم بدم میشه", "نصفشو الان بدم بقیشو بعدا"]},
    "i_payment": {"keys": ["کارت بکشم", "کارت کشیدن", "پوز دارید", "کارتخوان دارید"],
                  "examples": ["کارت بکشم میشه", "با کارت بانکی پرداخت کنم"]},
    "i_shipping": {"keys": ["میفرستین", "میاد شهر", "پست میکنید", "ارسال به"],
                   "examples": ["تا اصفهان میفرستید", "برای شهر خودم میفرستید", "به شهرستان پست میکنید"]},
    "i_tradein": {"keys": ["گوشی خودمو بدم", "گوشیمو بدم", "بدم یه نو", "میفروشم", "بفروشمش"],
                  "examples": ["گوشی خودمو بدم یه نو بگیرم", "گوشیمو میخوام بفروشم", "گوشی قدیمیمو میخرید"]},
    "i_return": {"keys": ["اگه خراب شد", "اگه مشکل داشت", "مشکل پیدا", "بعد خرید مشکل", "پس میگیرید", "پس میگیرین", "برگشت بزنم"],
                 "examples": ["اگه مشکل داشت پس میگیرین", "اگه خراب شد چیکار کنم", "خراب در اومد چی میشه"]},
    "i_genuine": {"keys": ["دستکاری", "باز نشده", "قطعه خورده", "تعویض قطعه", "سالمه"],
                  "examples": ["دستکاری نشده باشه", "از کجا بفهمم اصله", "تا حالا باز نشده"]},
    "i_registry": {"keys": ["خط باز میشه", "خطش باز", "سیم کارت", "سیمکارت", "انتن میده", "انتن", "ثبت شده", "رو خط"],
                   "examples": ["خطش باز میشه", "رو سیم کارت ایران کار میکنه", "انتن میده یا نه"]},
    "i_site": {"keys": ["اینترنتی", "انلاین", "از سایت", "سفارش اینترنتی"],
               "examples": ["اینترنتی هم میفروشید", "میشه انلاین سفارش بدم"]},
    "i_accessory": {"keys": ["هدفون", "هدست", "ایرفون", "محافظ صفحه", "قاب گوشی", "کاور", "پاوربانک"],
                    "examples": ["قاب گوشی میخوام", "محافظ صفحه دارین", "هدفون دارید"]},
    "i_advisor": {"keys": ["به دردم میخوره", "پیشنهاد میدی", "پیشنهادت چیه", "بودجم", "بودجه دارم"],
                  "examples": ["نمیدونم کدوم مدل به دردم میخوره", "بودجم کمه چی پیشنهاد میدی",
                               "یه گوشی میخوام که عکسهاش خوب باشه"]},
    "i_notify": {"keys": ["موجود شد", "اومد بهم", "رسید خبر"], "examples": ["موجود شد بهم پیام بدید"]},
    "i_human": {"keys": ["با یه نفر", "یه ادم", "خود فروشنده"], "examples": ["میخوام با یه نفر حرف بزنم"]},
}
# ۶ آذر ۱۴۰۵: دیکشنری تخصصی آیفون و موضوع‌های «اطلاعات کسب‌وکار» (جدا، تا با موردهای بالا جمع شود نه جایشان را بگیرد)
INTENT_EXTRA_2 = {
    "i_products": {"keys": ["فروش هم دارید", "فروش هم دارین", "فروش دارید"], "examples": ["شما فروش هم دارید"]},
    "i_condition": {"keys": ["اوپن باکس", "اپن باکس", "open box", "openbox", "کارتن باز", "جعبه باز"],
                    "examples": ["گوشی جعبه باز هم دارین", "اپن باکس چی دارید"]},
    "i_genuine": {"keys": ["ریفربیش", "رفربیش", "ریفر", "refurbished", "refurbish", "ترو تون", "تروتون", "true tone",
                           "truetone", "فیس ایدی", "faceid", "face id", "ال سی دی", "lcd", "صفحه عوض", "ال سی دیش",
                           "صفحش عوض", "باتری عوض", "قطعه داره", "چند ماه کار کرده", "چقدر کار کرده", "چند وقت کار کرده"],
                  "examples": ["فیس ایدی گوشی کار میکنه", "تروتونش فعاله", "گوشی ریفربیش شده نیست",
                               "صفحه گوشی اصلیه"]},
    "i_payment": {"keys": ["زرین پال", "زرینپال", "zarinpal", "سامان", "شبا", "پایا", "واریز", "درگاه پرداخت",
                           "پرداخت انلاین", "پرداخت اینترنتی", "شماره شبا"],
                  "examples": ["میتونم شبا کنم", "درگاه اینترنتی دارید", "پول رو واریز کنم"]},
    "i_shipping": {"keys": ["هزینه ارسال", "هزینه پست", "کرایه ارسال", "پیک دارید", "پیک میفرستید", "تیپاکس دارید",
                            "با پست", "پست پیشتاز", "داخل قم", "تو قم", "طول میکشه برسه", "کی میرسه", "برسه دستم"],
                   "examples": ["هزینه ارسال به شهرستان", "برای قم پیک میفرستید", "با تیپاکس بفرستید"]},
    "i_tradein": {"keys": ["کارشناسی", "کارشناسی گوشی", "ارزش گوشیم", "قیمت گوشی من", "کسر کنید"],
                  "examples": ["گوشیمو کارشناسی میکنید", "گوشی من چقدر ارزش داره"]},
    "i_address": {"keys": ["اهل کجا", "اهل کجایی", "اهل کدوم شهر", "کدوم شهر", "کدوم شهرید", "کجای قم", "تو قم کجا", "کدوم پاساژ", "بازار سلام", "عمار یاسر"],
                  "examples": ["مغازتون تو کدوم پاساژه", "کجای قم هستین"]},
    "i_hours": {"keys": ["تا چند باز", "تا ساعت چند", "ظهر باز", "ظهر تعطیل", "جمعه باز"],
                "examples": ["امروز تا ساعت چند هستید", "ظهرا بازید"]},
    "i_install": {"keys": ["ضامن", "ضمانت چک", "قسطی بخوام", "قسطی بخرم", "صدی چند", "صدی چنده", "شرایطتون",
                           "شرایط چی"],
                  "examples": ["برای خرید قسطی چه کاری باید بکنم", "مدارک قسطی چیه", "اگه قسطی بخوام بخرم چیکار کنم"]},
    "i_advisor": {"keys": ["بنظرتون بگیرم", "به نظرتون بگیرم", "بنظرت بگیرم", "بگیرم یا نه"]},
    "i_owner": {"keys": ["رییس کیه", "رئیس کیه", "رییستون", "صاحب مغازه"]},
    "i_notify": {"keys": ["بهم خبر بدید", "خبر بدید", "موجود شد خبر", "خبرش بدی", "خبرش بدید", "خبرش کنید"], "examples": ["هر وقت موجود شد بهم خبر بدید"]},
    "i_about": {"keys": ["شما کیه", "شماها کی هستین", "شما کجایی هستین"], "examples": ["شما چه فروشگاهی هستید"]},
    "i_order": {"keys": ["خریدارم", "چطوری میشه خرید", "چجوری میشه خرید", "چطور میشه خرید", "مراحل خرید", "چطوری سفارش"],
                "examples": ["چجوری میتونم ازتون خرید کنم", "مراحل خریدش چیه", "چطوری میتونم سفارش بدم"]},
}
for _it in DEFAULT_INTENTS:
    for _extra in (INTENT_EXTRA, INTENT_EXTRA_2):
        for _f, _v in _extra.get(_it["id"], {}).items():
            _it[_f] = list(_it.get(_f) or []) + [x for x in _v if x not in (_it.get(_f) or [])]
_SEED_SCALARS = ("button","answer","action","suggest","offer","offer_to","enabled")
_SEED_LISTS = ("keys","examples")

def _seed_h(v):
    return hashlib.sha1(json.dumps(v,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:10]

def _seed_snapshot(d):
    return {"h":{f:_seed_h(d.get(f,True if f=="enabled" else None)) for f in _SEED_SCALARS},
            **{f:list(d.get(f,[])) for f in _SEED_LISTS}}

# نسخه‌ی ۱ (پیش از ذخیره‌ی _seed) — فقط برای ارتقای نصب‌های قبلی
_SEED_V1 = {
  'i_price':{"h": {"button": "a4ffba70ce", "answer": "9b0bc4d62a", "action": "58fc4e0e6b", "suggest": "dd93a11665", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["قیمت", "لیست قیمت", "چند تومن", "چند تومنه", "نرخ روز", "قیمتا", "چقدر", "چنده"], "examples": []},
  'i_stock':{"h": {"button": "7724634990", "answer": "e1ffc610b8", "action": "7db8b8b5df", "suggest": "fb737964ce", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["موجودی", "موجود", "موجوده", "دارید", "دارین"], "examples": []},
  'i_install':{"h": {"button": "fb5121618e", "answer": "dd29ecf524", "action": "684482763c", "suggest": "fb737964ce", "offer": "4dee737341", "offer_to": "39f17ffeea", "enabled": "5ffe533b83"}, "keys": ["قسط", "اقساط", "چک", "طلا", "شرایط خرید", "پیش پرداخت", "بدون ضامن"], "examples": []},
  'i_address':{"h": {"button": "a188c160b7", "answer": "dd29ecf524", "action": "42379e30bd", "suggest": "7f48788959", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["ادرس", "لوکیشن", "کجا", "مسیر", "نقشه", "حضوری", "مغازه", "فروشگاه کجاست", "چطوری بیام", "چجوری بیام", "کجا بیام"], "examples": []},
  'i_hours':{"h": {"button": "d69e4a06a6", "answer": "dd29ecf524", "action": "f333e3fb14", "suggest": "ebcdd6edef", "offer": "00da6ffb58", "offer_to": "530cd3b605", "enabled": "5ffe533b83"}, "keys": ["ساعت کاری", "ساعت کار", "ساعت چند", "تا ساعت", "از ساعت چند", "تا کی", "چه ساعتی", "باز", "بسته", "تعطیل"], "examples": []},
  'i_site':{"h": {"button": "97f49cec50", "answer": "dd29ecf524", "action": "3b46d3f7f3", "suggest": "2be88ca424", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["سایت", "ادرس سایت", "خرید انلاین", "سفارش انلاین"], "examples": []},
  'i_social':{"h": {"button": "cb80b69145", "answer": "dd29ecf524", "action": "7db8b8b5df", "suggest": "2be88ca424", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["اینستاگرام", "کانال", "شبکه اجتماعی", "شبکه های اجتماعی"], "examples": []},
  'i_notify':{"h": {"button": "6fa3f3e463", "answer": "62ed694b3f", "action": "3faa602f31", "suggest": "2be88ca424", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["خبرم کنید", "خبرم کن", "اطلاع بدید", "تخفیف", "جشنواره"], "examples": []},
  'i_human':{"h": {"button": "c067ea5750", "answer": "660fef9b6a", "action": "353f64ee59", "suggest": "2be88ca424", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "5ffe533b83"}, "keys": ["همکار", "تماس", "شماره", "زنگ", "صحبت کنم", "کسی هست", "پشتیبانی"], "examples": []},
  'i_warranty':{"h": {"button": "621c00e6ce", "answer": "21ac6d5ce7", "action": "2be88ca424", "suggest": "11115ef936", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "7cb6efb98b"}, "keys": ["گارانتی", "ضمانت اصالت", "اصالت"], "examples": []},
  'i_shipping':{"h": {"button": "3bdba9ee14", "answer": "26a2eb31cf", "action": "2be88ca424", "suggest": "11115ef936", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "7cb6efb98b"}, "keys": ["ارسال", "شهرستان", "شهر دیگه", "ارسال رایگان"], "examples": []},
  'i_tradein':{"h": {"button": "e20e514ef8", "answer": "44011de9b0", "action": "2be88ca424", "suggest": "11115ef936", "offer": "2be88ca424", "offer_to": "2be88ca424", "enabled": "7cb6efb98b"}, "keys": ["تعویض", "معاوضه", "کارکرده", "میخرید", "بفروشم", "دست دوم"], "examples": ["گوشی خودمو بیارم شما میخرید", "گوشی قدیمیمو میخرید"]},
}

def _upgrade_intent(it,d):
    """فیلدهای دست‌نخورده‌ی یک نیت پیش‌فرض را به نسخه‌ی تازه می‌برد."""
    base=it.get("_seed") or _SEED_V1.get(it["id"])
    if not base: return False
    changed=False
    for f in _SEED_SCALARS:
        cur=it.get(f,True if f=="enabled" else None)
        new=d.get(f,True if f=="enabled" else None)
        if _seed_h(cur)==base["h"].get(f) and cur!=new:
            if new is None: it.pop(f,None)
            else: it[f]=list(new) if isinstance(new,list) else new
            changed=True
    for f in _SEED_LISTS:
        cur=list(it.get(f,[])); old=set(base.get(f,[]))
        if cur==base.get(f,[]): merged=list(d.get(f,[]))
        else: merged=cur+[x for x in d.get(f,[]) if x not in old and x not in cur]
        if merged!=cur:
            if merged: it[f]=merged
            else: it.pop(f,None)
            changed=True
    snap=_seed_snapshot(d)
    if it.get("_seed")!=snap: it["_seed"]=snap; changed=True
    return changed

async def seed_intents():
    """نیت‌های پیش‌فرض را می‌کارد یا به نسخه‌ی تازه می‌برد.

    هرچه ادمین خودش نوشته محترم است: اگر سؤال آماده‌ای با همان کلیدواژه‌ها
    دارد و متنش واقعی است، پیش‌فرضِ هم‌کلید اضافه نمی‌شود. فقط نمونه‌های
    خالیِ نسخه‌های قبلی («… را اینجا بنویسید») جایشان را به نسخه‌ی کامل
    می‌دهند."""
    if settings.get("assistant_seed_v",0)>=SEED_VERSION: return
    # نصبی که نسخه‌ی ۱ را کاشته بود: همه‌ی آن شناسه‌ها «دیده شده‌اند» —
    # اگر الان نیستند یعنی ادمین حذفشان کرده
    seen=set(settings.get("assistant_ids") or
             (_SEED_V1.keys() if settings.get("assistant_seeded") else ()))
    ours={d["id"] for d in DEFAULT_INTENTS}
    changed=False
    # برگرداندن یک‌باره‌ی موضوع‌های گم‌شده (۲ دی ۱۴۰۵): روی سرور از ۳۵ نیت پیش‌فرض فقط ۲ تا مانده بود و چون «دیده شده»
    # بودند هیچ نسخه‌ای برشان نمی‌گرداند؛ ربات حتی «قسط» را نمی‌فهمید. نیتی که بعد از این حذف شود برنمی‌گردد.
    lost=[i for i in seen if i in ours and not faq_item(i)]
    if len(lost)>=LOST_MIN and not settings.get("assistant_revived") and FAQ_FILE not in SHARED_FILES:
        if not await _wj("faq.before-revive.json",faq): return          # بی نسخه‌ی پشتیبان دست نمی‌زنیم
        seen-=set(lost); settings["assistant_revived"]=gregorian_now()
        logger.warning(f"assistant: {len(lost)} نیت پیش‌فرض گم شده بود و برگشت: {' '.join(sorted(lost))}")
    for d in DEFAULT_INTENTS:
        it=faq_item(d["id"])
        if it:
            changed|=_upgrade_intent(it,d); seen.add(d["id"]); continue
        if d["id"] in seen: continue
        seen.add(d["id"])
        dkeys={brain.norm(k) for k in d["keys"]}
        clash=[x for x in faq if x.get("id") not in ours
               and dkeys & {brain.norm(k) for k in x.get("keys",[])}]
        real=[x for x in clash if x.get("enabled",True) or PLACEHOLDER_MARK not in x.get("answer","")]
        if real: continue
        for x in clash: faq.remove(x)
        it={k:(list(v) if isinstance(v,list) else v) for k,v in d.items()}
        it.setdefault("enabled",True); it.setdefault("hits",0)
        it["_seed"]=_seed_snapshot(d)
        faq.append(it); changed=True
    settings.update(assistant_seeded=True,assistant_seed_v=SEED_VERSION,
                    assistant_ids=sorted(seen))
    await save_settings()
    if changed:
        await save_faq(); logger.info(f"assistant: نیت‌های پیش‌فرض نسخه‌ی {SEED_VERSION}")

def brain_intents():
    return brain.with_sections(faq,lambda k: bool(((responses or {}).get(k) or "").strip()))

def intent_item(iid):
    """نیت پیش‌فرض، یا جواب خود صاحب فروشگاه برای همان موضوع (نیت پیش‌فرض شاید روی این سرور نباشد)."""
    return faq_item(iid) or brain.resolve(iid,brain_intents())

# ── حافظه‌ی کوتاه گفت‌وگو (در حافظه؛ با ری‌استارت پاک می‌شود و اشکالی ندارد)
brain_ctx: dict = {}      # uid → {"intent","ts","offer","offer_ts"}
human_until: dict = {}    # uid → تا کِی گفت‌وگو دست همکار است
CTX_TTL, OFFER_TTL, HUMAN_TTL = 6*3600, 10*60, 60*60     # مدل گفتگو ۶ ساعت می‌ماند (قبلاً ۱۵ دقیقه)، مثل دایرکت

# ── موضوع گفتگو (focus.py): گوشی‌هایی که حرفشان است، از اولین پیام تا آخرین؛ با ری‌استارت هم می‌ماند
_focus: dict = {}         # uid → state
_focus_saved: dict = {}

async def focus_of(uid):
    if uid not in _focus:
        st={}
        try:
            async with db.execute("SELECT state FROM conv_focus WHERE user_id=?",(uid,)) as c: r=await c.fetchone()
            if r: st=json.loads(r[0])
        except Exception as e: logger.debug(f"focus load: {e}")
        if len(_focus)>3000: _focus.pop(next(iter(_focus)))
        _focus.setdefault(uid,st)
    _focus[uid]=focus.fresh(_focus[uid])
    if not _focus[uid]: _focus[uid]={}
    return _focus[uid]

async def focus_save(uid):
    st=_focus.get(uid)
    if not st: return
    try:
        await db.execute("INSERT OR REPLACE INTO conv_focus(user_id,state,ts) VALUES(?,?,?)",
                         (uid,json.dumps(st,ensure_ascii=False),time.time()))
        await db.execute("DELETE FROM conv_focus WHERE ts<?",(time.time()-focus.TTL,)); await db.commit()
    except Exception as e: logger.debug(f"focus save: {e}")

async def focus_show(uid,xs,asked=""):
    """ربات این کالاها را به این مشتری نشان داد (لیست، کارت، دکمه)."""
    focus.show(await focus_of(uid),xs,asked); await focus_save(uid)

def in_human_mode(uid): return human_until.get(uid,0)>time.time()

WAIT_ACK_MIN = 10          # مشتریِ منتظرِ همکار بعد از این‌قدر دقیقه «پیامتون رسید» می‌گیرد
_wait_acked: dict = {}     # uid → open_msg_at که برایش «پیامتون رسید» رفته (یک‌بار برای هر انتظار)

def _mode_kb(uid,human):
    return InlineKeyboardMarkup([[InlineKeyboardButton(
        "🤖 برگرداندن به ربات" if human else "🧑‍💼 من جواب می‌دم",
        callback_data=f"{'tobot' if human else 'tohuman'}_{uid}")]])

async def topic_note(bot,uid,text,kb=None):
    """یک خط وضعیت در تاپیکِ مشتری؛ بی‌گروه یا بی‌تاپیک کاری نمی‌کند."""
    gid=support_group(); tid=await topic_of(uid) if gid else 0
    if not tid: return
    try: await bot.send_message(gid,text,message_thread_id=tid,reply_markup=kb,disable_notification=True)    # خط وضعیت، بی‌صدا
    except Exception as e: logger.debug(f"topic_note {uid}: {e}")

async def _save_human(uid,bot=None):
    await db.execute("UPDATE users SET human_until=? WHERE user_id=?",(human_until.get(uid,0),uid))
    await db.commit()
    if bot:
        await topic_note(bot,uid,"🧑‍💼 گفتگو دست همکار است — ربات برای این مشتری ساکت است.",
                         _mode_kb(uid,True))

async def release_human(uid,bot,note):
    """گفتگو به ربات برمی‌گردد (دکمه، بستن تاپیک یا ۶۰ دقیقه بی‌پیامیِ تیم)."""
    human_until.pop(uid,None); await _save_human(uid)
    if note: await topic_note(bot,uid,note,_mode_kb(uid,False))

async def human_active(uid,bot):
    """ربات برای این مشتری ساکت بماند؟ خارج از ساعت کاری نه — ساعت ۲ بامداد کسی
    از تیم نیست و مشتری نباید بی‌جواب بماند."""
    if in_human_mode(uid): return is_open()
    if human_until.get(uid):          # همین الان سر رسید
        await release_human(uid,bot,"🤖 ۶۰ دقیقه کسی از تیم ننوشت — ربات دوباره جواب می‌دهد.")
    return False

async def load_human():
    async with db.execute("SELECT user_id,human_until FROM users WHERE human_until>?",(time.time(),)) as c:
        human_until.update({u:t for u,t in await c.fetchall()})

# ── میز کار تیم (۴ دی ۱۴۰۵، desk.py): یک کارت انتظار در تاپیک مشتری که سر جایش به‌روز می‌شود، دکمه‌های جواب آماده،
# و تاپیک «📥 منتظر جواب» که همه‌ی منتظرها را با میان‌بر به گفتگویشان نشان می‌دهد
_desk_dirty = True         # چیزی عوض شد: فهرست زودتر تازه شود
_card_text: dict = {}      # uid → متن فعلی کارت (ویرایش بیهوده نکنیم)
_board_text = ""
QUICK_BASE = ("i_install","i_address","i_hours","i_shipping","i_payment","i_warranty")

def _wait_min(at):
    try: return max(0,int((datetime.now(IRAN_TZ).replace(tzinfo=None)-datetime.strptime(at,"%Y-%m-%d %H:%M:%S")).total_seconds()//60))
    except Exception: return 0

def open_question(uid):
    """آخرین حرف مشتری (تا ۲۴ ساعت) برای کارت و فهرست."""
    lq,lt=_last_q.get(uid),last_text.get(uid)
    x=max((t for t in (lq,lt) if t and time.time()-t[1]<24*3600),key=lambda t:t[1],default=None)
    return x[0] if x else next((t for who,t in reversed(_recent.get(uid,[])) if who=="مشتری"),"")

async def quick_rows(uid,q=""):
    """جواب‌های آماده‌ای که با یک لمس برای مشتری می‌روند: اول چیزی که به سؤالش می‌خورد، بعد پرکاربردها."""
    its=brain_intents(); ids=[]
    if q:
        try:
            best=brain.match(brain.spell(q,its) or q,its)[0]
            ids=[x["id"] for x in ([best] if best else [])+[n[0] for n in brain.near(q,its,limit=2)]]
        except Exception as e: logger.debug(f"quick: {e}")
    out=[]
    if [x for x in focus.items_of(await focus_of(uid)) if x["model"]]:
        out.append(InlineKeyboardButton("💰 قیمت همین گوشی‌ها",callback_data=f"qa_{uid}_focus"))
    for i in dict.fromkeys(ids+list(QUICK_BASE)):
        it=intent_item(i)
        if not it or not it.get("enabled",True) or (it.get("action") or "") in ("human","notify","advisor","prices","compare","specs","invite","appleid") \
                or not (it.get("answer") or it.get("action")): continue
        out.append(InlineKeyboardButton(_fit(faq_title(it),28),callback_data=f"qa_{uid}_{it['id']}"))
        if len(out)>=6: break
    return [out[k:k+2] for k in range(0,len(out),2)]

async def _card_get(uid):
    async with db.execute("SELECT mid,at FROM wait_cards WHERE user_id=?",(uid,)) as c: return await c.fetchone()

async def wait_card_post(bot,uid,who,at,acked=False):
    """کارت انتظار را می‌سازد (با صدا، یک بار) یا همان را بی‌صدا به‌روز می‌کند."""
    gid=support_group(); tid=await topic_of(uid) if gid else 0
    if not tid: return False
    q=open_question(uid); st=await focus_of(uid)
    text=desk.wait_card(who,_wait_min(at),q,focus.note(st),acked,int(get_setting("sla_min") or 0))
    r=await _card_get(uid)
    if r and r[1]==at and _card_text.get(uid)==text: return True
    kb=InlineKeyboardMarkup(await quick_rows(uid,q)+[[InlineKeyboardButton("✅ جواب نمی‌خواد",callback_data=f"qdone_{uid}"),
                                                     InlineKeyboardButton("🤖 بسپار به ربات",callback_data=f"qbot_{uid}")]])
    try:
        if r and r[1]==at:
            try: await bot.edit_message_text(text,chat_id=gid,message_id=r[0],parse_mode="HTML",reply_markup=kb)
            except BadRequest as e:
                if "not modified" not in str(e).lower(): raise
        else:
            m=await bot.send_message(gid,text,parse_mode="HTML",message_thread_id=tid,reply_markup=kb)
            await db.execute("INSERT OR REPLACE INTO wait_cards(user_id,mid,at) VALUES(?,?,?)",(uid,m.message_id,at)); await db.commit()
        _card_text[uid]=text; return True
    except Exception as e:
        logger.debug(f"wait card {uid}: {e}"); return bool(r)

async def wait_card_done(bot,uid,how="جواب داده شد"):
    """جواب رفت: همان کارت سبز می‌شود، نه یک پیام تازه."""
    r=await _card_get(uid)
    if not r: return
    await db.execute("DELETE FROM wait_cards WHERE user_id=?",(uid,)); await db.commit(); _card_text.pop(uid,None)
    async with db.execute("SELECT first_name FROM users WHERE user_id=?",(uid,)) as c: u=await c.fetchone()
    try: await bot.edit_message_text(desk.done_card(u[0] if u else "",_wait_min(r[1]),how),chat_id=support_group(),
                                     message_id=r[0],parse_mode="HTML")
    except Exception as e: logger.debug(f"wait card done {uid}: {e}")

async def board_refresh(bot):
    """تاپیک «📥 منتظر جواب»: یک پیام که سر جایش تازه می‌شود، با میان‌بر به تاپیک هر مشتری."""
    global _board_text
    gid=support_group()
    if not gid or IS_BALE: return
    async with db.execute("SELECT user_id,first_name,open_msg_at,topic_id FROM users WHERE COALESCE(open_msg_at,'')<>'' "
                          "AND COALESCE(is_blocked,0)=0 AND COALESCE(has_left,0)=0 ORDER BY open_msg_at") as c:
        rows=await c.fetchall()
    text=desk.board([(fn,_wait_min(at),open_question(uid)) for uid,fn,at,_ in rows],int(get_setting("sla_min") or 0))
    if text==_board_text: return
    link=str(gid).removeprefix("-100")
    btn=[InlineKeyboardButton(_fit(f"💬 {fn or uid}",30),url=f"https://t.me/c/{link}/{tid}") for uid,fn,_,tid in rows[:10] if tid]
    kb=InlineKeyboardMarkup([btn[k:k+2] for k in range(0,len(btn),2)]) if btn else None
    mid,tid=settings.get("board_mid"),settings.get("board_topic")
    try:
        if mid:
            try:
                await bot.edit_message_text(text,chat_id=gid,message_id=mid,parse_mode="HTML",reply_markup=kb); _board_text=text; return
            except BadRequest as e:
                if "not modified" in str(e).lower(): _board_text=text; return
                if "not found" not in str(e).lower() and "can't be edited" not in str(e).lower(): raise
        if not rows and not tid: return           # تا وقتی کسی منتظر نبوده، تاپیک خالی نسازیم
        for _ in range(2):
            if not tid: tid=(await bot.create_forum_topic(gid,"📥 منتظر جواب")).message_thread_id
            try:
                m=await bot.send_message(gid,text,parse_mode="HTML",message_thread_id=tid,reply_markup=kb,disable_notification=True); break
            except BadRequest as e:
                if "thread" not in str(e).lower() and "topic" not in str(e).lower(): raise
                tid=None                          # تیم تاپیک را پاک کرده؛ یک بار از نو
        else: return
        settings.update(board_topic=tid,board_mid=m.message_id); await save_settings(); _board_text=text
    except Exception as e: logger.warning(f"board: {e}")

async def desk_tick(bot):
    """هر دقیقه: «پیامتون رسید» برای منتظرِ همکار، کارت انتظار، و فهرست."""
    async with db.execute("SELECT w.user_id FROM wait_cards w JOIN users u ON u.user_id=w.user_id "
                          "WHERE COALESCE(u.open_msg_at,'')<>w.at") as c:
        for (uid,) in await c.fetchall(): await wait_card_done(bot,uid)      # از راه دیگری جواب گرفت (پنل، چت خصوصی)
    if is_open():
        lim=int(get_setting("sla_min") or 0)
        async with db.execute("SELECT user_id,first_name,open_msg_at,human_until FROM users WHERE COALESCE(open_msg_at,'')<>''") as c:
            rows=await c.fetchall()
        for uid,fn,at,hu in rows:
            mins,human=_wait_min(at),(hu or 0)>time.time()
            if human and mins>=WAIT_ACK_MIN and _wait_acked.get(uid)!=at and not await _acked_before(uid,at):
                _wait_acked[uid]=at
                try: await bot.send_message(uid,"پیامتون رسید 🙏 همکارم به‌زودی همین‌جا جواب می‌ده.")
                except Exception as e: logger.debug(f"wait ack {uid}: {e}")
            if (human and mins>=WAIT_ACK_MIN) or (lim and lim<=mins):
                if mins<24*60 or await _card_get(uid):
                    await wait_card_post(bot,uid,fn,at,_wait_acked.get(uid)==at)
    await board_refresh(bot)
    await followup_tick(bot)

# ── پیگیری مشتری داغ (۴ دی ۱۴۰۵): چند ساعت بعد از آخرین پیامش، اگر سفارشی نداده و کسی از تیم هم جوابش را نداده
FOLLOWUP_AFTER_H, FOLLOWUP_UNTIL_H = 3, 24
FOLLOWUP_EVERY_DAYS = 7            # هر مشتری حداکثر یک پیشنهاد در این مدت
FOLLOWUP_PER_DAY = 10              # تا گروه پر از کارت نشود

def _stamp(**ago): return (datetime.now(IRAN_TZ)-timedelta(**ago)).strftime("%Y-%m-%d %H:%M:%S")

async def followup_due(limit=3):
    """[(uid, اسم، ساعت سکوت)] — داغ، ساکت، بی‌سفارش، بی‌جواب همکار، و اخیراً پیگیری‌نشده."""
    async with db.execute("SELECT COUNT(*) FROM followups WHERE ts>=?",(_stamp(days=1),)) as c:
        room=FOLLOWUP_PER_DAY-(await c.fetchone())[0]
    if room<=0: return []
    async with db.execute(
        "SELECT u.user_id,u.first_name,MAX(e.ts,COALESCE(u.last_seen,'')) FROM users u "
        "JOIN (SELECT user_id,MAX(ts) ts FROM events WHERE key=? GROUP BY user_id) e ON e.user_id=u.user_id "
        "WHERE u.user_id IN (SELECT user_id FROM events WHERE key=? AND ts>=?) "
        "AND COALESCE(u.open_msg_at,'')='' AND COALESCE(u.human_until,0)<? "
        "AND COALESCE(u.is_blocked,0)=0 AND COALESCE(u.has_left,0)=0 "
        "AND u.user_id NOT IN (SELECT user_id FROM followups WHERE ts>=?) "
        "AND u.user_id NOT IN (SELECT user_id FROM events WHERE key='rsv' AND ts>=?) "
        "AND u.user_id NOT IN (SELECT user_id FROM staff_replies WHERE ts>=?)",
        (EV_MSG,EV_HOT,_stamp(hours=FOLLOWUP_UNTIL_H),time.time(),_stamp(days=FOLLOWUP_EVERY_DAYS),
         _stamp(days=FOLLOWUP_EVERY_DAYS),_stamp(hours=FOLLOWUP_UNTIL_H))) as c:
        rows=await c.fetchall()
    out=[]
    for uid,fn,last in rows:
        quiet=_wait_min(last)/60
        if FOLLOWUP_AFTER_H<=quiet<FOLLOWUP_UNTIL_H and not is_admin(uid): out.append((uid,fn,int(quiet)))
    return out[:min(limit,room)]

async def followup_message(uid,first_name):
    """متن پیگیری از روی وضع همین لحظه: گوشی‌هایی که دیده و هنوز موجودند."""
    xs=[x for x in focus.items_of(await focus_of(uid)) if x["model"]]
    phones=[(focus.label(x),catalog.fmt_price(x["price"])) for x in xs[:3]]
    return desk.followup_text(first_name,phones,(await hot_signals(uid))["product"] if not phones else "")

async def followup_tick(bot):
    if not get_setting("followup") or not is_open(): return
    for uid,fn,hours in await followup_due():
        text=await followup_message(uid,fn)
        g=await hot_signals(uid)
        why="، ".join(x for x,ok in (("قیمت دیده",g["look"]),("شرایط خرید پرسیده",g["buy"]),("آدرس یا تماس خواسته",g["visit"])) if ok)
        await db.execute("INSERT OR REPLACE INTO followups(user_id,ts,text,status) VALUES(?,?,?,'offered')",(uid,gregorian_now(),text))
        await db.commit()
        card=desk.followup_card(fn,hours,why,text)
        rows=[[InlineKeyboardButton("📤 همین را بفرست",callback_data=f"fus_{uid}"),
               InlineKeyboardButton("✖️ لازم نیست",callback_data=f"fun_{uid}")]]
        gid=support_group(); tid=await topic_of(uid) if gid else 0
        try:
            if tid:
                await bot.send_message(gid,card,parse_mode="HTML",message_thread_id=tid,reply_markup=InlineKeyboardMarkup(rows))
            else:
                rows.append([InlineKeyboardButton("✍️ خودم می‌نویسم",callback_data=f"chat_{uid}")])
                await bot.send_message(OWNER_ID,card,parse_mode="HTML",reply_markup=InlineKeyboardMarkup(rows))
        except Exception as e: logger.warning(f"followup card {uid}: {e}")

async def followup_cb(query,ctx):
    """«بفرست» یا «لازم نیست» زیر کارت پیگیری."""
    kind,uid_=query.data.split("_",1); uid=int(uid_); bot=ctx.bot
    async with db.execute("SELECT text,status FROM followups WHERE user_id=?",(uid,)) as c: r=await c.fetchone()
    async def close(note):
        try: await query.message.edit_reply_markup(None)
        except Exception: pass
        await query.answer(note,show_alert=True)
    if not r or r[1]!="offered": return await close("این پیگیری قبلاً انجام یا بسته شده")
    async def mark(status):
        await db.execute("UPDATE followups SET status=? WHERE user_id=?",(status,uid)); await db.commit()
    if kind=="fun": await mark("skipped"); return await close("✖️ فرستاده نشد")
    async with db.execute("SELECT first_name,open_msg_at,human_until,last_seen FROM users WHERE user_id=?",(uid,)) as c: u=await c.fetchone()
    if not u or u[1] or (u[2] or 0)>time.time() or _wait_min(u[3])<30:
        await mark("stale"); return await close("مشتری دوباره پیام داده یا گفتگو دست همکار است؛ این متن فرستاده نشد")
    fresh=await followup_message(uid,u[0])
    if fresh!=r[0]:          # قیمت یا موجودی از وقت ساخت کارت عوض شده: متن تازه، و تأیید دوباره
        await db.execute("UPDATE followups SET text=? WHERE user_id=?",(fresh,uid)); await db.commit()
        try: await query.message.edit_text(desk.followup_card(u[0],max(1,_wait_min(u[3])//60),"قیمت یا موجودی تازه شد",fresh),
                                           parse_mode="HTML",reply_markup=query.message.reply_markup)
        except Exception as e: logger.debug(f"followup edit: {e}")
        return await query.answer("قیمت یا موجودی عوض شده؛ متن تازه را ببینید و دوباره بزنید",show_alert=True)
    try: await bot.send_message(uid,fresh)
    except Forbidden:
        await mark_left(uid); await mark("failed"); return await close("🚪 این مشتری ربات را بلاک یا حذف کرده؛ نرسید")
    except Exception as e:
        logger.warning(f"followup send {uid}: {e}"); return await query.answer("❌ ارسال نشد؛ دوباره بزنید",show_alert=True)
    await mark("sent")
    st=await focus_of(uid)
    if len([x for x in focus.items_of(st) if x["model"]])==1: st["offer"]="install"; await focus_save(uid)      # «آره» = حساب اقساط
    r_=_recent.setdefault(uid,[]); r_.append(("ربات",_plain(fresh,500))); del r_[:-10]
    await close("📤 برای مشتری رفت")
    await topic_note(bot,uid,f"📤 پیگیری برای مشتری رفت · {query.from_user.first_name or ''}")

async def _acked_before(uid,at):
    """بعد از ری‌استارت: اگر کارت همین انتظار هست، «پیامتون رسید» هم قبلاً رفته."""
    r=await _card_get(uid)
    if r and r[1]==at: _wait_acked[uid]=at; return True
    return False

async def _human_wait_loop(bot):
    global _desk_dirty
    n=0
    while True:
        await asyncio.sleep(10); n+=1
        try:
            if n%6==0: _desk_dirty=False; await desk_tick(bot)
            elif _desk_dirty: _desk_dirty=False; await board_refresh(bot)
        except Exception as e: logger.error(f"desk loop: {e}")

async def desk_cb(query,ctx):
    """دکمه‌های کارت انتظار و کارت گفتگو، داخل گروه تیم."""
    kind,uid_,*rest=query.data.split("_",2); uid=int(uid_); bot=ctx.bot; staff=query.from_user
    if kind=="qdone":
        await mark_answered(uid); await wait_card_done(bot,uid,"بسته شد، جواب نمی‌خواست")
        return await query.answer("✅ از فهرست انتظار برداشته شد")
    if kind=="qbot":
        await mark_answered(uid); await release_human(uid,bot,""); await wait_card_done(bot,uid,"سپرده شد به ربات")
        return await query.answer("🤖 از پیام بعدی، ربات جواب این مشتری را می‌دهد")
    iid=rest[0] if rest else ""
    async with db.execute("SELECT first_name,username FROM users WHERE user_id=?",(uid,)) as c: u=await c.fetchone()
    chat=_ProxyChat(bot,uid)
    try:
        if iid=="focus":
            xs=[x for x in focus.items_of(await focus_of(uid)) if x["model"]]
            if not xs: return await query.answer("این گوشی‌ها دیگر موجود نیستند",show_alert=True)
            title="قیمت همین گوشی‌ها"; await chat.reply_text(focus._reply("price",xs,{},""))
        else:
            it=intent_item(iid)
            if not it: return await query.answer("این جواب آماده دیگر نیست",show_alert=True)
            title=faq_title(it)
            await run_intent(chat,it,types.SimpleNamespace(id=uid,first_name=(u[0] if u else "") or "",username=u[1] if u else None),bot,tail=False)
    except Forbidden:
        await mark_left(uid); return await query.answer("🚪 این مشتری ربات را بلاک یا حذف کرده؛ نرسید",show_alert=True)
    except Exception as e:
        logger.error(f"quick answer → {uid}: {e}"); return await query.answer("❌ ارسال نشد؛ خودتان بنویسید",show_alert=True)
    await mark_answered(uid,staff=staff.id); set_human(uid,bot); await wait_card_done(bot,uid)
    await topic_note(bot,uid,f"📤 «{title}» برای مشتری رفت · {staff.first_name or ''}")
    await query.answer(f"✅ «{title}» برای مشتری رفت")

def now_fresh(c): return time.time()-(c or {}).get("ts",0)<CTX_TTL

def set_human(uid,bot=None):
    """همکار وارد گفت‌وگو شد: دستیار برای این مشتری کنار می‌کشد تا
    وسط حرفِ آدم‌ها جواب خودکار نپرد. هر پیام تیم ۶۰ دقیقه را از نو می‌شمارد؛
    فقط ورودِ تازه به حالت همکار در تاپیک خبر داده می‌شود."""
    was=in_human_mode(uid)
    human_until[uid]=time.time()+HUMAN_TTL; brain_ctx.pop(uid,None)
    _bg(_save_human(uid,None if was else bot),"human")

def suggest_rows(item=None,ids=None):
    if chat_mode(): return []
    ids=ids if ids is not None else (item.get("suggest") or [] if item else [])
    btns=[]
    for i in ids:
        it=faq_item(i)
        if it and it.get("enabled",True) and (it.get("answer") or it.get("action")):
            btns.append(InlineKeyboardButton(faq_title(it),callback_data=f"ai_{it['id']}"))
    return [btns[i:i+2] for i in range(0,len(btns),2)]

async def _typing(bot,chat_id,n=80):
    """«در حال نوشتن…» برای یک لحظه — جواب فوری و بی‌مکث، ماشینی به نظر می‌رسد."""
    if not get_setting("typing_delay"): return
    # «در حال نوشتن…» نشان داده می‌شود ولی منتظرش نمی‌مانیم — جواب فوراً می‌رود
    async def _act():
        try: await bot.send_chat_action(chat_id=chat_id,action="typing")
        except Exception: pass
    _bg(_act(),"typing")

async def _keep_typing(bot,chat_id,stop,every=4.5,limit=90):
    """«در حال نوشتن…» تلگرام ۵ ثانیه می‌ماند؛ تا وقتی جواب آماده نشده تکرار می‌شود (حداکثر ۹۰ ثانیه)."""
    t0=time.time()
    while not stop.is_set() and time.time()-t0<limit:
        try: await bot.send_chat_action(chat_id=chat_id,action="typing")
        except Exception: pass
        try: await asyncio.wait_for(stop.wait(),timeout=every)
        except asyncio.TimeoutError: pass

# ── زمان جواب (۶ آذر ۱۴۰۵): از رسیدن پیام مشتری تا اولین جواب ربات، برای گزارش صبح و هشدار کندی
_latency: list = []      # [(زمان، ثانیه)] ۵۰۰ تای آخر

def note_latency(sec):
    _latency.append((time.time(),sec)); del _latency[:-500]
    if sec>8: logger.warning(f"کندی: جواب بعد از {sec:.1f} ثانیه")

def latency_stats(hours=24):
    xs=sorted(v for t,v in _latency if time.time()-t<hours*3600)
    if not xs: return None
    return {"n":len(xs),"median":xs[len(xs)//2],"p90":xs[min(len(xs)-1,int(len(xs)*0.9))]}

def _join(*parts): return "\n\n".join(p for p in parts if p and p.strip())

# ── کارهای پشت‌صحنه: اول جواب مشتری، بعد ثبت آمار و رونوشت مدیر
_bg_tasks: set = set()

def _bg(coro,name="bg"):
    t=asyncio.create_task(coro)
    _bg_tasks.add(t)
    def _done(task):
        _bg_tasks.discard(task)
        if not task.cancelled() and task.exception():
            logger.error(f"{name}: {task.exception()}")
    t.add_done_callback(_done)
    return t

async def drain_bg():
    """منتظر ماندن برای کارهای پشت‌صحنه (برای خاموشی و آزمایش‌ها)."""
    while _bg_tasks:
        await asyncio.gather(*list(_bg_tasks),return_exceptions=True)

_faq_save_task=None

# ════════════════════════════════════════════════
#  تغییرهای پنل وب igbot (دانش مشترک اینستاگرام و تلگرام)
# ════════════════════════════════════════════════
# پنل وب نیت‌ها و متن بخش‌ها را ویرایش می‌کند، ولی مستقیم روی faq.json و data.json
# نمی‌نویسد (وگرنه نسخه‌ی داخل حافظه‌ی همین ربات رویش می‌نوشت). هر تغییر یک فایل JSON
# در پوشه‌ی inbox است؛ ربات آن را مثل ویرایش از پنل داخل تلگرام اعمال و ذخیره می‌کند.
PANEL_INBOX = "inbox"
_PANEL_ID_RX = re.compile(r"^[A-Za-z0-9_]{1,40}$")
PANEL_ACTIONS = ("prices","hours","human","notify","specs","compare","advisor")

def _panel_list(v,n=80,ln=300):
    return [str(x).strip()[:ln] for x in (v or []) if str(x).strip()][:n]

def apply_panel_op(op):
    """یک تغییر پنل وب را اعمال می‌کند. خروجی: (faq عوض شد، data عوض شد)."""
    kind=op.get("op") if isinstance(op,dict) else None
    if kind=="intent_upsert":
        src=op.get("item") or {}
        iid=str(src.get("id") or "")
        it=faq_item(iid) if iid else None
        if it is None:
            if iid and not _PANEL_ID_RX.match(iid): return False,False
            it={"id":iid or "p_"+secrets.token_hex(4),"hits":0,"enabled":True}
            faq.append(it)
        for k in ("keys","examples"):
            if k not in src: continue
            if op.get("merge"):      # از ربات بله: فقط افزودن، تا یادگرفته‌های همین‌جا پاک نشوند
                have={brain.norm(x) for x in it.get(k) or []}
                it[k]=_panel_list(list(it.get(k) or [])+[x for x in _panel_list(src[k]) if brain.norm(x) not in have])
            else: it[k]=_panel_list(src[k])
        if "answer" in src: it["answer"]=str(src["answer"] or "")[:4000]
        if "action" in src:
            a=str(src["action"] or "")
            if not a: it.pop("action",None)
            elif a in PANEL_ACTIONS or (a.startswith("section:") and a[8:] in SECTION_NAMES): it["action"]=a
        if "enabled" in src: it["enabled"]=bool(src["enabled"])
        if not (it.get("answer") or it.get("action")): faq.remove(it)
        return True,False
    if kind=="intent_delete":
        it=faq_item(str(op.get("id") or ""))
        if it is None: return False,False
        faq.remove(it); return True,False
    if kind=="section_set":
        key=str(op.get("key") or "")
        if key in SECTION_NAMES and key not in ("workhours","notify") and isinstance(responses,dict):
            responses[key]=str(op.get("text") or "")[:4000]; return False,True
    return False,False

async def process_panel_inbox(bot=None):
    """یک دور: همه‌ی تغییرهای در صف، به ترتیب زمان. فایل هر تغییر بعد از اعمال پاک می‌شود."""
    try: files=sorted(f for f in os.listdir(PANEL_INBOX) if f.endswith(".json"))
    except FileNotFoundError: return 0
    fc=dc=False
    for f in files:
        p=os.path.join(PANEL_INBOX,f)
        # اول فایل برداشته (پاک) می‌شود، بعد اعمال؛ اگر پاک نشد (مثلاً دسترسی) اعمال نمی‌شود،
        # وگرنه هر ۲ ثانیه دوباره اعمال می‌شد (نیت تازه‌ی تکراری)
        try:
            with open(p,encoding="utf-8") as fh: op=json.load(fh)
        except Exception as e:
            logger.warning(f"panel op {f}: {e}"); op=None
        try: os.remove(p)
        except OSError as e:
            logger.error(f"panel op {f}: پاک نشد، اعمال نمی‌شود: {e}"); continue
        if op is None: continue
        if isinstance(op,dict) and op.get("op")=="teach_suggest":      # آموزش یک‌باره (app/teach.py)
            try:
                tok,pg=teach_store(op); await save_settings()
                if bot and tok: await bot.send_message(OWNER_ID,teach_text(pg),parse_mode="HTML",reply_markup=teach_kb(tok,pg))
            except Exception as e: logger.warning(f"panel op {f}: {e}")
            continue
        if isinstance(op,dict) and op.get("op")=="review_suggest":     # بازبینی شبانه‌ی مغز مرکزی
            try:
                r=review_store(op); await save_settings()
                if bot and (r["items"] or r["leads"] or r["gaps"] or r["summary"]):
                    await bot.send_message(OWNER_ID,review_text(r),parse_mode="HTML",reply_markup=review_kb(r))
            except Exception as e: logger.warning(f"panel op {f}: {e}")
            continue
        if isinstance(op,dict) and op.get("op")=="search_log":         # جستجوی کالای اینستاگرام/فروشنده‌ی هوشمند (گزارش تقاضا)
            try:
                q=str(op.get("q") or "")[:120].strip()
                if q:
                    who=op.get("who")
                    uid_=-(int(hashlib.md5(str(who).encode()).hexdigest()[:8],16)) if who else -1   # منفی: بیرون از تلگرام
                    await db.execute("INSERT INTO searches(ts,user_id,q,found) VALUES(?,?,?,?)",
                                     (gregorian_now(),uid_,q,1 if op.get("found") else 0)); await db.commit()
            except Exception as e: logger.warning(f"panel op {f}: {e}")
            continue
        if isinstance(op,dict) and op.get("op")=="unmatched_add":      # سؤال نفهمیده‌ی بله یا اینستاگرام
            try: await log_unmatched(str(op.get("text") or "")[:_UNM_MAX],None,str(op.get("src") or ""),
                                     who=str(op.get("who") or "")[:60],ext_uid=op.get("ext_uid") if isinstance(op.get("ext_uid"),(int,str)) else None)
            except Exception as e: logger.warning(f"panel op {f}: {e}")
            continue
        try:
            a,b=apply_panel_op(op); fc|=a; dc|=b
        except Exception as e: logger.warning(f"panel op {f}: {e}")
    if fc: await save_faq()
    if dc: await save_data()
    if files: logger.info(f"پنل وب: {len(files)} تغییر اعمال شد")
    return len(files)

async def _panel_inbox_loop(bot=None):
    while True:
        await asyncio.sleep(2)
        try: await process_panel_inbox(bot)
        except Exception as e: logger.error(f"panel inbox: {e}")

# ════════════════════════════════════════════════
#  کانال تلگرام در پروژه‌ی igbot: روشن/خاموش از پنل وب، و گزارش وضعیت
# ════════════════════════════════════════════════
CHANNELS_FILE = os.path.join("..", "channels.json")   # /opt/igbot/data/channels.json
STATUS_FILE = "status.json"
_ch_cache = [None, True]

def channel_enabled():
    """خاموش‌شدن از پنل وب igbot. فایل نبود یعنی روشن."""
    try: mt=os.path.getmtime(CHANNELS_FILE)
    except OSError: return True
    if mt!=_ch_cache[0]:
        try:
            with open(CHANNELS_FILE,encoding="utf-8") as f: d=json.load(f)
            _ch_cache[:]=[mt,bool((d.get(PLATFORM) or {}).get("enabled",True))]   # بله: کلید جدا، پیش‌فرض روشن
        except Exception as e: logger.warning(f"channels.json: {e}")
    return _ch_cache[1]

async def channel_gate(update,ctx):
    """کانال خاموش: پیام خصوصی مشتری‌ها بی‌جواب می‌ماند. مدیرها و گروه تیم کار می‌کنند."""
    if channel_enabled(): return
    chat=update.effective_chat; u=update.effective_user
    if chat is not None and chat.type!="private": return
    if u is not None and is_admin(u.id): return
    raise ApplicationHandlerStop

async def _status_loop():
    """هر دقیقه یک گزارش کوچک برای پنل وب: زنده است، نام ربات، تعداد کاربر."""
    await asyncio.sleep(5)        # تا نام ربات (get_me) در post_init پر شود
    while True:
        try: await _wj(STATUS_FILE,{"ts":time.time(),"username":BOT_USERNAME,"users":await total_users(),
                                     "enabled":channel_enabled()})
        except Exception as e: logger.debug(f"status: {e}")
        await asyncio.sleep(60)

# ════════════════════════════════════════════════
#  هوش مصنوعی مرکزی igbot — وقتی موتور فهم پیامی را نفهمید
# ════════════════════════════════════════════════
# کلید، مدل، بودجه، دانش و لاگ همان هسته‌ی مرکزی است (پنل وب ← مغز مرکزی)؛ اینجا فقط صدا زده می‌شود.
CORE_URL = os.getenv("CORE_URL","http://127.0.0.1:8011")
INTERNAL_KEY_FILE = os.path.join("..","internal.key")      # /opt/igbot/data/internal.key

_core_pause = {"all":0.0,"first":0.0}     # هسته جواب نداد یا خاموش است: مدتی دوباره معطلش نمی‌شویم

async def core_think(text,user,dry=False,first=False,product=""):
    """جواب هوش مصنوعی مرکزی: {"action": "reply"|"handoff", "reply": ...} یا None اگر خاموش/در دسترس نبود.
    first: پیش از موتور آفلاین می‌پرسیم (هسته‌ی مرکزی اول)؛ اگر در پنل خاموش باشد فوراً «core_off» می‌گیرد."""
    if time.time()<_core_pause["all"] or (first and time.time()<_core_pause["first"]): return None
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return None
    if not key: return None
    try:
        import httpx
        # فروشنده‌ی هوشمند ممکن است چند نوبت ابزار بزند (و یک دور وارسی)، پس مهلت بیشتر
        async with httpx.AsyncClient(timeout=50 if first else 90,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/think",headers={"X-Internal-Key":key},
                            json={"channel":CORE_CHANNEL,"user_id":str(user.id),"username":user.username or "",
                                  "text":(text or "")[:2000],"test":bool(dry),"first":bool(first),"product":product or "",
                                  "context":[list(x) for x in _recent.get(user.id,[])][-10:]})
        if r.status_code!=200:
            logger.warning(f"core think: HTTP {r.status_code}"); return None
        d=r.json()
    except Exception as e:
        _core_pause["all"]=time.time()+45
        logger.warning(f"core think: {type(e).__name__}: {e}"); return None
    if d.get("skip_reason")=="core_off": _core_pause["first"]=time.time()+60
    elif d.get("action")=="error": _core_pause["all"]=time.time()+45
    if d.get("action") in ("reply","handoff") and (d.get("reply") or "").strip(): return d
    return None

async def core_touch(user,text=""):
    """پیام مشتری ← پرونده‌ی مشتری در پنل (شماره‌ی داخل پیام هم ثبت می‌شود؛ همان شخص در اینستاگرام یکی دیده می‌شود)."""
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return
    if not key: return
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10,trust_env=False) as cl:
            await cl.post(CORE_URL+"/internal/touch",headers={"X-Internal-Key":key},
                          json={"channel":ORDER_CHANNEL,"user_id":str(user.id),"username":user.username or "",
                                "name":" ".join(x for x in (user.first_name,user.last_name) if x)[:100],"text":(text or "")[:2000]})
    except Exception as e: logger.debug(f"core touch: {e}")

async def core_vision_phone(data):
    """اسکرین‌شات تنظیمات آیفون ← {model, storage_gb, battery, parts} از هسته؛ None اگر خاموش یا ناخوانا."""
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return None
    if not key: return None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=60,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/vision",content=bytes(data),
                            headers={"X-Internal-Key":key,"X-Mode":"phone"})
        if r.status_code!=200: return None
        return r.json().get("info") or None
    except Exception as e:
        logger.warning(f"vision phone: {type(e).__name__}: {e}"); return None

async def core_transcribe(data,filename="voice.ogg"):
    """ویس ← متن از هسته‌ی مرکزی (با کلید هوش مصنوعی پنل). None اگر کلید یا هسته نبود."""
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return None
    if not key: return None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=70,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/transcribe",content=bytes(data),
                            headers={"X-Internal-Key":key,"X-Filename":filename})
        if r.status_code!=200: return None
        return (r.json().get("text") or "").strip() or None
    except Exception as e:
        logger.warning(f"transcribe: {type(e).__name__}: {e}"); return None

VOICE_MAX_SEC = 120
_vision_off_until = 0.0     # هسته گفت کلید هوش مصنوعی نیست: تا ده دقیقه دوباره نمی‌پرسیم

async def core_vision(data,caption=""):
    """عکس ← جمله‌ی کوتاه / RECEIPT / NONE از هسته. None یعنی قابلیت خاموش است (کلید نیست) یا نرسید."""
    global _vision_off_until
    if time.time()<_vision_off_until: return None
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return None
    if not key: return None
    try:
        import httpx
        from urllib.parse import quote
        async with httpx.AsyncClient(timeout=50,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/vision",content=bytes(data),
                            headers={"X-Internal-Key":key,"X-Caption":quote((caption or "")[:300])})
        if r.status_code!=200: return None
        j=r.json()
        if not j.get("provider"): _vision_off_until=time.time()+600; return None
        return (j.get("text") or "").strip() or None
    except Exception as e:
        logger.warning(f"vision: {type(e).__name__}: {e}"); return None

async def photo_to_text(msg,bot):
    """عکس مشتری (نسخه‌ی متوسط، نه اصلی) ← جمله‌ی کوتاه. بی کلید: None و عکس مثل قبل برای همکار می‌رود."""
    if not msg.photo or time.time()<_vision_off_until: return None
    ph=next((p for p in reversed(msg.photo) if (p.width or 0)<=1280),msg.photo[-1])
    try:
        f=await bot.get_file(ph.file_id)
        data=await f.download_as_bytearray()
    except Exception as e:
        logger.warning(f"photo download: {e}"); return None
    return await core_vision(data,msg.caption or "")

async def voice_to_text(msg,bot):
    v=msg.voice or msg.audio
    if not v or (getattr(v,"duration",0) or 0)>VOICE_MAX_SEC: return None
    try:
        f=await bot.get_file(v.file_id)
        data=await f.download_as_bytearray()
    except Exception as e:
        logger.warning(f"voice download: {e}"); return None
    return await core_transcribe(data,"voice.ogg" if msg.voice else (getattr(v,"file_name",None) or "audio.mp3"))

async def core_order(user,text="",image=False,product_id="",hint=""):
    """گفتگوی سفارش در هسته‌ی مرکزی (همان روند اینستاگرام؛ سفارش‌ها یکجا در پنل).
    خروجی: {"reply","order_id","receipt"} یا None اگر هسته در دسترس نبود."""
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
    except OSError: return None
    if not key: return None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/order",headers={"X-Internal-Key":key},
                            json={"channel":CORE_CHANNEL,"user_id":str(user.id),"username":user.username or "",
                                  "text":(text or "")[:2000],"image":bool(image),"product_id":str(product_id or ""),
                                  "hint":(hint or "")[:60]})
        if r.status_code!=200:
            logger.warning(f"core order: HTTP {r.status_code}"); return None
        return r.json()
    except Exception as e:
        logger.warning(f"core order: {type(e).__name__}: {e}"); return None

# دعوت به خرید زیر نتیجه‌ی قیمت (ثبت سفارش در هسته؛ «رزرو می‌کنم» زیر کارت هر کالا هم همین را شروع می‌کند)
CTA_LINES = ["🛒 کدومش رو براتون ثبت کنم؟ بنویسید «ثبت سفارش» یا شماره‌ی کالا رو بزنید و «رزرو می‌کنم».",
             "اگه یکی‌شون رو پسندیدید، «ثبت سفارش» رو بفرستید تا براتون ثبت کنم 🛒"]

async def core_feedback(user,log_id,vote):
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
        import httpx
        async with httpx.AsyncClient(timeout=15,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/feedback",headers={"X-Internal-Key":key},
                            json={"channel":CORE_CHANNEL,"user_id":str(user.id),"log_id":int(log_id),"vote":vote})
        return r.json() if r.status_code==200 else None
    except Exception as e:
        logger.warning(f"core feedback: {type(e).__name__}: {e}"); return None

async def feedback_cb(query,ctx):
    """«👍 مفید بود» / «👎 نه» زیر جواب هوش مصنوعی."""
    user=query.from_user; parts=query.data.split("_")
    if len(parts)!=3 or parts[1] not in ("u","d") or not parts[2].isdigit():
        return await query.answer()
    vote="up" if parts[1]=="u" else "down"
    await core_feedback(user,parts[2],vote)
    try: await query.edit_message_reply_markup(reply_markup=None)   # یک بار رأی؛ دکمه‌ها برداشته می‌شوند
    except Exception: pass
    if vote=="up":
        await query.answer("ممنون از نظرتون 🙏")
    else:
        await query.answer()
        await query.message.reply_text("ممنون که گفتید 🙏 سؤالتون رو به همکارم دادم تا دقیق‌تر جواب بده.",
                                       reply_markup=main_menu())
        await notify_handoff(ctx.bot if ctx else query.get_bot(),user,
                             why="مشتری جواب هوش مصنوعی رو نپسندید",icon="👎",extra=(query.message.text or "")[:800])
        set_human(user.id,ctx.bot if ctx else None)

async def order_done(bot,user,oid):
    """سفارش ثبت شد: همکار در گفتگوی همین مشتری خبردار می‌شود و برای پرداخت و ارسال هماهنگ می‌کند."""
    await notify_handoff(bot,user,why=f"سفارش #{oid} ثبت شد (جزئیات در تاپیک «🛒 سفارش‌ها»)",icon="🛒")
    set_human(user.id,bot)
    _bg(record_event(user.id,"rsv"),"ev order")

# ════════════════════════════════════════════════
#  خبرهای هسته به گروه پشتیبانی: «📸 اینستاگرام»، «🛒 سفارش‌ها»، «⚙️ سیستم و گزارش‌ها»
# ════════════════════════════════════════════════
IG_NOTIFY_DIR = "notify"

async def process_ig_notify(bot):
    try: files=sorted(f for f in os.listdir(IG_NOTIFY_DIR) if f.endswith(".json"))
    except FileNotFoundError: return 0
    for f in files:
        p=os.path.join(IG_NOTIFY_DIR,f)
        photo=""; topic=""; kb=None; to_owner=False
        try:
            with open(p,encoding="utf-8") as fh: d=json.load(fh)
            text=str(d.get("text") or "")[:3500]
            topic=d.get("topic") if d.get("topic") in ("orders","ig") else ""
            kb=_notify_kb(d.get("buttons")); to_owner=d.get("to")=="owner"
            photo=str(d.get("photo") or "")
            if not photo.startswith("https://"): photo=""
        except Exception as e:
            logger.warning(f"ig notify {f}: {e}"); text=""
        try: os.remove(p)
        except OSError as e:
            logger.error(f"ig notify {f}: پاک نشد، فرستاده نمی‌شود: {e}"); continue
        if not text: continue
        if to_owner:          # تأییدهای مالک (مثلاً بارگذاری یوتیوب): چت خصوصی مالک، نه گروه
            try: await bot.send_message(OWNER_ID,text,reply_markup=kb,disable_web_page_preview=True)
            except Exception as e: logger.warning(f"ig notify owner: {e}")
            continue
        sent=False
        gid=support_group()
        # «📸 اینستاگرام» فقط پیام واقعی مشتری در اینستاگرام؛ خبرهای خود برنامه و گزارش‌ها تاپیک جدا دارند
        tkey,tname={"orders":("orders_topic","🛒 سفارش‌ها"),"ig":("ig_topic","📸 اینستاگرام")}.get(
            topic,("sys_topic","⚙️ سیستم و گزارش‌ها"))
        if gid:
            tid=settings.get(tkey)
            if not tid:
                try:
                    t=await bot.create_forum_topic(gid,tname)
                    tid=t.message_thread_id; settings[tkey]=tid; await save_settings()
                except Exception as e: logger.warning(f"ig topic: {e}"); tid=None
            try:
                await bot.send_message(gid,text,message_thread_id=tid,disable_web_page_preview=True); sent=True
                if photo:
                    try: await bot.send_photo(gid,photo,message_thread_id=tid,caption="🧾 رسید پرداخت")
                    except Exception as e: logger.warning(f"ig notify photo: {e}")
            except Exception as e:
                logger.warning(f"ig notify group: {e}")
                if settings.pop(tkey,None): await save_settings()   # تاپیک پاک شده بود؛ بار بعد از نو
        if not sent:
            for aid in admin_ids():
                try:
                    await bot.send_message(aid,text,disable_web_page_preview=True)
                    if photo: await bot.send_photo(aid,photo,caption="🧾 رسید پرداخت")
                except Exception as e: logger.debug(f"ig notify admin {aid}: {e}")
    return len(files)

NOTIFY_CB_OK = ("yt_ok_","yt_no_")      # فقط این دکمه‌ها از هسته پذیرفته می‌شوند

def _notify_kb(buttons):
    rows=[]
    for row in buttons or []:
        r=[InlineKeyboardButton(str(b.get("text"))[:40],callback_data=str(b.get("data"))[:60])
           for b in (row if isinstance(row,list) else []) if isinstance(b,dict)
           and str(b.get("data") or "").startswith(NOTIFY_CB_OK)]
        if r: rows.append(r)
    return InlineKeyboardMarkup(rows) if rows else None

async def core_youtube(media_id,action):
    try:
        with open(INTERNAL_KEY_FILE,encoding="utf-8") as f: key=f.read().strip()
        import httpx
        async with httpx.AsyncClient(timeout=20,trust_env=False) as cl:
            r=await cl.post(CORE_URL+"/internal/youtube",json={"media_id":media_id,"action":action},
                            headers={"X-Internal-Key":key})
        return r.status_code==200
    except Exception as e:
        logger.warning(f"core youtube: {e}"); return False

async def youtube_cb(query):
    """دکمه‌ی کارت «ریلز تازه ← یوتیوب؟» (فقط مالک و مدیرها)."""
    if not is_admin(query.from_user.id):
        return await query.answer("فقط مدیر",show_alert=True)
    ok_=query.data.startswith("yt_ok_"); mid=query.data[6:]
    done=await core_youtube(mid,"ok" if ok_ else "no")
    try: await query.edit_message_reply_markup(reply_markup=None)
    except Exception: pass
    await query.answer(("⏳ بارگذاری در یوتیوب شروع شد؛ نتیجه همین‌جا می‌آید" if ok_ else "✖️ بارگذاری نمی‌شود")
                       if done else "⚠️ هسته در دسترس نبود؛ از پنل ← محتوا ← یوتیوب بزنید",show_alert=True)

async def _ig_notify_loop(bot):
    while True:
        await asyncio.sleep(3)
        try: await process_ig_notify(bot)
        except Exception as e: logger.error(f"ig notify: {e}")

def save_faq_soon(delay=3.0):
    """شمارنده‌ها هر چند ثانیه یک‌بار روی دیسک می‌روند، نه با هر پیام
    (خاموشی هم یک‌بار ذخیره می‌کند، پس چیزی گم نمی‌شود)."""
    global _faq_save_task
    if _faq_save_task is not None and not _faq_save_task.done(): return
    async def _later():
        await asyncio.sleep(delay)
        try: await save_faq()
        except Exception as e: logger.error(f"faq save: {e}")
    _faq_save_task=asyncio.create_task(_later())

# ── مسیر گفتگو (در حافظه) — برای خلاصه‌ای که همکار بالای پیام می‌بیند
trail: dict = {}          # uid → [(زمان, نیت, محصول)]
TRAIL_TTL = 24*3600

def add_trail(uid,iid,product=""):
    now=time.time()
    t=[x for x in trail.get(uid,[]) if now-x[0]<TRAIL_TTL]
    if t and t[-1][1]==iid and t[-1][2]==product: t[-1]=(now,iid,product)
    else: t.append((now,iid,product))
    trail[uid]=t[-8:]

# اسم کوتاهِ هر موضوع، برای جمله‌هایی مثل «دفعه‌ی قبل درباره‌ی … پرسیده بودید»
TOPIC_WORDS = {"i_price":"قیمت","i_stock":"موجودی","i_products":"محصولات",
               "i_android":"گوشی غیر اپل","i_other":"سایر محصولات اپل","i_accessory":"لوازم جانبی",
               "i_condition":"آک یا کارکرده","i_registry":"رجیستری","i_install":"خرید اقساطی",
               "i_payment":"روش پرداخت","i_snapppay":"دیجی‌پی","i_warranty":"گارانتی","i_return":"مهلت تست",
               "i_shipping":"ارسال","i_tradein":"معاوضه","i_software":"خدمات نرم‌افزاری",
               "i_address":"آدرس","i_hours":"ساعت کاری","i_site":"سایت",
               "i_social":"شبکه‌های اجتماعی","i_about":"درباره‌ی فروشگاه","i_notify":"خبرم کن",
               "i_phone":"شماره تماس","i_human":"صحبت با همکار","i_compare":"مقایسه‌ی مدل‌ها",
               "i_specs":"مشخصات فنی","i_advisor":"مشاور خرید","i_help":"راهنما"}

def topic_word(iid):
    if iid in TOPIC_WORDS: return TOPIC_WORDS[iid]
    it=faq_item(iid)
    return re.sub(r"^\W+","",faq_title(it)).strip() if it else ""

def trail_line(uid):
    now=time.time()
    parts=[]
    for _,iid,p in [x for x in trail.get(uid,[]) if now-x[0]<TRAIL_TTL][-5:]:
        w=topic_word(iid)
        if w: parts.append(f"{w} ({p})" if p else w)
    return ("🧠 پرسیده: "+" ← ".join(parts)) if parts else ""

def canon_product(p):
    """«۱۳ پرو» → «آیفون ۱۳ پرو» — فروشگاه تخصصی اپل است."""
    p=(p or "").strip()
    return f"آیفون {p}" if p and p[0] in "۰۱۲۳۴۵۶۷۸۹0123456789" else p

# ── حافظه‌ی ماندگار مشتری (دیتابیس)
# فقط موضوع‌هایی که «علاقه» نشان می‌دهند — «دفعه‌ی قبل آدرس پرسیده بودید»
# حرف بی‌معنی است.
MEM_TOPICS = {"i_price","i_stock","i_install","i_registry","i_condition","i_tradein",
              "i_compare","i_specs","i_advisor","i_accessory","i_payment","i_snapppay","i_warranty",
              "i_shipping","i_software","i_return"}
MEM_MIN_GAP = 12*3600         # «خوش برگشتید» فقط برای کسی که واقعاً رفته و برگشته
MEM_MAX_AGE = 60*86400

async def remember(uid,iid,product=""):
    if iid not in MEM_TOPICS: return
    try:
        # محصول تا وقتی گفتگو ادامه دارد می‌ماند: «قیمت ۱۳ پرو» و بعد «قسطی میشه؟»
        # یعنی خرید اقساطیِ همان ۱۳ پرو
        cutoff=(datetime.now(IRAN_TZ)-timedelta(hours=6)).strftime("%Y-%m-%d %H:%M:%S")
        await db.execute(
            "UPDATE users SET mem_intent=?,mem_at=?,"
            "mem_product=CASE WHEN ?<>'' THEN ? WHEN mem_at>=? THEN mem_product ELSE '' END "
            "WHERE user_id=?",(iid,gregorian_now(),product,product,cutoff,uid))
        await db.commit()
    except Exception as e: logger.debug(f"remember: {e}")

async def recall(uid,any_age=False):
    """حافظه‌ی قابل گفتن: مشتری‌ای که ۱۲ ساعت تا ۶۰ روز پیش چیزی پرسیده و
    هنوز «خوش برگشتید» را برای همان نشنیده."""
    try:
        async with db.execute("SELECT mem_intent,mem_product,mem_at,mem_greet_at,mem_profile "
                              "FROM users WHERE user_id=?",(uid,)) as c:
            r=await c.fetchone()
    except Exception: return None
    if not r or not r[0] or not r[2] or not faq_item(r[0]): return None
    if not any_age:
        try: at=datetime.strptime(r[2],"%Y-%m-%d %H:%M:%S")
        except Exception: return None
        age=(datetime.now(IRAN_TZ).replace(tzinfo=None)-at).total_seconds()
        if age<MEM_MIN_GAP or age>MEM_MAX_AGE: return None
        if r[3] and r[3]>=r[2]: return None
    return {"intent":r[0],"product":r[1] or "","profile":r[4] or ""}

async def mark_recalled(uid):
    try:
        await db.execute("UPDATE users SET mem_greet_at=? WHERE user_id=?",(gregorian_now(),uid))
        await db.commit()
    except Exception as e: logger.debug(f"recalled: {e}")

async def profile_of(uid):
    try:
        async with db.execute("SELECT mem_profile FROM users WHERE user_id=?",(uid,)) as c:
            r=await c.fetchone()
        return (r[0] or "") if r else ""
    except Exception: return ""

def memory_text(mem,name):
    w=topic_word(mem["intent"]); p=mem["product"]
    topic=f"{w} {p}".strip()
    who=f" {name} جان" if name else ""
    return (f"خوش برگشتید{who} 🙂\nدفعه‌ی قبل درباره‌ی «{topic}» پرسیده بودید — "
            "هنوز دنبالشید؟")

def memory_kb():
    return InlineKeyboardMarkup([[InlineKeyboardButton("👍 آره، ادامه بدیم",callback_data="mem_yes"),
                                  InlineKeyboardButton("✨ سؤال تازه دارم",callback_data="mem_new")]])

async def send_memory(msg,user,mem,lead=""):
    name=(user.first_name or "").strip()[:20]
    await msg.reply_text(_join(lead,memory_text(mem,name)),
                         reply_markup=main_menu() if chat_mode() else memory_kb())
    brain_ctx[user.id]={"intent":mem["intent"],"ts":time.time(),"product":mem["product"],
                        "offer":mem["intent"],"offer_ts":time.time(),
                        "offer_product":mem["product"]}
    await mark_recalled(user.id)

# ── لیست انتظار مدل‌ها: «هر وقت ۱۵ پرو مکس اومد خبرم کن»
def _ph(p): return hashlib.sha1(p.encode()).hexdigest()[:8]

async def wl_add(uid,product):
    await db.execute("INSERT OR REPLACE INTO waitlist(user_id,product,ts) VALUES(?,?,?)",
                     (uid,product,gregorian_now()))
    await db.commit()

async def wl_groups():
    async with db.execute("SELECT product,COUNT(*) FROM waitlist GROUP BY product "
                          "ORDER BY COUNT(*) DESC,product") as c:
        return await c.fetchall()

async def wl_users(product):
    async with db.execute("SELECT w.user_id FROM waitlist w LEFT JOIN users u "
                          "ON u.user_id=w.user_id WHERE w.product=? "
                          "AND COALESCE(u.has_left,0)=0 AND COALESCE(u.is_blocked,0)=0",
                          (product,)) as c:
        return [r[0] for r in await c.fetchall()]

async def wl_announce(bot,product):
    """به همه‌ی منتظرهای یک مدل خبر می‌دهد و فهرستشان را پاک می‌کند."""
    sent=0
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("💰 قیمت امروز",callback_data="ai_i_price"),
                              InlineKeyboardButton("🧑‍💼 رزرو با همکار",callback_data="ai_i_human")]])
    for uid in await wl_users(product):
        try:
            await bot.send_message(uid,f"🔔 خبر خوب! <b>{esc(product)}</b> رسید ✨\n"
                                   "برای قیمت و رزرو، همین‌جا پیام بدید یا یکی از این‌ها رو بزنید 👇",
                                   parse_mode="HTML",reply_markup=kb)
            sent+=1
            brain_ctx[uid]={"intent":"i_stock","ts":time.time(),"product":product}
        except Forbidden: await mark_left(uid)
        except Exception as e: logger.warning(f"waitlist → {uid}: {e}")
        await asyncio.sleep(0.05)
    await db.execute("DELETE FROM waitlist WHERE product=?",(product,)); await db.commit()
    return sent

# ── مشاور خرید: چند سؤال کوتاه با دکمه → کارت «مشتری آماده‌ی خرید» برای فروشنده
ADV_STEPS = {
  "c":("دنبال چه محصولی هستید؟",
       [("📱 آیفون","آیفون"),("📲 آیپد","آیپد"),("💻 مک‌بوک","مک‌بوک"),
        ("⌚️ اپل‌واچ","اپل‌واچ"),("🎧 ایرپاد","ایرپاد")]),
  "n":("نو باشه یا کارکرده؟",
       [("✨ آک (نو و پلمب)","آک"),("🔍 کارکرده‌ی تمیز","کارکرده"),("🤷 فرقی نداره","فرقی نداره")]),
  "b":("بودجه‌تون حدوداً چقدره؟",
       [("💰 اقتصادی","اقتصادی"),("⚖️ متوسط","متوسط"),("💎 بهترین مدل","بهترین مدل"),
        ("✍️ مبلغش رو می‌نویسم","?")]),
  "p":("پرداخت چطور باشه؟",[("💵 نقدی","نقدی"),("💳 اقساطی (چک یا طلا)","اقساطی")]),
  "f":("براتون کدوم مهم‌تره؟",
       [("📸 دوربین","دوربین"),("🔋 باتری و صفحه‌ی بزرگ","باتری و صفحه‌ی بزرگ"),
        ("🤏 سایز جمع‌وجور","سایز جمع‌وجور"),("🎮 سرعت و بازی","سرعت و بازی")]),
}
ADV_TIPS = {
  "دوربین":"برای عکاسی، مدل‌های «پرو» به خاطر لنز تله‌فوتو انتخاب بهتری‌ان 📸",
  "باتری و صفحه‌ی بزرگ":"مدل‌های «پرو مکس» و «پلاس» صفحه و باتری بزرگ‌تری دارن 🔋",
  "سایز جمع‌وجور":"اگه گوشی جمع‌وجور می‌خواید، مدل‌های ۶٫۱ اینچی و «مینی» راحت‌ترن 🤏",
  "سرعت و بازی":"برای بازی، مدل‌های «پرو» با صفحه‌ی ۱۲۰ هرتز و تراشه‌ی جدیدتر عالی‌ان 🎮",
}
# ── بار کردن دوباره‌ی دانش مشترک (فقط وقتی KNOWLEDGE_DIR هست، یعنی ربات بله)
def _shared_loaders():
    return {FAQ_FILE:load_faq, LEARN_FILE:load_learn, DATA_FILE:load_data, WORKHOURS_FILE:load_workhours,
            MENU_FILE:load_menu, PLACES_FILE:load_places, PAGES_FILE:load_pages, BUTTONS_FILE:load_buttons}

def _mtime(p):
    try: return os.stat(p).st_mtime
    except OSError: return 0

async def shared_reload(seen):
    """فایل‌های دانش مشترکی که از دفعه‌ی قبل عوض شده‌اند دوباره بار می‌شوند. JSON نیمه‌کاره یا خراب نادیده
    گرفته می‌شود تا دانش فعلی پاک نشود. خروجی: فهرست فایل‌های بارشده."""
    done=[]
    for path,loader in _shared_loaders().items():
        m=_mtime(path)
        if not m or seen.get(path)==m: continue
        try:
            with open(path,encoding="utf-8") as f: json.load(f)
        except Exception: continue
        seen[path]=m
        try: await loader(); done.append(os.path.basename(path))
        except Exception as e: logger.error(f"shared reload {path}: {e}")
    return done

async def _shared_loop():
    seen={p:_mtime(p) for p in _shared_loaders()}
    while True:
        await asyncio.sleep(60)
        try:
            d=await shared_reload(seen)
            if d: logger.info("دانش مشترک تازه شد: "+"، ".join(d))
        except Exception as e: logger.error(f"shared loop: {e}")

# ── عملکرد تیم و هشدار انتظار (۲۸ آبان ۱۴۰۵)
_sla_sent: set = set()      # (uid, open_msg_at) که هشدارش رفته

async def staff_report(days=7):
    """[(برچسب مدیر, تعداد جواب, میانه‌ی انتظار به ثانیه یا None)] — پرکارترین اول."""
    async with db.execute("SELECT admin_id,wait_sec FROM staff_replies WHERE ts>=?",
                          ((datetime.now(IRAN_TZ)-timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),)) as c:
        rows=await c.fetchall()
    by={}
    for aid,w in rows: by.setdefault(aid,[]).append(w)
    out=[]
    for aid,ws in sorted(by.items(),key=lambda x:-len(x[1])):
        waits=sorted(w for w in ws if w is not None)
        out.append((await admin_label(aid),len(ws),waits[len(waits)//2] if waits else None))
    return out

def wait_text(sec):
    if sec is None: return "—"
    if sec<90: return "زیر ۲ دقیقه"
    if sec<3600: return f"{to_fa(round(sec/60))} دقیقه"
    return f"{to_fa(round(sec/3600,1))} ساعت"

def staff_lines(rep):
    return [f"• {esc(lbl)}: {to_fa(n)} جواب · میانه‌ی انتظار {wait_text(w)}" for lbl,n,w in rep]

async def sla_due(now=None):
    """پیام‌های بی‌جوابی که از سقف انتظار گذشته‌اند و هشدارشان هنوز نرفته (فقط در ساعت کاری)."""
    lim=int(get_setting("sla_min") or 0)
    if lim<=0: return []
    now=now or datetime.now(IRAN_TZ)
    async with db.execute("SELECT user_id,first_name,open_msg_at FROM users WHERE COALESCE(open_msg_at,'')<>'' "
                          "AND reminded=0 AND open_msg_at<? AND open_msg_at>?",
                          ((now-timedelta(minutes=lim)).strftime("%Y-%m-%d %H:%M:%S"),
                           (now-timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"))) as c:
        rows=await c.fetchall()
    return [r for r in rows if (r[0],r[2]) not in _sla_sent]

async def _sla_loop(bot):
    await asyncio.sleep(150)
    while True:
        try:
            if is_open():
                for uid,fn,at in ([] if support_group() and not IS_BALE else await sla_due()):      # در گروه، کارت انتظار (desk_tick)
                    _sla_sent.add((uid,at))
                    txt=f"{desk.RLM}⏱ {desk.FSI}{fn or uid}{desk.PDI}: {to_fa(get_setting('sla_min'))} دقیقه منتظر جواب است."
                    tid=await topic_of(uid) if support_group() else 0
                    if tid:
                        try: await bot.send_message(support_group(),txt,message_thread_id=tid)
                        except Exception as e: logger.debug(f"sla topic {uid}: {e}")
                    else:
                        for aid in admin_ids():
                            mid=await thread_last_msg(aid,uid)
                            try: await bot.send_message(aid,txt,reply_to_message_id=mid)
                            except Exception as e: logger.debug(f"sla {aid}: {e}")
            if len(_sla_sent)>2000: _sla_sent.clear()
        except Exception as e: logger.error(f"sla loop: {e}")
        await asyncio.sleep(180)

async def cmd_staff(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/staff — عملکرد تیم در ۷ روز. /sla ۲۰ — سقف انتظار (دقیقه؛ ۰ = خاموش)."""
    if not is_admin(update.effective_user.id): return
    rep=await staff_report(7)
    lim=int(get_setting("sla_min") or 0)
    head=f"<b>👥 عملکرد تیم — ۷ روز</b>\n{HR}\n"
    body="\n".join(staff_lines(rep)) or "هنوز جوابی از تیم ثبت نشده."
    await update.message.reply_text(head+body+f"\n{HR}\n⏱ هشدار انتظار: "+
                                    (f"بعد از {to_fa(lim)} دقیقه در ساعت کاری" if lim else "خاموش")+
                                    "\nتغییر: /sla ۲۰ (۰ = خاموش)",parse_mode="HTML")

async def cmd_sla(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id): return
    a=" ".join(ctx.args or []).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹","0123456789"))
    if not a.isdigit() or int(a)>600:
        return await update.message.reply_text("مثال: /sla ۲۰  (دقیقه؛ ۰ یعنی خاموش)")
    settings["sla_min"]=int(a); await save_settings()
    await update.message.reply_text("✅ "+(f"هشدار بعد از {to_fa(int(a))} دقیقه انتظار" if int(a) else "هشدار انتظار خاموش شد"))

# ── باشگاه مشتری و دعوت از دوستان (۲۸ آبان ۱۴۰۵): لینک اختصاصی t.me/<bot>?start=ref_<uid>.
# ربات جایزه‌ای نمی‌سازد؛ متن جایزه را فقط مالک با /refreward می‌نویسد (خالی = بی ذکر جایزه).
_REF_RE = re.compile(r"^ref_?(\d{3,15})$")

async def ref_record(bot,user,src):
    """کاربر تازه با لینک دعوت آمد: معرف ثبت و به خودش خبر داده می‌شود. شناسه‌ی معرف یا None."""
    m=_REF_RE.match(src or "")
    if not m or not get_setting("referral"): return None
    rid=int(m.group(1))
    if rid==user.id: return None
    async with db.execute("SELECT 1 FROM users WHERE user_id=?",(rid,)) as c:
        if not await c.fetchone(): return None
    cur=await db.execute("INSERT OR IGNORE INTO referrals(user_id,referrer,ts) VALUES(?,?,datetime('now','localtime'))",(user.id,rid))
    await db.commit()
    if not cur.rowcount: return None
    n=await ref_count(rid)
    try:
        await bot.send_message(rid,f"🎉 {(user.first_name or 'یکی از دوستاتون')[:20]} با لینک دعوت شما به {SHOP_NAME} اومد!\n"
                                   f"تا حالا {to_fa(n)} نفر رو آوردید 🙏",reply_markup=main_menu())
    except Exception as e: logger.debug(f"ref notify {rid}: {e}")
    return rid

async def ref_count(uid):
    return await _cnt("SELECT COUNT(*) FROM referrals WHERE referrer=?",(uid,))

async def ref_of(uid):
    async with db.execute("SELECT referrer FROM referrals WHERE user_id=?",(uid,)) as c:
        r=await c.fetchone()
    return r[0] if r else None

async def ref_text(uid,username):
    if not get_setting("referral") or not username:
        return "برای معرفی دوستان، کافیه آیدی همین ربات رو براشون بفرستید 🙏"
    n=await ref_count(uid); reward=(settings.get("ref_reward") or "").strip()
    out=[f"🎁 <b>باشگاه مشتریان {esc(SHOP_NAME)}</b>",
         "این لینک مخصوص شماست؛ برای دوستاتون بفرستید:",
         f"https://{LINK_HOST}/{esc(username)}?start=ref_{uid}"]
    if reward: out += ["",esc(reward)]
    out += ["",f"👥 تا حالا {to_fa(n)} نفر با لینک شما اومدن." if n else "👥 هنوز کسی با لینک شما نیومده."]
    return "\n".join(out)

async def ref_top(days=30,limit=5):
    async with db.execute("SELECT r.referrer,u.first_name,COUNT(*) n FROM referrals r LEFT JOIN users u ON u.user_id=r.referrer "
                          "WHERE r.ts>=datetime('now',?,'localtime') GROUP BY r.referrer ORDER BY n DESC LIMIT ?",
                          (f"-{days} days",limit)) as c:
        return await c.fetchall()

async def cmd_invite(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    await save_user(update.effective_user)
    await update.message.reply_text(await ref_text(update.effective_user.id,ctx.bot.username or ""),
                                    parse_mode="HTML",disable_web_page_preview=True,reply_markup=main_menu())

async def cmd_refreward(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/refreward متن جایزه — فقط مالک. «/refreward -» پاکش می‌کند."""
    if not is_owner(update.effective_user.id): return
    t=" ".join(ctx.args or []).strip()
    if not t:
        cur=settings.get("ref_reward") or "— (بی ذکر جایزه)"
        top=await ref_top()
        lines=[f"{to_fa(n)} نفر — {esc(name or '—')} (<code>{rid}</code>)" for rid,name,n in top]
        return await update.message.reply_text(f"🎁 متن جایزه‌ی فعلی:\n{esc(cur)}\n\nبرای تغییر: /refreward متن\nبرای پاک کردن: /refreward -"
                                               +("\n\n🏆 بیشترین دعوت (۳۰ روز):\n"+"\n".join(lines) if lines else ""),parse_mode="HTML")
    settings["ref_reward"]="" if t=="-" else t[:300]; await save_settings()
    await update.message.reply_text("✅ ذخیره شد.")

# ── رزرو بازدید حضوری (۲۸ آبان ۱۴۰۵): روز و ساعت از برنامه‌ی کاری، کارت برای همکار، یادآوری یک ساعت قبل
VISIT_DAYS = 3            # چند روزِ باز آینده پیشنهاد شود
VISIT_LEAD = 3600         # امروز: دست‌کم یک ساعت بعد
VISIT_REMIND = 3600       # یادآوری یک ساعت قبل

def visit_slots(day,off,now):
    """ساعت‌های رُند داخل شیفت‌های یک روز (آخرین ساعت شیفت پیشنهاد نمی‌شود)."""
    out=[]
    for sh in day.get("shifts",[]):
        if not valid_shift(sh) or sh["from"]>sh["to"]: continue
        h=int(sh["from"][:2])+(1 if sh["from"][3:]!="00" else 0)
        end=int(sh["to"][:2])
        while h<end:
            t=(now+timedelta(days=off)).replace(hour=h,minute=0,second=0,microsecond=0)
            if t.timestamp()-now.timestamp()>=VISIT_LEAD: out.append(f"{h:02d}:00")
            h+=1
    return sorted(set(out))[:10]

def visit_days(now=None):
    """[(off, برچسب, [ساعت‌ها])] برای نزدیک‌ترین روزهای باز. بی برنامه‌ی کاری یا با رزرو خاموش: []."""
    if not get_setting("visits") or not get_setting("store_open") or not workhours.get("enabled",True): return []
    now=now or datetime.now(IRAN_TZ); sched=workhours.get("schedule",{}); out=[]
    for off in range(0,8):
        j=jdatetime.datetime.fromgregorian(datetime=now+timedelta(days=off))
        day=sched.get(str(j.weekday()),{})
        if not day.get("open",False): continue
        sl=visit_slots(day,off,now)
        if not sl: continue
        when="امروز" if off==0 else "فردا" if off==1 else DAY_FA.get(str(j.weekday()),"")
        out.append((off,f"{when} {to_fa(j.day)} {MONTH_FA[j.month]}",sl))
        if len(out)>=VISIT_DAYS: break
    return out

async def visit_upcoming(uid):
    async with db.execute("SELECT id,at FROM visits WHERE user_id=? AND status='ok' AND at>=? ORDER BY at LIMIT 1",
                          (uid,datetime.now(IRAN_TZ).strftime("%Y-%m-%d %H:%M"))) as c:
        return await c.fetchone()

def visit_label(at):
    d=datetime.strptime(at,"%Y-%m-%d %H:%M"); j=jdatetime.datetime.fromgregorian(datetime=d)
    return f"{DAY_FA.get(str(j.weekday()),'')} {to_fa(j.day)} {MONTH_FA[j.month]} ساعت {to_fa(at[11:])}"

async def visit_callback(query,bot,data):
    user=query.from_user; msg=query.message
    if data=="vis_go":
        days=visit_days()
        if not days:
            return await msg.reply_text("الان زمان آزادی برای رزرو نداریم؛ لطفاً بعداً دوباره سر بزنید 🙏",reply_markup=main_menu())
        cur=await visit_upcoming(user.id)
        head=(f"🗓 الان برای <b>{esc(visit_label(cur[1]))}</b> رزرو دارید. اگه روز دیگه‌ای رو انتخاب کنید، رزرو قبلی عوض می‌شه.\n\n"
              if cur else "🗓 ")+"کدوم روز تشریف میارید؟"
        kb=[[InlineKeyboardButton(lbl,callback_data=f"vis_d{off}")] for off,lbl,_ in days]
        if cur: kb.append([InlineKeyboardButton("❌ لغو رزرو فعلی",callback_data="vis_x")])
        return await msg.reply_text(head,parse_mode="HTML",reply_markup=InlineKeyboardMarkup(kb))
    if data.startswith("vis_d") and data[5:].isdigit():
        d=next((x for x in visit_days() if x[0]==int(data[5:])),None)
        if not d: return await msg.reply_text("این روز دیگه وقت آزاد نداره؛ لطفاً روز دیگه‌ای انتخاب کنید.",reply_markup=main_menu())
        btns=[InlineKeyboardButton(to_fa(t),callback_data=f"vis_t{d[0]}_{t.replace(':','')}") for t in d[2]]
        kb=[btns[i:i+3] for i in range(0,len(btns),3)]
        try: await msg.edit_text(f"🗓 {d[1]} — چه ساعتی؟",reply_markup=InlineKeyboardMarkup(kb))
        except Exception: await msg.reply_text(f"🗓 {d[1]} — چه ساعتی؟",reply_markup=InlineKeyboardMarkup(kb))
        return
    m=re.fullmatch(r"vis_t(\d)_(\d{4})",data)
    if m:
        off,t=int(m.group(1)),m.group(2)[:2]+":"+m.group(2)[2:]
        d=next((x for x in visit_days() if x[0]==off),None)
        if not d or t not in d[2]:
            return await msg.reply_text("این ساعت دیگه آزاد نیست؛ لطفاً دوباره انتخاب کنید 🙏",reply_markup=main_menu())
        at=(datetime.now(IRAN_TZ)+timedelta(days=off)).strftime("%Y-%m-%d ")+t
        old=await visit_upcoming(user.id)
        await db.execute("UPDATE visits SET status='moved' WHERE user_id=? AND status='ok'",(user.id,))
        await db.execute("INSERT INTO visits(user_id,at,ts) VALUES(?,?,datetime('now','localtime'))",(user.id,at))
        await db.commit()
        try: await msg.edit_reply_markup(reply_markup=None)
        except Exception: pass
        lbl=visit_label(at)
        await msg.reply_text(f"✅ رزرو شد: <b>{esc(lbl)}</b>\nمنتظرتون هستیم 🌸 یک ساعت قبل یادآوری می‌کنم.\n"
                             "اگه برنامه‌تون عوض شد، از «📍 آدرس و ساعت» ← «🗓 رزرو زمان بازدید» عوضش کنید.",
                             parse_mode="HTML",reply_markup=main_menu())
        _bg(record_event(user.id,"vis"),"ev visit")
        await notify_handoff(bot,user,why="رزرو بازدید حضوری"+(" (تغییر زمان)" if old else ""),icon="🗓",
                             extra=f"⏰ {lbl}"+(f"\n(قبلی: {visit_label(old[1])})" if old else ""))
        return
    if data=="vis_x":
        cur=await visit_upcoming(user.id)
        if not cur: return await msg.reply_text("رزرو فعالی ندارید 🙂",reply_markup=main_menu())
        await db.execute("UPDATE visits SET status='cancel' WHERE id=?",(cur[0],)); await db.commit()
        await msg.reply_text("رزروتون لغو شد. هر وقت خواستید دوباره رزرو کنید 🙏",reply_markup=main_menu())
        await notify_handoff(bot,user,why="لغو رزرو بازدید",icon="🗓",extra=f"⏰ {visit_label(cur[1])}")

async def visits_due(now=None):
    """رزروهایی که تا یک ساعت دیگر می‌رسند و هنوز یادآوری نگرفته‌اند."""
    now=now or datetime.now(IRAN_TZ)
    lo=now.strftime("%Y-%m-%d %H:%M"); hi=(now+timedelta(seconds=VISIT_REMIND)).strftime("%Y-%m-%d %H:%M")
    async with db.execute("SELECT id,user_id,at FROM visits WHERE status='ok' AND reminded=0 AND at>? AND at<=?",(lo,hi)) as c:
        return await c.fetchall()

async def visits_today(now=None):
    now=now or datetime.now(IRAN_TZ); d=now.strftime("%Y-%m-%d")
    async with db.execute("SELECT v.at,u.first_name FROM visits v LEFT JOIN users u ON u.user_id=v.user_id "
                          "WHERE v.status='ok' AND v.at LIKE ? ORDER BY v.at",(d+"%",)) as c:
        return await c.fetchall()

async def _visit_loop(bot):
    await asyncio.sleep(60)
    while True:
        try:
            for vid,uid,at in await visits_due():
                await db.execute("UPDATE visits SET reminded=1 WHERE id=?",(vid,)); await db.commit()
                try:
                    await bot.send_message(uid,f"⏰ یادآوری: امروز ساعت {to_fa(at[11:])} منتظرتون هستیم 🌸\n"
                                               "آدرس و مسیر از «📍 آدرس و ساعت».",reply_markup=main_menu())
                except Forbidden: await mark_left(uid)
                except Exception as e: logger.warning(f"visit remind → {uid}: {e}")
        except Exception as e: logger.error(f"visit loop: {e}")
        await asyncio.sleep(300)

# ── کارشناسی معاوضه (۲۸ آبان ۱۴۰۵): سه سؤال کوتاه، بعد یک کارت کامل برای همکار. ربات قیمت نمی‌دهد.
ti_state: dict = {}      # uid → {"ts","step","a":[]}
TI_TTL = 15*60
TI_STEPS = (("مدل و حافظه","📱 مدل و حافظه‌ی گوشی‌تون چیه؟ (مثلاً «۱۳ پرو ۲۵۶»)"),
            ("سلامت باتری","🔋 سلامت باتری چند درصده؟ (تنظیمات ← باتری ← سلامت باتری؛ اگه نمی‌دونید بنویسید «نمی‌دونم»)"),
            ("وضعیت ظاهری","✨ وضعیت ظاهری و فنی چطوره؟"))
TI_COND = ("سالم و تمیز","خط و خش جزئی","شکستگی یا تعمیرشده")

async def ti_answer(msg,user,bot,st,value):
    st["a"].append(str(value).strip()[:120]); st["step"]+=1; st["ts"]=time.time()
    if st["step"]<len(TI_STEPS):
        kb=(InlineKeyboardMarkup([[InlineKeyboardButton(t,callback_data=f"ti_c{i}")] for i,t in enumerate(TI_COND)])
            if st["step"]==2 else main_menu())
        await msg.reply_text(TI_STEPS[st["step"]][1],reply_markup=kb)
        return
    ti_state.pop(user.id,None)
    est=ti_estimate(st)
    if est:
        await msg.reply_text(f"ممنون 🙏\n💡 تخمین اولیه برای گوشی شما: <b>{tradein.fmt_m(est[0])} تا {tradein.fmt_m(est[1])} تومان</b>.\n"
                             "این فقط برآورد از روی اطلاعاتیه که دادید؛ قیمت قطعی بعد از کارشناسی حضوری گوشی گفته می‌شه. "
                             "اطلاعات رو به همکارم هم دادم تا هماهنگ کنه.",parse_mode="HTML",reply_markup=main_menu())
    else:
        await msg.reply_text("ممنون 🙏 اطلاعات گوشی‌تون رو به همکارم دادم؛ قیمت رو بعد از بررسی همین‌جا بهتون می‌گه.",
                             reply_markup=main_menu())
    lines="\n".join(f"• {TI_STEPS[i][0]}: {a}" for i,a in enumerate(st["a"]))
    if est: lines+=f"\n• تخمین ربات به مشتری: {tradein.fmt_m(est[0])} تا {tradein.fmt_m(est[1])}"
    if st.get("parts"): lines+="\n• ⚠️ پیام قطعه در تنظیمات: "+"، ".join(st["parts"])
    await notify_handoff(bot,user,why="درخواست ارزیابی گوشی برای معاوضه یا فروش",icon="🔄",extra=lines)
    try: await mark_open(user.id)
    except Exception: pass
    set_human(user.id,bot)

def ti_model(text):
    """«۱۳ پرو ۲۵۶» ← («13 pro», «256»)."""
    q=catalog.parse(text or "")
    return q.get("model"),(q.get("storage") if q.get("storage")!="ترا" else "1024")

def ti_estimate(st):
    """تخمین با جدول صاحب فروشگاه (tradein)؛ None اگر جدول این گوشی کامل نیست."""
    a=st.get("a") or []
    if len(a)<3: return None
    model,storage=ti_model(a[0])
    cond=TI_COND.index(a[2]) if a[2] in TI_COND else None
    return tradein.estimate(tradein_cfg(),model,storage,tradein.battery_of(a[1]),cond)

def tradein_cfg():
    """جدول کارشناسی: ربات تلگرام از تنظیمات خودش؛ بله از همان جدول تلگرام (یک جا وارد می‌شود)."""
    if KNOWLEDGE_DIR:
        try:
            with open(os.path.join(KNOWLEDGE_DIR,"settings.json"),encoding="utf-8") as f:
                v=json.load(f).get("tradein")
            if v: return v
        except (OSError,ValueError): pass
    return settings.get("tradein")

async def ti_photo(msg,user,bot,st):
    """اسکرین‌شات «درباره‌ی گوشی» یا «سلامت باتری» در میانه‌ی کارشناسی ← پر شدن جواب‌ها. False اگر خوانده نشد."""
    try:
        f=await bot.get_file(msg.photo[-1].file_id); data=await f.download_as_bytearray()
    except Exception as e:
        logger.warning(f"ti photo: {e}"); return False
    info=await core_vision_phone(data)
    if not info: return False
    got=[]
    if st["step"]==0 and (info.get("model") or info.get("storage_gb")):
        m=catalog.parse(info.get("model") or "")
        model=(specs.name_of(m["model"]) if m.get("model") else (info.get("model") or ""))
        val=" ".join(x for x in (model,(f"{info['storage_gb']} گیگ" if info.get("storage_gb") else "")) if x)
        got.append(f"📱 {val}")
        if info.get("battery"):
            st["a"].append(val); st["step"]=1
            got.append(f"🔋 سلامت باتری {to_fa(info['battery'])}٪")
            if info.get("parts"): st["parts"]=info["parts"]
            await msg.reply_text("از اسکرین‌شات خوندم:\n"+"\n".join(got),reply_markup=main_menu())
            await ti_answer(msg,user,bot,st,f"{info['battery']}٪")
            return True
        await msg.reply_text("از اسکرین‌شات خوندم:\n"+"\n".join(got),reply_markup=main_menu())
        await ti_answer(msg,user,bot,st,val)
        return True
    if st["step"]==1 and info.get("battery"):
        if info.get("parts"): st["parts"]=info["parts"]
        await msg.reply_text(f"از اسکرین‌شات خوندم: 🔋 سلامت باتری {to_fa(info['battery'])}٪",reply_markup=main_menu())
        await ti_answer(msg,user,bot,st,f"{info['battery']}٪")
        return True
    return False

async def cmd_tradein(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/tradein — جدول قیمت پایه و کسرهای کارشناسی معاوضه (فقط مدیر)."""
    if not is_admin(update.effective_user.id): return
    if KNOWLEDGE_DIR:
        return await update.message.reply_text("جدول کارشناسی را در ربات تلگرام وارد کنید؛ بله از همان استفاده می‌کند.\n\n"
                                               +tradein.table_text(tradein_cfg()),parse_mode="HTML")
    a=list(getattr(ctx,"args",None) or [])
    cfg,note=tradein.apply_cmd(settings.get("tradein"),a,ti_model)
    if a and note.startswith(("✅","🗑")):
        settings["tradein"]=cfg; await save_settings()
    await update.message.reply_text(_join(note,tradein.table_text(settings.get("tradein"))),parse_mode="HTML")

async def ti_typed(msg,user,bot,st,text):
    """جواب تایپی مشتری به سؤال کارشناسی. اگر سؤال دیگری پرسید (نیت روشن دیگر)، کارشناسی کنار می‌رود."""
    it,sc=brain.match(text,brain_intents())
    if it is not None and it.get("id")!="i_tradein" and sc>=1.0 and st["step"]!=0:
        ti_state.pop(user.id,None); return False
    await ti_answer(msg,user,bot,st,text)
    return True

adv_state: dict = {}     # uid → {"ts","dry","await",…جواب‌ها}
ADV_TTL = 30*60

def _adv_done(st):
    return sum(1 for k in ("c","n","b","p","f") if k in st and not (k=="c" and st.get("c_auto")))

def _adv_next(st):
    for k in ("c","n","b","p"):
        if k not in st: return k
    if st.get("c")=="آیفون" and "f" not in st: return "f"
    return None

# کلمه‌هایی که مشتری برای هر گزینه تایپ می‌کند
ADV_TYPED = {
  "c":[("آیفون",("ایفون","iphone","گوشی")),("آیپد",("ایپد","ipad","تبلت")),
       ("مک‌بوک",("مکبوک","مک","لپتاپ","لپ","macbook","mac")),("اپل‌واچ",("واچ","ساعت","watch")),
       ("ایرپاد",("ایرپاد","هندزفری","airpods","ایرپادز"))],
  "n":[("آک",("اک","نو","پلمب","اکبند")),("کارکرده",("کارکرده","کار","استوک","دست","دوم")),
       ("فرقی نداره",("فرقی","فرق","هردو","هر","مهم"))],
  "b":[("اقتصادی",("اقتصادی","ارزون","ارزان","ارزونتر")),("متوسط",("متوسط","معمولی","وسط")),
       ("بهترین مدل",("بهترین","گرون","گران","پرچمدار","بالاترین"))],
  "p":[("نقدی",("نقد","نقدی","کارتی","یکجا")),("اقساطی",("قسط","اقساط","قسطی","اقساطی","چک","طلا"))],
  "f":[("دوربین",("دوربین","عکس","عکاسی","فیلم")),("باتری و صفحه‌ی بزرگ",("باتری","شارژ","بزرگ")),
       ("سایز جمع‌وجور",("کوچیک","کوچک","جمع","جمعوجور","سبک")),
       ("سرعت و بازی",("سرعت","بازی","گیم","سریع","پردازنده"))],
}
_ADV_CANCEL = {"بیخیال","لغو","ولش","نمیخوام","کنسل","انصراف"}

def adv_match(step,text):
    toks=set(brain.tokens(text))
    for val,words in ADV_TYPED.get(step,()):
        if any(w in toks or any(t.startswith(w) and len(w)>=3 for t in toks) for w in words):
            return val
    if step=="b" and (re.search(r"\d",brain.norm(text)) or toks & {"میلیون","تومن","تومان","هزار"}):
        return _fit(text.strip(),40)
    return None

async def adv_typed(msg,user,bot,st,text,a):
    """جوابِ تایپیِ مرحله‌ی فعلیِ مشاور خرید. False یعنی مشتری موضوع را عوض کرد."""
    if set(brain.tokens(text)) & _ADV_CANCEL:
        adv_state.pop(user.id,None)
        await msg.reply_text("باشه 🙂 هر وقت خواستید بگید «کمکم کن انتخاب کنم».",reply_markup=main_menu())
        return True
    step="b" if st.get("await")=="budget" else _adv_next(st)
    if not step: return False
    val=adv_match(step,text) if step!="b" or st.get("await")!="budget" else _fit(text.strip(),40)
    if val:
        await adv_step(msg,user,bot,choice=(step,val)); return True
    if a["intent"] and a["intent"].get("id")!="i_advisor":
        adv_state.pop(user.id,None); return False   # سؤال دیگری پرسید — مشاور کنار می‌رود
    done=_adv_done(st)
    await msg.reply_text("متوجه نشدم 🙂")
    await _adv_ask(msg,step,done+1)
    return True

def _or_list(xs):
    return xs[0] if len(xs)==1 else "، ".join(xs[:-1])+" یا "+xs[-1]

async def _adv_ask(msg,step,num):
    q,opts=ADV_STEPS[step]
    if chat_mode():
        names=[re.sub(r"^\W+","",t).split(" (")[0] for t,v in opts if v!="?"]
        extra=" — یا مبلغش رو بنویسید" if step=="b" else ""
        await msg.reply_text(f"{to_fa(num)}) {q}\n{_or_list(names)}؟{extra}",reply_markup=main_menu())
        return
    rows=[[InlineKeyboardButton(t,callback_data=f"adv_{step}_{i}")] for i,(t,_) in enumerate(opts)]
    await msg.reply_text(f"{to_fa(num)}) {q}",reply_markup=InlineKeyboardMarkup(rows))

def adv_profile(st):
    parts=[st.get("c",""),st.get("n","")]
    if st.get("b"): parts.append(f"بودجه: {st['b']}")
    parts.append(st.get("p",""))
    if st.get("f"): parts.append(f"اولویت: {st['f']}")
    return " · ".join(x for x in parts if x)

async def adv_start(msg,user,dry=False,lead=""):
    # فعلاً فقط آیفون می‌فروشیم — سؤال «چه محصولی؟» لازم نیست
    adv_state[user.id]={"ts":time.time(),"dry":dry,"c":"آیفون","c_auto":True}
    await msg.reply_text(_join(lead,"🎯 بذارید کمکتون کنم بهترین انتخاب رو بکنید — "
                               "فقط چند سؤال کوتاه، با یک تپ."),reply_markup=main_menu())
    await _adv_ask(msg,_adv_next(adv_state[user.id]),1)

async def adv_step(msg,user,bot,step=None,idx=None,typed=None,choice=None):
    """جواب یک مرحله (دکمه یا بودجه‌ی تایپ‌شده) → سؤال بعدی یا جمع‌بندی."""
    st=adv_state.get(user.id)
    if not st or time.time()-st["ts"]>ADV_TTL:
        adv_state.pop(user.id,None)
        await msg.reply_text("این گفتگو قدیمی شده 🙏 برای شروع دوباره بنویسید «کمکم کن انتخاب کنم».",
                             reply_markup=main_menu())
        return
    if typed is not None:
        st["b"]=_fit(typed.strip(),40); st.pop("await",None)
    elif choice is not None:
        st[choice[0]]=choice[1]; st.pop("await",None)
    else:
        if step not in ADV_STEPS or step!=_adv_next(st): return
        opts=ADV_STEPS[step][1]
        if not (0<=idx<len(opts)): return
        val=opts[idx][1]
        if val=="?":
            st["await"]="budget"; st["ts"]=time.time()
            await msg.reply_text("مبلغ تقریبی بودجه‌تون رو بنویسید ✍️ (مثلاً «۴۰ میلیون»)")
            return
        st[step]=val
    st["ts"]=time.time()
    nxt=_adv_next(st)
    if nxt:
        done=_adv_done(st)
        await _adv_ask(msg,nxt,done+1); return
    await adv_finish(msg,user,bot,st)

async def adv_finish(msg,user,bot,st):
    adv_state.pop(user.id,None)
    prof=adv_profile(st)
    tip=ADV_TIPS.get(st.get("f",""),"")
    picks=catalog.suggest(st) if catalog.fresh() else []
    await msg.reply_text(_join("عالیه، ممنون 🙌 خلاصه‌ی نیازتون:",f"🎯 {prof}",tip,
                               "" if picks else "همکارم با توجه به موجودی امروز، بهترین گزینه‌ها رو "
                               "همین‌جا براتون می‌فرسته 🙏"),reply_markup=main_menu())
    if picks:
        await msg.reply_text(catalog.list_html(picks,"📱 از موجودی امروز اینا به نیازتون می‌خوره:",
                                               "همکارم هم همین‌جا راهنماییتون می‌کنه 🙏"),
                             parse_mode="HTML",disable_web_page_preview=True,reply_markup=main_menu())
    if st.get("dry"):
        await msg.reply_text("🧪 (حالت آزمایش: کارت «مشتری آماده‌ی خرید» برای همکارها فرستاده می‌شد)")
        return
    uid=user.id
    try:
        await db.execute("UPDATE users SET mem_profile=? WHERE user_id=?",(prof,uid)); await db.commit()
    except Exception as e: logger.debug(f"profile: {e}")
    add_trail(uid,"i_advisor"); await remember(uid,"i_advisor","")
    await notify_handoff(bot,user,why="مشتری آماده‌ی خرید — مشاور خرید",
                         icon="🎯",extra=f"🎯 نیاز: {prof}"+
                         (f"\n📱 پیشنهاد ربات: {'، '.join(x['name'] for x in picks)}" if picks else ""))
    # ربات ساکت نمی‌شود: مشتری ممکن است همین حالا قیمت یا اقساط بپرسد. با اولین جواب همکار
    # در تاپیک، گفتگو خودش دست همکار می‌شود.

# ── «منظورتون کدومه؟»
DYM_TTL = 30*60

class _StoredMsg:
    """پیامی که قبلاً آمده و حالا باید فوروارد شود (بعد از «هیچکدوم»)."""
    def __init__(self,reply_to,chat_id,message_id,text):
        self._r=reply_to; self.chat_id=chat_id; self.message_id=message_id; self.text=text
        self.caption=None
    async def reply_text(self,*a,**k): return await self._r.reply_text(*a,**k)

_NONE_WORDS = {"هیچکدوم","هیچ کدوم","هیچکدام","هیچ کدام","هیچکدومش","هیچی","هیچ‌کدوم"}
_ORDINALS = ({"اولی","اول","اولیه","1","یک","یکی"},{"دومی","دوم","2","دو"})

async def dym_typed(update,ctx,user,d,text,a,tags,dry=False):
    """مشتری به «منظورتون … یا …؟» با نوشتن جواب داد."""
    msg=update.message; uid=user.id
    t=brain.norm(text)
    c=brain_ctx.get(uid) or {}
    pick=None
    if t in {brain.norm(x) for x in _NONE_WORDS} or ("no" in tags and not a["rest"]):
        c.pop("dym",None)
        if dry:
            await msg.reply_text("🧪 (حالت آزمایش: پیام برای همکار فرستاده می‌شد)"); return True
        shim=_StoredMsg(msg,d["chat"],d["mid"],d["text"])
        await forward_to_admin(types.SimpleNamespace(message=shim,effective_user=user,effective_message=shim),
                               ctx,count=False,ack_lead="چشم 🙏 سؤالتون رو به همکارم دادم.")
        return True
    if "yes" in tags and not a["rest"] and len(d["ids"])==1: pick=d["ids"][0]
    if not pick and a["intent"] and a["intent"]["id"] in d["ids"]: pick=a["intent"]["id"]
    if not pick:
        for i,words in enumerate(_ORDINALS):
            if i<len(d["ids"]) and t in words: pick=d["ids"][i]
    if not pick:
        for i in d["ids"]:
            w=brain.norm(topic_word(i))
            if w and (w in t or t in w) and len(t)>=2: pick=i; break
    if not pick:
        c.pop("dym",None); return False          # موضوع را عوض کرده — مسیر عادی
    c.pop("dym",None)
    it=faq_item(pick)
    if not it: return False
    await _typing(ctx.bot,msg.chat_id)
    await run_intent(msg,it,user,ctx.bot,dry=dry,text=d["text"],product=brain.product(d["text"]))
    if not dry:
        if await learn_vote(d["text"],pick,uid,"dym"):
            await unmatched_remove(d["text"])
        shim=_StoredMsg(msg,d["chat"],d["mid"],d["text"])
        upd=types.SimpleNamespace(message=shim,effective_user=user,effective_message=shim)
        if (it.get("action") or "")=="human": await forward_to_admin(upd,ctx,ack=False,count=False)
        elif get_setting("ai_cc_admin"): _bg(forward_to_admin(upd,ctx,auto=it,count=False),"cc admin")
    return True

# ════════════════════════════════════════════════
#  یادگیری خودکار
# ════════════════════════════════════════════════
# دستیار از سه منبع یاد می‌گیرد و هر چه یاد گرفته در پنل «🎓 یادگیری» با
# یک تپ قابل پس‌گرفتن است:
#   admin — مدیر به سؤالی با #کلیدواژه جواب داد → همان لحظه
#   dym   — مشتری در «منظورتون کدومه؟» یکی را انتخاب کرد → همان لحظه
#   click — مشتری بعد از سؤالِ نافهمیده، خودش دکمه‌ی موضوعی را زد → وقتی
#           دست‌کم دو نفرِ مختلف همین کار را کردند
# چیزی یاد گرفته نمی‌شود اگر: خیلی کوتاه/بلند باشد، توهین‌آمیز باشد، یا
# (برای منابع غیرمدیر) همین حالا محکم به نیت دیگری بخورد.
learn_data: dict = {"votes":{},"log":[],"aliases":{}}
LEARN_NEED = {"admin":1,"dym":1,"click":2}
LEARN_SRC = {"admin":"👨‍💼 جواب # مدیر","dym":"🤔 انتخاب مشتری","click":"👆 رفتار مشتری‌ها",
             "admin-reply":"✨ از سؤال و جواب مدیر"}
UNK_TTL = 120            # ثانیه — «سؤال نافهمیده، بعد دکمه» فقط اگر پشت سر هم باشد
CLARIFY_TTL = 10*60      # دومین پیامِ نافهمیده در این فاصله → همکار (اولی فقط «بازتر بنویسید»)
last_text: dict = {}     # uid → (متن آخرین پیام مشتری که به مدیر رسید, زمان)

async def load_learn():
    global learn_data
    d=await _rj(LEARN_FILE,dict)
    d=d if isinstance(d,dict) else {}
    learn_data={"votes":d.get("votes") if isinstance(d.get("votes"),dict) else {},
                "log":d.get("log") if isinstance(d.get("log"),list) else [],
                # جستجوی کالا: «کلمه‌های مشتری» → دسته/مدل (از رفتار مشتری‌ها)
                "aliases":d.get("aliases") if isinstance(d.get("aliases"),dict) else {}}

async def save_learn(): return await _wj(LEARN_FILE,learn_data)

def _learnable(text):
    toks=brain.tokens(text or "")
    if not (2<=len(toks)<=14): return False
    if len([t for t in toks if t not in brain.STOPWORDS])<2: return False
    return not profanity.find(text)

def _sig(text):
    return " ".join(sorted({brain.stem(t) for t in brain.tokens(text) if t not in brain.STOPWORDS}))

async def learn_example(text,iid,src):
    it=faq_item(iid)
    if not it or not _learnable(text): return False
    t=text.strip()[:200]; n=brain.norm(t)
    if any(brain.norm(x)==n for x in it.get("examples") or []): return False
    if src!="admin":
        rest=brain.smalltalk(t)[1] or t
        cur,sc=brain.match(rest,brain_intents())
        if cur is not None and cur.get("id")!=iid and sc>=1.0: return False
    it.setdefault("examples",[]).append(t)
    learn_data["log"].insert(0,{"id":new_btn_id(),"text":t,"intent":iid,"src":src,
                                "ts":gregorian_now()})
    del learn_data["log"][300:]
    await save_faq(); await save_learn()
    if src in ("admin","admin-reply"): reg_add([(t,iid)])
    logger.info(f"learn: «{t}» → {iid} ({src})")
    return True

async def learn_vote(text,iid,uid,src):
    if not _learnable(text) or not faq_item(iid): return False
    need=LEARN_NEED.get(src,2)
    if need<=1: return await learn_example(text,iid,src)
    key=f"{_sig(text)}|{iid}"
    v=learn_data["votes"].setdefault(key,{"text":text.strip()[:200],"intent":iid,"users":[],
                                          "src":src,"ts":gregorian_now()})
    if uid not in v["users"]: v["users"].append(uid)
    v["ts"]=gregorian_now()
    if len(v["users"])>=need:
        learn_data["votes"].pop(key,None)
        if await learn_example(v["text"],iid,src): return True
    if len(learn_data["votes"])>500:
        for k,_ in sorted(learn_data["votes"].items(),key=lambda kv:kv[1].get("ts",""))[:100]:
            learn_data["votes"].pop(k,None)
    await save_learn(); return False

def learn_view():
    log=learn_data["log"][:12]
    lines=["<b>🎓 آنچه دستیار خودش یاد گرفته</b>",HR,
           "دستیار از این‌ها یاد می‌گیرد:",
           "👨‍💼 جوابی که شما با <code>#کلیدواژه</code> می‌دهید (همان لحظه)",
           "🤔 انتخاب مشتری در «منظورتون کدومه؟» (همان لحظه)",
           "👆 رفتار مشتری‌ها: سؤالِ نافهمیده و بعد زدن یک موضوع (دست‌کم ۲ نفر)",
           "📦 جستجوی کالا: کلمه‌ی نافهمیده و بعد زدن یک دسته یا مدل (دست‌کم ۲ نفر)",
           "✨ سؤال بی‌پاسخ + جوابی که شما دادید (با یک تپ در «سؤال‌های بی‌پاسخ»)",HR]
    if not log: lines.append("هنوز چیزی یاد نگرفته — با اولین گفتگوها شروع می‌کند.")
    for i,x in enumerate(log,1):
        it=faq_item(x["intent"])
        dest=f"📦 {x.get('label','')}" if x["intent"]=="cat" else (faq_title(it) if it else "—")
        lines.append(f"{to_fa(i)}. «{esc(_fit(x['text'],45))}» → "
                     f"{esc(dest)}  ·  {LEARN_SRC.get(x['src'],x['src'])}")
    pend=len(learn_data["votes"])
    if pend: lines += ["",f"⏳ {to_fa(pend)} مورد منتظر تأیید رفتار مشتری‌های بیشتر"]
    if log: lines += ["","اگر چیزی اشتباه یاد گرفته، شماره‌اش را بزنید تا پس گرفته شود."]
    btns=[InlineKeyboardButton(f"↩️ {to_fa(i)}",callback_data=f"lrn_undo_{x['id']}")
          for i,x in enumerate(log,1)]
    rows=[btns[i:i+4] for i in range(0,len(btns),4)]
    return _fit("\n".join(lines),TEXT_LIMIT),InlineKeyboardMarkup(_nav(*rows,back="faq_menu"))

def learned_this_week():
    since=(datetime.now(IRAN_TZ)-timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    return sum(1 for x in learn_data["log"] if x.get("ts","")>=since)

def unmatched_find(text):
    n=faq_norm(text)
    return next((u for u in unmatched if faq_norm(u["text"])==n),None)

async def unmatched_remove(text):
    u=unmatched_find(text)
    if u:
        unmatched[:] = [x for x in unmatched if x is not u]; await save_unmatched()

def section_intent(key):
    return next((x for x in faq if x.get("enabled",True) and x.get("action")==f"section:{key}"),None)

async def implicit_vote(uid,iid):
    """مشتری بعد از سؤالی که نفهمیدیم، خودش موضوعی را انتخاب کرد."""
    c=brain_ctx.get(uid) or {}
    u=c.pop("unk",None)
    if u and time.time()-u[1]<UNK_TTL and iid:
        try: await learn_vote(u[0],iid,uid,"click")
        except Exception as e: logger.debug(f"implicit: {e}")

# ════════════════════════════════════════════════
#  اجرای یک نیت
# ════════════════════════════════════════════════
async def _send_html(msg,html,rows=None):
    await msg.reply_text(_fit(html,TEXT_LIMIT),parse_mode="HTML",
                         reply_markup=InlineKeyboardMarkup(rows) if rows else main_menu(),
                         disable_web_page_preview=True)

# «لیست»، «چی دارید؟»، «موجودیاتون» — لیست کالای امروز از سایت
LIST_RX = re.compile(r"(?:^|\s)(?:لیست|لیستتون|لیستو|لیستش)(?:\s|$)|همین (?:دو|سه|چند) ?تا.*دار|چی\s*(?:دارید|دارین|داری)|"
                     r"چه\s*(?:گوشی|مدل|محصول|کالا|ایفون)\S*\s*(?:دارید|دارین|موجود)|"
                     r"موجودی(?:ا|ها)?(?:تون|تان)|محصولات(?:تون)?|کالاها(?:تون)?")

cat_state: dict = {}   # uid → آخرین نتیجه‌ی جستجو (برای «بعدی ▶️» و «بیشتر»)
cat_unk: dict = {}     # uid → (کلمه‌های ناشناخته، زمان) — اگر بعدش دسته‌ای زد، یاد می‌گیریم
CAT_TTL, CAT_UNK_TTL = 30*60, 5*60
MORE_WORDS = {"بیشتر","ادامه","بقیه","بعدی","بیشتر بفرست","بقیش","بقیه اش","ادامش"}

def _cat_foot():
    at=datetime.fromtimestamp(catalog.updated,IRAN_TZ).strftime("%H:%M")
    return f"🕐 به‌روز {to_fa(at)} · با زدن نام هر کالا، عکس و جزئیاتش در سایت باز می‌شود"

def _cat_markup(rows):
    """دکمه‌های لیست؛ در حالت چت (بی‌دکمه) منوی همیشگی."""
    if chat_mode() or not rows: return main_menu()
    return InlineKeyboardMarkup([[InlineKeyboardButton(l,callback_data=d) for l,d in r] for r in rows])

def _cat_hint(html_,rows):
    """در حالت چت راهنمای تایپی به جای دکمه."""
    if not chat_mode(): return html_
    if any(d.startswith("cat_g_") for r in rows for _,d in r):
        return html_+"\n\n✍️ بنویسید مثلاً «آیفون کارکرده»، «شارژر» یا «۱۳ پرو مشکی»."
    if any(d.startswith(("cat_r_","cat_a_","cat_m_")) and "بعدی" in l for r in rows for l,d in r):
        return html_+"\n\n✍️ برای صفحه‌ی بعد بنویسید «بیشتر»."
    return html_

async def _cat_send(msg,view,note=""):
    html_,rows=view
    await msg.reply_text(_cat_hint(_join(note,html_),rows),parse_mode="HTML",
                         disable_web_page_preview=True,reply_markup=_cat_markup(rows))

def _cat_alias(rest):
    a=learn_data.get("aliases",{}).get(_sig(" ".join(rest)))
    return dict(a["pick"]) if a else None

HAVE_RX = re.compile(r"(?<!\S)(?:دارید|دارین|داری|دارن|هست|هستش|موجود\S*|قیمت\S*|چند|چنده|چقدر\S*|چقد|"
                     r"میخوام|میخواستم|میخام|میخواهم|لازم دارم|بخرم|نشون ?بده|نشونم ?بده|نشون ?بدید|ببینم)(?!\S)")   # «یه ۱۳ نرمال میخوام»، «۱۵ پرو را نشون بده»

async def send_catalog(msg,text,product,lead="",rows=None,uid=None,force=None):
    """جواب قیمت/موجودی/لیست از روی لیست زنده‌ی سایت. False یعنی لیست در
    دسترس نیست و رفتار قبلی (عکس لیست قیمت / لینک سایت) اجرا شود.

    بی‌فیلتر → دسته‌ها؛ با فیلتر («۱۳ پرو مشکی زیر ۲۰۰») → نتیجه، صفحه‌به‌صفحه."""
    if not catalog.fresh(): return False
    q=catalog.parse(text,product,alias=_cat_alias)
    if force and not any(k in q for k in force): q.update(force); q.pop("phone",None)
    foot=_cat_foot()
    if lead: await msg.reply_text(lead,reply_markup=main_menu())
    # لیست تازه: حرف قبلی تمام شد. «ایفون میخوام» یعنی همه‌ی گوشی‌ها (بعدش «ارزونه باتریش چنده؟»)
    # حالت آزمایش مدیر (uid=None: بی ثبت آمار) هم باید گفتگو را یادش بماند، وگرنه مدیر رباتی بی‌حافظه می‌بیند
    fid=uid or (msg.chat_id if getattr(msg,"chat_id",0)>0 else None)
    if fid: await focus_show(fid,catalog.search({"phone":True}) if q.get("phone") else [])
    if not catalog.is_search(q) or set(q)-{"rest"}=={"phone"}:
        note=""
        if q.get("rest") and not catalog.is_search(q):
            note="🙏 دقیق متوجه نشدم دنبال چه کالایی هستید — از دسته‌ها انتخاب کنید یا مدل رو بنویسید (مثلاً «۱۳ پرو»)."
            if uid: cat_unk[uid]=(q["rest"],time.time())
            _bg(log_unmatched(text),"unmatched catalog")
        await _cat_send(msg,catalog.view_home(foot),note); return True
    keys=set(q)-{"rest","phone"}
    if keys in ({"new"},{"gid"},{"gid","model"}):     # فقط یک دسته (یا مدلِ یادگرفته) — همان نما
        gid=q.get("gid") or ("new" if q["new"] else "used")
        v=catalog.view_model(gid,q["model"],0,foot) if "model" in q else catalog.view_group(gid,0,foot)
        if v:
            if fid and "model" in q: await focus_show(fid,catalog.search({"gid":gid,"model":q["model"]}))
            await _cat_send(msg,v); return True
    res=catalog.search(q); note=""; title=None
    if uid and not is_admin(uid): _bg(log_search(uid,q,len(res)),"log search")
    if not res and q.get("model") and "acc" not in q:
        fam=catalog.search(q,family=True) or catalog.search({"model":q["model"],"phone":True},family=True)
        note=f"🙏 {catalog.describe(q)} الان موجود نیست."
        if fam:
            res=fam; note+=" از همین خانواده اینا هست 👇"
            title=f"📱 هم‌خانواده‌های {catalog.model_name(q['model'])} — {to_fa(len(fam))} مورد موجود"
        else:
            note+="\nهر وقت رسید همین‌جا خبرتون می‌کنم؛ کافیه دکمه‌ی زیر رو بزنید 🔔"
    if not res:
        rows=[[("📦 دیدن همه‌ی دسته‌ها","cat_home")]]
        want=catalog.describe(q)
        if uid and want and (q.get("model") or q.get("variant")):
            c=brain_ctx.setdefault(uid,{"ts":time.time()}); c["wl"]=want
            rows.insert(0,[("🔔 وقتی رسید خبرم کن","wl_add")])
        await msg.reply_text(note or f"🙏 {want or 'با این مشخصات'} الان موجود نداریم.",
                             reply_markup=_cat_markup(rows))
        return True
    hint="" if title else catalog.neighbor_line(q)   # یک اشاره به مدل بالاتر و پایین‌تر، نه بیشتر
    hint=_join(hint,CTA_LINES[1] if chat_mode() else random.choice(CTA_LINES)).replace("\n\n","\n")   # دعوت به خرید، یک خط
    title=title or catalog.results_title(q,len(res))
    if fid and note: focus.show_near(await focus_of(fid),res,q.get("model","")); await focus_save(fid)
    elif fid: await focus_show(fid,res)
    if uid: cat_state[uid]={"ids":[x["id"] for x in res],"q":q,"title":title,"page":0,"ts":time.time()}
    await _cat_send(msg,catalog.view_results(res,q,0,(hint+"\n"+foot) if hint else foot,title),note)
    return True

def _cat_results(uid):
    st=cat_state.get(uid)
    if not st or time.time()-st["ts"]>CAT_TTL: return None,None
    by={x["id"]:x for x in catalog.in_stock()}
    return st,[by[i] for i in st["ids"] if i in by]

async def _cat_vote(uid,pick,label):
    """مشتری بعد از جستجوی نافهمیده خودش دسته/مدلی را زد → رأی؛ با دو نفر یاد گرفته می‌شود."""
    u=cat_unk.pop(uid,None)
    if not u or time.time()-u[1]>CAT_UNK_TTL or len(u[0])>6 or profanity.find(" ".join(u[0])): return
    text=" ".join(u[0]); sig=_sig(text)
    if not sig: return
    key=f"cat|{sig}|{json.dumps(pick,sort_keys=True)}"
    v=learn_data["votes"].setdefault(key,{"text":text,"intent":"cat","users":[],"src":"click",
                                          "ts":gregorian_now(),"pick":pick,"label":label})
    if uid not in v["users"]: v["users"].append(uid)
    v["ts"]=gregorian_now()
    if len(v["users"])>=LEARN_NEED["click"]:
        learn_data["votes"].pop(key,None)
        learn_data.setdefault("aliases",{})[sig]={"text":text,"pick":pick,"label":label,"ts":gregorian_now()}
        learn_data["log"].insert(0,{"id":new_btn_id(),"text":text,"intent":"cat","label":label,
                                    "alias":sig,"src":"click","ts":gregorian_now()})
        del learn_data["log"][300:]
        logger.info(f"learn: «{text}» → 📦 {label} (catalog)")
    await save_learn()

async def cat_cb(query,ctx=None):
    """دکمه‌های لیست کالا: دسته → مدل → کالاها، صفحه‌به‌صفحه (پیام همان‌جا عوض می‌شود)؛
    شماره‌ی کالا → کارت محصول با رزرو، اقساط و سؤال از همکار."""
    data=query.data; uid=query.from_user.id; foot=_cat_foot()
    if data=="cat_noop": return
    if not catalog.fresh():
        await query.message.reply_text("🙏 لیست کالا الان در دسترس نیست؛ کمی بعد دوباره امتحان کنید.",
                                       reply_markup=main_menu()); return
    parts=data.split("_",4)       # cat, نوع, …
    kind=parts[1]; view=None
    if kind in ("p","rsv","ask","ins"):
        return await product_cb(query,ctx,kind,parts[2])
    if kind=="home": view=catalog.view_home(foot)
    elif kind=="r":
        st,res=_cat_results(uid)
        if not res:
            await query.message.reply_text("این جستجو قدیمی شده 🙏 دوباره بنویسید دنبال چی هستید.",
                                           reply_markup=main_menu()); return
        st["page"]=int(parts[2]); st["ts"]=time.time()
        view=catalog.view_results(res,st["q"],st["page"],foot,st["title"])
    elif kind in ("g","a"):
        gid,page=parts[2],int(parts[3])
        view=(catalog.view_group if kind=="g" else catalog.view_all)(gid,page,foot)
        g=catalog.group(gid)
        if g and kind=="g" and page==0: await _cat_vote(uid,{"gid":gid},g[1])
    elif kind=="m":
        gid,page,model=parts[2],int(parts[3]),parts[4]
        view=catalog.view_model(gid,model,page,foot)
        await focus_show(uid,catalog.search({"gid":gid,"model":model}))
        g=catalog.group(gid)
        if g and page==0: await _cat_vote(uid,{"gid":gid,"model":model},f"{catalog.model_name(model)} · {g[1]}")
    if view is None: view=catalog.view_home(foot)   # دسته خالی شد — از اول
    html_,rows=view
    await safe_edit(query.message,_cat_hint(html_,rows),parse_mode="HTML",disable_web_page_preview=True,
                    reply_markup=_cat_markup(rows))

def _site_client():
    import httpx
    tkw={"local_address":"0.0.0.0"} if os.getenv("FORCE_IPV4","1")!="0" else {}
    return httpx.AsyncClient(timeout=30,transport=httpx.AsyncHTTPTransport(**tkw))

async def _catalog_loop(bot):
    """هر ۱۰ دقیقه لیست کالا از سایت؛ خطا یعنی ربات با آخرین لیست ادامه می‌دهد.
    بعد از هر دریافت، منتظرهای «خبرم کن» که کالایشان رسیده خبر می‌گیرند."""
    fails=0
    while True:
        try:
            async with _site_client() as cl:
                new=await catalog.fetch(cl)
            if new:
                catalog.set_items(new,CATALOG_FILE)
                if fails: logger.info(f"catalog: دوباره وصل شد — {len(new)} کالا")
                fails=0
                await wl_auto(bot)
                await price_drop_auto(bot)
        except Exception as e:
            fails+=1
            if fails in (1,6): logger.warning(f"catalog: سایت در دسترس نیست ({fails}): {e}")
        await asyncio.sleep(600)

async def _site_pages_loop():
    """هر ۱۲ ساعت صفحه‌ها و نوشته‌های سایت (درباره‌ی ما، گارانتی، ارسال، راهنماها…) برای جواب آفلاین."""
    while True:
        try:
            async with _site_client() as cl:
                new=await sitepages.fetch(cl)
            if new: sitepages.set_items(new,SITE_PAGES_FILE); logger.info(f"site pages: {len(new)}")
        except Exception as e:
            logger.warning(f"site pages: سایت در دسترس نیست: {e}")
        await asyncio.sleep(12*3600)

# ── «خبرم کن» خودکار: کالای منتظرها در سایت موجود شد → خبر با همان کالاها
async def wl_auto(bot):
    if not catalog.fresh(): return
    for product,_ in await wl_groups():
        q=catalog.parse(product)
        if not catalog.is_search(q): continue
        res=catalog.search(q)
        if not res: continue
        body=catalog.list_html(res[:3],f"🔔 خبر خوب! {product} رسید ✨",
                               "برای رزرو یا سؤال، همین‌جا پیام بدید 🙏"
                               +(f"\nهمه‌ی {to_fa(len(res))} مورد: بنویسید «{product}»" if len(res)>3 else ""))
        sent=0
        for uid in await wl_users(product):
            try:
                await bot.send_message(uid,body,parse_mode="HTML",disable_web_page_preview=True)
                brain_ctx[uid]={"intent":"i_stock","ts":time.time(),"product":product}
                await topic_note(bot,uid,f"🔔 «{product}» رسید — خبرش خودکار برای این مشتری رفت.")
                sent+=1
            except Forbidden: await mark_left(uid)
            except Exception as e: logger.warning(f"wl_auto → {uid}: {e}")
            await asyncio.sleep(0.05)
        await db.execute("DELETE FROM waitlist WHERE product=?",(product,)); await db.commit()
        logger.info(f"wl_auto: «{product}» رسید — {sent} نفر خبر گرفتند")

# ── خبر افت قیمت (۷ آذر ۱۴۰۵): کالایی که مشتری جزئیاتش را دید و قیمتش دست‌کم ۳٪ پایین آمد، یک بار خبر می‌گیرد
WATCH_DAYS = 14
pd_off: set = set()      # مشتری‌هایی که «دیگه خبر نده» زدند (در settings ماندگار)
DROP_MIN = 0.03

async def watch_add(uid,x):
    await db.execute("INSERT OR REPLACE INTO watch(user_id,pid,name,price,ts,notified) VALUES(?,?,?,?,?,0)",
                     (uid,str(x["id"]),x["name"][:120],int(x["price"]),gregorian_now()))
    await db.commit()

async def price_drop_due():
    """[(uid, کالا, قیمت قبلی)] برای کالاهای دیده‌شده در ۱۴ روز اخیر که موجودند و ارزان‌تر شده‌اند."""
    since=(datetime.now(IRAN_TZ)-timedelta(days=WATCH_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    async with db.execute("SELECT w.user_id,w.pid,w.price FROM watch w LEFT JOIN users u ON u.user_id=w.user_id "
                          "WHERE w.notified=0 AND w.ts>=? AND COALESCE(u.has_left,0)=0 AND COALESCE(u.is_blocked,0)=0",
                          (since,)) as c:
        rows=await c.fetchall()
    out=[]
    for uid,pid,old in rows:
        x=catalog.by_id(pid)
        if x and x["stock"] and x.get("price") and old and x["price"]<=old*(1-DROP_MIN):
            out.append((uid,x,old))
    return out

async def price_drop_auto(bot):
    if not get_setting("price_drop") or not catalog.fresh(): return
    for uid,x,old in await price_drop_due():
        await db.execute("UPDATE watch SET notified=1 WHERE user_id=? AND pid=?",(uid,str(x["id"]))); await db.commit()
        body=(f"📉 خبر خوب! قیمت <b>{esc(x['name'])}</b> که دیده بودید کم شد:\n"
              f"قبلاً {catalog.fmt_price(old)} ← الان <b>{catalog.fmt_price(x['price'])}</b>")
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("🖼 عکس و جزئیات",callback_data=f"cat_p_{x['id']}")],
                                 [InlineKeyboardButton("🔕 دیگه خبر افت قیمت نده",callback_data="pd_off")]])
        try:
            await bot.send_message(uid,body,parse_mode="HTML",reply_markup=kb)
            await topic_note(bot,uid,f"📉 خبر افت قیمت «{x['name']}» خودکار برای این مشتری رفت.")
        except Forbidden: await mark_left(uid)
        except Exception as e: logger.warning(f"price drop → {uid}: {e}")
        await asyncio.sleep(0.05)

# ── گزارش تقاضا: مشتری‌ها دنبال چه بودند و چه نداشتیم
async def log_search(uid,q,found):
    d=catalog.describe(q)
    if not d: return
    await db.execute("INSERT INTO searches(ts,user_id,q,found) VALUES(?,?,?,?)",
                     (gregorian_now(),uid,d,found))
    await db.commit()

async def demand_text(days=7):
    since=(datetime.now(IRAN_TZ)-timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    async with db.execute("SELECT q,COUNT(*),COUNT(DISTINCT user_id),SUM(found=0) FROM searches "
                          "WHERE ts>=? GROUP BY q ORDER BY COUNT(DISTINCT user_id) DESC,COUNT(*) DESC",
                          (since,)) as c:
        rows=await c.fetchall()
    out=[f"<b>📈 تقاضای {to_fa(days)} روز گذشته</b> (تلگرام، بله، اینستاگرام)",HR]
    if not rows:
        out.append("هنوز جستجویی ثبت نشده.")
    else:
        out.append("🔎 بیشترین جستجو:")
        out += [f"• {esc(q)} — {to_fa(u)} نفر"+(f" · {to_fa(z)} بار نداشتیم ❌" if z else "")
                for q,n,u,z in rows[:10]]
        miss=sorted([r for r in rows if r[3]],key=lambda r:(-r[2],-r[3]))[:8]
        if miss:
            out += ["",f"❌ <b>خواستند و نداشتیم</b>:"]
            out += [f"• {esc(q)} — {to_fa(u)} نفر، {to_fa(z)} بار" for q,n,u,z in miss]
            top=[q for q,n,u,z in miss if u>=2][:3]
            if top:
                out += ["",f"🛒 <b>پیشنهاد خرید این هفته</b>: {esc('، '.join(top))} (بیش از یک نفر خواستند و موجود نبود)"]
    wl=(await wl_groups())[:5]
    if wl:
        out += ["","🔔 منتظر «خبرم کن»:"]+[f"• {esc(p)} — {to_fa(n)} نفر" for p,n in wl]
    return _fit("\n".join(out),TEXT_LIMIT)

async def cmd_demand(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/demand [روز] — گزارش تقاضا برای مدیر."""
    if not is_admin(update.effective_user.id): return
    a=getattr(ctx,"args",None) or []
    days=int(a[0]) if a and a[0].isdigit() and 0<int(a[0])<=90 else 7
    await update.message.reply_text(await demand_text(days),parse_mode="HTML")

# ── کارت محصول: عکس (از سایت، یک‌بار آپلود و بعد file_id)، جزئیات، رزرو، اقساط، سؤال
_card_photo: dict = {}     # id کالا → (آدرس عکس, file_id تلگرام)
_rsv_seen: dict = {}       # (uid, id) → زمان آخرین رزرو — دوبار زدن دو کارت نسازد

# شرایط اقساط فروشگاه (۹ آبان ۱۴۰۵، از کاربر): پیش‌پرداخت حداقل یک‌سوم، مانده با چک یا طلا تا ۱۰ ماه،
# یک‌دهم مانده (حداکثر ۵ میلیون) هزینه‌ی نقد به اقساط روی مانده، سود ۶٪ ماهانه به روز (بدون راس):
# مانده‌ی مؤثر × ۶ × روز ÷ ۳۰۰۰ — فرمول در catalog.installments.
DEFAULT_INSTALLMENT = {"down":100/3,"rate":6,"max_months":10,"fee_pct":10,"fee_cap":5_000_000,
                       "cap_cheque":100_000_000,"cap_gold":200_000_000}   # سقف مبلغ اقساط

def inst_cfg():
    v=settings.get("installment")
    if v is False: return None                      # «/installment off»
    return v if isinstance(v,dict) and "rate" in v else DEFAULT_INSTALLMENT

def _card_kb(x):
    rows=[[InlineKeyboardButton("🛒 رزرو می‌کنم",callback_data=f"cat_rsv_{x['id']}")]]
    if inst_cfg() and x["price"]:
        rows[0].append(InlineKeyboardButton("💳 اقساط",callback_data=f"cat_ins_{x['id']}"))
    rows.append([InlineKeyboardButton("🧑‍💼 سؤال از همکار",callback_data=f"cat_ask_{x['id']}")])
    if x.get("link"): rows.append([InlineKeyboardButton("🌐 صفحه‌ی کالا در سایت",url=x["link"])])
    return InlineKeyboardMarkup(rows)

async def _send_card(msg,bot,x):
    cap=_fit(catalog.card_html(x),1000)
    kb=_card_kb(x)
    src=x.get("image","")
    if src:
        cached=_card_photo.get(x["id"])
        try:
            if cached and cached[0]==src:
                return await msg.reply_photo(cached[1],caption=cap,parse_mode="HTML",reply_markup=kb)
            # سایت درخواستِ خارج از ایران را می‌بندد، پس تلگرام خودش نمی‌تواند عکس را
            # از آدرس بگیرد — ربات دانلود و آپلود می‌کند
            async with _site_client() as cl:
                r=await cl.get(src); r.raise_for_status()
            m=await msg.reply_photo(r.content,caption=cap,parse_mode="HTML",reply_markup=kb)
            if m.photo: _card_photo[x["id"]]=(src,m.photo[-1].file_id)
            return m
        except Exception as e: logger.warning(f"card photo {x['id']}: {e}")
    return await msg.reply_text(cap,parse_mode="HTML",reply_markup=kb,disable_web_page_preview=True)

async def product_cb(query,ctx,kind,pid):
    user=query.from_user; uid=user.id; bot=ctx.bot if ctx else query.get_bot()
    x=catalog.by_id(pid)
    if not x or not x["stock"]:
        await query.message.reply_text("🙏 این کالا همین الان فروش رفت یا از سایت برداشته شد. "
                                       "برای دیدن موجودی امروز بنویسید «لیست».",reply_markup=main_menu())
        return
    await focus_show(uid,[x])          # روی همین کالا زد: از این به بعد حرف همین است
    if kind=="p":
        await _send_card(query.message,bot,x)
        add_trail(uid,"i_price",x["name"])
        if get_setting("price_drop") and not is_admin(uid) and x.get("price") and uid not in pd_off:
            _bg(watch_add(uid,x),"watch")
    elif kind=="ins":
        body=catalog.installment_html(x,inst_cfg())
        await query.message.reply_text(body or "شرایط اقساط رو همکارم همین‌جا می‌گه 🙏",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🛒 رزرو می‌کنم",
                                                                     callback_data=f"cat_rsv_{x['id']}")]]))
    elif kind=="rsv" and get_setting("assistant") and (r:=await core_order(user,product_id=x["id"])) and r.get("reply"):
        # «رزرو می‌کنم» ← گرفتن اطلاعات سفارش در همین گفتگو (اگر هسته در دسترس نبود، روال قبلی: سپردن به همکار)
        await query.message.reply_text(r["reply"],reply_markup=main_menu())
    elif kind in ("rsv","ask"):
        rsv=kind=="rsv"
        if rsv and time.time()-_rsv_seen.get((uid,x["id"]),0)<600:
            await query.message.reply_text("✅ درخواست رزرو این کالا ثبت شده؛ همکارم همین‌جا پیام می‌ده 🙏",
                                           reply_markup=main_menu()); return
        if rsv: _rsv_seen[(uid,x["id"])]=time.time()
        await query.message.reply_text(
            (f"✅ درخواست رزرو «{x['name']}» ثبت شد.\nهمکارم همین‌جا برای نهایی کردن پیام می‌ده 🙏"
             if rsv else f"🙏 سؤالتون درباره‌ی «{x['name']}» رو همین‌جا بنویسید؛ همکارم جواب می‌ده."),
            reply_markup=main_menu())
        details=re.sub(r"<[^>]+>","",catalog.card_html(x))+(f"\n🔗 {x['link']}" if x.get("link") else "")
        await notify_handoff(bot,user,why="درخواست رزرو کالا" if rsv else "سؤال درباره‌ی یک کالا",
                             icon="🛒" if rsv else "❓",extra=details)
        set_human(uid,bot)
        _bg(record_event(uid,"rsv" if rsv else "ai:i_human"),"ev rsv")

async def cmd_installment(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """/installment ۳۳.۳ ۶ ۱۰ ۱۰ ۵ — پیش‌پرداخت٪، سود ماهانه٪، حداکثر ماه، هزینه‌ی اقساط٪ مانده، سقف آن (میلیون).
    بی‌آرگومان: شرایط فعلی؛ off: خاموش؛ default: شرایط پیش‌فرض فروشگاه."""
    if not is_admin(update.effective_user.id): return
    # فقط ارقام فارسی → لاتین؛ norm علامت «.» را هم می‌کَند
    a=[x.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٫/","0123456789..")).lower() for x in (getattr(ctx,"args",None) or [])]
    usage=("تغییر:  /installment 33.3 6 10 10 5\n"
           "یعنی پیش‌پرداخت ۳۳٫۳٪، سود ۶٪ ماهانه، تا ۱۰ ماه، هزینه‌ی اقساط ۱۰٪ مانده تا سقف ۵ میلیون.\n"
           "برگشت به پیش‌فرض:  /installment default\nخاموش:  /installment off")
    sample=lambda c: catalog.installment_html({"name":"نمونه‌ی ۱۰۰ میلیونی","price":100_000_000},c)
    if not a:
        c=inst_cfg()
        return await update.message.reply_text(("⚫️ محاسبه‌گر اقساط خاموش است." if not c else sample(c))
                                               +"\n\n"+esc(usage),parse_mode="HTML")
    if a[0] in ("off","default"):
        if a[0]=="off": settings["installment"]=False
        else: settings.pop("installment",None)
        await save_settings()
        return await update.message.reply_text("⚫️ محاسبه‌گر اقساط خاموش شد." if a[0]=="off" else
                                               "✅ برگشت به شرایط پیش‌فرض.\n\n"+sample(inst_cfg()),parse_mode="HTML")
    try:
        v=[float(x) for x in a]
        if len(v) not in (3,5): raise ValueError
        c={"down":v[0],"rate":v[1],"max_months":int(v[2]),
           "fee_pct":v[3] if len(v)==5 else 0,"fee_cap":int(v[4]*1_000_000) if len(v)==5 else 0}
        if not (0<=c["down"]<100 and 0<=c["rate"]<30 and 0<c["max_months"]<=60 and 0<=c["fee_pct"]<50): raise ValueError
    except ValueError:
        return await update.message.reply_text("❌ درست نیست.\n"+usage)
    settings["installment"]=c; await save_settings()
    await update.message.reply_text("✅ ذخیره شد. نمونه:\n\n"+sample(c),parse_mode="HTML")

async def run_intent(msg,item,user,bot,lead="",product="",dry=False,text="",tail=True):
    """یک نیت را اجرا می‌کند: متن (چندشکلی، پرشده) + کارِ نیت + پیشنهادها.
    tail=False یعنی این جواب وسط یک جواب چندتایی است: پیشنهاد و سؤال
    بعدی فقط زیر آخرین جواب می‌آید."""
    uid=user.id
    product=canon_product(product)
    values={"name":(user.first_name or "").strip()[:20],"product":product,
            "shop":SHOP_NAME,"status":status_line() or "","hours":wh_today_block() or ""}
    raw=brain.pick_variant(item.get("answer",""),product=product)
    answer=brain.fill(raw,**values)
    action=item.get("action") or ""
    # آزمایش متن‌ها: کدام شکلِ جواب فرستاده شد (گزارش هفتگی می‌سنجد بعد از کدام، مشتری بیشتر خرید کرد)
    variants=[p.strip() for p in brain.VARIANT_SEP.split(item.get("answer","")) if p.strip()]
    if not dry and len(variants)>1 and raw in variants:
        _bg(record_event(uid,f"v:{item['id']}:{variants.index(raw)}"),"ev variant")
    rows=suggest_rows(item) if tail else []
    if not dry:
        item["hits"]=item.get("hits",0)+1; save_faq_soon()
        add_trail(uid,item["id"],product)
        async def _book(iid=item["id"],sec=action.startswith("section:")):
            if not sec:
                try: await record_event(uid,f"ai:{iid}")
                except Exception as e: logger.debug(f"ai event: {e}")
            await remember(uid,iid,product)
        _bg(_book(),"intent bookkeeping")
    prev=brain_ctx.get(uid) or {}
    keep_product=product or prev.get("product","")
    if dialog.is_general(text): keep_product=product    # «ارزون‌ترین گوشی چنده» بعد از «۱۷ پرو»: همه‌ی گوشی‌ها
    wl_product=""

    if (action=="prices" or item.get("id")=="i_stock") and \
            await send_catalog(msg,text,keep_product,lead,rows,uid=None if dry else uid):
        pass
    elif item.get("id")=="i_accessory" and await send_catalog(   # «قاب ۱۳» یعنی لوازم جانبی، نه آیفون ۱۳
            msg,text,"",lead,rows,uid=None if dry else uid,force={"acc":"لوازم جانبی"}):
        pass
    elif action.startswith("section:") and action[8:] in SECTION_NAMES:
        if item.get("id")=="i_address" and not dry and visit_days():
            rows=rows+[[InlineKeyboardButton("🗓 رزرو زمان بازدید",callback_data="vis_go")]]
        pre=_join(lead,answer)
        if pre: await msg.reply_text(pre,reply_markup=main_menu())
        await send_section(msg,action[8:],uid=None if dry else uid,extra_rows=rows)
    elif action=="appleid":
        # ربات اصلی استوک‌لند برای خرید اپل‌آیدی — همان دکمه‌ی منوی ربات (نشانی از پنل مدیر)
        link=appleid.find(menu_cfg,buttons,responses)
        if link:
            body=_join(lead,answer)+("\n\n🤖 "+link[1] if chat_mode() else "")
            await msg.reply_text(body,disable_web_page_preview=True,
                                 reply_markup=InlineKeyboardMarkup([[link_button("🤖 ربات اپل‌آیدی استوک‌لند",link[1])]]+rows))
        else:
            await msg.reply_text(_join(lead,"برای خرید اپل‌آیدی همکارم همین‌جا راهنمایی‌تون می‌کنه 🙏"),
                                 reply_markup=main_menu())
            if not dry: await notify_handoff(bot,user,why="درخواست اپل‌آیدی (لینک ربات اپل‌آیدی در منو تنظیم نشده)",icon="🆔")
    elif action=="hours":
        today=str(jdatetime.datetime.fromgregorian(datetime=datetime.now(IRAN_TZ)).weekday())
        one=dialog.day_line(text,workhours.get("schedule",{}),today) if workhours.get("enabled",True) else ""
        # «جمعه‌ها بازید؟» همان جمعه را می‌خواهد، نه وضعیت همین لحظه
        body=_join(lead,answer,one or wh_today_block() or status_line() or "")
        rows=rows+[[InlineKeyboardButton("📆 برنامه‌ی هفتگی",callback_data="wh_weekly")]]
        if not dry and visit_days():
            rows=rows+[[InlineKeyboardButton("🗓 رزرو زمان بازدید",callback_data="vis_go")]]
        await msg.reply_text(body or "🕐",reply_markup=InlineKeyboardMarkup(rows))
    elif action=="prices":
        pic=item if item.get("photo") else next(
            (x for x in faq if x.get("photo") and any(brain.norm(k)==brain.PRICE_KEY
                                                      for k in x.get("keys",[]))),None)
        if pic:
            shown=dict(pic); shown["answer"]=answer or pic.get("answer","")
            await send_faq(msg,shown,chat=True,lead=lead,values=values,extra_rows=rows)
        else:
            await msg.reply_text(_join(lead,f"قیمت روز {product} رو همیشه تو سایت به‌روز داریم 👇"
                                       if product else "قیمت‌های روز رو همیشه تو سایت به‌روز داریم 👇"),
                                 reply_markup=main_menu())
            await send_section(msg,"2",uid=None if dry else uid,extra_rows=rows)
    elif action=="notify":
        wp=keep_product if (product or prev.get("intent")=="i_stock") else ""
        if wp:
            # «هر وقت ۱۴ پرو زیر ۶۰ میلیون اومد»: سقف قیمت هم کنار مدل نگه داشته می‌شود (wl_auto با همان می‌سنجد)
            try: cap=int((catalog.parse(text).get("max") or 0)//1_000_000)
            except Exception: cap=0
            if cap and "زیر" not in wp: wp=f"{wp} زیر {to_fa(cap)} میلیون"
            if not dry: await wl_add(uid,wp)
            when="با این قیمت موجود شد" if cap else "رسید"
            await msg.reply_text(_join(esc(lead),f"✅ حتماً! هر وقت <b>{esc(wp)}</b> {when}، همین‌جا "
                                       "خبرتون می‌کنم 🔔"),parse_mode="HTML",reply_markup=main_menu())
        else:
            pre=_join(lead,answer)
            if pre: await msg.reply_text(pre,reply_markup=main_menu())
            await send_notify(msg,uid)
    elif action=="human":
        await msg.reply_text(_join(lead,answer) or "🙏",reply_markup=main_menu())
        if not dry: set_human(uid,bot)
    elif action in ("specs","compare"):
        keys=specs.find_models(text)
        pk=specs.key_of(keep_product)
        # «با ۱۶ پرو چه فرقی داره؟» — طرف دوم مقایسه، مدلِ قبلیِ گفتگوست
        prev_k=specs.key_of(canon_product(prev.get("product",""))) if now_fresh(prev) else None
        if action=="compare" and len(keys)==1 and prev_k and prev_k not in keys: keys=[prev_k]+keys
        ars=apple_db.find(text)
        if action=="specs" and not keys and pk and not ars: keys=[pk]
        facts_=dialog.fact_lines(ars[0],text) if action=="specs" and len(ars)==1 else []   # فقط همان چیزی که پرسیده، نه کل کارت
        if action=="compare" and len(keys)>=2:
            await _send_html(msg,_join(esc(lead),specs.compare_text(keys)),rows)
            keep_product=specs.name_of(keys[1])
        elif action=="compare" and len(ars)>=2:          # مدل‌های بیرون از جدول آیفون ۱۱+ (آیفون قدیمی، آیپد، مک…)
            await _send_html(msg,_join(esc(lead),apple_db.compare(ars)),rows)
        elif facts_:
            name_=ars[0].get("name_fa") or ars[0]["name"]
            await msg.reply_text(_join(lead,f"📱 {name_}\n"+"\n".join(facts_)),reply_markup=InlineKeyboardMarkup(rows) if rows else main_menu())
            if keys: keep_product=specs.name_of(keys[0])
        elif keys:
            # کارت دانشنامه کامل‌تر است (رنگ‌ها، حافظه‌ها، وزن)؛ اگر داده نبود همان جدول
            one=next((r for r in ars if r.get("category")=="iphone"),None) if ars else None
            await _send_html(msg,_join(esc(lead),apple_db.card(one) if one else specs.spec_text(keys[0])),rows)
            keep_product=specs.name_of(keys[0])
            if action=="compare":
                await msg.reply_text(f"با کدوم مدل مقایسه‌اش کنم؟ مثلاً «با {specs.name_of('16')}»")
        elif apple_db.find(text):
            rs=apple_db.find(text)
            await _send_html(msg,_join(esc(lead),apple_db.compare(rs) if action=="compare" and len(rs)>=2
                                       else apple_db.card(rs[0])),rows)
        elif brain.product(text) and not brain.product(text).startswith("آیفون"):
            hr=suggest_rows(ids=["i_human"])
            await msg.reply_text(_join(lead,"مشخصات دقیق این مدل رو همکارم براتون می‌گه 🙏"),
                                 reply_markup=InlineKeyboardMarkup(hr) if hr else main_menu())
        else:
            ask=("کدوم دو مدل رو مقایسه کنم؟ مثلاً «۱۳ با ۱۴» یا «۱۵ پرو یا ۱۶»"
                 if action=="compare" else "مشخصات کدوم مدل؟ مثلاً «مشخصات آیفون ۱۵ پرو»")
            ar=suggest_rows(ids=["i_advisor"])
            await msg.reply_text(_join(lead,ask),
                                 reply_markup=InlineKeyboardMarkup(ar) if ar else main_menu())
            tail=False
    elif action=="invite":
        await msg.reply_text(_join(esc(lead),await ref_text(uid,getattr(bot,"username","") or "")),
                             parse_mode="HTML",disable_web_page_preview=True,reply_markup=main_menu())
        tail=False
    elif action=="advisor":
        await adv_start(msg,user,dry=dry,lead=_join(lead,answer))
        tail=False
    else:
        if item.get("id")=="i_tradein" and not dry:
            rows=rows+[[InlineKeyboardButton("📝 ارزیابی سریع گوشی من",callback_data="ti_go")]]
        if item.get("id")=="i_stock" and product:
            wl_product=product
            if not chat_mode():
                rows=rows+[[InlineKeyboardButton(f"🔔 وقتی {product} رسید خبرم کن",
                                                 callback_data="wl_add")]]
        await send_faq(msg,{**item,"answer":raw},chat=True,lead=lead,values=values,extra_rows=rows)
        if wl_product and chat_mode():
            await msg.reply_text(f"اگه الان نبود، بنویسید «خبرم کن» تا هر وقت {wl_product} رسید "
                                 "همین‌جا خبرتون کنم 🔔",reply_markup=main_menu())

    # پیشنهادِ قدم بعد به شکل سؤال: «آدرس رو هم بفرستم؟» — جوابِ «آره»ی
    # مشتری همین را اجرا می‌کند
    c={"intent":item["id"],"ts":time.time(),"product":keep_product}
    if wl_product: c["wl"]=wl_product
    to=faq_item(item.get("offer_to") or "")
    if tail and item.get("offer") and to and to.get("enabled",True):
        await msg.reply_text(item["offer"],reply_markup=main_menu() if chat_mode() else
            InlineKeyboardMarkup([[InlineKeyboardButton("👍 بله",callback_data=f"ai_{to['id']}")]]))
        c.update(offer=to["id"],offer_ts=time.time())
    brain_ctx[uid]=c
    focus.topic(await focus_of(uid),item["id"]); await focus_save(uid)

async def notify_handoff(bot,user,why="درخواست صحبت با همکار",icon="🧑‍💼",extra=""):
    """وقتی مشتری با دکمه (نه با پیام) همکار را خواست، پیامی نیست که فوروارد
    شود؛ یک کارت برای مدیرها می‌رود که روی همان ریپلای بزنند."""
    card=(f"<b>{icon} {esc(why)}</b>  ·  {HERE}\n{HR}\n"
          f"👤 {esc(user.first_name or '—')}"+(f"  ·  @{esc(user.username)}" if user.username else "")+
          f"\n🆔 <code>{user.id}</code>")
    if extra: card+=f"\n{esc(extra)}"
    tl=trail_line(user.id)
    if tl: card+=f"\n{esc(tl)}"
    try:
        more=await customer_card(user.id)
        if more: card+=f"\n{HR}\n{more}"
    except Exception: pass
    topic=await to_topic(bot,user,card,note=card)
    card+="\n"+REPLY_HINT
    for aid in ([] if topic else await card_targets(user.id)):
        try:
            m=await bot.send_message(aid,card,parse_mode="HTML",reply_markup=reply_kb(user.id))
            await link_thread(aid,m.message_id,user.id)
        except Exception as e: logger.error(f"handoff → {aid}: {e}")
    await mark_open(user.id)

def _multi_label(items):
    return {"id":"multi","button":" + ".join(faq_title(x) for x in items)}

async def _many_reply(update,ctx,msg,user,text,a,lead,prod,dry):
    """پیام چندسؤالی: هر بخش جواب خودش را می‌گیرد؛ پیشنهاد و دکمه‌ها فقط زیر آخری."""
    ps=dialog.parts(text,brain_intents(),a["product"] or prod)
    if not ps: return False
    own=next(iter(specs.find_models(text)),None); p=specs.name_of(own) if own else (a["product"] or prod)
    await _typing(ctx.bot,msg.chat_id,200)
    human=False
    for i,(kind,clause,val) in enumerate(ps):
        ld=lead if i==0 else ""
        if kind=="fact": await msg.reply_text(_join(ld,val),reply_markup=main_menu())
        elif kind=="inst" and inst_cfg():
            await msg.reply_text(_join(esc(ld),catalog.installment_html(val,inst_cfg())),parse_mode="HTML",
                reply_markup=_cat_markup([[("🖼 عکس و جزئیات",f"cat_p_{val['id']}"),("🛒 رزرو",f"cat_rsv_{val['id']}")]]))
        else:
            it=val if kind=="item" else faq_item("i_install")
            if not it: continue
            await run_intent(msg,it,user,ctx.bot,lead=ld,product=p,dry=dry,text=clause,tail=i==len(ps)-1)
            human=human or (it.get("action") or "")=="human"
    brain_ctx[user.id]={**(brain_ctx.get(user.id) or {}),"ts":time.time(),"product":p}
    if human and not dry: await forward_to_admin(update,ctx,ack=False,count=False)
    return True

COMPLAINT_OK = {"i_return","i_warranty","i_phone","i_address","i_hours"}

async def _dialog_reply(update,ctx,msg,user,text,a,lead,mood,prod,c,dry):
    """راهنما، پیام چندسؤالی، موقعیت‌ها و سؤال‌های ادامه‌دار (advice.py و dialog.py، مشترک با اینستاگرام). True یعنی رسیدگی شد."""
    uid=user.id
    raw=msg.text if isinstance(getattr(msg,"text",None),str) and msg.text else text
    custom=dialog.is_custom(a["intent"])       # چیزی که یاد گرفته شده بر راهنمای خودکار مقدم است
    gname,gtext=("","") if custom else advice.guide(raw,text)
    if gname:
        await _typing(ctx.bot,msg.chat_id)
        fix=gname in advice.REPAIR
        await msg.reply_text(_join(lead,gtext,advice.HANDOVER if fix else ""),reply_markup=main_menu())
        if gname=="check" and intent_item("i_genuine"):
            await run_intent(msg,intent_item("i_genuine"),user,ctx.bot,dry=dry,text=text,product=a["product"] or prod)
        if fix and not dry: await forward_to_admin(update,ctx,ack=False,count=False)
        return True
    sit="" if custom else dialog.situation(text,c.get("intent")=="i_tradein" and time.time()-c.get("ts",0)<CTX_TTL,(a["intent"] or {}).get("id"))
    custom=custom or sit in dialog.HUMAN|{"human"}     # کار آدم است: پیشنهاد خودکار جلویش را نگیرد
    if mood!="issue" and catalog.fresh():
        if not custom and await _many_reply(update,ctx,msg,user,raw,a,lead,prod,dry): return True
        tip,xs=(dialog.about_it(text,prod) if prod and not dialog.own_model(text) else ""),[]
        if tip or custom: pass
        elif advice.wants_worth(text): tip=advice.worth(text,a["product"] or prod)
        elif advice.wants_advice(text) and advice.clear(text): tip,xs=advice.recommend(text)
        if tip:
            await _typing(ctx.bot,msg.chat_id)
            rows=[[("🖼 "+catalog.model_name(x["model"]),f"cat_p_{x['id']}")] for x in xs]
            await msg.reply_text(_join(lead,tip),reply_markup=_cat_markup(rows) if rows else main_menu())
            m=next(iter(specs.find_models(text)),None)
            brain_ctx[uid]={**c,"intent":"i_advisor","ts":time.time(),
                            "product":specs.name_of(m) if m else (catalog.model_name(xs[0]["model"]) if len(xs)==1 else prod)}
            if xs and not dry: _bg(record_event(uid,"ai:i_advisor"),"ev advice")
            return True
    if sit in dialog.HUMAN:
        day=dialog.day_line(text,workhours.get("schedule",{}),str(jdatetime.datetime.fromgregorian(
            datetime=datetime.now(IRAN_TZ)).weekday())) if sit=="visit" and workhours.get("enabled",True) else ""
        rows=[[InlineKeyboardButton("🗓 رزرو زمان بازدید",callback_data="vis_go")]] if sit=="visit" and not dry and visit_days() else None
        await _typing(ctx.bot,msg.chat_id)
        await msg.reply_text(_join(lead,dialog.LEADS[sit],day),reply_markup=InlineKeyboardMarkup(rows) if rows else main_menu())
        if not dry: await forward_to_admin(update,ctx,ack=False,count=False)
        return True
    if sit=="decline":
        brain_ctx.pop(uid,None)
        await msg.reply_text(_join(lead,brain.say("no")),reply_markup=main_menu())
        return True
    own=a["product"] or prod
    if sit=="restock" and "خبر" not in brain.norm(text) and catalog.fresh():             # همین حالا موجود است؟ اول همان را نشان بده
        q=catalog.parse(text,own)
        if q.get("model"): own=catalog.model_name(q["model"])
        if q.get("model") and catalog.search(q):
            await run_intent(msg,price_item(),user,ctx.bot,lead=lead,dry=dry,text=text,product=own)
            return True
    it=intent_item(dialog.INTENT.get(sit,""))
    if it and it.get("enabled",True):
        await _typing(ctx.bot,msg.chat_id)
        if (it.get("action") or "")=="human" and sit!="human":
            # «گرونه»: همکار خبردار می‌شود ولی ربات ساکت نمی‌شود (run_intent یک ساعت ساکتش می‌کرد) تا سؤال بعدی بی‌جواب نماند
            await msg.reply_text(_join(lead,brain.fill(brain.pick_variant(it.get("answer",""),product=own),name="",
                product=canon_product(own),shop=SHOP_NAME,status="",hours="")) or "🙏",reply_markup=main_menu())
            brain_ctx[uid]={**c,"intent":it["id"],"ts":time.time(),"product":own}
            if not dry: await forward_to_admin(update,ctx,ack=False,count=False)
            return True
        await run_intent(msg,it,user,ctx.bot,lead=lead,dry=dry,text=text,product=own)
        if sit=="human" and not dry: await forward_to_admin(update,ctx,ack=False,count=False)
        return True
    if mood=="issue" or not prod or not catalog.fresh(): return False
    x=dialog.installment_item(text,prod) if inst_cfg() and not dialog.own_model(text) else None
    if x:
        await _typing(ctx.bot,msg.chat_id)
        await msg.reply_text(_join(esc(lead),catalog.installment_html(x,inst_cfg())),parse_mode="HTML",
            reply_markup=_cat_markup([[("🖼 عکس و جزئیات",f"cat_p_{x['id']}"),("🛒 رزرو",f"cat_rsv_{x['id']}")]]))
        brain_ctx[uid]={**c,"intent":"i_install","ts":time.time(),"product":prod}
        return True
    ans=dialog.follow_text(text,prod)
    if ans:
        await _typing(ctx.bot,msg.chat_id)
        await msg.reply_text(_join(lead,ans),reply_markup=main_menu())
        brain_ctx[uid]={**c,"ts":time.time(),"product":prod}
        return True
    return False

async def _focus_reply(update,ctx,user,raw,text,a,lead,c,dry=False):
    """جواب از روی موضوع گفتگو (focus.py). True یعنی جواب داد؛ پیام چندسؤالی و موقعیت‌های آدم‌خواه مال مسیرهای بعدی‌اند."""
    msg,bot=update.message,ctx.bot
    uid=user.id; st=await focus_of(uid); it=a["intent"]; iid=(it or {}).get("id") or ""
    if dialog.is_custom(it) or len(brain.clauses(focus.one(raw)))>1 or advice.guide(raw,text)[0]: return False
    if dialog.situation(text,c.get("intent")=="i_tradein",iid) in dialog.HUMAN|{"human","decline","trade"}: return False
    top=focus.follow_topic(text,st,iid,float(a["score"] or 0))
    if top in focus.TO_HUMAN:
        await focus_save(uid)
        if dry:
            await msg.reply_text(_join(lead,focus.EXACT)+"\n\n🧪 (در حالت واقعی، پیام برای همکار فرستاده می‌شد)"); return True
        return await forward_to_admin(update,ctx,count=False,ack_lead=_join(lead,focus.EXACT))
    r=focus.answer(text,st,inst_cfg(),iid,install=True) if top=="i_install" else None      # حساب همین گوشی، نه متن کلی
    if top and not r and (it2:=intent_item(top)) and it2.get("enabled",True):
        await _typing(bot,msg.chat_id)
        await run_intent(msg,it2,user,bot,lead=lead,text=text,dry=dry,product=a["product"] or c.get("product",""))
        return True
    r=r or focus.answer(text,st,inst_cfg(),iid,install=iid=="i_install")
    if not r:
        focus.wait(st,text); await focus_save(uid); return False
    await _typing(bot,msg.chat_id)
    xs=r["items"]
    rows=[[("🖼 عکس و جزئیات",f"cat_p_{xs[0]['id']}"),("🛒 رزرو",f"cat_rsv_{xs[0]['id']}")]] if len(xs)==1 else \
         [[(f"🖼 {focus.label(x)}"[:60],f"cat_p_{x['id']}")] for x in xs[:4]]
    if r.get("buy"): r["text"]+="\nبرای نهایی شدن، دکمه‌ی 🛒 رزرو رو بزنید؛ یا بنویسید «ثبت سفارش»."
    await msg.reply_text(_join(esc(lead),r["text"] if r["html"] else esc(r["text"])),parse_mode="HTML",
                         disable_web_page_preview=True,reply_markup=_cat_markup(rows))
    m=next((x["model"] for x in xs if x["model"]),None)
    prod=catalog.model_name(m) if m and len({x["model"] for x in xs})==1 else c.get("product","")
    did={"install":"i_install","compare":"i_compare"}.get(r.get("kind"),"")
    brain_ctx[uid]={"intent":did or iid or "i_price","ts":time.time(),"product":prod}
    await focus_save(uid)
    if not dry: _bg(remember(uid,did or "i_price",prod),"remember focus")
    return True

async def _core_reply(update,ctx,msg,user,text,lead,prod,dry,first=False):
    """جواب مغز مرکزی (هوش مصنوعی) اگر روشن است. None: خاموش یا بی‌جواب؛ وگرنه نتیجه‌ی رسیدگی."""
    _stop_typing=asyncio.Event()
    if not dry: _bg(_keep_typing(ctx.bot,msg.chat_id,_stop_typing),"typing loop")
    try: ai=await core_think(text,user,dry,first=first,product=canon_product(prod)) if first else await core_think(text,user,dry)
    finally: _stop_typing.set()
    if not ai: return None
    brain_ctx[user.id]={"ts":time.time(),"product":prod}
    await _typing(ctx.bot,msg.chat_id)
    body=_join(lead,ai["reply"].strip())
    if ai["action"]=="reply":
        # رضایت مشتری: جوابی که پسندید به دانش آفلاین می‌رود و دفعه‌ی بعد بی‌هزینه جواب داده می‌شود
        kb=(InlineKeyboardMarkup([[InlineKeyboardButton("👍 مفید بود",callback_data=f"fb_u_{ai['log_id']}"),
                                   InlineKeyboardButton("👎 نه",callback_data=f"fb_d_{ai['log_id']}")]])
            if ai.get("ask_feedback") and ai.get("log_id") and not dry else main_menu())
        await msg.reply_text(body,reply_markup=kb)
        if not dry and get_setting("ai_cc_admin"):
            _bg(forward_to_admin(update,ctx,auto={"id":"ai","button":"🤖 هوش مصنوعی: "+ai["reply"].strip()[:120]},
                                 count=False),"cc admin")
        return True
    if dry:
        await msg.reply_text(body+"\n\n🧪 (در حالت واقعی، پیام برای همکار فرستاده می‌شد)")
        return True
    await log_unmatched(text,user)
    return await forward_to_admin(update,ctx,count=False,ack_lead=body)

async def assistant_reply(update,ctx,text,user,dry=False):
    """پاسخ دستیار (_assistant_reply) و بعد، نگه داشتن موضوع گفتگو وقتی مشتری چند مدل را با هم نام برده."""
    ok=await _assistant_reply(update,ctx,text,user,dry)
    if ok and focus.show_named(await focus_of(user.id),text): await focus_save(user.id)
    return ok

async def _assistant_reply(update,ctx,text,user,dry=False):
    """پاسخ دستیار به یک پیام متنی مشتری. True یعنی رسیدگی شد.

    ترتیب: بودجه‌ی مشاور خرید → «آره/نه» به پیشنهاد قبلی → ناراحتی و شکایت
    → چند سؤال در یک پیام → نیتِ پیام / ادامه‌ی بحث / مقایسه → حرفِ روزمره
    (و «خوش برگشتید») → «منظورتون کدومه؟» → و اگر هیچ‌کدام، صادقانه به
    همکار سپردن."""
    msg=update.message; uid=user.id; now=time.time()
    intents=brain_intents()
    try:                      # غلط تایپی پیش از هر چیز: «ساام»، «ایغون ۱۱»، «سفارس بدم»
        text=brain.spell(text,intents) or text
    except Exception as e: logger.debug(f"spell: {e}")
    raw=msg.text if isinstance(getattr(msg,"text",None),str) and msg.text else text
    if not brain_ctx.get(uid):        # بعد از ری‌استارت: مدل گفتگو از حافظه‌ی ماندگار برمی‌گردد
        st=await focus_of(uid); ms={x["model"] for x in focus.items_of(st) if x["model"]}
        if len(ms)==1: brain_ctx[uid]={"product":catalog.model_name(ms.pop()),"ts":st["ts"],"intent":st.get("topic","") if st.get("last")=="topic" else ""}
    c=brain_ctx.get(uid) or {}
    text=dialog.with_prev(dialog.expand(text),c.get("product","") if now-c.get("ts",0)<CTX_TTL else "")
    a=brain.analyze(text,intents)
    tags=a["tags"]
    name=(user.first_name or "").strip()[:20]
    hour=datetime.now(IRAN_TZ).hour
    lead=""
    if "greet" in tags: lead=brain.greet_line(name,hour,text=text)
    if "tired" in tags: lead=_join(lead,brain.say("tired"))
    if not dry: _bg(record_event(uid,EV_MSG),"ev msg")

    # ۰) کارشناسی معاوضه وسط کار است
    ti=ti_state.get(uid)
    if ti and now-ti["ts"]<TI_TTL and not dry:
        if await ti_typed(msg,user,ctx.bot,ti,text): return True

    # ۰) مشاور خرید وسط کار است — جواب تایپی را می‌گیریم
    st=adv_state.get(uid)
    if st and now-st["ts"]<ADV_TTL:
        if await adv_typed(msg,user,ctx.bot,st,text,a): return True

    # ۰٫۵) جوابِ تایپیِ «منظورتون کدومه؟»
    d=c.get("dym")
    if d and now-d["ts"]<DYM_TTL:
        if await dym_typed(update,ctx,user,d,text,a,tags,dry): return True

    # ۱) «آره» / «نه» به پیشنهاد قبلی
    if c.get("offer") and now-c.get("offer_ts",0)<OFFER_TTL and ("yes" in tags or "no" in tags):
        if "yes" in tags and faq_item(c["offer"]):
            await _typing(ctx.bot,msg.chat_id)
            await run_intent(msg,faq_item(c["offer"]),user,ctx.bot,lead=lead,dry=dry,
                             product=c.get("offer_product") or c.get("product",""))
        else:
            brain_ctx.pop(uid,None)
            await msg.reply_text(_join(lead,brain.say("no")),reply_markup=main_menu())
        return True

    # ۲) ناراحتی و شکایت — اول همدلی، بعد فوری به آدم
    mood=brain.mood(raw) or brain.mood(text)
    if mood in ("complaint","wait"):
        body=_join(lead,random.choice(brain.MOOD_LEADS[mood]))
        if dry:
            await msg.reply_text(body+"\n\n🧪 (حالت آزمایش: با برچسب 🔴 فوری برای همکارها می‌رفت)")
            return True
        await _typing(ctx.bot,msg.chat_id)
        await msg.reply_text(body,reply_markup=main_menu())
        it=a["intent"]
        # کنار شکایت فقط چیزی که به کارش می‌آید؛ «معاوضه هم داریم» زیر «گوشی خریدم خاموش میشه» بی‌ربط بود
        if it and (it.get("id") in COMPLAINT_OK if mood=="complaint" else
                   (it.get("action") or "") not in ("human","notify","advisor")):
            await run_intent(msg,it,user,ctx.bot,product=a["product"],text=text)
        await forward_to_admin(update,ctx,ack=False,count=False,urgent=mood)
        # شکایت دستِ آدم است؛ ولی «چرا جواب نمیدید» شاید نیمه‌شب باشد — دستیار
        # کنار نمی‌کشد تا مشتری بی‌جواب نماند
        if mood=="complaint": set_human(uid,ctx.bot)
        return True
    if mood=="issue": lead=_join(lead,random.choice(brain.MOOD_LEADS["issue"]))

    # ۲٫۲) موقعیت‌ها («واریز کردم»، «سفارشم کجاست»، «گرونه») و سؤال ادامه‌دار درباره‌ی مدل گفتگو («باتریش چنده؟»)
    ctx_prod=c.get("product","") if now-c.get("ts",0)<CTX_TTL else ""
    # حرف همان گوشی‌هایی است که ربات نشان داد، یا ادامه‌ی همان موضوع («باتریش چنده؟»، «دومی قسطی چند؟»، «هزینش چقدره؟»)
    if mood!="issue" and await _focus_reply(update,ctx,user,raw,text,a,lead,c,dry): return True
    # هسته‌ی مرکزی اول: هر پیامی که جواب آماده‌ی کوتاه و روشن ندارد. خاموش یا بی‌جواب: موتور آفلاین پایین (مشتری معطل نمی‌ماند)
    if not dialog.instant(text,a,catalog.parse(text) if catalog.items else {},c.get("intent")=="i_tradein" and bool(ctx_prod or now-c.get("ts",0)<CTX_TTL),
                          brain.match_all(text,intents),ctx_prod):
        done=await _core_reply(update,ctx,msg,user,text,"",ctx_prod,dry,first=True)
        if done is not None: return done
    if await _dialog_reply(update,ctx,msg,user,text,a,lead,mood,ctx_prod,c,dry): return True

    # ۲٫۴) مشخصات، رنگ‌ها، حافظه‌ها و سال عرضه‌ی هر محصول اپل از دانشنامه (apple_db؛ ۶ آذر ۱۴۰۵) — نه قیمت و موجودی
    if mood!="issue":
        rs=apple_db.spec_question(text)
        if rs:
            it=faq_item("i_compare" if len(rs)>=2 else "i_specs")
            await _typing(ctx.bot,msg.chat_id)
            if it and it.get("enabled",True):          # همان مسیر نیت (آمار، حافظه‌ی گفتگو، دکمه‌ها)
                await run_intent(msg,it,user,ctx.bot,lead=lead,dry=dry,text=text)
            else:
                await _send_html(msg,_join(esc(lead),apple_db.compare(rs) if len(rs)>=2 else apple_db.card(rs[0])))
            return True

    # ۲٫۵) محصولی که فعلاً نداریم (آیپد، مک‌بوک…) — قیمت و موجودی‌اش بی‌معنی است
    oth=faq_item("i_other")
    if oth and oth.get("enabled",True) and brain.product(text).startswith(INACTIVE_BRANDS):
        await _typing(ctx.bot,msg.chat_id)
        await run_intent(msg,oth,user,ctx.bot,lead=lead,dry=dry,text=text)
        return True

    # ۲٫۷) لیست کالا: «بیشتر» (صفحه‌ی بعدِ جستجوی قبلی)، «لیست»/«چی دارید؟»، یا جستجوی
    # کالایی («مشکی زیر ۱۵۰»، «شارژر دارید») — از مسیر نیتِ قیمت، تا آمار و حافظه ثبت شود.
    # نیتِ دیگری که محکم فهمیده شده («گارانتی ۱۳ پرو») جلوتر است.
    if catalog.fresh():
        if brain.norm(text) in MORE_WORDS:
            st,res=_cat_results(uid)
            if res and (st["page"]+1)*catalog.PAGE<len(res):
                st["page"]+=1; st["ts"]=now
                await _cat_send(msg,catalog.view_results(res,st["q"],st["page"],_cat_foot(),st["title"]))
                return True
        pit=price_item(); q=catalog.parse(text,a["product"])
        # «۲۵۶ ندارید؟»، «ارزون‌ترینش»: ادامه‌ی همان مدل گفتگو
        fq=dialog.follow_query(text,ctx_prod,(a["intent"] or {}).get("id"))
        if pit and fq is not None:
            await _typing(ctx.bot,msg.chat_id)
            await run_intent(msg,pit,user,ctx.bot,lead=lead,dry=dry,text=text,product=ctx_prod)
            return True
        # «قسطی ۱۳ پرو چقدر میشه؟» — اقساط ارزان‌ترین موجودهای همان مدل
        if inst_cfg() and (q.get("model") or q.get("variant")) and \
                re.search(r"قسط|اقساط|پیش ?پرداخت",brain.norm(text)):
            res=catalog.search(q)[:2]
            if res:
                await _typing(ctx.bot,msg.chat_id)
                for x in res:
                    await msg.reply_text(catalog.installment_html(x,inst_cfg()),parse_mode="HTML",
                        reply_markup=_cat_markup([[("🖼 عکس و جزئیات",f"cat_p_{x['id']}"),
                                                   ("🛒 رزرو",f"cat_rsv_{x['id']}")]]))
                return True
        # قاعده‌ی مشترک با اینستاگرام (catalog.wants_catalog): مدل تنها یا مدل + «قیمت/دارید»، رنگ و حافظه…؛
        # معاوضه («۱۳ دارم ۵۰ روش بذارم») و نیت‌های محکم دیگر (اقساط، مقایسه…) جستجوی کالا نیستند
        if pit and catalog.wants_catalog(text,q,(a["intent"] or {}).get("id"),HAVE_RX,LIST_RX):
            await _typing(ctx.bot,msg.chat_id)
            # «قیمت ۱۳» هم مدل گفتگو را معلوم می‌کند (brain.product عدد تنها را مدل نمی‌گیرد)
            await run_intent(msg,pit,user,ctx.bot,lead=lead,dry=dry,text=text,
                             product=a["product"] or (catalog.model_name(q["model"]) if q.get("model") else ""))
            return True

    fresh=now-c.get("ts",0)<CTX_TTL
    prod=brain.carry_product(text,c.get("product","") if fresh else "")

    # ۳) چند سؤال در یک پیام
    multi=brain.match_all(text,intents)
    if multi:
        items=[x[0] for x in multi]
        await _typing(ctx.bot,msg.chat_id,200)
        for i,(it,_,clause) in enumerate(multi):
            last=i==len(multi)-1
            await run_intent(msg,it,user,ctx.bot,lead=lead if i==0 else "",
                             product=brain.carry_product(clause,prod) or prod,dry=dry,
                             text=clause,tail=last)
        if not dry:
            if any((x.get("action") or "")=="human" for x in items):
                await forward_to_admin(update,ctx,ack=False,count=False)
            elif get_setting("ai_cc_admin"):
                _bg(forward_to_admin(update,ctx,auto=_multi_label(items),count=False),"cc admin")
        return True

    # ۴) نیت پیام، یا ادامه‌ی بحث قبلی («واسه ۱۴ چی؟»)، یا دو مدل = مقایسه
    item=a["intent"]; follow=""
    if not item and len(specs.find_models(a["rest"] or text))>=2 and faq_item("i_compare"):
        item=faq_item("i_compare")
    if not item and (a["followup"] or prod) and c.get("intent") and fresh:
        item=faq_item(c["intent"])
        if item and prod: follow=f"برای {canon_product(prod)} 👇"
    if item:
        await _typing(ctx.bot,msg.chat_id,len(item.get("answer","")))
        await run_intent(msg,item,user,ctx.bot,lead=_join(lead,follow),
                         product=prod,dry=dry,text=text)
        if not dry:
            if (item.get("action") or "")=="human":
                await forward_to_admin(update,ctx,ack=False,count=False)
            elif get_setting("ai_cc_admin"):
                _bg(forward_to_admin(update,ctx,auto=item,count=False),"cc admin")
        return True

    # ۵) فقط حرف روزمره: سلام، مرسی، خداحافظ، خوبی؟، «رباتی؟»
    if tags and not a["rest"]:
        if "greet" in tags and not ({"thanks","bye","later","who"} & tags):
            mem=await recall(uid)
            if mem:
                await _typing(ctx.bot,msg.chat_id)
                await send_memory(msg,user,mem,lead=lead)
                return True
        lines=[lead] if lead else []
        quick=None
        if "who" in tags:
            lines.append(brain.who_reply(SHOP_NAME)); quick=suggest_rows(ids=["i_human"])
        if "how" in tags: lines.append(brain.say("how"))
        if "thanks" in tags: lines.append(brain.say("thanks"))
        if "bye" in tags: lines.append(brain.say("bye"))
        if "later" in tags: lines.append(brain.say("later"))
        if "laugh" in tags: lines.append(brain.say("laugh"))
        if "no" in tags: lines.append(brain.say("no"))
        if ("yes" in tags or ("greet" in tags and len(lines)==1)
                or ("tired" in tags and len(lines)<=1)):
            lines.append(brain.say(("greet_chat" if chat_mode() else "greet_only")
                                   if ("greet" in tags or "tired" in tags) else "yes_nothing"))
            quick=suggest_rows(ids=QUICK_INTENTS)
        await _typing(ctx.bot,msg.chat_id)
        await msg.reply_text(_join(*lines) or "🙂",
                             reply_markup=InlineKeyboardMarkup(quick) if quick else main_menu())
        return True

    # ۵٫۵) جواب از متن خود سایت (درباره‌ی ما، گارانتی، ارسال، راهنماها…): فقط اگر یک صفحه روشن به سؤال می‌خورد
    if mood!="issue":
        hit=sitepages.search(text)
        if hit:
            brain_ctx[uid]={"ts":now,"product":prod}
            await _typing(ctx.bot,msg.chat_id)
            await msg.reply_text(_join(lead,f"📄 {hit['title']}\n\n{hit['snippet']}\n\n🔗 ادامه در سایت: {hit['link']}"),
                                 reply_markup=main_menu())
            return True

    # ۶) نزدیک بود ولی مطمئن نیستیم — از خودِ مشتری می‌پرسیم
    # مشکلِ دستگاه را با گزینه‌سازی معطل نمی‌کنیم — مستقیم به آدم
    cands=brain.near(text,intents) if mood!="issue" else []
    if cands:
        brain_ctx[uid]={"ts":now,"product":prod,
                        "dym":{"text":text,"chat":msg.chat_id,"mid":msg.message_id,
                               "ids":[x[0]["id"] for x in cands],"ts":now,"dry":dry},
                        "unk":(text,now),"unk_n":1}
        await _typing(ctx.bot,msg.chat_id)
        if chat_mode():
            names=[f"«{topic_word(it['id']) or faq_title(it)}»" for it,_ in cands]
            q=(f"منظورتون {names[0]} بود؟ (آره / نه)" if len(names)==1 else
               f"منظورتون {' یا '.join(names)}؟ کافیه بنویسید کدوم — یا «هیچکدوم» تا از همکارم بپرسم.")
            await msg.reply_text(_join(lead,"مطمئن نیستم درست فهمیده باشم 🤔",q),reply_markup=main_menu())
        else:
            rows=[[InlineKeyboardButton(faq_title(it),callback_data=f"dym_{i}")]
                  for i,(it,_) in enumerate(cands)]
            rows.append([InlineKeyboardButton("🙋 هیچکدوم — از همکار بپرسید",callback_data="dym_x")])
            await msg.reply_text(_join(lead,"مطمئن نیستم درست فهمیده باشم 🤔 منظورتون کدومه؟"),
                                 reply_markup=InlineKeyboardMarkup(rows))
        if not dry: await log_unmatched(text,user)
        return True

    # ۶٫۵) هوش مصنوعی مرکزی (اگر در پنل وب روشن است): جواب واقعی به‌جای «متوجه نشدم» یا سپردن به همکار.
    # مشکلِ دستگاه هم از آن می‌گذرد: اگر جواب کامل نداشته باشد خودش ارجاع (handoff) می‌دهد.
    # تا جواب مغز مرکزی برسد (چند ثانیه)، «در حال نوشتن…» یکسره دیده شود، نه سکوت
    done=await _core_reply(update,ctx,msg,user,text,lead,prod,dry)
    if done is not None: return done

    # ۷) نفهمیدم — حدس نمی‌زنیم. بار اول از خودِ مشتری می‌خواهیم بازتر بنویسد (با چند موضوع
    # پرکاربرد)؛ فقط اگر پشت سر هم دوباره نفهمیدیم، یا مشکلِ دستگاه است، به همکار می‌سپاریم.
    # قبلاً همان اولین پیامِ نافهمیده گفت‌وگو را به همکار می‌داد — مشتری‌ای که فقط جور دیگری
    # پرسیده بود بی‌دلیل منتظر آدم می‌ماند.
    misses=c.get("unk_n",0) if now-c.get("ts",0)<CLARIFY_TTL else 0
    if misses==0 and mood!="issue":
        brain_ctx[uid]={"ts":now,"product":prod,"unk":(text,now),"unk_n":1}
        if not dry: await log_unmatched(text,user)
        await _typing(ctx.bot,msg.chat_id)
        quick=[] if chat_mode() else suggest_rows(ids=QUICK_INTENTS)
        await msg.reply_text(_join(lead,"🤔 دقیق متوجه نشدم. می‌شه یه‌کم بازتر بنویسید؟",
                                   "مثلاً: «قیمت ۱۳ پرو»، «با ۸۰ میلیون چی بگیرم»، «شرایط اقساط»، «آدرس فروشگاه»"
                                   +("" if chat_mode() else " — یا یکی از این‌ها 👇")),
                             reply_markup=InlineKeyboardMarkup(quick) if quick else main_menu())
        return True
    if dry:
        await msg.reply_text(_join(lead,random.choice(brain.UNKNOWN_LEADS),
                                   "(در حالت واقعی، پیام برای همکار فرستاده می‌شد)"))
        return True
    brain_ctx[uid]={"ts":now,"product":prod,"unk":(text,now)}
    await log_unmatched(text,user)
    return await forward_to_admin(update,ctx,count=False,
                                  ack_lead=_join(lead,random.choice(brain.UNKNOWN_LEADS)))


# ════════════════════════════════════════════════
#  برخورد با توهین
# ════════════════════════════════════════════════
# بار اول تذکر محترمانه، بار دوم هشدار، بار سوم (در ۲۴ ساعت) گفتگو یک ساعت
# متوقف می‌شود و مدیرها خبردار می‌شوند. پیام توهین‌آمیز نه جواب خودکار
# می‌گیرد و نه برای همکارها فوروارد می‌شود. شمارش در حافظه است.
abuse_hits: dict = {}     # uid → [زمان‌ها]
muted_until: dict = {}    # uid → تا کِی پیام‌هایش نادیده گرفته می‌شود
ABUSE_WINDOW, MUTE_MIN = 24*3600, 60

def is_muted(uid): return muted_until.get(uid,0)>time.time()

async def check_abuse(update,ctx,text,user,dry=False):
    """True یعنی پیام رسیدگی شد (توهین بود یا کاربر موقتاً ساکت است) و
    نباید جلوتر برود."""
    if not get_setting("profanity_filter"): return False
    uid=user.id; msg=update.message
    if not dry and is_muted(uid): return True
    hit=profanity.find(text,settings.get("bad_words_extra") or ())
    if not hit: return False
    if dry:
        await msg.reply_text(random.choice(profanity.WARN_1)+
                             f"\n\n🧪 (حالت آزمایش — تشخیص: «{hit}»)")
        return True
    now=time.time()
    hits=[t for t in abuse_hits.get(uid,[]) if now-t<ABUSE_WINDOW]+[now]
    abuse_hits[uid]=hits
    try: await record_event(uid,EV_ABUSE)
    except Exception as e: logger.debug(f"ev abuse: {e}")
    brain_ctx.pop(uid,None)
    if len(hits)==1: body=random.choice(profanity.WARN_1)
    elif len(hits)==2: body=profanity.WARN_2
    else:
        muted_until[uid]=now+MUTE_MIN*60; abuse_hits[uid]=[]
        body=profanity.MUTED.format(minutes=to_fa(MUTE_MIN))
        card=(f"<b>⛔️ گفتگو با یک مشتری {to_fa(MUTE_MIN)} دقیقه متوقف شد</b>\n{HR}\n"
              f"دلیل: سه پیام توهین‌آمیز در ۲۴ ساعت\n"
              f"👤 {esc(user.first_name or '—')}"+(f"  ·  @{esc(user.username)}" if user.username else "")+
              f"\n🆔 <code>{uid}</code>\n💬 «{esc(_fit(text,120))}»\n"
              "↩️ اگر لازم است، روی همین پیام ریپلای کنید.")
        for aid in ([] if await to_topic(ctx.bot,user,card,note=card) else admin_ids()):
            try:
                m=await ctx.bot.send_message(aid,card,parse_mode="HTML")
                await link_thread(aid,m.message_id,uid)
            except Exception as e: logger.error(f"abuse → {aid}: {e}")
    try: await msg.reply_text(body,reply_markup=main_menu())
    except Exception as e: logger.error(f"abuse reply: {e}")
    return True

def event_label(k):
    """برچسب خوانای یک رویداد برای کارت شناخت و گزارش هفتگی."""
    if k=="wh_page": return "🕐 ساعت کاری"
    if k=="rsv": return "🛒 رزرو کالا"
    if k=="vis": return "🗓 رزرو بازدید"
    if k.startswith("ai:"):
        it=faq_item(k[3:]); return f"💬 {faq_title(it)}" if it else "💬 پرسش"
    return SECTION_NAMES.get(k,k)

# نوع پیام → برچسبی که در اعلان ادمین می‌آید
_KIND_BY_ATTR = (("voice","🎤 ویس"),("video_note","🎥 ویدیو پیام"),("video","🎬 ویدیو"),
                 ("audio","🎵 صوت"),("photo","🖼 عکس"),("document","📎 فایل"),
                 ("contact","📇 مخاطب"),("sticker","🙂 استیکر"))

async def user_media_handler(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    """رسانه‌ای که مشتری می‌فرستد — عکس، ویس، ویدیو، فایل، مخاطب."""
    user=update.effective_user
    msg=update.message
    if is_admin(user.id): return          # مسیر ادمین در هندلرهای اختصاصی است
    await save_user(user)
    if await is_blocked(user.id): return
    if spam_check(user.id)!='ok': return
    if await check_abuse(update,ctx,msg.caption or "",user): return
    kind=next((lbl for attr,lbl in _KIND_BY_ATTR if getattr(msg,attr,None)),"پیام")
    if msg.contact and msg.contact.phone_number:      # شماره‌ای که خود مشتری فرستاد ← پرونده‌اش در پنل
        _bg(core_touch(user,msg.contact.phone_number.replace("+98","0")),"crm contact")
    # ویس: به متن تبدیل و مثل پیام نوشتاری جواب داده می‌شود (اگر کلید هوش مصنوعی در پنل هست)
    if (msg.voice or msg.audio) and get_setting("voice") and get_setting("assistant") and get_setting("faq_auto") \
            and not await human_active(user.id,ctx.bot):
        text=await voice_to_text(msg,ctx.bot)
        if text:
            tx_start(user.id,"🎤 "+text)
            ok=await assistant_reply(update,ctx,text,user)
            await asyncio.sleep(1.5); await tx_flush(ctx.bot,user)
            if ok: return
    ti=ti_state.get(user.id)
    if msg.photo and ti and time.time()-ti["ts"]<TI_TTL and ti["step"]<2 and get_setting("vision"):
        if await ti_photo(msg,user,ctx.bot,ti): return
    if msg.photo:     # شاید رسید پرداختِ سفارشی باشد که در هسته ثبت شده
        r=await core_order(user,image=True)
        if r and r.get("receipt"):
            await msg.reply_text(r["reply"],reply_markup=main_menu())
            await forward_to_admin(update,ctx,"🧾 رسید پرداخت",ack=False)
            return
        # فهم عکس (فقط با کلید هوش مصنوعی در پنل): عکس گوشی/محصول ← سؤال کوتاه ← همان جواب‌گوی ربات
        if get_setting("assistant") and get_setting("faq_auto") and get_setting("vision") \
                and not await human_active(user.id,ctx.bot):
            seen=await photo_to_text(msg,ctx.bot)
            if seen=="RECEIPT":
                await forward_to_admin(update,ctx,"🧾 احتمالاً رسید پرداخت",ack=True)
                return
            if seen and seen!="NONE":
                tx_start(user.id,"🖼 عکس"+(f" «{msg.caption[:80]}»" if msg.caption else "")+f" ← {seen}")
                ok=await assistant_reply(update,ctx,seen,user)
                try:          # خود عکس هم در تاپیک مشتری بنشیند تا همکار ببیند ربات درباره‌ی چه جواب داد
                    gid=support_group(); tid=await topic_of(user.id) if gid else 0
                    if tid: await ctx.bot.copy_message(gid,user.id,msg.message_id,message_thread_id=tid)
                except Exception as e: logger.debug(f"photo → topic: {e}")
                await asyncio.sleep(1.5); await tx_flush(ctx.bot,user)
                if ok: return
    if not await forward_to_admin(update,ctx,kind,ack=not await human_active(user.id,ctx.bot)):
        await msg.reply_text(
            ("سؤالتون رو همین‌جا بنویسید 🙂" if chat_mode()
             else "لطفاً یکی از گزینه‌های منوی زیر را انتخاب کنید 👇"),reply_markup=main_menu())

# ════════════════════════════════════════════════
#  PHOTO HANDLER
# ════════════════════════════════════════════════
async def photo_handler(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    user=update.effective_user
    # PTB در هر گروه فقط اولین هندلرِ منطبق را اجرا می‌کند؛ چون این هندلر
    # زودتر ثبت شده، عکسِ مشتری باید همین‌جا به مسیر فوروارد سپرده شود
    # وگرنه بی‌صدا دور ریخته می‌شود.
    if not is_admin(user.id):
        return await user_media_handler(update,ctx)
    mode=ctx.user_data.get("mode"); photo=update.message.photo[-1]
    if mode=="ban_up":
        key=ctx.user_data.pop("ban_key",None); ctx.user_data.pop("mode",None)
        if not key: await update.message.reply_text("❌ خطا.",reply_markup=main_menu()); return
        sizes=update.message.photo
        big=sizes[-1]                                   # نسخه‌ی اصلی (سنگین)
        main=pick_photo(sizes) or big                   # نسخه‌ی بهینه برای ارسال
        thumb=pick_photo(sizes,THUMB_MAX_W) or main     # پیش‌نمایش پنل
        b=get_banner(key)
        if b.get("uid") and b["uid"]==main.file_unique_id:
            b["active"]=True; await save_banners()
            await update.message.reply_text(
                "ℹ️ همین تصویر از قبل ثبت شده بود — دوباره آپلود نشد، فقط فعال شد.",
                reply_markup=main_menu()); return
        b.update({"file_id":main.file_id,"uid":main.file_unique_id,
                  "w":getattr(main,"width",0),"h":getattr(main,"height",0),
                  "thumb_id":thumb.file_id,"active":True})
        await save_banners()
        saved=""
        if getattr(big,"file_size",0) and getattr(main,"file_size",0) and main.file_id!=big.file_id:
            saved=(f"\n📉 به‌جای {human_kb(big.file_size)}، نسخه‌ی "
                   f"{human_kb(main.file_size)} استفاده می‌شود.")
        await update.message.reply_text(
            f"✅ بنر «{SECTION_NAMES.get(key,key)}» ثبت شد.\n"
            f"📐 {to_fa(getattr(main,'width',0))}×{to_fa(getattr(main,'height',0))}"
            f"{saved}\n\n♻️ این تصویر فقط یک‌بار آپلود می‌شود و از این پس بدون "
            f"آپلود مجدد برای کاربران ارسال می‌گردد.",
            reply_markup=main_menu()); return
    if mode=="faq_photo":
        fid=ctx.user_data.pop("faq_id",None); ctx.user_data.pop("mode",None)
        it=faq_item(fid)
        if not it:
            await update.message.reply_text("❌ یافت نشد.",reply_markup=main_menu()); return
        await faq_set_photo(update.message,it)
        return
    if mode=="broadcast":
        ctx.user_data.pop("mode",None); caption=update.message.caption or""
        bc=pick_photo(update.message.photo) or photo   # سبک‌تر = ارسال سریع‌تر به همه
        ctx.user_data["bc_text"]=caption; ctx.user_data["bc_photo"]=bc.file_id
        aud=ctx.user_data.get("bc_aud","all"); n=len(await bc_uids(aud))
        await update.message.reply_text(
            f"👁 پیش‌نمایش بالا.\n🎯 {bc_label(aud)} — {to_fa(n)} نفر\nچه کار کنم؟",
            reply_markup=bc_confirm_kb())
        return
    # میان‌بر: عکس با کپشن #کلیدواژه → عکسِ همان سؤال آماده عوض می‌شود.
    # کارِ روزانه‌ی «لیست قیمت امروز» را یک‌مرحله‌ای می‌کند.
    cap=(update.message.caption or "").strip()
    if cap.startswith("#"):
        it=faq_by_key(cap[1:].strip())
        if it:
            await faq_set_photo(update.message,it); return
        await update.message.reply_text(
            f"❌ سؤال آماده‌ای با کلیدواژه‌ی «{cap[1:].strip()}» پیدا نشد.",
            reply_markup=main_menu()); return
async def faq_set_photo(msg,it):
    """عکس سؤال آماده.

    برخلاف بنرها اینجا بزرگ‌ترین نسخه را برمی‌داریم: پای لیست قیمت،
    خوانا بودن متنِ داخل عکس از چند کیلوبایت صرفه‌جویی مهم‌تر است.
    """
    pic=msg.photo[-1]
    it["photo"]=pic.file_id; it["photo_at"]=gregorian_now()
    if not it.get("enabled",True):
        it["enabled"]=True            # عکس گذاشتی یعنی می‌خواهی استفاده شود
    await save_faq()
    size=f"  ·  {human_kb(pic.file_size)}" if getattr(pic,"file_size",0) else ""
    await msg.reply_text(
        f"✅ عکس «{faq_title(it)}» ثبت شد — {faq_photo_stamp(it)}{size}\n"
        f"📐 {to_fa(getattr(pic,'width',0))}×{to_fa(getattr(pic,'height',0))}\n"
        f"♻️ فقط یک‌بار آپلود می‌شود و از این پس بدون آپلود دوباره ارسال می‌گردد.",
        reply_markup=main_menu())

# ════════════════════════════════════════════════
#  LOCATION HANDLER — ثبت لوکیشن بخش‌ها
# ════════════════════════════════════════════════
async def location_handler(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    user=update.effective_user
    if not is_admin(user.id): return
    if ctx.user_data.get("mode")!="loc_up": return
    key=ctx.user_data.pop("loc_key",None); ctx.user_data.pop("mode",None)
    if not key:
        await update.message.reply_text("❌ خطا.",reply_markup=main_menu()); return
    msg=update.message
    # هم «موقعیت مکانی» ساده و هم «مکان/Venue» فورواردشده پشتیبانی می‌شود
    ven=getattr(msg,"venue",None)
    loc=getattr(msg,"location",None) or (ven.location if ven else None)
    if not loc:
        await update.message.reply_text("❌ موقعیت دریافت نشد.",reply_markup=main_menu()); return
    pl=get_place(key)
    pl["lat"]=loc.latitude; pl["lon"]=loc.longitude; pl["active"]=True
    if ven:
        pl["title"]=ven.title or pl.get("title") or SHOP_NAME
        pl["address"]=ven.address or pl.get("address") or ""
    else:
        pl.setdefault("title",SHOP_NAME) or None
        if not pl.get("title"): pl["title"]=SHOP_NAME
        if not pl.get("address"):
            # متن همان بخش (بدون لینک نقشه) به‌عنوان آدرس پیش‌فرض — چون از این
            # پس متن جداگانه‌ای ارسال نمی‌شود و همه‌چیز داخل کارت است
            body=strip_map_links(responses.get(key,"") or "").strip()
            pl["address"]=" ".join(body.split())[:255]
    ok=await save_places()
    await update.message.reply_text(
        ("✅ لوکیشن ثبت و فعال شد." if ok else "⚠️ ثبت شد ولی روی دیسک ذخیره نشد!")
        + "\n\nاز این پس وقتی کاربر این بخش را باز کند، نقشه داخل خودِ تلگرام"
          " برایش می‌آید — بدون نیاز به لینک بیرونی.",
        reply_markup=main_menu())
    try: await send_place_preview(update.message,key)
    except Exception as e: logger.error(f"preview after set: {e}")
    await update.message.reply_text(place_text(key),reply_markup=place_kb(key))

# ════════════════════════════════════════════════
#  DOCUMENT HANDLER (backup import)
# ════════════════════════════════════════════════
async def document_handler(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    user=update.effective_user
    if not is_admin(user.id):
        return await user_media_handler(update,ctx)   # فایل مشتری گم نشود
    mode=ctx.user_data.get("mode")
    if mode!="backup_restore": return
    if not is_owner(user.id):
        ctx.user_data.pop("mode",None)
        return await update.message.reply_text("⛔ بازگردانی فقط دستِ مالک ربات است.",
                                               reply_markup=main_menu())
    ctx.user_data.pop("mode",None)
    doc=update.message.document
    if not (doc.file_name or "").endswith(".zip"):
        await update.message.reply_text("❌ فقط فایل ZIP قابل قبول است.",reply_markup=main_menu()); return
    await update.message.reply_text("⏳ در حال بازگردانی...")
    ok,result=await restore_backup(ctx.bot,doc.file_id)
    if ok: await update.message.reply_text(f"✅ بک‌آپ بازگردانی شد.\nفایل‌ها: {', '.join(result)}",reply_markup=main_menu())
    else: await update.message.reply_text(f"❌ خطا: {result}",reply_markup=main_menu())

# ════════════════════════════════════════════════
#  MAIN
# ════════════════════════════════════════════════
def _spawn(coro,name):
    """تسک پس‌زمینه با گزارش مرگ.

    با ensure_future خالی، اگر تسکی استثنا بدهد پایتون فقط هنگام جمع‌آوری
    زباله یک هشدار می‌دهد و عملاً بی‌صدا می‌میرد — یعنی یک قابلیت تا
    ری‌استارت بعدی از کار می‌افتد و کسی نمی‌فهمد.
    """
    t=asyncio.ensure_future(coro)
    def _done(f):
        try: f.result()
        except asyncio.CancelledError: pass
        except Exception as e:
            logger.error(f"⛔ تسک پس‌زمینه‌ی «{name}» متوقف شد: {e}",exc_info=True)
    t.add_done_callback(_done)
    return t

async def post_init(app):
    await init_db(); await load_human(); catalog.load(CATALOG_FILE); sitepages.load(SITE_PAGES_FILE); await load_pages(); await load_topics(); await load_data(); await load_banners()
    await load_workhours(); await load_buttons(); await load_settings()
    await load_stats(); await load_menu(); await load_places(); await load_backup_registry()
    await load_admins(); await bc_load(); await load_faq(); await load_unmatched()
    await load_learn(); await load_reg()
    _spawn(_spam_cleanup_loop(),"پاکسازی")
    _spawn(_stats_flush_loop(),"ذخیره‌ی آمار")
    _spawn(_auto_backup_loop(app.bot),"بکاپ هفتگی")
    _spawn(_bc_loop(app.bot),"پخش همگانی")
    _spawn(_pending_loop(app.bot),"پیام‌های بی‌جواب")
    _spawn(_human_wait_loop(app.bot),"انتظار برای همکار")
    _spawn(_catalog_loop(app.bot),"لیست کالای سایت")
    _spawn(_site_pages_loop(),"صفحه‌های سایت")
    _spawn(_morning_loop(app.bot),"گزارش صبحگاهی")
    _spawn(_aftersale_loop(app.bot),"پیگیری بعد از خرید")
    _spawn(_visit_loop(app.bot),"یادآوری بازدید")
    _spawn(_sla_loop(app.bot),"هشدار انتظار")
    if SHARED_FILES: _spawn(_shared_loop(),"دانش مشترک با تلگرام")
    _spawn(_panel_inbox_loop(app.bot),"تغییرهای پنل وب")
    _spawn(_status_loop(),"گزارش وضعیت")
    _spawn(_ig_notify_loop(app.bot),"خبرهای اینستاگرام")
    global BOT_USERNAME
    try:
        me=await app.bot.get_me(); BOT_USERNAME=me.username or ""
    except Exception as e: logger.warning(f"get_me: {e}")
    try:
        if chat_mode():
            # مشتری حتی دکمه‌ی Menu تلگرام را هم نمی‌بیند؛ فقط مدیرها فهرست دستور دارند
            await app.bot.set_my_commands([],scope=BotCommandScopeDefault())
        else:
            await app.bot.set_my_commands([BotCommand("start","شروع و نمایش منو"),
                                           BotCommand("help","راهنما")])
        # مدیرها: دستورهای گزارش هم در دکمه‌ی Menu، تا لازم به تایپ نباشد
        for aid in admin_ids():
            try:
                await app.bot.set_my_commands(
                    [BotCommand("admin","پنل مدیریت"),BotCommand("review","سؤال‌های نفهمیده و درصد فهم"),
                     BotCommand("brief","گزارش امروز"),BotCommand("staff","عملکرد تیم"),
                     BotCommand("demand","تقاضا: خواستند و نداشتیم"),BotCommand("tradein","جدول کارشناسی معاوضه"),
                     BotCommand("test","امتحان مثل مشتری"),BotCommand("ask","فهم دستیار از یک جمله"),
                     BotCommand("start","صفحه‌ی مشتری")],
                    scope=BotCommandScopeChat(aid))
            except Exception as e: logger.debug(f"admin commands {aid}: {e}")
        # چیزی که کاربر پیش از زدن Start می‌بیند
        if get_setting("assistant"):
            short=(f"🤖 دستیار هوشمند {SHOP_NAME} — قیمت، اقساط، گارانتی، معاوضه و آدرس؛ "
                   "فقط بپرسید")
            desc=(f"🤖 دستیار هوشمند {SHOP_NAME}\n\n"
                  "سؤالتان را مثل چت با یک آدم بنویسید؛ همان لحظه جواب می‌گیرید ⚡️\n\n"
                  "💬 «آیفون ۱۳ پرو قیمتش چنده؟»\n"
                  "💬 «قسطی با چک میشه خرید؟»\n"
                  "💬 «رجیستر شده دارید؟»\n"
                  "💬 «گوشیمو معاوضه می‌کنید؟»\n\n"
                  "قیمت روز، اقساط، گارانتی، ارسال به سراسر ایران، آدرس و ساعت کاری — "
                  "و هر جا لازم باشد، همکاران ما همین‌جا وارد گفتگو می‌شوند.\n\n"
                  "برای شروع «Start» را بزنید.")
        else:
            short=f"پشتیبانی {SHOP_NAME} — آدرس، ساعت کاری، شبکه‌های اجتماعی و پاسخ به سؤالات شما"
            desc=(f"به پشتیبانی {SHOP_NAME} خوش آمدید 👋\n\n"
                  "اینجا می‌توانید:\n"
                  "• آدرس فروشگاه و موقعیت روی نقشه را ببینید\n"
                  "• از ساعت کاری امروز باخبر شوید\n"
                  "• به سایت و شبکه‌های اجتماعی ما دسترسی داشته باشید\n"
                  "• شرایط خرید اقساطی را بخوانید\n"
                  "• سؤالتان را بپرسید و از همکاران ما پاسخ بگیرید\n\n"
                  "برای شروع دکمه‌ی «Start» را بزنید.")
        await app.bot.set_my_short_description(short[:120])
        await app.bot.set_my_description(desc[:512])
    except Exception as e: logger.warning(f"معرفی ربات: {e}")
    logger.info("✅ ربات راه‌اندازی شد")

async def on_error(update:object,ctx:ContextTypes.DEFAULT_TYPE):
    """هر خطای گرفته‌نشده — به ادمین گزارش می‌شود و کاربر بی‌پاسخ نمی‌ماند."""
    if isinstance(ctx.error,Conflict):
        logger.error("⛔ Conflict — یک نسخه دیگر از همین ربات هم‌زمان در حال اجراست. "
                     "با `systemctl status telegram-bot` و `pgrep -af bot.py` بررسی کنید "
                     "و نسخه اضافی را ببندید.")
        return
    # قطعیِ چندثانیه‌ایِ خودِ تلگرام (Bad Gateway، timeout) — ربات خودش دوباره وصل می‌شود؛ پیام «خطا»
    # به مشتری و گزارش به مالک فقط نگرانی بی‌مورد بود. BadRequest هم زیرشاخه‌ی NetworkError است ولی باگ واقعی است.
    if isinstance(ctx.error,NetworkError) and not isinstance(ctx.error,BadRequest):
        logger.warning(f"قطعی موقت تلگرام: {ctx.error}")
        return
    logger.error("خطای گرفته‌نشده:",exc_info=ctx.error)
    # ۱) کاربر بی‌پاسخ نماند
    try:
        if isinstance(update,Update) and update.effective_message:
            await update.effective_message.reply_text(
                "❌ خطایی رخ داد. لطفاً دوباره تلاش کنید یا /start را بزنید.")
    except Exception: pass
    # ۲) ادمین خبردار شود (با محدودیت نرخ تا در خطای پیاپی اسپم نشود)
    global _last_err_report
    now=time.time()
    if now-_last_err_report < _ERR_REPORT_GAP: return
    _last_err_report=now
    try:
        tb="".join(traceback.format_exception(type(ctx.error),ctx.error,ctx.error.__traceback__))[-1200:]
        who=""
        if isinstance(update,Update) and update.effective_user:
            u=update.effective_user; who=f"\n👤 {u.first_name or'—'} | 🆔 {u.id}"
        await ctx.bot.send_message(OWNER_ID,f"⚠️ خطای ربات{who}\n\n<pre>{html.escape(tb)}</pre>",
                                   parse_mode="HTML")
    except Exception as e: logger.error(f"گزارش خطا به ادمین نرسید: {e}")

async def post_shutdown(app):
    """قبل از خاموش‌شدن — flush داده‌ها و بستن دیتابیس.

    بستن db حیاتی است: aiosqlite یک رشته‌ی non-daemon می‌سازد، پس اگر اتصال
    باز بماند پروسه هرگز خارج نمی‌شود. systemd آن‌وقت تا TimeoutStopSec صبر
    می‌کند (پیش‌فرض ۹۰ ثانیه) و سرویس در حالت deactivating گیر می‌کند؛ در همان
    فاصله نسخه‌ی جدید با نسخه‌ی قدیمی روی getUpdates تداخل (Conflict) پیدا
    می‌کند و ربات عملاً از کار می‌افتد.
    """
    global db,_bc_task
    try: await drain_bg()
    except Exception as e: logger.debug(f"drain: {e}")
    await save_faq()
    if _stats_dirty:   await save_stats();   logger.info("shutdown: stats saved")
    # پخش نیمه‌تمام: تسک را ببند و شماره‌ی آخرین نفر را ذخیره کن تا اجرای
    # بعدی دقیقاً از نفر بعدی ادامه دهد (نه از اول، نه با پیام تکراری).
    if _bc_task is not None and not _bc_task.done():
        _bc_task.cancel()
        try: await _bc_task
        except Exception: pass
    if _bc_job is not None:
        await bc_save(); logger.info(f"shutdown: پخش در {_bc_job['i']}/{len(_bc_job['queue'])} ذخیره شد")
    if db is not None:
        try:
            await db.close(); db=None
            logger.info("shutdown: دیتابیس بسته شد")
        except Exception as e: logger.error(f"بستن دیتابیس هنگام خاموشی: {e}")
    logger.info("✅ shutdown clean")

def _fast_request(pool,read):
    """اتصال سریع به تلگرام:
    • IPv4 اجباری — IPv6 خروجیِ سرور کار نمی‌کند و هر اتصال تازه اول آن را
      امتحان می‌کرد (با FORCE_IPV4=0 خاموش می‌شود)
    • اتصال‌ها ۶۰ ثانیه گرم می‌مانند (پیش‌فرض httpx فقط ۵ ثانیه)، پس پیام
      بعدی بدون دست‌دادن TLS تازه فرستاده می‌شود"""
    import httpx
    from telegram.request import HTTPXRequest
    tkw={"limits":httpx.Limits(max_connections=pool,max_keepalive_connections=pool,
                               keepalive_expiry=60.0),"retries":1}
    if os.getenv("FORCE_IPV4","1")!="0": tkw["local_address"]="0.0.0.0"
    return HTTPXRequest(connection_pool_size=pool,pool_timeout=20.0,connect_timeout=10.0,
                        read_timeout=read,write_timeout=20.0,
                        httpx_kwargs={"transport":httpx.AsyncHTTPTransport(**tkw)})

def main():
    app=(ApplicationBuilder()
         .bot(TxBot(TOKEN,request=_fast_request(64,20.0),get_updates_request=_fast_request(4,35.0),
                    **({"base_url":"https://tapi.bale.ai/bot","base_file_url":"https://tapi.bale.ai/file/bot"} if IS_BALE else {})))
         .post_init(post_init).post_shutdown(post_shutdown)
         # پیش‌فرض PTB آپدیت‌ها را «یکی‌یکی» پردازش می‌کند: اگر ارسال عکس یک
         # کاربر یک ثانیه طول بکشد، بقیه‌ی کاربران پشتش صف می‌کشند. با موازی
         # کردن، هر کاربر مستقل از بقیه پاسخ می‌گیرد.
         .concurrent_updates(32)
         .build())
    # گروه ۱- : ریپلای مدیر روی پیام مشتری زودتر از هر هندلر دیگری دیده می‌شود.
    # اگر واقعاً پاسخ بود، ApplicationHandlerStop جلوی پردازش دوباره را می‌گیرد؛
    # وگرنه پیام مسیر عادی خودش را ادامه می‌دهد.
    # کانال خاموش از پنل وب igbot: پیش از هر هندلر دیگری
    app.add_handler(TypeHandler(Update,channel_gate),group=-10)
    app.add_handler(MessageHandler(~filters.COMMAND,topic_relay),group=-2)
    app.add_handler(MessageHandler(~filters.COMMAND,reply_relay),group=-1)
    app.add_handler(CommandHandler("setgroup",cmd_setgroup))
    app.add_handler(CommandHandler("demand",cmd_demand))
    app.add_handler(CommandHandler("tradein",cmd_tradein))
    app.add_handler(CommandHandler("review",cmd_review))
    app.add_handler(CommandHandler("brief",cmd_brief))
    app.add_handler(CommandHandler("invite",cmd_invite))
    app.add_handler(CommandHandler("staff",cmd_staff))
    app.add_handler(CommandHandler("sla",cmd_sla))
    app.add_handler(CommandHandler("refreward",cmd_refreward))
    app.add_handler(CommandHandler("installment",cmd_installment))
    app.add_handler(CommandHandler("start",cmd_start))
    app.add_handler(CommandHandler("help",cmd_help))
    app.add_handler(CommandHandler("admin",cmd_admin))
    app.add_handler(CommandHandler("ask",cmd_ask))
    app.add_handler(CommandHandler("test",cmd_test))
    app.add_handler(CommandHandler("badword",cmd_badword))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(MessageHandler(filters.PHOTO & ~filters.COMMAND,photo_handler))
    app.add_handler(MessageHandler(filters.Document.ZIP & ~filters.COMMAND,document_handler))
    app.add_handler(MessageHandler(filters.LOCATION | filters.VENUE,location_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text_handler))
    # رونوشت گفت‌وگو در تاپیک، بعد از این‌که text_handler همه‌ی جواب‌هایش را فرستاد
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,transcript_flush),group=5)
    # هر چیز دیگری که مشتری بفرستد — ویس، ویدیو، فایل، مخاطب، استیکر.
    # بدون این، پیام مشتری بی‌صدا دور ریخته می‌شد.
    app.add_handler(MessageHandler(
        (filters.VOICE | filters.VIDEO | filters.VIDEO_NOTE | filters.AUDIO
         | filters.Document.ALL | filters.CONTACT | filters.Sticker.ALL) & ~filters.COMMAND,
        user_media_handler))
    app.add_error_handler(on_error)
    print("🚀 ربات در حال اجراست...")
    app.run_polling(drop_pending_updates=True, poll_interval=0.0, timeout=30)

if __name__=="__main__":
    main()