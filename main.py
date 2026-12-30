import asyncio
import json
import os
import re
from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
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

# پشتیبانی خودکار از Railway Volume برای حفظ سشن‌ها
DATA_DIR = "/app/data" if os.path.exists("/app/data") else "."
DATA_FILE = os.path.join(DATA_DIR, "sniper_pro_data.json")
BOT_SESSION = os.path.join(DATA_DIR, "controller_pro_bot")
# ==============================================================================

PERSIAN_COUNTRIES = {
    "تایلند": "Thailand",
    "الجزایر": "Algeria",
    "آرژانتین": "Argentina",
    "اندونزی": "Indonesia",
    "روسیه": "Russia",
    "آمریکا": "USA",
    "امریکا": "USA",
    "انگلیس": "United Kingdom",
    "آلمان": "Germany",
    "فرانسه": "France",
    "ترکیه": "Turkey",
    "مصر": "Egypt",
    "مراکش": "Morocco",
    "کلمبیا": "Colombia",
    "برزیل": "Brazil",
    "هند": "India",
    "ویتنام": "Vietnam",
    "فیلیپین": "Philippines",
    "مالزی": "Malaysia",
    "نیجریه": "Nigeria",
    "کنیا": "Kenya",
    "عراق": "Iraq",
    "امارات": "UAE",
    "عربستان": "Saudi Arabia",
    "اوکراین": "Ukraine",
    "قزاقستان": "Kazakhstan",
    "ازبکستان": "Uzbekistan",
    "پاکستان": "Pakistan",
    "بنگلادش": "Bangladesh",
    "مکزیک": "Mexico",
    "کانادا": "Canada",
    "استرالیا": "Australia",
    "اسپانیا": "Spain",
    "ایتالیا": "Italy",
    "هلند": "Netherlands",
    "لهستان": "Poland",
    "آفریقای جنوبی": "South Africa",
    "همه": "ALL",
}


def normalize_country(user_input: str) -> str:
    cleaned = user_input.strip()
    if cleaned.upper() == "ALL" or cleaned == "همه":
        return "ALL"
    return PERSIAN_COUNTRIES.get(cleaned, cleaned)


bot = TelegramClient(BOT_SESSION, API_ID, API_HASH)

active_clients = {}   # {uid: TelegramClient}
user_states = {}      # {uid: {"step": ...}}
login_clients = {}    # {uid: TelegramClient}
sent_cache = {}       # {uid: set()}


# ---------------- مدیریت دیتابیس ----------------
def load_data():
    if not os.path.exists(DATA_FILE):
        return {
            "allowed_users": [ADMIN_ID],
            "users": {},
            "stats": {"total_numbers": 0, "total_otps": 0},
        }
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    if ADMIN_ID and ADMIN_ID not in data.get("allowed_users", []):
        data.setdefault("allowed_users", []).append(ADMIN_ID)
    data.setdefault("stats", {"total_numbers": 0, "total_otps": 0})
    return data


def save_data():
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


db = load_data()


def get_user(uid: int):
    suid = str(uid)
    if suid not in db["users"]:
        db["users"][suid] = {
            "session": None,
            "status": "off",        # off | hunting | waiting_otp
            "country": "ALL",
            "max_price": 0.0,       # 0 = بدون محدودیت
            "target_count": 1,      # تعداد شماره درخواستی در هر نوبت
            "caught_in_batch": 0,   # تعداد شکارشده در نوبت فعلی
            "numbers_caught": 0,
            "otps_received": 0,
            "last_number": "—",
        }
        save_data()
    u = db["users"][suid]
    u.setdefault("target_count", 1)
    u.setdefault("caught_in_batch", 0)
    return u


def is_authorized(uid: int) -> bool:
    return uid == ADMIN_ID or uid in db["allowed_users"]


# ---------------- رابط کاربری (پنل شیشه‌ای) ----------------
def get_status_badge(u: dict) -> str:
    st = u["status"]
    if st == "hunting":
        return f"🟢 **در حال شکار ({u['caught_in_batch']} از {u['target_count']})**"
    elif st == "waiting_otp":
        return "🟡 **تعداد تکمیل شد (در انتظار کد OTP)**"
    return "🔴 **خاموش**"


def main_panel_text(uid: int) -> str:
    u = get_user(uid)
    if not u["session"]:
        return (
            "⚡️ **به پنل هوشمند شکار شماره (Pulse Sniper Pro) خوش آمدید**\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "وضعیت اکانت: ❌ **متصل نیست**\n\n"
            "برای شروع، ابتدا اکانت تلگرام خود را به ربات متصل کنید:"
        )

    country_txt = "همه کشورها (ALL)" if u["country"] == "ALL" else f"`{u['country']}`"
    price_txt = "بدون محدودیت" if u["max_price"] <= 0 else f"حداکثر `{u['max_price']}$`"

    return (
        "⚡️ **داشبورد کنترل اسنایپر (Pulse Sniper Pro)**\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📡 وضعیت: {get_status_badge(u)}\n"
        f"🌍 فیلتر کشور: {country_txt}\n"
        f"🔢 تعداد شماره هدف: `{u['target_count']}` عدد\n"
        f"💰 سقف قیمت: {price_txt}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📊 **آمار کل شما:**\n"
        f"├ 📱 شماره‌های شکارشده: `{u['numbers_caught']}`\n"
        f"├ 🔑 کدهای دریافت‌شده: `{u['otps_received']}`\n"
        f"└ 🕒 آخرین شماره: `{u['last_number']}`"
    )


def main_panel_buttons(uid: int):
    u = get_user(uid)
    buttons = []

    if not u["session"]:
        buttons.append([Button.inline("🔐 اتصال اکانت تلگرام", b"login")])
    else:
        if u["status"] == "off":
            buttons.append([Button.inline("🟢 روشن کردن اسنایپر (شروع شکار)", b"start_hunt")])
        elif u["status"] == "hunting":
            buttons.append([Button.inline("🔴 خاموش کردن اسنایپر", b"stop_hunt")])
        elif u["status"] == "waiting_otp":
            buttons.append([
                Button.inline("▶️ شروع شکار جدید", b"start_hunt"),
                Button.inline("🔴 خاموش", b"stop_hunt"),
            ])

        buttons.append([
            Button.inline("🌍 تنظیم کشور", b"menu_country"),
            Button.inline("🔢 تعداد شماره", b"menu_count"),
        ])

        buttons.append([
            Button.inline("💰 سقف قیمت", b"menu_price"),
            Button.inline("🔄 بروزرسانی پنل", b"refresh_panel"),
        ])

        buttons.append([Button.inline("🗑 خروج و حذف اکانت", b"confirm_logout")])

    if uid == ADMIN_ID:
        buttons.append([Button.inline("👑 پنل مدیریت (ادمین)", b"admin_panel")])

    return buttons


def admin_panel_text() -> str:
    total_users = len(db["allowed_users"])
    active_cnt = sum(1 for u in db["users"].values() if u.get("status") in ("hunting", "waiting_otp"))
    return (
        "👑 **پنل مدیریت پیشرفته**\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 کل کاربران مجاز: `{total_users}`\n"
        f"🟢 اکانت‌های فعال الان: `{active_cnt}`\n"
        f"📱 کل شماره‌های شکارشده: `{db['stats']['total_numbers']}`\n"
        f"🔑 کل کدهای دریافت‌شده: `{db['stats']['total_otps']}`\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "گزینه مورد نظر را انتخاب کنید:"
    )


def admin_panel_buttons():
    return [
        [
            Button.inline("➕ افزودن کاربر", b"admin_add"),
            Button.inline("➖ حذف کاربر", b"admin_del"),
        ],
        [
            Button.inline("👥 لیست کاربران", b"admin_list"),
            Button.inline("📢 پیام همگانی", b"admin_broadcast"),
        ],
        [Button.inline("🔙 بازگشت به پنل اصلی", b"back_main")],
    ]


# ---------------- موتور اسنایپر فوق‌سریع و تضمینی ----------------
def extract_number_and_otp(event):
    raw_text = event.raw_text or ""
    btn_texts = []

    if event.buttons:
        for row in event.buttons:
            for btn in row:
                t = (getattr(btn, "text", "") or "").strip()
                if t:
                    btn_texts.append(t)

    combined = raw_text + "\n" + "\n".join(btn_texts)

    phone_match = re.search(r"\+\d{7,16}", combined)
    phone = phone_match.group(0) if phone_match else None

    otp = None
    for bt in btn_texts:
        clean_bt = bt.strip()
        if re.fullmatch(r"\d{4,8}", clean_bt):
            otp = clean_bt
            break

    if not otp and "otp received" in raw_text.lower():
        for m in re.findall(r"\b\d{4,8}\b", raw_text):
            if not phone or m not in phone:
                otp = m
                break

    return phone, otp


def extract_price(text: str):
    m = re.search(r"(\d+(?:\.\d+)?)\s*\$", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


async def click_buy_button_reliably(event):
    """کلیک تضمینی روی دکمه Buy Now با پشتیبانی از تکرار در صورت تاخیر"""
    if not event.buttons:
        return False, "دکمه‌ای در پیام پیدا نشد."

    for r_idx, row in enumerate(event.buttons):
        for c_idx, btn in enumerate(row):
            btn_text = (getattr(btn, "text", "") or "").lower()
            if "buy" in btn_text:
                for attempt in range(2):
                    try:
                        await event.click(r_idx, c_idx)
                        return True, "کلیک انجام شد."
                    except BotResponseTimeoutError:
                        # گاهی ربات خرید را انجام می‌دهد ولی جواب callback دیر می‌رسد
                        return True, "کلیک ارسال شد (پاسخ با تاخیر)."
                    except Exception as e:
                        if attempt == 0:
                            await asyncio.sleep(0.1)
                        else:
                            return False, str(e)
    return False, "دکمه Buy Now یافت نشد."


async def handle_pulse_event(uid: int, event, is_edit: bool = False):
    u = get_user(uid)
    if u["status"] == "off":
        return

    text = event.raw_text or ""
    text_lower = text.lower()

    # 1) شکار لحظه‌ای اعلان موجودی (فقط وقتی در حالت hunting است و به تعداد هدف نرسیده)
    if (
        not is_edit
        and u["status"] == "hunting"
        and u["caught_in_batch"] < u["target_count"]
        and ("now available" in text_lower or "country available" in text_lower)
    ):
        # بررسی فیلتر کشور
        target_country = u.get("country", "ALL")
        if target_country != "ALL" and target_country.lower() not in text_lower:
            return

        # بررسی فیلتر سقف قیمت
        max_price = u.get("max_price", 0.0)
        if max_price > 0:
            price = extract_price(text)
            if price is not None and price > max_price:
                return

        # کلیک آنی و تضمینی روی Buy Now
        ok, info = await click_buy_button_reliably(event)
        print(f"[SNIPER] User {uid} | Click Buy Now -> {ok} ({info})")
        if not ok:
            await bot.send_message(uid, f"⚠️ اعلان پیدا شد ولی خطا در کلیک روی Buy Now:\n`{info}`")
        return

    # 2) تشخیص رزرو شماره و دریافت کد OTP (در هر دو حالت hunting و waiting_otp)
    if "number reserved" in text_lower or "otp received" in text_lower or "waiting for otp" in text_lower:
        phone, otp = extract_number_and_otp(event)
        cache = sent_cache.setdefault(uid, set())

        # الف) شماره رزرو شد
        if phone and (event.id, "phone", phone) not in cache:
            cache.add((event.id, "phone", phone))
            u["numbers_caught"] += 1
            u["caught_in_batch"] += 1
            u["last_number"] = phone
            db["stats"]["total_numbers"] += 1

            reached_target = u["caught_in_batch"] >= u["target_count"]
            if reached_target:
                u["status"] = "waiting_otp"
            save_data()

            progress_txt = f"({u['caught_in_batch']} از {u['target_count']})"

            if reached_target:
                status_note = (
                    f"🎯 **تعداد درخواستی شما ({u['target_count']} شماره) تکمیل شد!**\n"
                    f"⏸ شکار شماره جدید متوقف شد، اما ربات متصل می‌ماند تا کدهای OTP را برایتان بفرستد."
                )
                btns = [
                    [
                        Button.inline("▶️ شروع شکار جدید", b"start_hunt"),
                        Button.inline("🔴 خاموش کردن", b"stop_hunt"),
                    ]
                ]
            else:
                remaining = u["target_count"] - u["caught_in_batch"]
                status_note = f"🟢 در حال شکار `{remaining}` شماره باقی‌مانده..."
                btns = [[Button.inline("🔴 توقف شکار", b"stop_hunt")]]

            await bot.send_message(
                uid,
                f"✅ **شماره شکار شد! {progress_txt}**\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📱 شماره: `{phone}`\n"
                f"⏳ در انتظار دریافت کد تایید (OTP)...\n\n"
                f"{status_note}",
                buttons=btns,
            )

        # ب) کد OTP رسید
        if otp and (event.id, "otp", otp) not in cache:
            cache.add((event.id, "otp", otp))
            u["otps_received"] += 1
            db["stats"]["total_otps"] += 1
            save_data()

            phone_line = f"📱 شماره: `{phone}`\n" if phone else ""
            btns = None
            ask_line = ""

            if u["status"] == "waiting_otp":
                ask_line = "\n━━━━━━━━━━━━━━━━━━\n❓ **آیا شکار نوبت جدید را شروع کنم؟**"
                btns = [
                    [
                        Button.inline("✅ بله، شروع شکار جدید", b"start_hunt"),
                        Button.inline("❌ خیر، خاموش کن", b"stop_hunt"),
                    ]
                ]

            await bot.send_message(
                uid,
                f"🔑 **کد تایید (OTP) دریافت شد!**\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"{phone_line}"
                f"💬 کد تایید: `{otp}`"
                f"{ask_line}",
                buttons=btns,
            )


async def ensure_client_connected(uid: int):
    if uid in active_clients and active_clients[uid].is_connected():
        return True, "متصل است."

    await stop_user_client(uid)
    u = get_user(uid)
    if not u["session"]:
        return False, "سشنی ثبت نشده است."

    client = TelegramClient(StringSession(u["session"]), API_ID, API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return False, "سشن منقضی شده است. لطفاً دوباره وارد شوید."

        # رصد تمام پیام‌های خصوصی ورودی (تضمینی بدون وابستگی به یوزرنیم)
        @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
        async def on_new_msg(event):
            await handle_pulse_event(uid, event, is_edit=False)

        @client.on(events.MessageEdited(incoming=True, func=lambda e: e.is_private))
        async def on_edit_msg(event):
            await handle_pulse_event(uid, event, is_edit=True)

        active_clients[uid] = client
        return True, "با موفقیت متصل شد."
    except Exception as e:
        await client.disconnect()
        return False, f"خطا در اتصال: {e}"


async def stop_user_client(uid: int):
    client = active_clients.pop(uid, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


# ---------------- دستور /start ----------------
@bot.on(events.NewMessage(pattern=r"^/start$", func=lambda e: e.is_private))
async def start_handler(event):
    uid = event.sender_id
    if not is_authorized(uid):
        return await event.reply(
            f"⛔️ **شما دسترسی استفاده از این ربات را ندارید.**\n"
            f"آیدی عددی شما جهت ارسال به ادمین: `{uid}`"
        )
    user_states.pop(uid, None)
    await event.reply(main_panel_text(uid), buttons=main_panel_buttons(uid))


# ---------------- مدیریت دکمه‌های شیشه‌ای ----------------
@bot.on(events.CallbackQuery)
async def callback_handler(event):
    uid = event.sender_id
    if not is_authorized(uid):
        return await event.answer("⛔️ دسترسی ندارید!", alert=True)

    data = event.data
    u = get_user(uid)

    if data in (b"back_main", b"refresh_panel"):
        user_states.pop(uid, None)
        try:
            await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))
        except Exception:
            await event.answer("✅ پنل بروز است.")

    elif data == b"start_hunt":
        await event.answer("⏳ در حال فعال‌سازی اسنایپر...")
        ok, msg = await ensure_client_connected(uid)
        if ok:
            u["status"] = "hunting"
            u["caught_in_batch"] = 0  # ریست شمارنده برای نوبت جدید
            save_data()
            await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))
        else:
            await event.answer(f"❌ {msg}", alert=True)

    elif data == b"stop_hunt":
        await stop_user_client(uid)
        u["status"] = "off"
        save_data()
        await event.answer("🔴 اسنایپر خاموش شد.", alert=False)
        await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))

    # ---- منوی انتخاب تعداد شماره ----
    elif data == b"menu_count":
        await event.edit(
            "🔢 **تعیین تعداد شماره برای شکار خودکار**\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "در هر نوبت، ربات چند شماره شکار کند و بعد متوقف شود؟",
            buttons=[
                [
                    Button.inline("1️⃣ عدد", b"set_cnt_1"),
                    Button.inline("2️⃣ عدد", b"set_cnt_2"),
                    Button.inline("3️⃣ عدد", b"set_cnt_3"),
                ],
                [
                    Button.inline("5️⃣ عدد", b"set_cnt_5"),
                    Button.inline("🔟 عدد", b"set_cnt_10"),
                    Button.inline("20 عدد", b"set_cnt_20"),
                ],
                [Button.inline("✍️ وارد کردن تعداد دلخواه", b"custom_count")],
                [Button.inline("🔙 بازگشت", b"back_main")],
            ],
        )

    elif data.startswith(b"set_cnt_"):
        cnt = int(data.decode().replace("set_cnt_", ""))
        u["target_count"] = cnt
        save_data()
        await event.answer(f"✅ تعداد هدف روی {cnt} شماره تنظیم شد.")
        await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))

    elif data == b"custom_count":
        user_states[uid] = {"step": "await_count"}
        await event.edit(
            "✍️ **تعداد شماره مورد نظر را به عدد بفرستید:**\n"
            "مثال: `7` یا `15`",
            buttons=[[Button.inline("🔙 بازگشت", b"menu_count")]],
        )

    # ---- منوی انتخاب کشور ----
    elif data == b"menu_country":
        await event.edit(
            "🌍 **تنظیم فیلتر کشور**\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "یکی از گزینه‌های سریع زیر را انتخاب کنید یا نام فارسی/انگلیسی کشور دلخواه را بنویسید:",
            buttons=[
                [Button.inline("🌐 همه کشورها (ALL)", b"set_c_ALL")],
                [
                    Button.inline("🇹🇭 Thailand", b"set_c_Thailand"),
                    Button.inline("🇩🇿 Algeria", b"set_c_Algeria"),
                ],
                [
                    Button.inline("🇦🇷 Argentina", b"set_c_Argentina"),
                    Button.inline("🇮🇩 Indonesia", b"set_c_Indonesia"),
                ],
                [Button.inline("✍️ وارد کردن نام کشور دلخواه", b"custom_country")],
                [Button.inline("🔙 بازگشت", b"back_main")],
            ],
        )

    elif data.startswith(b"set_c_"):
        chosen = data.decode().replace("set_c_", "")
        u["country"] = chosen
        save_data()
        await event.answer(f"✅ کشور روی {chosen} تنظیم شد.")
        await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))

    elif data == b"custom_country":
        user_states[uid] = {"step": "await_country"}
        await event.edit(
            "✍️ **نام فارسی یا انگلیسی کشور مورد نظر را تایپ و ارسال کنید:**\n"
            "مثال: `تایلند` یا `Thailand`",
            buttons=[[Button.inline("🔙 بازگشت", b"menu_country")]],
        )

    # ---- منوی سقف قیمت ----
    elif data == b"menu_price":
        user_states[uid] = {"step": "await_price"}
        await event.edit(
            "💰 **تنظیم سقف قیمت خرید (به دلار)**\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "حداکثر قیمت مجاز را بفرستید (مثال: `0.25`)\n"
            "برای بدون محدودیت عدد `0` را بفرستید:",
            buttons=[[Button.inline("🔙 بازگشت", b"back_main")]],
        )

    # ---- ورود و خروج اکانت ----
    elif data == b"login":
        user_states[uid] = {"step": "await_phone"}
        await event.edit(
            "📱 **اتصال اکانت تلگرام**\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "شماره اکانت خود را همراه با `+` و کد کشور بفرستید:\n"
            "مثال: `+989123456789`",
            buttons=[[Button.inline("🔙 انصراف", b"back_main")]],
        )

    elif data == b"confirm_logout":
        await event.edit(
            "⚠️ **آیا مطمئن هستید می‌خواهید اکانت خود را از ربات حذف کنید؟**",
            buttons=[
                [
                    Button.inline("✅ بله، حذف شود", b"do_logout"),
                    Button.inline("❌ خیر، بازگشت", b"back_main"),
                ]
            ],
        )

    elif data == b"do_logout":
        await stop_user_client(uid)
        u["session"] = None
        u["status"] = "off"
        save_data()
        await event.answer("🗑 اکانت با موفقیت حذف شد.")
        await event.edit(main_panel_text(uid), buttons=main_panel_buttons(uid))

    # ================= پنل مدیریت (ادمین) =================
    elif data == b"admin_panel" and uid == ADMIN_ID:
        user_states.pop(uid, None)
        await event.edit(admin_panel_text(), buttons=admin_panel_buttons())

    elif data == b"admin_add" and uid == ADMIN_ID:
        user_states[uid] = {"step": "admin_add_uid"}
        await event.edit(
            "➕ **آیدی عددی کاربر جدید را ارسال کنید:**",
            buttons=[[Button.inline("🔙 بازگشت", b"admin_panel")]],
        )

    elif data == b"admin_del" and uid == ADMIN_ID:
        user_states[uid] = {"step": "admin_del_uid"}
        await event.edit(
            "➖ **آیدی عددی کاربری که می‌خواهید حذف شود را ارسال کنید:**",
            buttons=[[Button.inline("🔙 بازگشت", b"admin_panel")]],
        )

    elif data == b"admin_broadcast" and uid == ADMIN_ID:
        user_states[uid] = {"step": "admin_broadcast_msg"}
        await event.edit(
            "📢 **متن پیام همگانی را ارسال کنید:**",
            buttons=[[Button.inline("🔙 بازگشت", b"admin_panel")]],
        )

    elif data == b"admin_list" and uid == ADMIN_ID:
        lines = ["👥 **لیست کاربران مجاز:**\n━━━━━━━━━━━━━━━━━━"]
        for u_id in db["allowed_users"]:
            info = db["users"].get(str(u_id), {})
            st = info.get("status", "off")
            icon = "🟢" if st == "hunting" else ("🟡" if st == "waiting_otp" else "🔴")
            acc = "متصل" if info.get("session") else "بدون اکانت"
            caught = info.get("numbers_caught", 0)
            lines.append(f"{icon} `{u_id}` | {acc} | شکار: `{caught}`")
        await event.edit(
            "\n".join(lines),
            buttons=[[Button.inline("🔙 بازگشت به پنل مدیریت", b"admin_panel")]],
        )


# ---------------- مدیریت ورودی‌های متنی ----------------
@bot.on(events.NewMessage(func=lambda e: e.is_private and not e.raw_text.startswith("/")))
async def text_handler(event):
    uid = event.sender_id
    if not is_authorized(uid) or uid not in user_states:
        return

    state = user_states[uid]
    step = state["step"]
    text = event.raw_text.strip()
    u = get_user(uid)

    if uid == ADMIN_ID and step == "admin_add_uid":
        if not text.isdigit():
            return await event.reply("❌ لطفاً فقط آیدی عددی بفرستید.")
        new_uid = int(text)
        if new_uid not in db["allowed_users"]:
            db["allowed_users"].append(new_uid)
            save_data()
            msg = f"✅ کاربر `{new_uid}` با موفقیت اضافه شد."
        else:
            msg = f"ℹ️ کاربر `{new_uid}` از قبل در لیست است."
        user_states.pop(uid, None)
        await event.reply(msg, buttons=admin_panel_buttons())
        return

    if uid == ADMIN_ID and step == "admin_del_uid":
        if not text.isdigit():
            return await event.reply("❌ لطفاً فقط آیدی عددی بفرستید.")
        del_uid = int(text)
        if del_uid == ADMIN_ID:
            return await event.reply("❌ ادمین اصلی قابل حذف نیست.")
        if del_uid in db["allowed_users"]:
            db["allowed_users"].remove(del_uid)
            if str(del_uid) in db["users"]:
                db["users"][str(del_uid)]["status"] = "off"
            save_data()
            await stop_user_client(del_uid)
            msg = f"🗑 کاربر `{del_uid}` حذف و اکانتش خاموش شد."
        else:
            msg = "❌ این کاربر در لیست مجاز نیست."
        user_states.pop(uid, None)
        await event.reply(msg, buttons=admin_panel_buttons())
        return

    if uid == ADMIN_ID and step == "admin_broadcast_msg":
        user_states.pop(uid, None)
        sent_ok = 0
        for target_uid in db["allowed_users"]:
            try:
                await bot.send_message(target_uid, f"📢 **پیام مدیریت:**\n\n{text}")
                sent_ok += 1
            except Exception:
                pass
        await event.reply(f"✅ پیام به `{sent_ok}` کاربر ارسال شد.", buttons=admin_panel_buttons())
        return

    if step == "await_count":
        if not text.isdigit() or int(text) < 1:
            return await event.reply("❌ لطفاً یک عدد صحیح بزرگ‌تر از صفر وارد کنید (مثلاً `5`):")
        u["target_count"] = int(text)
        save_data()
        user_states.pop(uid, None)
        await event.reply(
            f"✅ تعداد هدف روی `{u['target_count']}` شماره تنظیم شد.\n\n" + main_panel_text(uid),
            buttons=main_panel_buttons(uid),
        )
        return

    if step == "await_country":
        eng_country = normalize_country(text)
        u["country"] = eng_country
        save_data()
        user_states.pop(uid, None)
        await event.reply(
            f"✅ فیلتر کشور روی `{eng_country}` تنظیم شد.\n\n" + main_panel_text(uid),
            buttons=main_panel_buttons(uid),
        )
        return

    if step == "await_price":
        try:
            val = float(text.replace("$", "").strip())
            if val < 0:
                raise ValueError
            u["max_price"] = val
            save_data()
            user_states.pop(uid, None)
            await event.reply(
                "✅ سقف قیمت ذخیره شد.\n\n" + main_panel_text(uid),
                buttons=main_panel_buttons(uid),
            )
        except ValueError:
            await event.reply("❌ عدد نامعتبر است. مثال صحیح: `0.25` یا `0`")
        return

    if step == "await_phone":
        phone = re.sub(r"[^\d+]", "", text)
        client = TelegramClient(StringSession(), API_ID, API_HASH)
        await client.connect()
        try:
            sent = await client.send_code_request(phone)
            login_clients[uid] = client
            user_states[uid] = {"step": "await_code", "phone": phone, "hash": sent.phone_code_hash}
            await event.reply(
                "📩 **کد تایید ارسال شد!**\n\n"
                "⚠️ **مهم:** بین اعداد کد فاصله بگذارید تا تلگرام آن را منقضی نکند:\n"
                "مثال: `1 2 3 4 5`"
            )
        except PhoneNumberInvalidError:
            await client.disconnect()
            await event.reply("❌ شماره نامعتبر است. دوباره با `+` و کد کشور بفرستید:")
        except FloodWaitError as e:
            await client.disconnect()
            user_states.pop(uid, None)
            await event.reply(f"⏳ محدودیت تلگرام! لطفاً `{e.seconds}` ثانیه دیگر تلاش کنید.")
        except Exception as e:
            await client.disconnect()
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")

    elif step == "await_code":
        code = re.sub(r"\D", "", text)
        client = login_clients.get(uid)
        if not client:
            user_states.pop(uid, None)
            return await event.reply("❌ نشست منقضی شد. دوباره `/start` بزنید.")
        try:
            await client.sign_in(phone=state["phone"], code=code, phone_code_hash=state["hash"])
            u["session"] = client.session.save()
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            save_data()
            await event.reply(
                "✅ **اکانت با موفقیت متصل شد!**\n\n" + main_panel_text(uid),
                buttons=main_panel_buttons(uid),
            )
        except SessionPasswordNeededError:
            user_states[uid]["step"] = "await_2fa"
            await event.reply("🔐 رمز **تایید دو مرحله‌ای (2FA)** اکانت را وارد کنید:")
        except PhoneCodeInvalidError:
            await event.reply("❌ کد اشتباه است. دوباره (با فاصله بین اعداد) بفرستید:")
        except Exception as e:
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")

    elif step == "await_2fa":
        client = login_clients.get(uid)
        if not client:
            user_states.pop(uid, None)
            return await event.reply("❌ نشست منقضی شد. دوباره `/start` بزنید.")
        try:
            await client.sign_in(password=text)
            u["session"] = client.session.save()
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            save_data()
            await event.reply(
                "✅ **اکانت با موفقیت متصل شد!**\n\n" + main_panel_text(uid),
                buttons=main_panel_buttons(uid),
            )
        except PasswordHashInvalidError:
            await event.reply("❌ رمز تایید دو مرحله‌ای اشتباه است. دوباره تلاش کنید:")
        except Exception as e:
            await client.disconnect()
            login_clients.pop(uid, None)
            user_states.pop(uid, None)
            await event.reply(f"❌ خطا: `{e}`")


# ---------------- اجرای اصلی و بازیابی خودکار ----------------
async def main():
    await bot.start(bot_token=BOT_TOKEN)
    print("⚡️ Pulse Sniper Pro Started!")

    for suid, info in db["users"].items():
        if info.get("status") in ("hunting", "waiting_otp") and info.get("session"):
            ok, msg = await ensure_client_connected(int(suid))
            print(f"Auto-restore user {suid}: {ok} ({msg})")

    await bot.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
