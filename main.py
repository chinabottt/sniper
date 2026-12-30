import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta

try:
    import uvloop
    uvloop.install()
except ImportError:
    pass

from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    PasswordHashInvalidError,
    FloodWaitError,
    BotResponseTimeoutError,
)

# ================= تنظیمات اصلی (خوانده‌شده از Railway Variables) =================
API_ID = int(os.environ.get("API_ID", 8477522))
API_HASH = os.environ.get("API_HASH", "366c19cf69e02cad530261ad81212a85")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9076213879:AAFF8xiWW4HlmJkhv_FstcI_HpR1wIUTAFE")
ADMIN_ID = int(os.environ.get("ADMIN_ID", 8816703339))
TARGET_BOT_USERNAME = os.environ.get("TARGET_BOT", "PulseSMSReBoT").lstrip("@")

DATA_DIR = "/app/data" if os.path.exists("/app/data") else "."
DATA_FILE = os.path.join(DATA_DIR, "sim_hunter_data.json")
BOT_SESSION = os.path.join(DATA_DIR, "sim_hunter_bot")
# ==============================================================================

COUNTRIES_LIST = [
    ("🇹🇭 تایلند", "Thailand"),
    ("🇲🇽 مکزیک", "Mexico"),
    ("🇩🇿 الجزایر", "Algeria"),
    ("🇦🇷 آرژانتین", "Argentina"),
    ("🇮🇩 اندونزی", "Indonesia"),
    ("🇦🇱 آلبانی", "Albania"),
    ("🇩🇪 آلمان", "Germany"),
    ("🇦🇹 اتریش", "Austria"),
    ("🇦🇲 ارمنستان", "Armenia"),
    ("🇯🇴 اردن", "Jordan"),
    ("🇺🇾 اروگوئه", "Uruguay"),
    ("🇺🇿 ازبکستان", "Uzbekistan"),
    ("🇦🇺 استرالیا", "Australia"),
    ("🇦🇫 افغانستان", "Afghanistan"),
    ("🇦🇪 امارات", "UAE"),
    ("🇮🇹 ایتالیا", "Italy"),
    ("🇺🇦 اوکراین", "Ukraine"),
    ("🇧🇷 برزیل", "Brazil"),
    ("🇬🇧 بریتانیا", "United Kingdom"),
    ("🇹🇷 ترکیه", "Turkey"),
    ("🇹🇳 تونس", "Tunisia"),
    ("🇷🇺 روسیه", "Russia"),
    ("🇸🇪 سوئد", "Sweden"),
    ("🇨🇭 سوئیس", "Switzerland"),
    ("🇫🇷 فرانسه", "France"),
    ("🇵🇭 فیلیپین", "Philippines"),
    ("🇨🇴 کلمبیا", "Colombia"),
    ("🇲🇾 مالزی", "Malaysia"),
    ("🇪🇬 مصر", "Egypt"),
    ("🇲🇦 مراکش", "Morocco"),
    ("🇮🇳 هند", "India"),
    ("🇻🇳 ویتنام", "Vietnam"),
    ("🇺🇸 آمریکا", "USA"),
]

FA_TO_EN = {fa.split(" ", 1)[1]: en for fa, en in COUNTRIES_LIST}
EN_TO_FA = {en: fa.split(" ", 1)[1] for fa, en in COUNTRIES_LIST}
EN_TO_FLAG_LABEL = {en: f"{fa.split(' ', 1)[1]} {fa.split(' ', 1)[0]}" for fa, en in COUNTRIES_LIST}

AVAILABLE_KEYWORDS = (
    "now available",
    "country available",
    "available for purchase",
    "موجود شد",
    "هم‌اکنون موجود",
    "هم اکنون موجود",
    "آماده خرید",
    "قابل خرید",
    "کشور موجود",
    "خرید اکنون",
)

BUY_BTN_KEYWORDS = ("buy", "خرید")

RESERVED_OTP_KEYWORDS = (
    "number reserved",
    "otp received",
    "waiting for otp",
    "شماره رزرو",
    "رزرو شد",
    "کد دریافت",
    "دریافت کد",
    "در انتظار کد",
    "کد تایید",
)

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

bot = TelegramClient(BOT_SESSION, API_ID, API_HASH)

active_clients = {}    # {uid: TelegramClient}
user_states = {}       # {uid: {"step": ...}}
login_clients = {}     # {uid: TelegramClient}
sent_cache = {}        # {uid: set()}
pending_otps = {}      # {uid: {msg_id: timestamp}}
reserve_clicks = {}    # {uid: [(event_t0, country_label, click_ms), ...]}
number_sessions = {}   # {(uid, pulse_msg_id): dict} برای ذخیره پیام پین‌شده و تایمر


# ---------------- مدیریت دیتابیس ----------------
def load_data():
    if not os.path.exists(DATA_FILE):
        return {"users": {}}
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data():
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


db = load_data()


def get_user(uid: int):
    suid = str(uid)
    if suid not in db["users"]:
        exp = (datetime.now() + timedelta(days=3650)).strftime("%Y-%m-%d %H:%M") if uid == ADMIN_ID else None
        db["users"][suid] = {
            "expire_at": exp,
            "session": None,
            "phone": None,
            "is_on": False,
            "max_price": 1.0,
            "countries": [],
            "vip_repeat": True,
            "repeat_delay": 1.0,
            "repeat_count": 10,
            "max_uncoded": 0,
            "stats_total_res": 0,
            "stats_total_otp": 0,
            "last_reserve": "—",
            "avg_speed_ms": 0,
        }
        save_data()
    return db["users"][suid]


def has_active_sub(uid: int) -> bool:
    if uid == ADMIN_ID:
        return True
    u = get_user(uid)
    if not u.get("expire_at"):
        return False
    try:
        exp = datetime.strptime(u["expire_at"], "%Y-%m-%d %H:%M")
        return datetime.now() < exp
    except Exception:
        return False


# ---------------- کیبورد اصلی ----------------
def main_reply_keyboard(uid: int):
    rows = [
        [Button.text("📁 اکانت‌های من", resize=True), Button.text("➕ افزودن اکانت", resize=True)],
        [Button.text("👤 وضعیت اشتراک", resize=True), Button.text("📊 آمار من", resize=True)],
        [Button.text("ℹ️ راهنما", resize=True), Button.text("🎫 پشتیبانی", resize=True)],
    ]
    if uid == ADMIN_ID:
        rows.append([Button.text("👑 پنل مدیریت ادمین", resize=True)])
    return rows


# ---------------- پنل تنظیمات اکانت ----------------
def account_settings_text(u: dict) -> str:
    return f"⚙️ **تنظیمات اکانت** `{u['phone']}`"


def account_settings_buttons(u: dict):
    on_btn = Button.inline("🟢 روشن (لمس = خاموش)", b"acc_toggle") if u["is_on"] else Button.inline("🔴 خاموش (لمس = روشن)", b"acc_toggle")
    price_lbl = "نامحدود" if u["max_price"] <= 0 else f"{u['max_price']}$"

    if not u["countries"]:
        c_lbl = "همه کشورها"
    else:
        fa_names = [EN_TO_FA.get(c, c) for c in u["countries"]]
        c_lbl = "، ".join(fa_names[:3]) + ("..." if len(fa_names) > 3 else "")

    vip_lbl = "روشن ✅" if u["vip_repeat"] else "خاموش ❌"
    uncoded_lbl = "نامحدود" if u["max_uncoded"] <= 0 else str(u["max_uncoded"])

    return [
        [on_btn],
        [Button.inline(f"💲 سقف قیمت: {price_lbl}", b"acc_price")],
        [Button.inline(f"🌍 کشورها: {c_lbl}", b"acc_countries")],
        [Button.inline("🕐 ساعت فعالیت: همیشه", b"acc_hours")],
        [Button.inline(f"🔥 حالت VIP (تکرار کلیک): {vip_lbl}", b"acc_vip")],
        [Button.inline(f"⏱ فاصله‌ی تکرار: هر {u['repeat_delay']} ثانیه", b"acc_delay")],
        [Button.inline(f"🔢 تعداد کلیک روی هر پیام: {u['repeat_count']}", b"acc_clicks")],
        [Button.inline(f"🧱 سقف شماره‌ی بدون کد: {uncoded_lbl}", b"acc_uncoded")],
        [Button.inline("📊 آمار من", b"acc_stats")],
        [Button.inline("🗑 حذف اکانت", b"acc_delete_confirm")],
        [Button.inline("🔙 بازگشت", b"acc_list")],
    ]


def countries_keyboard(u: dict):
    selected = set(u["countries"])
    rows = []
    row = []
    for fa_flag, en_name in COUNTRIES_LIST:
        mark = " ✅" if en_name in selected else ""
        row.append(Button.inline(f"{fa_flag}{mark}", f"ctog_{en_name}".encode()))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    rows.append([
        Button.inline("🌐 همه کشورها", b"ctog_ALL"),
        Button.inline("✍️ تایپ دستی", b"ctog_MANUAL"),
    ])
    rows.append([Button.inline("🔙 بازگشت", b"acc_open")])
    return rows


# ---------------- توابع کمکی کارت‌ها و استخراج اطلاعات ----------------
def detect_country_label(text: str) -> str:
    text_lower = text.lower()
    for fa_flag, en_name in COUNTRIES_LIST:
        fa_name = fa_flag.split(" ", 1)[1]
        if en_name.lower() in text_lower or fa_name in text_lower:
            return EN_TO_FLAG_LABEL[en_name]
    return "نامشخص"


def format_duration_fa(ms: int) -> str:
    if ms < 1000:
        return f"{ms} میلی‌ثانیه"
    return f"{ms / 1000:.2f} ثانیه"


def build_reserve_card_buttons(country_label: str, click_ms: int, reply_ms: int, status_text: str):
    return [
        [Button.inline(f"🌍 {country_label}", b"noop")],
        [Button.inline(f"⚡️ سرعت زدن دکمه: {click_ms} میلی‌ثانیه", b"noop")],
        [Button.inline(f"🤖 جواب ربات: {format_duration_fa(reply_ms)}", b"noop")],
        [Button.inline(status_text, b"noop")],
    ]


def build_number_received_buttons(country_label: str, phone: str, remaining_sec: int, otp_group_url: str, click_ms: int, arrived_sec: float):
    mins, secs = divmod(max(0, remaining_sec), 60)
    rows = [
        [Button.inline(f"🌍 {country_label}", b"noop")],
        [Button.inline(f"📱 {phone}", b"noop")],
        [Button.inline(f"⏳ زمان مانده برای کد: {mins:02d}:{secs:02d}", b"noop")],
    ]
    if otp_group_url:
        rows.append([Button.url("👥 گروه گزارش‌ها", otp_group_url)])
    rows.append([Button.inline(f"⚡️ سرعت زدن دکمه: {click_ms} میلی‌ثانیه", b"noop")])
    rows.append([Button.inline(f"⏱ شماره {arrived_sec:.2f} ثانیه بعد از دیدن پیام رسید", b"noop")])
    return rows


def build_otp_pinned_buttons(country_label: str, phone: str, otp: str, acc_name: str, otp_group_url: str, click_ms: int):
    rows = [
        [Button.inline(f"🌍 {country_label}", b"noop")],
        [Button.inline(f"📱 {phone}", b"noop")],
        [Button.inline(f"🔑 {otp}", b"noop")],
    ]
    if acc_name:
        rows.append([Button.inline(f"👤 {acc_name}", b"noop")])
    if otp_group_url:
        rows.append([Button.url("👥 گروه گزارش‌ها", otp_group_url)])
    rows.append([Button.inline(f"⚡️ سرعت زدن دکمه: {click_ms} میلی‌ثانیه", b"noop")])
    rows.append([Button.inline("✅ کد دریافت شد", b"noop")])
    return rows


def extract_details_from_pulse(event):
    """استخراج شماره، کد OTP، نام اکانت (در صورت وجود) و لینک گروه گزارش‌ها"""
    raw_text = (event.raw_text or "").translate(PERSIAN_DIGITS)
    btn_texts = []
    otp_group_url = None

    if event.buttons:
        for row in event.buttons:
            for btn in row:
                t = (getattr(btn, "text", "") or "").translate(PERSIAN_DIGITS).strip()
                url = getattr(btn, "url", None)
                if url and any(k in t.lower() for k in ("otp", "group", "گزارش", "گروه")):
                    otp_group_url = url
                if t:
                    btn_texts.append(t)

    combined = raw_text + "\n" + "\n".join(btn_texts)
    phone_match = re.search(r"\+\d{7,16}", combined)
    phone = phone_match.group(0) if phone_match else None

    otp = None
    for bt in btn_texts:
        if re.fullmatch(r"\d{4,8}", bt.strip()):
            otp = bt.strip()
            break

    raw_lower = raw_text.lower()
    if not otp and any(k in raw_lower for k in ("otp received", "کد دریافت", "دریافت کد", "کد تایید")):
        for m in re.findall(r"\b\d{4,8}\b", raw_text):
            if not phone or m not in phone:
                otp = m
                break

    # استخراج نام اکانت اگر در دکمه‌ها یا متن باشد (مثل Laura Taylor)
    acc_name = None
    ignore_words = ("otp", "group", "buy", "number", "reserved", "waiting", "received", "گروه", "گزارش", "شماره", "کد")
    for bt in btn_texts:
        b_low = bt.lower()
        if phone and phone in bt:
            continue
        if otp and otp == bt.strip():
            continue
        if any(w in b_low for w in ignore_words):
            continue
        if detect_country_label(bt) != "نامشخص":
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z\s]{2,30}", bt.strip()):
            acc_name = bt.strip()
            break

    return phone, otp, acc_name, otp_group_url


def extract_price(text: str):
    clean = text.translate(PERSIAN_DIGITS)
    m = re.search(r"(?:\$\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*\$)", clean)
    if m:
        val = m.group(1) or m.group(2)
        try:
            return float(val)
        except ValueError:
            return None
    return None


def matches_selected_countries(selected_countries: list, text_lower: str) -> bool:
    if not selected_countries:
        return True
    for c in selected_countries:
        if c.lower() in text_lower:
            return True
        fa_name = EN_TO_FA.get(c)
        if fa_name and fa_name in text_lower:
            return True
    return False


def cleanup_expired_pending(uid: int):
    now = time.time()
    p = pending_otps.setdefault(uid, {})
    expired = [mid for mid, ts in p.items() if now - ts > 600]
    for mid in expired:
        del p[mid]
    return len(p)


async def countdown_updater(uid: int, pulse_msg_id: int, duration_sec: int = 600):
    """آپدیت تایمر شمارش معکوس روی پیام پین‌شده هر ۱۵ ثانیه (برای جلوگیری از FloodWait)"""
    key = (uid, pulse_msg_id)
    start_ts = time.perf_counter()

    while True:
        await asyncio.sleep(15)
        sess = number_sessions.get(key)
        if not sess or sess.get("got_otp"):
            break

        remaining = duration_sec - int(time.perf_counter() - start_ts)
        if remaining <= 0:
            try:
                await sess["pinned_msg"].edit(
                    buttons=build_number_received_buttons(
                        sess["country"], sess["phone"], 0, sess["otp_url"], sess["click_ms"], sess["arrived_sec"]
                    )
                )
            except Exception:
                pass
            break

        try:
            await sess["pinned_msg"].edit(
                buttons=build_number_received_buttons(
                    sess["country"], sess["phone"], remaining, sess["otp_url"], sess["click_ms"], sess["arrived_sec"]
                )
            )
        except Exception:
            break


# ---------------- موتور اسنایپر فوق‌سریع ----------------
async def vip_click_loop(uid: int, client, peer, msg_id: int, btn_data: bytes, country_label: str, event_t0: float):
    u = get_user(uid)
    total_clicks = u["repeat_count"] if u["vip_repeat"] else 1
    delay = max(0.15, float(u["repeat_delay"]))

    req = GetBotCallbackAnswerRequest(
        peer=peer,
        msg_id=msg_id,
        data=btn_data,
    )

    card_sent = False

    for i in range(total_clicks):
        if not u["is_on"]:
            break
        if u["max_uncoded"] > 0 and cleanup_expired_pending(uid) >= u["max_uncoded"]:
            break

        click_ms = max(1, int((time.perf_counter() - event_t0) * 1000)) if i == 0 else 1
        req_t0 = time.perf_counter()

        try:
            await client(req)
            reply_ms = int((time.perf_counter() - req_t0) * 1000)
            u["avg_speed_ms"] = click_ms
        except BotResponseTimeoutError:
            reply_ms = int((time.perf_counter() - req_t0) * 1000)
        except Exception:
            break

        if not card_sent:
            card_sent = True
            reserve_clicks.setdefault(uid, []).append((event_t0, country_label, click_ms))
            if len(reserve_clicks[uid]) > 10:
                reserve_clicks[uid].pop(0)
            try:
                await bot.send_message(
                    uid,
                    "🛒 رزرو زده شد",
                    buttons=build_reserve_card_buttons(
                        country_label, click_ms, reply_ms, "⏳ منتظر شماره..."
                    ),
                )
            except Exception:
                pass

        if i < total_clicks - 1:
            await asyncio.sleep(delay)


async def handle_pulse_event(uid: int, client, target_peer, event, is_edit: bool = False):
    event_t0 = time.perf_counter()
    u = get_user(uid)
    if not u["is_on"] or not has_active_sub(uid):
        return

    text = event.raw_text or ""
    text_lower = text.lower()

    # 1) شکار فوق‌سریع اعلان موجودی
    if not is_edit and any(k in text_lower for k in AVAILABLE_KEYWORDS):
        if u["max_uncoded"] > 0 and cleanup_expired_pending(uid) >= u["max_uncoded"]:
            return

        if not matches_selected_countries(u["countries"], text_lower):
            return

        if u["max_price"] > 0:
            price = extract_price(text)
            if price is not None and price > u["max_price"]:
                return

        markup = getattr(event.message, "reply_markup", None)
        if markup and hasattr(markup, "rows"):
            for row in markup.rows:
                for btn in row.buttons:
                    btxt = (getattr(btn, "text", "") or "").lower()
                    if any(k in btxt for k in BUY_BTN_KEYWORDS):
                        btn_data = getattr(btn, "data", None)
                        if btn_data:
                            country_label = detect_country_label(text)
                            asyncio.create_task(
                                vip_click_loop(
                                    uid, client, target_peer, event.id, btn_data, country_label, event_t0
                                )
                            )
                            return

    # 2) دریافت شماره و کد OTP + پین کردن خودکار
    if any(k in text_lower for k in RESERVED_OTP_KEYWORDS):
        phone, otp, acc_name, otp_group_url = extract_details_from_pulse(event)
        cache = sent_cache.setdefault(uid, set())
        sess_key = (uid, event.id)

        # الف) شماره جدید دریافت شد -> ارسال کارت + پین کردن خودکار
        if phone and (event.id, "phone", phone) not in cache:
            cache.add((event.id, "phone", phone))
            u["stats_total_res"] += 1
            u["last_reserve"] = datetime.now().strftime("%H:%M:%S")
            pending_otps.setdefault(uid, {})[event.id] = time.time()
            save_data()

            # پیدا کردن زمان دیدن پیام و سرعت کلیک
            clicks = reserve_clicks.get(uid)
            if clicks:
                seen_t0, c_lbl, c_ms = clicks.pop(0)
                arrived_sec = max(0.01, time.perf_counter() - seen_t0)
            else:
                c_lbl = detect_country_label(text)
                c_ms = u.get("avg_speed_ms", 1) or 1
                arrived_sec = 0.50

            if c_lbl == "نامشخص":
                c_lbl = detect_country_label(text)

            pinned_msg = await bot.send_message(
                uid,
                f"✅ شماره دریافت شد\n`{phone}`",
                buttons=build_number_received_buttons(
                    c_lbl, phone, 600, otp_group_url, c_ms, arrived_sec
                ),
            )

            # پین کردن خودکار پیام شماره در چت
            try:
                await pinned_msg.pin(notify=False)
            except Exception:
                pass

            number_sessions[sess_key] = {
                "pinned_msg": pinned_msg,
                "country": c_lbl,
                "phone": phone,
                "otp_url": otp_group_url,
                "click_ms": c_ms,
                "arrived_sec": arrived_sec,
                "reserved_t0": time.perf_counter(),
                "got_otp": False,
            }

            asyncio.create_task(countdown_updater(uid, event.id, duration_sec=600))

        # ب) کد OTP رسید -> آپدیت پیام پین‌شده + ارسال پیام ریپلای
        if otp and (event.id, "otp", otp) not in cache:
            cache.add((event.id, "otp", otp))
            u["stats_total_otp"] += 1
            pending_otps.setdefault(uid, {}).pop(event.id, None)
            save_data()

            sess = number_sessions.get(sess_key)
            name_line = f"\n{acc_name}" if acc_name else ""

            if sess:
                sess["got_otp"] = True
                elapsed_after_res = time.perf_counter() - sess["reserved_t0"]

                # 1. ویرایش همان پیام پین‌شده (مشابه عکس دوم)
                try:
                    await sess["pinned_msg"].edit(
                        f"🔑 کد ورود دریافت شد\n`{otp}`{name_line}",
                        buttons=build_otp_pinned_buttons(
                            sess["country"],
                            phone or sess["phone"],
                            otp,
                            acc_name,
                            otp_group_url or sess["otp_url"],
                            sess["click_ms"],
                        ),
                    )
                except Exception:
                    pass

                # 2. ارسال پیام ریپلای روی پیام پین‌شده (مشابه عکس سوم)
                reply_btns = [[Button.inline(f"🔑 {otp}", b"noop")]]
                if acc_name:
                    reply_btns.append([Button.inline(f"👤 {acc_name}", b"noop")])
                reply_btns.append([Button.inline(f"⏱ {elapsed_after_res:.2f} ثانیه بعد از رزرو", b"noop")])

                await bot.send_message(
                    uid,
                    f"✅ کد ورود دریافت شد\n`{otp}`{name_line}",
                    reply_to=sess["pinned_msg"].id,
                    buttons=reply_btns,
                )
            else:
                phone_line = f"📱 شماره: `{phone}`\n" if phone else ""
                await bot.send_message(
                    uid,
                    f"🔑 کد ورود دریافت شد\n{phone_line}`{otp}`{name_line}",
                )


async def start_user_client(uid: int):
    await stop_user_client(uid)
    u = get_user(uid)
    if not u["session"]:
        return False, "سشنی ثبت نشده است."

    client = TelegramClient(StringSession(u["session"]), API_ID, API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return False, "سشن منقضی شده است. اکانت را حذف و دوباره اضافه کنید."

        target_peer = await client.get_input_entity(TARGET_BOT_USERNAME)

        @client.on(events.NewMessage(chats=target_peer, incoming=True))
        async def on_new(event):
            await handle_pulse_event(uid, client, target_peer, event, is_edit=False)

        @client.on(events.MessageEdited(chats=target_peer, incoming=True))
        async def on_edit(event):
            await handle_pulse_event(uid, client, target_peer, event, is_edit=True)

        active_clients[uid] = client
        return True, "متصل شد."
    except Exception as e:
        await client.disconnect()
        return False, str(e)


async def stop_user_client(uid: int):
    client = active_clients.pop(uid, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


# ---------------- دستور /start ----------------
@bot.on(events.NewMessage(pattern=r"^/start$", func=lambda e: e.is_private))
async def start_cmd(event):
    uid = event.sender_id
    user_states.pop(uid, None)
    get_user(uid)
    await event.reply(
        f"سلام 👋\n"
        f"این ربات روی اکانت تلگرامت، ربات @{TARGET_BOT_USERNAME} رو زیر نظر می‌گیره، "
        f"به محض اومدن دکمه «Buy Now» یا «خرید اکنون»، روش می‌زنه و شماره و کد رو همین‌جا برات می‌فرسته و پین می‌کنه.",
        buttons=main_reply_keyboard(uid),
    )


# ---------------- مدیریت دکمه‌های کیبورد پایین و ورودی‌ها ----------------
@bot.on(events.NewMessage(func=lambda e: e.is_private and not e.raw_text.startswith("/")))
async def message_router(event):
    uid = event.sender_id
    text = event.raw_text.strip()
    u = get_user(uid)

    if text == "📁 اکانت‌های من":
        user_states.pop(uid, None)
        if not has_active_sub(uid):
            return await event.reply(f"⛔️ اشتراک شما فعال نیست.\nآیدی عددی شما: `{uid}`")
        if not u["session"]:
            return await event.reply("📭 هنوز اکانتی اضافه نکرده‌ای. از دکمه «➕ افزودن اکانت» استفاده کن.")
        dot = "🟢" if u["is_on"] else "🔴"
        await event.reply(
            "اکانت‌های تو:",
            buttons=[[Button.inline(f"{dot} {u['phone']}", b"acc_open")]],
        )
        return

    if text == "➕ افزودن اکانت":
        if not has_active_sub(uid):
            return await event.reply(f"⛔️ اشتراک شما فعال نیست.\nآیدی عددی شما: `{uid}`")
        if u["session"]:
            return await event.reply("حداکثر 1 اکانت می‌تونی اضافه کنی. برای بیشتر با پشتیبانی تماس بگیر.")
        user_states[uid] = {"step": "await_phone"}
        await event.reply("📱 شماره اکانت تلگرام خود را با کد کشور بفرست (مثال: `+989123456789`):")
        return

    if text == "👤 وضعیت اشتراک":
        exp = u.get("expire_at") or "ندارد ❌"
        status = "✅ فعال" if has_active_sub(uid) else "❌ منقضی / غیرفعال"
        await event.reply(f"👤 **وضعیت اشتراک**\nوضعیت: {status}\nانقضا: `{exp}`\nآیدی عددی: `{uid}`")
        return

    if text == "📊 آمار من":
        rate = f"{int((u['stats_total_otp'] / u['stats_total_res']) * 100)}%" if u["stats_total_res"] > 0 else "—"
        spd = f"{u['avg_speed_ms']}ms" if u["avg_speed_ms"] > 0 else "—"
        await event.reply(
            "📊 **آمار من**\n"
            f"📦 کل: 🛒 `{u['stats_total_res']}` - 🔑 `{u['stats_total_otp']}`\n"
            f"✅ نرخ موفقیت (کد + رزرو): `{rate}`\n"
            f"⚡️ میانگین سرعت دکمه: `{spd}`\n"
            f"🕒 آخرین رزرو: `{u['last_reserve']}`\n"
            f"👤 اشتراک تا: `{u.get('expire_at') or '—'}`"
        )
        return

    if text == "ℹ️ راهنما":
        await event.reply(
            "ℹ️ **راهنمای سریع:**\n"
            "1️⃣ از «➕ افزودن اکانت» اکانتت رو متصل کن.\n"
            "2️⃣ از «📁 اکانت‌های من» وارد تنظیمات شو، کشور، سقف قیمت و حالت VIP رو تنظیم کن.\n"
            "3️⃣ اکانت رو روشن (🟢) کن تا به محض اومدن اعلان، خودکار خرید بزنه و شماره و کد رو بفرسته و پین کنه."
        )
        return

    if text == "🎫 پشتیبانی":
        await event.reply("🎫 برای تمدید اشتراک یا پشتیبانی به ادمین پیام بده.")
        return

    if text == "👑 پنل مدیریت ادمین" and uid == ADMIN_ID:
        user_states.pop(uid, None)
        await event.reply(
            "👑 **پنل مدیریت اشتراک‌ها**",
            buttons=[
                [Button.inline("➕ فعال‌سازی اشتراک کاربر (۳۰ روز)", b"adm_add30")],
                [Button.inline("➖ لغو اشتراک کاربر", b"adm_rem")],
                [Button.inline("👥 لیست کاربران", b"adm_list")],
            ],
        )
        return

    if uid not in user_states:
        return

    state = user_states[uid]
    step = state["step"]

    if uid == ADMIN_ID and step == "adm_add30":
        clean = text.translate(PERSIAN_DIGITS)
        if not clean.isdigit():
            return await event.reply("❌ فقط آیدی عددی بفرست.")
        target = int(clean)
        tu = get_user(target)
        tu["expire_at"] = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M")
        save_data()
        user_states.pop(uid, None)
        await event.reply(f"✅ اشتراک ۳۰ روزه برای `{target}` فعال شد (تا `{tu['expire_at']}`).")
        return

    if uid == ADMIN_ID and step == "adm_rem":
        clean = text.translate(PERSIAN_DIGITS)
        if not clean.isdigit():
            return await event.reply("❌ فقط آیدی عددی بفرست.")
        target = int(clean)
        tu = get_user(target)
        tu["expire_at"] = None
        tu["is_on"] = False
        save_data()
        await stop_user_client(target)
        user_states.pop(uid, None)
        await event.reply(f"🗑 اشتراک کاربر `{target}` لغو و اکانتش خاموش شد.")
        return

    if step == "await_price":
        try:
            val = float(text.translate(PERSIAN_DIGITS).replace("$", "").strip())
            if val < 0:
                raise ValueError
            u["max_price"] = val
            save_data()
            user_states.pop(uid, None)
            await event.reply(account_settings_text(u), buttons=account_settings_buttons(u))
        except ValueError:
            await event.reply("❌ عدد نامعتبر است. مثال: `0.5` یا `1`")
        return

    if step == "await_country_manual":
        en = FA_TO_EN.get(text, text)
        if en not in u["countries"]:
            u["countries"].append(en)
        save_data()
        user_states.pop(uid, None)
        await event.reply(f"✅ کشور `{en}` اضافه شد.", buttons=countries_keyboard(u))
        return

    if step == "await_uncoded":
        clean = text.translate(PERSIAN_DIGITS)
        if not clean.isdigit():
            return await event.reply("❌ فقط عدد بفرست (0 = نامحدود):")
        u["max_uncoded"] = int(clean)
        save_data()
        user_states.pop(uid, None)
        await event.reply(account_settings_text(u), buttons=account_settings_buttons(u))
        return

    if step == "await_phone":
        phone = re.sub(r"[^\d+]", "", text.translate(PERSIAN_DIGITS))
        client = TelegramClient(StringSession(), API_ID, API_HASH)
        await client.connect()
        try:
            sent = await client.send_code_request(phone)
            login_clients[uid] = client
            user_states[uid] = {"step": "await_code", "phone": phone, "hash": sent.phone_code_hash}
            await event.reply("📩 کد تایید ارسال شد. برای جلوگیری از انقضا، با فاصله بفرست (مثال: `1 2 3 4 5`):")
        except PhoneNumberInvalidError:
            await client.disconnect()
            await event.reply("❌ شماره نامعتبر است. دوباره با `+` بفرست:")
        except FloodWaitError as e:
            await client.disconnect()
            user_states.pop(uid, None)
            await event.reply(f"⏳ محدودیت تلگرام: `{e.seconds}` ثانیه دیگر تلاش کن.")
        except Exception as e:
            await client.disconnect()
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")
        return

    if step == "await_code":
        code = re.sub(r"\D", "", text.translate(PERSIAN_DIGITS))
        client = login_clients.get(uid)
        if not client:
            user_states.pop(uid, None)
            return await event.reply("❌ نشست منقضی شد. دوباره تلاش کن.")
        try:
            await client.sign_in(phone=state["phone"], code=code, phone_code_hash=state["hash"])
            u["session"] = client.session.save()
            u["phone"] = state["phone"]
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            save_data()
            await event.reply("✅ اکانت با موفقیت اضافه شد!\n\n" + account_settings_text(u), buttons=account_settings_buttons(u))
        except SessionPasswordNeededError:
            user_states[uid]["step"] = "await_2fa"
            await event.reply("🔐 رمز تایید دو مرحله‌ای (2FA) را بفرست:")
        except PhoneCodeInvalidError:
            await event.reply("❌ کد اشتباه است. دوباره (با فاصله) بفرست:")
        except Exception as e:
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")
        return

    if step == "await_2fa":
        client = login_clients.get(uid)
        if not client:
            user_states.pop(uid, None)
            return await event.reply("❌ نشست منقضی شد.")
        try:
            await client.sign_in(password=text)
            u["session"] = client.session.save()
            u["phone"] = state["phone"]
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            save_data()
            await event.reply("✅ اکانت با موفقیت اضافه شد!\n\n" + account_settings_text(u), buttons=account_settings_buttons(u))
        except PasswordHashInvalidError:
            await event.reply("❌ رمز اشتباه است. دوباره بفرست:")
        except Exception as e:
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")


# ---------------- مدیریت دکمه‌های شیشه‌ای ----------------
@bot.on(events.CallbackQuery)
async def inline_handler(event):
    uid = event.sender_id
    data = event.data
    u = get_user(uid)

    if data == b"acc_list":
        user_states.pop(uid, None)
        if not u["session"]:
            return await event.edit("📭 اکانتی ثبت نشده است.")
        dot = "🟢" if u["is_on"] else "🔴"
        await event.edit("اکانت‌های تو:", buttons=[[Button.inline(f"{dot} {u['phone']}", b"acc_open")]])

    elif data == b"acc_open":
        user_states.pop(uid, None)
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_toggle":
        if not u["is_on"]:
            ok, msg = await start_user_client(uid)
            if not ok:
                return await event.answer(f"❌ {msg}", alert=True)
            u["is_on"] = True
            save_data()
            await event.answer("🟢 روشن شد!")
        else:
            await stop_user_client(uid)
            u["is_on"] = False
            save_data()
            await event.answer("🔴 خاموش شد!")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_price":
        user_states[uid] = {"step": "await_price"}
        await event.edit(
            "💲 سقف قیمت خرید رو انتخاب کن یا عددش رو بفرست (مثلاً 0.5 یا 1 دلار).\n"
            "شماره‌های گران‌تر از این رد می‌شن.",
            buttons=[
                [
                    Button.inline("$0.25", b"sp_0.25"),
                    Button.inline("$0.5", b"sp_0.5"),
                    Button.inline("$1", b"sp_1"),
                    Button.inline("$2", b"sp_2"),
                    Button.inline("$5", b"sp_5"),
                ],
                [Button.inline("🔙 بازگشت", b"acc_open")],
            ],
        )

    elif data.startswith(b"sp_"):
        u["max_price"] = float(data.decode().replace("sp_", ""))
        save_data()
        user_states.pop(uid, None)
        await event.answer(f"✅ سقف قیمت: {u['max_price']}$")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_countries":
        await event.edit(
            "🌍 **فیلتر کشور**\n"
            "فقط کشورهای ✅ گرفته می‌شن؛ بقیه رد می‌شن.\n"
            "(اگه همه رو خاموش کنی، یعنی همه کشورها مجازن.)",
            buttons=countries_keyboard(u),
        )

    elif data.startswith(b"ctog_"):
        val = data.decode().replace("ctog_", "")
        if val == "ALL":
            u["countries"] = []
            save_data()
            await event.answer("🌐 همه کشورها مجاز شدند")
            await event.edit(buttons=countries_keyboard(u))
        elif val == "MANUAL":
            user_states[uid] = {"step": "await_country_manual"}
            await event.edit("✍️ نام فارسی یا انگلیسی کشور را تایپ و ارسال کن:", buttons=[[Button.inline("🔙 بازگشت", b"acc_countries")]])
        else:
            if val in u["countries"]:
                u["countries"].remove(val)
            else:
                u["countries"].append(val)
            save_data()
            await event.edit(buttons=countries_keyboard(u))

    elif data == b"acc_hours":
        await event.answer("🕐 ساعت فعالیت روی ۲۴ ساعته (همیشه) تنظیم است.", alert=False)

    elif data == b"acc_vip":
        u["vip_repeat"] = not u["vip_repeat"]
        save_data()
        st = "روشن 🔥" if u["vip_repeat"] else "خاموش"
        await event.answer(f"حالت VIP {st}")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_delay":
        delays = [0.25, 0.5, 1, 2, 3]
        cur = u["repeat_delay"]
        nxt = delays[(delays.index(cur) + 1) % len(delays)] if cur in delays else 1
        u["repeat_delay"] = nxt
        save_data()
        await event.answer(f"فاصله: هر {nxt} ثانیه")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_clicks":
        counts = [1, 5, 10, 20, 30]
        cur = u["repeat_count"]
        nxt = counts[(counts.index(cur) + 1) % len(counts)] if cur in counts else 10
        u["repeat_count"] = nxt
        save_data()
        await event.answer(f"تا {nxt} کلیک روی هر پیام")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_uncoded":
        user_states[uid] = {"step": "await_uncoded"}
        cur = "نامحدود" if u["max_uncoded"] <= 0 else str(u["max_uncoded"])
        await event.edit(
            "🧱 **سقف شماره‌ی رزروشده‌ی بدون کد**\n\n"
            "یه عدد بفرست (مثلاً 5). وقتی این قدر شماره رزرو داشته باشی و هنوز کدشون نیومده باشه، "
            "ربات کلیک نمی‌کنه؛ هر کدوم کد داد یا منقضی شد، دوباره کلیک می‌کنه.\n"
            f"0 = نامحدود\nالان: **{cur}**",
            buttons=[
                [
                    Button.inline("نامحدود", b"su_0"),
                    Button.inline("10", b"su_10"),
                    Button.inline("5", b"su_5"),
                    Button.inline("3", b"su_3"),
                ],
                [Button.inline("🔙 انصراف", b"acc_open")],
            ],
        )

    elif data.startswith(b"su_"):
        u["max_uncoded"] = int(data.decode().replace("su_", ""))
        save_data()
        user_states.pop(uid, None)
        await event.answer("✅ ذخیره شد")
        await event.edit(account_settings_text(u), buttons=account_settings_buttons(u))

    elif data == b"acc_stats":
        rate = f"{int((u['stats_total_otp'] / u['stats_total_res']) * 100)}%" if u["stats_total_res"] > 0 else "—"
        spd = f"{u['avg_speed_ms']}ms" if u["avg_speed_ms"] > 0 else "—"
        await event.edit(
            "📊 **آمار من**",
            buttons=[
                [Button.inline(f"📦 کل: 🛒 {u['stats_total_res']} - 🔑 {u['stats_total_otp']}", b"noop")],
                [Button.inline(f"✅ نرخ موفقیت (کد + رزرو): {rate}", b"noop")],
                [Button.inline(f"⚡️ میانگین سرعت دکمه: {spd}", b"noop")],
                [Button.inline(f"🕒 آخرین رزرو: {u['last_reserve']}", b"noop")],
                [Button.inline(f"👤 اشتراک تا: {u.get('expire_at') or '—'}", b"noop")],
                [Button.inline("🔙 بازگشت", b"acc_open")],
            ],
        )

    elif data == b"acc_delete_confirm":
        await event.edit(
            "⚠️ مطمئنی می‌خوای این اکانت رو حذف کنی؟",
            buttons=[
                [Button.inline("✅ بله حذف کن", b"acc_delete_yes"), Button.inline("❌ لغو", b"acc_open")]
            ],
        )

    elif data == b"acc_delete_yes":
        await stop_user_client(uid)
        u["session"] = None
        u["phone"] = None
        u["is_on"] = False
        save_data()
        await event.answer("🗑 اکانت حذف شد")
        await event.edit("🗑 اکانت با موفقیت حذف شد.")

    elif data == b"noop":
        await event.answer()

    elif uid == ADMIN_ID and data == b"adm_add30":
        user_states[uid] = {"step": "adm_add30"}
        await event.edit("➕ آیدی عددی کاربر را بفرست تا اشتراک ۳۰ روزه فعال شود:")

    elif uid == ADMIN_ID and data == b"adm_rem":
        user_states[uid] = {"step": "adm_rem"}
        await event.edit("➖ آیدی عددی کاربر را بفرست تا اشتراکش لغو شود:")

    elif uid == ADMIN_ID and data == b"adm_list":
        lines = ["👥 **لیست کاربران:**\n"]
        for suid, info in db["users"].items():
            st = "🟢" if info.get("is_on") else "🔴"
            lines.append(f"{st} `{suid}` | انقضا: `{info.get('expire_at') or 'ندارد'}`")
        await event.edit("\n".join(lines))


# ---------------- اجرای اصلی ----------------
async def main():
    await bot.start(bot_token=BOT_TOKEN)
    print("⚡️ SIM Hunter X Pro (Auto-Pin + Countdown) Started!")

    for suid, info in db["users"].items():
        if info.get("is_on") and info.get("session") and has_active_sub(int(suid)):
            ok, msg = await start_user_client(int(suid))
            print(f"Auto-start {suid}: {ok} ({msg})")

    await bot.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
