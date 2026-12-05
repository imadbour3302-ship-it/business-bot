"""Business Telegram bot — config-driven (business.yaml).

Menus, service catalog, appointment booking with owner notification,
keyword FAQ. Edit business.yaml per client — no code changes needed.
"""
import json
import logging
import os
import time
from datetime import datetime, timedelta

import yaml
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ContextTypes, ConversationHandler, MessageHandler, filters,
)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bizbot")

with open("business.yaml", "r", encoding="utf-8") as f:
    BIZ = yaml.safe_load(f)

ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "")
BOOKINGS_FILE = "bookings.json"

SERVICE, DAY, SLOT, NAME, PHONE, CONFIRM = range(6)


def main_menu():
    kb = [
        [InlineKeyboardButton("🦷 الخدمات والأسعار", callback_data="services")],
        [InlineKeyboardButton("📅 حجز موعد", callback_data="book")],
        [InlineKeyboardButton("🕐 أوقات العمل", callback_data="hours"),
         InlineKeyboardButton("📍 الموقع", callback_data="location")],
        [InlineKeyboardButton("💬 اسألنا", callback_data="ask")],
    ]
    return InlineKeyboardMarkup(kb)


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (f"مرحباً بك في {BIZ['name']} 👋\n{BIZ.get('tagline', '')}\n\n"
            "اختر ما تحتاجه:")
    if update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=main_menu())
    else:
        await update.message.reply_text(text, reply_markup=main_menu())


async def show_services(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    lines = [f"• {s['name']} — {s['price']} ({s['duration_min']} د)"
             for s in BIZ["services"]]
    await q.message.reply_text("خدماتنا:\n\n" + "\n".join(lines),
                               reply_markup=main_menu())


async def show_hours(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.message.reply_text(
        "أوقات العمل:\n\n" + "\n".join(BIZ["hours"]),
        reply_markup=main_menu())


async def show_location(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        "📍 افتح الخريطة", url=BIZ["map_url"])]])
    await update.callback_query.message.reply_text(
        f"{BIZ['name']}\n{BIZ['address']}\n📞 {BIZ['phone']}",
        reply_markup=kb)


async def ask_prompt(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.message.reply_text(
        "اكتب سؤالك وسأجيبك فوراً — أو سأحوّله للفريق إن لزم 👇")


# ---------- booking flow ----------
async def book_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    kb = [[InlineKeyboardButton(s["name"], callback_data=f"svc_{i}")]
          for i, s in enumerate(BIZ["services"])]
    await update.callback_query.message.reply_text(
        "اختر الخدمة:", reply_markup=InlineKeyboardMarkup(kb))
    return SERVICE


async def pick_day(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    ctx.user_data["service"] = BIZ["services"][int(q.data.split("_")[1])]
    days = []
    for i in range(BIZ["booking"]["days_ahead"]):
        d = datetime.now() + timedelta(days=i + 1)
        days.append([InlineKeyboardButton(
            d.strftime("%d/%m — %A"), callback_data=f"day_{d:%Y-%m-%d}")])
    await q.message.reply_text(
        f"اخترت: {ctx.user_data['service']['name']}\nاختر اليوم:",
        reply_markup=InlineKeyboardMarkup(days))
    return DAY


async def pick_slot(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    ctx.user_data["day"] = q.data.split("_", 1)[1]
    taken = _taken_slots(ctx.user_data["day"])
    kb = [[InlineKeyboardButton(t, callback_data=f"slot_{t}")]
          for t in BIZ["booking"]["slots"] if t not in taken]
    if not kb:
        await q.message.reply_text("لا مواعيد متاحة هذا اليوم — اختر يوماً آخر.")
        return await book_start(update, ctx)
    await q.message.reply_text("اختر الوقت:", reply_markup=InlineKeyboardMarkup(kb))
    return SLOT


def _taken_slots(day: str) -> set:
    try:
        with open(BOOKINGS_FILE, "r", encoding="utf-8") as f:
            return {b["slot"] for b in json.load(f) if b["day"] == day}
    except Exception:
        return set()


async def enter_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["slot"] = update.callback_query.data.split("_", 1)[1]
    await update.callback_query.message.reply_text("اسمك الكامل:")
    return NAME


async def enter_phone(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["name"] = update.message.text.strip()
    await update.message.reply_text("رقم هاتفك:")
    return PHONE


async def confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["phone"] = update.message.text.strip()
    s, d, sl = (ctx.user_data["service"], ctx.user_data["day"],
                ctx.user_data["slot"])
    kb = [[InlineKeyboardButton("✅ تأكيد", callback_data="ok"),
           InlineKeyboardButton("❌ إلغاء", callback_data="cancel")]]
    await update.message.reply_text(
        f"تأكيد الحجز:\n\n🦷 {s['name']} — {s['price']}\n"
        f"📅 {d} على {sl}\n👤 {ctx.user_data['name']}\n📞 {ctx.user_data['phone']}",
        reply_markup=InlineKeyboardMarkup(kb))
    return CONFIRM


async def finalize(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.data == "cancel":
        await q.message.reply_text("أُلغي الحجز.", reply_markup=main_menu())
        return ConversationHandler.END

    booking = {
        "id": int(time.time()), "service": ctx.user_data["service"]["name"],
        "price": ctx.user_data["service"]["price"],
        "day": ctx.user_data["day"], "slot": ctx.user_data["slot"],
        "name": ctx.user_data["name"], "phone": ctx.user_data["phone"],
        "user": f"@{q.from_user.username or q.from_user.id}",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    bookings = []
    try:
        with open(BOOKINGS_FILE, "r", encoding="utf-8") as f:
            bookings = json.load(f)
    except Exception:
        pass
    bookings.append(booking)
    with open(BOOKINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(bookings, f, ensure_ascii=False, indent=2)

    if ADMIN_CHAT_ID:
        await ctx.bot.send_message(
            ADMIN_CHAT_ID,
            f"{BIZ.get('owner_notify_text', 'حجز جديد')}\n\n"
            f"🦷 {booking['service']}\n📅 {booking['day']} {booking['slot']}\n"
            f"👤 {booking['name']} — {booking['phone']}\n{booking['user']}")

    await q.message.reply_text(
        f"تم تأكيد موعدك ✅\n{ctx.user_data['service']['name']} — "
        f"{booking['day']} على {booking['slot']}\nسنتصل بك للتأكيد. شكراً!",
        reply_markup=main_menu())
    return ConversationHandler.END


# ---------- FAQ ----------
async def faq(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.lower()
    for item in BIZ.get("faq", []):
        if any(k.lower() in text for k in item["keywords"]):
            await update.message.reply_text(item["answer"],
                                            reply_markup=main_menu())
            return
    await update.message.reply_text(
        f"سأحوّل سؤالك للفريق وسنرد قريباً 🙏\nللاستعجال: {BIZ['phone']}")
    if ADMIN_CHAT_ID:
        await ctx.bot.send_message(
            ADMIN_CHAT_ID,
            f"سؤال من @{update.message.from_user.username or update.message.from_user.id}:\n{text}")


def main():
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Set BOT_TOKEN env var (from @BotFather)")
    app = Application.builder().token(token).build()

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(book_start, pattern="^book$")],
        states={
            SERVICE: [CallbackQueryHandler(pick_day, pattern="^svc_")],
            DAY: [CallbackQueryHandler(pick_slot, pattern="^day_")],
            SLOT: [CallbackQueryHandler(enter_name, pattern="^slot_")],
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_phone)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, confirm)],
            CONFIRM: [CallbackQueryHandler(finalize)],
        },
        fallbacks=[CommandHandler("start", start)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(show_services, pattern="^services$"))
    app.add_handler(CallbackQueryHandler(show_hours, pattern="^hours$"))
    app.add_handler(CallbackQueryHandler(show_location, pattern="^location$"))
    app.add_handler(CallbackQueryHandler(ask_prompt, pattern="^ask$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, faq))

    log.info("bot running for %s", BIZ["name"])
    app.run_polling()


if __name__ == "__main__":
    main()
