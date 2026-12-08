import os
import uuid
import asyncpg
from datetime import datetime, timezone

from fastapi import FastAPI, Request, HTTPException
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, PreCheckoutQueryHandler, ContextTypes, filters
)

# ========== SETTINGS ==========
BOT_TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
ADMIN_ID = 5503718533
SUPPORT = "@Zk7Store"

PRODUCTS = {
    "KING": {"name": "👑 King Account 👑", "price": 25},
    "12K": {"name": "🪙 12K Coin Account", "price": 15},
    "20K": {"name": "🪙 20K Coin Account", "price": 30},
}

pool = None
bot_app = Application.builder().token(BOT_TOKEN).build()
api = FastAPI()


# ========== DATABASE ==========
async def setup_database():
    global pool
    pool = await asyncpg.create_pool(DATABASE_URL, ssl="require")

    async with pool.acquire() as con:
        await con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                joined_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS products (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                price INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stock (
                id BIGSERIAL PRIMARY KEY,
                code TEXT REFERENCES products(code),
                account_info TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS orders (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                code TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                total INTEGER NOT NULL,
                payload TEXT UNIQUE NOT NULL,
                status TEXT DEFAULT 'pending',
                charge_id TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)

        for code, item in PRODUCTS.items():
            await con.execute("""
                INSERT INTO products(code, name, price)
                VALUES($1, $2, $3)
                ON CONFLICT(code) DO NOTHING
            """, code, item["name"], item["price"])


async def stock_count(code):
    async with pool.acquire() as con:
        return await con.fetchval(
            "SELECT COUNT(*) FROM stock WHERE code=$1", code
        )


# ========== MENUS ==========
def main_menu(user_id):
    rows = [
        [
            InlineKeyboardButton("🏪 SHOP", callback_data="shop"),
            InlineKeyboardButton("👤 Profile", callback_data="profile"),
        ],
        [
            InlineKeyboardButton("⭐ My Order", callback_data="orders"),
            InlineKeyboardButton("🤖 Support", callback_data="support"),
        ],
    ]
    if user_id == ADMIN_ID:
        rows.append([
            InlineKeyboardButton("👑 Admin Panel", callback_data="admin")
        ])
    return InlineKeyboardMarkup(rows)


def back_button(destination="main"):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🔙 Back", callback_data=destination)
    ]])


async def show_shop(query):
    rows = []
    for code, item in PRODUCTS.items():
        count = await stock_count(code)
        rows.append([InlineKeyboardButton(
            f'{item["name"]} | ⭐{item["price"]} | Stock: {count}',
            callback_data=f"prod:{code}"
        )])
    rows.append([InlineKeyboardButton(
        "🔙 Back to Main Menu", callback_data="main"
    )])
    await query.edit_message_text(
        "🏪 **CPM2 SHOP**\n\nសូមជ្រើសរើសផលិតផល៖",
        reply_markup=InlineKeyboardMarkup(rows),
        parse_mode="Markdown"
    )


async def show_product(query, code, quantity=1):
    item = PRODUCTS[code]
    count = await stock_count(code)
    quantity = max(1, min(quantity, max(count, 1)))
  total = item["price"] * quantity

    keyboard = [
        [
            InlineKeyboardButton("➖", callback_data=f"qty:{code}:{quantity-1}"),
            InlineKeyboardButton(str(quantity), callback_data="ignore"),
            InlineKeyboardButton("➕", callback_data=f"qty:{code}:{quantity+1}"),
        ],
        [InlineKeyboardButton(
            f"🛒 Buy Now | ⭐ {total}",
            callback_data=f"buy:{code}:{quantity}"
        )],
        [InlineKeyboardButton("🔙 Back to SHOP", callback_data="shop")]
    ]

    await query.edit_message_text(
        f'{item["name"]}\n\n'
        f'💰 តម្លៃមួយ: ⭐ {item["price"]}\n'
        f'📦 មានក្នុង Stock: {count}\n'
        f'🔢 ចំនួន: {quantity}\n'
        f'💵 សរុប: ⭐ {total}',
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# ========== START ==========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    async with pool.acquire() as con:
        await con.execute("""
            INSERT INTO users(user_id, username)
            VALUES($1, $2)
            ON CONFLICT(user_id)
            DO UPDATE SET username=EXCLUDED.username
        """, user.id, user.username)

    await update.message.reply_text(
        "✨ សូមស្វាគមន៍មកកាន់ CPM2 SHOP ✨\n"
        "ទិញ Car Parking 2 Account នៅទីនេះ!",
        reply_markup=main_menu(user.id)
    )


# ========== BUTTONS ==========
async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = query.from_user.id

    if data == "ignore":
        return

    if data == "main":
        await query.edit_message_text(
            "✨ CPM2 SHOP ✨\nសូមជ្រើសរើសមុខងារ៖",
            reply_markup=main_menu(user_id)
        )

    elif data == "shop":
        await show_shop(query)

    elif data.startswith("prod:"):
        await show_product(query, data.split(":")[1])

    elif data.startswith("qty:"):
        _, code, number = data.split(":")
        count = await stock_count(code)
        quantity = max(1, min(int(number), count if count else 1))
        await show_product(query, code, quantity)

    elif data.startswith("buy:"):
        _, code, number = data.split(":")
        quantity = int(number)
        count = await stock_count(code)

        if quantity < 1 or quantity > count:
            await query.answer("Stock មិនគ្រប់គ្រាន់ទេ!", show_alert=True)
            return

        item = PRODUCTS[code]
        total = item["price"] * quantity
        payload = str(uuid.uuid4())

        async with pool.acquire() as con:
            await con.execute("""
                INSERT INTO orders(user_id, code, quantity, total, payload)
                VALUES($1, $2, $3, $4, $5)
            """, user_id, code, quantity, total, payload)

        await context.bot.send_invoice(
            chat_id=user_id,
            title=item["name"],
            description=f"ចំនួន {quantity} | CPM2 SHOP",
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(item["name"], total)]
        )

    elif data == "profile":
        async with pool.acquire() as con:
            orders = await con.fetchval(
                "SELECT COUNT(*) FROM orders WHERE user_id=$1 AND status='paid'",
                user_id
            )
            spent = await con.fetchval(
                "SELECT COALESCE(SUM(total),0) FROM orders "
                "WHERE user_id=$1 AND status='paid'", user_id
            )
        await query.edit_message_text(
            f"👤 Profile\n\n"
            f"🆔 ID: {user_id}\n"
            f"👤 Username: @{query.from_user.username or 'None'}\n"
            f"📦 Orders: {orders}\n"
            f"⭐ Total Spent: {spent}",
            reply_markup=back_button()
        )

    elif data == "orders":
        async with pool.acquire() as con:
            records = await con.fetch("""
                SELECT id, code, quantity, total, status, created_at
                FROM orders WHERE user_id=$1
                ORDER BY id DESC LIMIT 10
            """, user_id)

        if not records:
            message = "⭐ My Order\n\nមិនទាន់មានការបញ្ជាទិញទេ។"
        else:
            message = "⭐ My Order\n\n"
            for order in records:
                message += (
                    f'🧾 Order #{order["id"]}\n'
                    f'📦 {order["code"]} x {order["quantity"]}\n'
                    f'⭐ {order["total"]} | {order["status"]}\n\n'
                )
        await query.edit_message_text(message, reply_markup=back_button())

    elif data == "support":
        await query.edit_message_text(
            f"🤖 Support\n\nទំនាក់ទំនង Admin: {SUPPORT}",
            reply_markup=back_button()
        )

    elif data == "admin" and user_id == ADMIN_ID:
        keyboard = [
            [InlineKeyboardButton("📥 Add Stock", callback_data="admin:add")],
            [InlineKeyboardButton("📤 Remove Stock", callback_data="admin:remove")],
            [InlineKeyboardButton("💰 Set Price", callback_data="admin:price")],
            [InlineKeyboardButton("📊 Sales Report", callback_data="admin:report")],
            [InlineKeyboardButton("👥 Users", callback_data="admin:users")],
            [InlineKeyboardButton("🔙 Back to Main Menu", callback_data="main")]
        ]
        await query.edit_message_text(
            "👑 ADMIN PANEL",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    elif data.startswith("admin:") and user_id == ADMIN_ID:
        action = data.split(":")[1]

        if action == "add":
            context.user_data["admin_action"] = "add"
            msg = (
                "📥 ផ្ញើ Stock មួយបន្ទាត់ម្តង៖\n"
                "KING|Account information\n"
                "12K|Account information\n"
                "20K|Account information\n\n"
                "អាចផ្ញើច្រើនបន្ទាត់ក្នុងសារតែមួយ។"
            )

        elif action == "remove":
            context.user_data["admin_action"] = "remove"
            msg = "សូមផ្ញើចំនួន Stock ដែលចង់លុប ឧទាហរណ៍៖ KING|2"

        elif action == "price":
            context.user_data["admin_action"] = "price"
            msg = "សូមផ្ញើតម្លៃថ្មី ឧទាហរណ៍៖ KING|25"

        elif action == "report":
            async with pool.acquire() as con:
                total = await con.fetchval(
                    "SELECT COALESCE(SUM(total),0) FROM orders WHERE status='paid'"
                )
                count = await con.fetchval(
                    "SELECT COUNT(*) FROM orders WHERE status='paid'"
                )
            msg = f"📊 Sales Report\n\nOrders: {count}\nStars: ⭐ {total}"

        else:
            async with pool.acquire() as con:
                count = await con.fetchval("SELECT COUNT(*) FROM users")
            msg = f"👥 Users សរុប: {count}"

        await query.edit_message_text(msg, reply_markup=back_button("admin"))


# ========== ADMIN TEXT INPUT ==========
async def admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    action = context.user_data.get("admin_action")
    if not action:
        return

    lines = update.message.text.strip().splitlines()
    done = 0

    try:
        async with pool.acquire() as con:
            for line in lines:
                parts = line.split("|", 1)
                if len(parts) != 2:
                    continue
                code, value = parts[0].strip().upper(), parts[1].strip()
                if code not in PRODUCTS:
                    continue

                if action == "add":
                    await con.execute(
                        "INSERT INTO stock(code, account_info) VALUES($1,$2)",
                        code, value
                    )
                    done += 1

                elif action == "remove":
                    number = int(value)
                    if number < 1:
                        continue
                    result = await con.execute("""
                        DELETE FROM stock WHERE id IN (
                            SELECT id FROM stock WHERE code=$1
                  ORDER BY id LIMIT $2
                        )
                    """, code, number)
                    done += int(result.split()[-1])

                elif action == "price":
                    price = int(value)
                    if price < 1:
                        continue
                    await con.execute(
                        "UPDATE products SET price=$1 WHERE code=$2",
                        price, code
                    )
                    PRODUCTS[code]["price"] = price
                    done += 1

        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"✅ រួចរាល់! បានធ្វើ {done} មុខ។",
            reply_markup=back_button("admin")
        )

    except Exception as error:
        await update.message.reply_text(
            f"មានបញ្ហា៖ {error}\nសូមពិនិត្យទិន្នន័យម្ដងទៀត។",
            reply_markup=back_button("admin")
        )


# ========== TELEGRAM STARS ==========
async def precheckout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.pre_checkout_query
    async with pool.acquire() as con:
        order = await con.fetchrow(
            "SELECT * FROM orders WHERE payload=$1 AND status='pending'",
            query.invoice_payload
        )

    if not order:
        await query.answer(ok=False, error_message="Order មិនត្រឹមត្រូវទេ។")
        return

    count = await stock_count(order["code"])
    if count < order["quantity"]:
        await query.answer(ok=False, error_message="Stock មិនគ្រប់គ្រាន់ទេ។")
        return

    await query.answer(ok=True)


async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    payload = payment.invoice_payload
    user_id = update.effective_user.id

    async with pool.acquire() as con:
        async with con.transaction():
            order = await con.fetchrow("""
                SELECT * FROM orders
                WHERE payload=$1 AND user_id=$2 AND status='pending'
                FOR UPDATE
            """, payload, user_id)

            if not order:
                return

            items = await con.fetch("""
                SELECT id, account_info FROM stock
                WHERE code=$1 ORDER BY id LIMIT $2 FOR UPDATE
            """, order["code"], order["quantity"])

            if len(items) == order["quantity"]:
                await con.execute(
                    "DELETE FROM stock WHERE id = ANY($1::bigint[])",
                    [item["id"] for item in items]
                )
                await con.execute("""
                    UPDATE orders SET status='paid', charge_id=$1
                    WHERE id=$2
                """, payment.telegram_payment_charge_id, order["id"])
                delivery = [item["account_info"] for item in items]
            else:
                delivery = None

    if delivery is None:
        try:
            await context.bot.refund_star_payment(
                user_id=user_id,
                telegram_payment_charge_id=payment.telegram_payment_charge_id
            )
            await update.message.reply_text(
                "សូមអភ័យទោស Stock មិនគ្រប់គ្រាន់។ "
                "ប្រព័ន្ធបានស្នើសុំ Refund Stars របស់អ្នកហើយ។"
            )
        except Exception:
            await update.message.reply_text(
                "សូមទាក់ទង Admin ដើម្បីដោះស្រាយការបង់ប្រាក់នេះ។"
            )
        return

    text = "✅ បង់ប្រាក់ជោគជ័យ!\n\n📦 ព័ត៌មានគណនីរបស់អ្នក៖\n\n"
    for index, account in enumerate(delivery, 1):
        text += f"Account {index}:\n{account}\n\n"

    await update.message.reply_text(text)
    await update.message.reply_text(
        "សូមអរគុណដែលបានទិញពី CPM2 SHOP ❤️",
        reply_markup=main_menu(user_id)
    )


# ========== BOT ROUTES ==========
bot_app.add_handler(CommandHandler("start", start))
bot_app.add_handler(CommandHandler(
    "paysupport",
    lambda update, context: update.message.reply_text(
        f"Payment Support: {SUPPORT}"
    )
))
bot_app.add_handler(CallbackQueryHandler(callbacks))
bot_app.add_handler(PreCheckoutQueryHandler(precheckout))
bot_app.add_handler(MessageHandler(
    filters.SUCCESSFUL_PAYMENT, successful_payment
))
bot_app.add_handler(MessageHandler(
    filters.TEXT & ~filters.COMMAND, admin_text
))


@api.on_event("startup")
async def startup():
    if not BOT_TOKEN or not DATABASE_URL or not WEBHOOK_URL:
        raise RuntimeError("Please set BOT_TOKEN, DATABASE_URL and WEBHOOK_URL")

    await setup_database()
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.bot.set_webhook(
        f"{WEBHOOK_URL}/telegram",
        secret_token=WEBHOOK_SECRET or None
    )


@api.on_event("shutdown")
async def shutdown():
    await bot_app.stop()
    await bot_app.shutdown()
    if pool:
        await pool.close()


@api.post("/telegram")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if supplied != WEBHOOK_SECRET:
            raise HTTPException(status_code=403, detail="Forbidden")

    data = await request.json()
    update = Update.de_json(data, bot_app.bot)
    await bot_app.process_update(update)
    return {"ok": True}


@api.get("/")
async def home():
    return {"status": "CPM2 SHOP is running"}
