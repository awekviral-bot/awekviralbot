import json
import os
import time
import logging
import uuid
import shutil
from datetime import datetime, timedelta
from urllib.parse import urlparse

from telegram import (BotCommand, MenuButtonCommands, InlineKeyboardButton, InlineKeyboardMarkup,
                      KeyboardButton, ReplyKeyboardMarkup)
from types import SimpleNamespace
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters
)

TOKEN = os.environ.get("9007972907:AAFalrioLXqMuhxyjYWvNTbc6uC-RVThdVo", "").strip()
ADMIN_ID = 8035553624

BASE = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE, "database.json")

LEVELS = ["Basic", "Premium", "VIP"]

LABEL = {
    "Basic": "◇ ━ BASIC ACCESS ━ ◇",
    "Premium": "✦ ━ PREMIUM ACCESS ━ ✦",
    "VIP": "♛ ━ VIP ACCESS ━ ♛"
}

WELCOME = "✦ SELAMAT DATANG KE AWEKVIRALBOT ✦\n\nSila tekan START."
HOME_TEXT = "✦ AWEKVIRALBOT ✦\n\nSila pilih pakej."

logging.basicConfig(level=logging.INFO)


# ================ DATABASE ================

def load():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, encoding="utf-8") as f:
            d = json.load(f)
    else:
        d = {}

    defaults = {
        "prices": dict(zip(LEVELS, [10, 25, 50])),
        "days": {k: 30 for k in LEVELS},
        "qr": None,
        "content": {k: [] for k in LEVELS},
        "video_links": {k: [] for k in LEVELS},
        "members": {},
        "orders": {},
        "next_order": 1,
        "welcome": {},
        "home_menu": {},
        "extra_prices": {"video": 14, "photo": 5},
        "extra_content": {"video": [], "photo": []},
        "promo": {},
        "screens": {},
        "customers": {},
        "reviews": {},
        "points": {},
        "referrals": {},
        "cart": {},
        "chat": {},
        "admin_online": True,
        "payment_text": (
            "💳 DANA BISNIS\n"
            "Produk: {produk}\n"
            "Jumlah: RM {harga}\n\n"
            "Sila hantar bukti pembayaran."
        ),
        "banned": [],
        "maintenance": False,
        "hours": "09:00-22:00",
        "offline_text": "Admin sedang offline. Sila tinggalkan mesej.",
        "faq": "Sila hubungi admin jika mempunyai pertanyaan.",
        "low_stock": 3,
        "promo_banner": {},
        "last_report": "",
        "reminders": {},
        "notified_stock": {},
        "pending_payments": {}
    }

    for k, v in defaults.items():
        d.setdefault(k, v)

    for k in LEVELS:
        d["prices"].setdefault(k, 10)
        d["days"].setdefault(k, 30)
        d["content"].setdefault(k, [])
        d["video_links"].setdefault(k, [])
        d["promo"].setdefault(k, {})
        d["promo"][k].setdefault("text", "Pakej " + k)
        d["promo"][k].setdefault("photo", None)

    d.setdefault("bulk_display", {"video": None, "photo": None})
    d.setdefault("bulk_links", {"video": [], "photo": []})
    return d


db = load()


def save():
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DB_FILE)


def kb(rows):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t, callback_data=v) for t, v in row]
        for row in rows
    ])


def back():
    return kb([[("⬅ Admin Studio", "admin")]])


def home_back():
    return kb([[("🏠 Menu Utama", "home")]])


def active(uid):
    if is_admin(uid):
        return LEVELS.copy()

    return [
        k for k, expiry in db["members"].get(str(uid), {}).items()
        if k in LEVELS and expiry > time.time()
    ]


def allowed(uid):
    return is_admin(uid) or str(uid) not in db["banned"]


def product_name(o):
    name = o.get("level", o.get("item_type", "Produk"))
    if o.get("kind") == "bulk":
        return f"Pukal {name} x{o.get('quantity', 1)}"
    return name


def online():
    if not db["admin_online"]:
        return False
    try:
        start, end = db["hours"].split("-")
        now = datetime.now().strftime("%H:%M")
        if start <= end:
            return start <= now <= end
        return now >= start or now <= end
    except ValueError:
        return db["admin_online"]


async def notify(ctx, text, markup=None):
    try:
        await ctx.bot.send_message(
            ADMIN_ID, text[:4000], reply_markup=markup
        )
    except TelegramError as e:
        logging.warning("Notifikasi admin gagal: %s", e)


async def delete_msg(bot, uid, mid):
    if mid:
        try:
            await bot.delete_message(uid, mid)
        except TelegramError:
            pass


def bottom_keyboard(markup, uid):
    """Convert callback buttons to a reply keyboard; keep URL buttons separate."""
    if not isinstance(markup, InlineKeyboardMarkup):
        return markup, None
    rows, links, actions = [], [], {}
    for row in markup.inline_keyboard:
        buttons = []
        for b in row:
            if b.callback_data is not None:
                buttons.append(KeyboardButton(b.text))
                actions[b.text] = b.callback_data
            elif b.url:
                links.append([b])
        if buttons:
            rows.append(buttons)
    db.setdefault("keyboard_actions", {})[str(uid)] = actions
    save()
    keyboard = ReplyKeyboardMarkup(rows, resize_keyboard=True,
                                   is_persistent=True) if rows else None
    return keyboard, InlineKeyboardMarkup(links) if links else None


async def screen(ctx, uid, text, markup=None, photo=None,
                 video=None, protect=False):
    markup, url_markup = bottom_keyboard(markup, uid)
    old = db["screens"].get(str(uid))
    await delete_msg(ctx.bot, uid, old)

    if photo:
        sent = await ctx.bot.send_photo(
            uid, photo, caption=text[:1024],
            reply_markup=markup, protect_content=protect
        )
    elif video:
        sent = await ctx.bot.send_video(
            uid, video, caption=text[:1024],
            reply_markup=markup, protect_content=protect
        )
    else:
        sent = await ctx.bot.send_message(
            uid, text[:4000], reply_markup=markup
        )

    if url_markup:
        await ctx.bot.send_message(uid, "🔗 Pautan video", reply_markup=url_markup)
    db["screens"][str(uid)] = sent.message_id
    save()
    return sent


def home(uid):
    rows = [[(pkg_label(k), "level:" + k) for k in ("VIP", "Premium")],
            [(pkg_label("Basic"), "level:Basic")]]
    rows += [
        [("▣ Koleksi Saya", "access")],
        [("🛒 Troli", "cart")],
        [("◈ Pesanan Khas", "extra")],
        [("📦 Beli Bulk", "bulk")],
        [("◷ Status Langganan", "status")],
        [("📦 Jejak Pesanan", "myorders")],
        [("⭐ Ulasan & Rating", "reviews")],
        [("🎁 Mata & Referral", "points")],
        [("❓ FAQ", "faq")],
        [("🎉 Promosi", "promo")],
        [("💬 Chat Admin", "chat")],
        [("🎫 Tiket Bantuan", "helpdesk"), ("🛡 Tuntutan Waranti", "warrantyhelp")]
    ]
    if is_admin(uid):
        rows.append([("⚙ Admin Studio", "admin")])
    return kb(rows)


async def show_home(ctx, uid):
    h = db["home_menu"]
    await screen(
        ctx, uid, h.get("text") or HOME_TEXT,
        home(uid), h.get("photo")
    )


def admin_kb():
    return kb([
        [("📊 Dashboard", "dashboard"), ("📅 Laporan", "report")],
        [("📦 Menunggu", "orders"), ("🔄 Diproses", "processed")],
        [("🔎 Cari Pesanan", "search")],
        [("💬 Chat Pelanggan", "inbox")],
        [("👥 Pelanggan", "members")],
        [("📢 Broadcast", "broadcast")],
        [("⭐ Ulasan", "adminreviews")],
        [("🟢 Status Admin", "toggleonline")],
        [("🕒 Waktu Operasi", "hours")],
        [("✏ Pesan Offline", "offline_text")],
        [("🛠 Maintenance", "maintenance")],
        [("🚫 Ban / Unban", "banmenu")],
        [("💾 Backup Database", "backup")],
        [("❓ Edit FAQ", "faqedit")],
        [("🎉 Banner Promo", "promoedit")],
        [("💰 Harga Pakej", "manage:price")],
        [("⏳ Tempoh Langganan", "manage:days")],
        [("🔗 Kelola Link Video", "links")],
        [("📂 Muat Naik Kandungan", "manage:upload")],
        [("🗑 Padam Kandungan", "manage:delete")],
        [("💎 Promosi Pakej", "manage:promo")],
        [("📱 QR Pembayaran", "qr")],
        [("✏ Teks Pembayaran", "paytext")],
        [("🖼 Foto Selamat Datang", "welcomephoto")],
        [("✏ Teks Selamat Datang", "welcometext")],
        [("🖼 Banner Menu", "homephoto")],
        [("✏ Teks Menu", "hometext")],
        [("◈ Harga Pesanan Khas", "exprice")],
        [("🎬 Stok Video", "exupload:video")],
        [("📸 Stok Foto", "exupload:photo")],
        [("🗑 Padam Stok", "exdelete")],
        [("📦 Urus Beli Bulk", "bulkadmin")],
        [("🛠 Pengurusan Tambahan", "x:menu")],
        [("🏠 Menu Utama", "home")]
    ])


def orders_kb(status):
    rows = [
        [(f"📦 #{oid}", "order:" + oid)]
        for oid, o in reversed(list(db["orders"].items()))
        if o["status"] == status
    ][:80]
    rows.append([("⬅ Admin Studio", "admin")])
    return kb(rows)


def video_list(k):
    rows = [
        [(f"🎬 Video {i+1}", f"watch:{k}:{i}")]
        for i in range(len(db["video_links"][k]))
    ]
    rows += [
        [(f"📁 Kandungan {i+1}", f"old:{k}:{i}")]
        for i in range(len(db["content"][k]))
    ]
    rows += [
        [("⬅ Koleksi Saya", "access")],
        [("🏠 Menu Utama", "home")]
    ]
    return kb(rows)


def payment_caption(product, price):
    return (
        db["payment_text"]
        .replace("{produk}", product)
        .replace("{harga}", f"{price:.2f}")
    )


async def payment_screen(ctx, uid, payment):
    if not db["qr"]:
        await screen(ctx, uid, "QR pembayaran belum tersedia.", home_back())
        return

    for oid, o in db["orders"].items():
        if (
            o["uid"] == uid
            and o["status"] == "pending"
            and product_name(o) == product_name(payment)
        ):
            await screen(
                ctx, uid,
                f"⚠ Pesanan #{oid} masih menunggu pengesahan.",
                home_back()
            )
            return

    ctx.user_data["payment"] = payment
    db["pending_payments"][str(uid)] = {
        "payment": payment,
        "time": time.time(),
        "reminded": False
    }
    save()

    await screen(
        ctx, uid,
        payment_caption(product_name(payment), payment["price"]) + "\n\nSelepas membuat bayaran, tekan Hantar Bukti Transaksi untuk menghantar resit.",
        kb([
            [("📤 Hantar Bukti Transaksi", "sendproof")],
            [("❌ Batal Pembayaran", "cancelpay")],
            [("🏠 Menu Utama", "home")]
        ]),
        db["qr"]
    )


# ================ COMMAND ================

async def start(update, ctx):
    uid = update.effective_user.id
    if not allowed(uid):
        return

    db.setdefault("usernames", {})[str(uid)] = update.effective_user.username or "tiada"
    new = str(uid) not in db["customers"]
    db["customers"][str(uid)] = True

    if new:
        await notify(
            ctx,
            f"👤 PELANGGAN BARU\n"
            f"Nama: {update.effective_user.full_name}\nID: {uid}"
        )

    if ctx.args and ctx.args[0].startswith("ref_"):
        ref = ctx.args[0][4:]
        if new and ref.isdigit() and int(ref) != uid:
            db["referrals"][str(uid)] = ref

    save()
    await delete_msg(ctx.bot, uid, update.effective_message.message_id)
    ctx.user_data.clear()

    if db["maintenance"] and not is_admin(uid):
        await screen(ctx, uid, "🛠 Bot sedang dalam penyelenggaraan.")
        return

    w = db["welcome"]
    await screen(
        ctx, uid, w.get("text") or WELCOME,
        kb([[("▶ START", "home")]]), w.get("photo")
    )


async def admin(update, ctx):
    uid = update.effective_user.id
    if not is_admin(uid):
        return
    ctx.user_data.pop("mode", None)
    await delete_msg(ctx.bot, uid, update.effective_message.message_id)
    await screen(ctx, uid, "⚙ AWEKVIRALBOT · ADMIN STUDIO", admin_kb())


async def cancel(update, ctx):
    uid = update.effective_user.id
    ctx.user_data.clear()
    await delete_msg(ctx.bot, uid, update.effective_message.message_id)
    await show_home(ctx, uid)


async def getid(update, ctx):
    if update.effective_user.id == ADMIN_ID:
        await update.effective_message.reply_text(
            f"ID chat: {update.effective_chat.id}"
        )


# ================ TOMBOL ================

async def button(update, ctx):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data
    await q.answer()

    if not q.message or q.message.chat_id != uid:
        return

    if not allowed(uid):
        return

    if db["maintenance"] and not is_admin(uid):
        await screen(ctx, uid, "🛠 Bot sedang maintenance.")
        return

    u = ctx.user_data
    u.pop("mode", None)

    if is_admin(uid) and data != "home":
        audit(uid, "Menu: " + data)
    if await extra_button(update, ctx, data, uid):
        return

    if data == "home":
        await show_home(ctx, uid)
        return

    if data == "sendproof":
        saved = db["pending_payments"].get(str(uid))
        if not saved:
            await screen(ctx, uid, "Tiada pembayaran yang sedang menunggu.", home_back())
            return
        await screen(
            ctx, uid,
            "📤 HANTAR BUKTI TRANSAKSI\n\nSila hantarkan gambar resit, video atau fail bukti pembayaran dalam ruangan chat ini.\n\nPesanan anda akan dihantar kepada admin untuk pengesahan.",
            kb([[("❌ Batal Pembayaran", "cancelpay")],
                [("🏠 Menu Utama", "home")]])
        )
        return

    if data == "cancelpay":
        u.pop("payment", None)
        db["pending_payments"].pop(str(uid), None)
        save()
        await screen(ctx, uid, "Pembayaran dibatalkan.", home_back())
        return

    if data.startswith("level:"):
        k = data.split(":")[1]
        if k not in LEVELS:
            return
        p = db["promo"][k]
        count = len(db["video_links"][k]) + sum(
            x.get("type") == "video" for x in db["content"][k]
        )
        text = (
            f"{pkg_label(k)}\n\n{p['text']}\n\n"
            f"💰 RM {sale_price(k):.2f}" + (" ⚡ FLASH SALE" if sale_price(k) < db["prices"][k] else "") + "\n"
            + f"⏳ {db['days'][k]} hari\n🎬 {db['catalog_counts'].get(k, count)} video"
        )
        await screen(ctx, uid, text, kb([
            [("💳 Bayar Sekarang", "pay:" + k)],
            [("🛒 Masuk Troli", "addcart:" + k)],
            [("⬅ Menu Utama", "home")]
        ]), p.get("photo"))
        return

    if data.startswith("pay:"):
        k = data.split(":")[1]
        if k in LEVELS:
            await payment_screen(ctx, uid, {
                "kind": "package", "level": k,
                "price": sale_price(k), "days": db["days"][k]
            })
        return

    if data.startswith("addcart:"):
        k = data.split(":")[1]
        if k in LEVELS:
            cart = db["cart"].setdefault(str(uid), [])
            if k not in cart:
                cart.append(k)
            save()
            await screen(ctx, uid, "🛒 Pakej dimasukkan ke troli.", kb([
                [("Lihat Troli", "cart")],
                [("🏠 Menu Utama", "home")]
            ]))
        return

    if data == "cart":
        cart = db["cart"].get(str(uid), [])
        rows = [
            [(f"💳 Bayar {k}", "pay:" + k)]
            for k in cart if k in LEVELS
        ]
        rows += [
            [("🗑 Kosongkan Troli", "clearcart")],
            [("🏠 Menu Utama", "home")]
        ]
        await screen(ctx, uid, "🛒 Troli\n\n" +
                     (", ".join(cart) if cart else "Troli kosong."), kb(rows))
        return

    if data == "clearcart":
        db["cart"][str(uid)] = []
        save()
        await screen(ctx, uid, "Troli dikosongkan.", home_back())
        return

    if data == "status":
        lines = ["◷ Status Langganan"]
        for k in active(uid):
            expiry = "ADMIN" if is_admin(uid) else datetime.fromtimestamp(
                db["members"][str(uid)][k]
            ).strftime("%d-%m-%Y")
            lines.append(f"{k} — {expiry}")
        if len(lines) == 1:
            lines.append("Tiada langganan aktif.")
        await screen(ctx, uid, "\n".join(lines), home_back())
        return

    if data == "access":
        levels = active(uid)
        if not levels:
            await screen(ctx, uid, "🔒 Sila langgan terlebih dahulu.", home_back())
            return
        await screen(ctx, uid, "▣ Koleksi Saya", kb(
            [[(k, "content:" + k)] for k in levels]
            + [[("🏠 Menu Utama", "home")]]
        ))
        return

    if data.startswith("content:"):
        k = data.split(":")[1]
        if k in active(uid):
            await screen(ctx, uid, pkg_label(k) + "\n\nSila pilih video.", video_list(k))
        return

    if data.startswith(("watch:", "old:")):
        action, k, index = data.split(":")
        index = int(index)
        if k not in active(uid):
            await screen(ctx, uid, "🔒 Akses ditolak.", home_back())
            return

        if action == "watch":
            links = db["video_links"][k]
            if not 0 <= index < len(links):
                return
            await screen(ctx, uid, f"🎬 {k} — Video {index+1}",
                         InlineKeyboardMarkup([
                             [InlineKeyboardButton("▶ Tonton Video", url=links[index])],
                             [InlineKeyboardButton("⬅ Senarai", callback_data="content:" + k)]
                         ]))
        else:
            items = db["content"][k]
            if not 0 <= index < len(items):
                return
            item = items[index]
            kwargs = {
                "photo" if item["type"] == "photo" else "video": item["file_id"]
            }
            await screen(ctx, uid, f"📁 {k} — Kandungan {index+1}",
                         kb([[("⬅ Senarai", "content:" + k)],
                             [("🏠 Menu Utama", "home")]]),
                         protect=True, **kwargs)
        return

    if data == "myorders":
        rows = []
        for oid, o in reversed(list(db["orders"].items())):
            if o["uid"] == uid:
                rows.append([
                    (f"#{oid} · {product_name(o)} · {o['status']}", "myorder:" + oid)
                ])
        rows.append([("🏠 Menu Utama", "home")])
        await screen(ctx, uid, "📦 Jejak Pesanan", kb(rows[:80]))
        return

    if data.startswith("myorder:"):
        oid = data.split(":")[1]
        o = db["orders"].get(oid)
        if not o or o["uid"] != uid:
            return
        rows = []
        if o["status"] == "pending":
            rows.append([("❌ Batal Pesanan", "cancelorder:" + oid)])
        rows += [[("⬅ Riwayat", "myorders")]]
        await screen(ctx, uid,
                     f"📦 #{oid}\nProduk: {product_name(o)}\n"
                     f"RM {o['price']:.2f}\nStatus: {o['status']}", kb(rows))
        return

    if data.startswith("cancelorder:"):
        oid = data.split(":")[1]
        o = db["orders"].get(oid)
        if o and o["uid"] == uid and o["status"] == "pending":
            o["status"] = "cancelled"
            save()
            await notify(ctx, f"❌ Pesanan #{oid} dibatalkan pelanggan.")
            await screen(ctx, uid, "Pesanan dibatalkan. Hubungi admin jika sudah membayar.", home_back())
        return

    if data == "chat":
        u["mode"] = "chat"
        status = "🟢 Admin online." if online() else "🔴 " + db["offline_text"]
        await screen(ctx, uid, "💬 Hantar mesej kepada admin.\n\n" + status, home_back())
        return

    if data == "points":
        bot = await ctx.bot.get_me()
        ref = f"https://t.me/{bot.username}?start=ref_{uid}"
        await screen(ctx, uid,
                     f"🎁 Mata: {db['points'].get(str(uid), 0)}\n\nLink referral:\n{ref}",
                     home_back())
        return

    if data == "faq":
        await screen(ctx, uid, "❓ FAQ\n\n" + db["faq"], home_back())
        return

    if data == "promo":
        p = db["promo_banner"]
        await screen(ctx, uid, p.get("text") or "Tiada promosi buat masa ini.",
                     home_back(), p.get("photo"))
        return

    if data == "reviews":
        await screen(ctx, uid, "⭐ Ulasan Pelanggan", kb([
            [("✏ Beri Ulasan", "reviewwrite")],
            [("📖 Baca Ulasan", "reviewread")],
            [("🏠 Menu Utama", "home")]
        ]))
        return

    if data == "reviewwrite":
        u["mode"] = "review"
        await screen(ctx, uid, "Hantar rating 1–5 dan ulasan.\nContoh: 5 - Servis terbaik.", home_back())
        return

    if data == "reviewread" or (data == "adminreviews" and uid == ADMIN_ID):
        text = "⭐ Ulasan Pelanggan\n\n" + "\n\n".join(list(db["reviews"].values())[-20:])
        await screen(ctx, uid, text, back() if data == "adminreviews" else home_back())
        return

    if data in ("bulk", "bulk_disabled"):
        await screen(ctx, uid, "📦 BELI PUKAL (BULK)\n\nSila pilih jenis kandungan.", kb([
            [("🎬 Video Pukal", "bulktype:video")],
            [("📸 Foto Pukal", "bulktype:photo")],
            [("🏠 Menu Utama", "home")]
        ]))
        return

    if data.startswith("bulktype:"):
        k = data.split(":")[1]
        if k not in ("video", "photo"):
            return
        count = len(db["extra_content"][k]) + len(db["bulk_links"][k])
        shown = db["bulk_display"].get(k)
        shown = count if shown is None else shown
        rows = [[(f"{n} unit · RM {db['extra_prices'][k]*n:.2f}", f"bulkpay:{k}:{n}")]
                for n in (5, 10, 20, 50, 100) if n <= count]
        rows += [[("⬅ Beli Pukal", "bulk")], [("🏠 Menu Utama", "home")]]
        nama = "Video" if k == "video" else "Foto"
        status = "Pilihan pembelian tersedia di bawah." if count >= 5 else "Stok belum mencukupi untuk pembelian pukal."
        await screen(ctx, uid, f"📦 PUKAL {nama.upper()}\nJumlah katalog: {shown} unit\nHarga seunit: RM {db['extra_prices'][k]:.2f}\n\n{status}", kb(rows))
        return

    if data.startswith("bulkpay:"):
        _, k, qty = data.split(":")
        if k not in ("video", "photo") or not qty.isdigit():
            return
        n = int(qty)
        if n not in (5, 10, 20, 50, 100) or len(db["extra_content"][k]) + len(db["bulk_links"][k]) < n:
            await screen(ctx, uid, "Stok tidak mencukupi.", home_back())
            return
        await payment_screen(ctx, uid, {"kind": "bulk", "item_type": k,
            "quantity": n, "price": round(db["extra_prices"][k] * n, 2)})
        return

    if data == "extra":
        if not active(uid):
            await screen(ctx, uid, "🔒 Khas untuk pelanggan aktif.", home_back())
            return
        await screen(ctx, uid, "◈ Pesanan Khas", kb([
            [(f"🎬 Video RM {db['extra_prices']['video']:.2f}", "buyextra:video")],
            [(f"📸 Foto RM {db['extra_prices']['photo']:.2f}", "buyextra:photo")],
            [("🏠 Menu Utama", "home")]
        ]))
        return

    if data.startswith("buyextra:"):
        k = data.split(":")[1]
        if k not in ["video", "photo"] or not active(uid):
            return
        if not db["extra_content"][k]:
            await screen(ctx, uid, "Stok belum tersedia.", home_back())
            return
        await payment_screen(ctx, uid, {
            "kind": "extra", "item_type": k, "price": db["extra_prices"][k]
        })
        return

    # ================ ADMIN SAHAJA ================

    if not is_admin(uid):
        return

    if data == "admin":
        await screen(ctx, uid, "⚙ AWEKVIRALBOT · ADMIN STUDIO", admin_kb())
        return

    if data in ["dashboard", "report"]:
        orders = list(db["orders"].values())
        paid = [o for o in orders if o["status"] in ["approved", "completed"]]

        if data == "report":
            today = datetime.now().date()
            paid = [
                o for o in paid
                if o.get("paid_at") and
                datetime.fromtimestamp(o["paid_at"]).date() == today
            ]

        text = (
            f"📊 {'LAPORAN HARIAN' if data == 'report' else 'DASHBOARD'}\n\n"
            f"👥 Pengguna: {len(db['customers'])}\n"
            f"📦 Pesanan: {len(orders)}\n"
            f"⏳ Menunggu: {sum(o['status']=='pending' for o in orders)}\n"
            f"🔄 Diproses: {sum(o['status']=='approved' for o in orders)}\n"
            f"✅ Selesai: {sum(o['status']=='completed' for o in orders)}\n"
            f"💰 Jualan: RM {sum(o['price'] for o in paid):.2f}"
        )
        await screen(ctx, uid, text, back())
        return

    if data == "toggleonline":
        db["admin_online"] = not db["admin_online"]
        save()
        await screen(ctx, uid, "🟢 Online" if db["admin_online"] else "🔴 Offline", admin_kb())
        return

    if data == "maintenance":
        db["maintenance"] = not db["maintenance"]
        save()
        await screen(ctx, uid, f"🛠 Maintenance: {'ON' if db['maintenance'] else 'OFF'}", admin_kb())
        return

    if data == "backup":
        name = os.path.join(BASE, "backup_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
        save()
        shutil.copy2(DB_FILE, name)
        with open(name, "rb") as f:
            await ctx.bot.send_document(ADMIN_ID, f, caption="💾 Backup database AWEKVIRALBOT")
        await screen(ctx, uid, "Backup dihantar ke chat admin.", back())
        return

    if data == "banmenu":
        await screen(ctx, uid, "🚫 Pengurusan pelanggan", kb([
            [("Ban ID", "ban")],
            [("Unban ID", "unban")],
            [("⬅ Admin", "admin")]
        ]))
        return

    if data in ["ban", "unban"]:
        u["mode"] = data
        await screen(ctx, uid, "Hantar ID Telegram pelanggan.", back())
        return

    if data in ["orders", "processed"]:
        await screen(ctx, uid, "📦 Senarai Pesanan",
                     orders_kb("pending" if data == "orders" else "approved"))
        return

    if data.startswith("order:"):
        oid = data.split(":")[1]
        o = db["orders"].get(oid)
        if not o:
            return
        rows = []
        if o["status"] == "pending":
            rows.append([("✅ Luluskan", "approve:" + oid), ("❌ Tolak", "reject:" + oid)])
        if o["status"] == "approved":
            rows.append([("✅ Selesai", "complete:" + oid)])
        rows.append([("⬅ Admin Studio", "admin")])
        await screen(ctx, uid,
                     f"📦 Pesanan #{oid}\nID: {o['uid']}\n"
                     f"Produk: {product_name(o)}\n"
                     f"RM {o['price']:.2f}\nStatus: {o['status']}",
                     kb(rows), o.get("proof"))
        return

    if data.startswith(("approve:", "reject:", "complete:")):
        action, oid = data.split(":")
        o = db["orders"].get(oid)
        if not o:
            return
        buyer = o["uid"]

        if action == "complete" and o["status"] == "approved":
            o["status"] = "completed"
            save()
            await ctx.bot.send_message(buyer, f"✅ Pesanan #{oid} selesai.")
            return

        if o["status"] != "pending":
            await screen(ctx, uid, "Pesanan sudah diproses.", back())
            return

        if action == "reject":
            o["status"] = "rejected"
            save()
            await ctx.bot.send_message(buyer, f"❌ Pembayaran #{oid} ditolak.")
            await screen(ctx, uid, "Pesanan ditolak.", admin_kb())
            return

        if action == "approve":
            if o["kind"] == "package":
                k = o["level"]
                m = db["members"].setdefault(str(buyer), {})
                m[k] = max(time.time(), m.get(k, 0)) + o["days"] * 86400
                cart = db["cart"].get(str(buyer), [])
                if k in cart:
                    cart.remove(k)
                o["status"] = "approved"
                o["paid_at"] = time.time()
                db["points"][str(buyer)] = db["points"].get(str(buyer), 0) + 1
                save()
                await ctx.bot.send_message(buyer, f"🧾 INVOIS #{oid}\nPakej: {pkg_label(k)}\nJumlah: RM {o['price']:.2f}\nStatus: Dibayar\nWaranti: {o.get('warranty_days', 0)} hari\n\n✅ Langganan {k} diaktifkan.\nSila buka Koleksi Saya untuk mengakses kandungan.")
            else:
                k = o["item_type"]
                stock = db["extra_content"][k]
                links = db["bulk_links"][k]
                if not stock and not links and o.get("delivered", 0) < o.get("quantity", 1):
                    await screen(ctx, uid, "Stok kosong.", back())
                    return
                quantity = o.get("quantity", 1) if o["kind"] == "bulk" else 1
                if len(stock) + len(links) < quantity - o.get("delivered", 0):
                    await screen(ctx, uid, "Stok tidak mencukupi untuk pesanan ini.", back())
                    return
                # Rekod setiap penghantaran supaya percubaan semula tidak menghantar dua kali.
                delivered = o.setdefault("delivered", 0)
                for i in range(delivered, quantity):
                    if stock:
                        item = stock[0]
                        if item["type"] == "photo":
                            await ctx.bot.send_photo(buyer, item["file_id"], protect_content=True)
                        else:
                            await ctx.bot.send_video(buyer, item["file_id"], protect_content=True)
                        stock.pop(0)
                    else:
                        await ctx.bot.send_message(buyer, "🔗 Pautan kandungan: " + links[0])
                        links.pop(0)
                    o["delivered"] = i + 1
                    save()
                o["status"] = "approved"
                o["paid_at"] = time.time()
                save()

                if len(stock) <= db["low_stock"]:
                    await notify(ctx, f"⚠ Stok {k} tinggal {len(stock)}.")

            await screen(ctx, uid, "✅ Pesanan diluluskan.", admin_kb())
        return

    if data == "search":
        u["mode"] = "search"
        await screen(ctx, uid, "🔎 Hantar nombor pesanan.", back())
        return

    if data == "members":
        lines = ["👥 Pelanggan Aktif"]
        for ident in db["members"]:
            levels = active(int(ident))
            if levels:
                lines.append(f"{ident}: {', '.join(levels)}")
        await screen(ctx, uid, "\n".join(lines), back())
        return

    if data == "inbox":
        rows = [[(f"💬 {ident}", "reply:" + ident)] for ident in db["chat"]]
        rows.append([("⬅ Admin Studio", "admin")])
        await screen(ctx, uid, "💬 Mesej Pelanggan", kb(rows))
        return

    if data.startswith("reply:"):
        u["mode"] = data
        await screen(ctx, uid, "Hantar jawapan kepada pelanggan.", back())
        return

    if data == "broadcast":
        u["mode"] = "broadcast"
        await screen(ctx, uid, "Hantar teks, foto atau video untuk broadcast.", back())
        return

    if data == "broadcastsend":
        mid = u.pop("draft", None)
        if not mid:
            return
        ok = 0
        for ident in db["customers"]:
            if ident in db["banned"]:
                continue
            try:
                await ctx.bot.copy_message(int(ident), uid, mid)
                ok += 1
            except TelegramError:
                pass
        await delete_msg(ctx.bot, uid, mid)
        await screen(ctx, uid, f"📢 Broadcast selesai: {ok} penerima.", back())
        return

    if data == "bulkadmin":
        await screen(ctx, uid, "📦 URUS BELI PUKAL", kb([
            [("🎬 Video Pukal", "bulkmanage:video")],
            [("📸 Foto Pukal", "bulkmanage:photo")],
            [("⬅ Admin Studio", "admin")]
        ]))
        return

    if data.startswith("bulkmanage:"):
        k = data.split(":")[1]
        if k not in ("video", "photo"):
            return
        count = len(db["extra_content"][k]) + len(db["bulk_links"][k])
        shown = db["bulk_display"].get(k)
        await screen(ctx, uid, f"📦 Pukal {k}\nJumlah katalog: {count if shown is None else shown}\nStok sebenar: {count}\nPautan: {len(db['bulk_links'][k])}", kb([
            [("✏ Edit Jumlah Katalog", "bulkcount:" + k)],
            [("🔗 Tambah Pautan", "bulklinkadd:" + k)],
            [("📋 Senarai Pautan", "bulklinklist:" + k)],
            [("📤 Muat Naik Stok", "exupload:" + k)],
            [("🔄 Jumlah Automatik", "bulkauto:" + k)],
            [("⬅ Kembali", "bulkadmin")]
        ]))
        return

    if data.startswith(("bulkcount:", "bulklinkadd:", "bulkauto:", "bulklinklist:", "bulklinkdel:")):
        parts = data.split(":")
        action, k = parts[:2]
        if k not in ("video", "photo"):
            return
        if action in ("bulkcount", "bulklinkadd"):
            u["mode"] = data
            prompt = "Masukkan jumlah katalog, contoh 100." if action == "bulkcount" else "Hantar satu pautan HTTPS kandungan."
            await screen(ctx, uid, prompt, kb([[("⬅ Kembali", "bulkmanage:" + k)]]))
        elif action == "bulkauto":
            db["bulk_display"][k] = None
            save()
            await screen(ctx, uid, "Jumlah ditetapkan secara automatik.", kb([[("⬅ Kembali", "bulkmanage:" + k)]]))
        elif action == "bulklinklist":
            rows = [[(f"🗑 Padam pautan {i+1}", f"bulklinkdel:{k}:{i}")] for i in range(len(db["bulk_links"][k]))]
            rows.append([("⬅ Kembali", "bulkmanage:" + k)])
            await screen(ctx, uid, "Senarai pautan stok (pilih untuk padam).", kb(rows))
        else:
            i = int(parts[2])
            if 0 <= i < len(db["bulk_links"][k]):
                db["bulk_links"][k].pop(i)
                save()
            await screen(ctx, uid, "Pautan dipadam.", kb([[("⬅ Kembali", "bulklinklist:" + k)]]))
        return

    if data == "links":
        await screen(ctx, uid, "🔗 Kelola Link Video", kb(
            [[(f"{k} · {len(db['video_links'][k])} video", "links:" + k)] for k in LEVELS]
            + [[("⬅ Admin Studio", "admin")]]
        ))
        return

    if data.startswith("links:"):
        k = data.split(":")[1]
        if k not in LEVELS:
            return
        rows = [
            [(f"🎬 Video {i+1}", f"linkitem:{k}:{i}")]
            for i in range(len(db["video_links"][k]))
        ]
        rows += [[("➕ Tambah Link", "linkadd:" + k)], [("⬅ Pilih Pakej", "links")]]
        await screen(ctx, uid, f"🔗 {k} · Senarai Video", kb(rows))
        return

    if data.startswith("linkadd:"):
        u["mode"] = data
        await screen(ctx, uid, "Hantar link post video Telegram.", back())
        return

    if data.startswith("linkitem:"):
        _, k, i = data.split(":")
        if k not in LEVELS:
            return
        await screen(ctx, uid, f"🎬 Video {int(i)+1}", kb([
            [("✏ Ganti Link", f"linkedit:{k}:{i}")],
            [("🗑 Padam Link", f"linkdel:{k}:{i}")],
            [("⬅ Kembali", "links:" + k)]
        ]))
        return

    if data.startswith(("linkedit:", "linkdel:")):
        action, k, i = data.split(":")
        i = int(i)
        if k not in LEVELS or not 0 <= i < len(db["video_links"][k]):
            return
        if action == "linkedit":
            u["mode"] = data
            await screen(ctx, uid, "Hantar link baharu.", back())
        else:
            db["video_links"][k].pop(i)
            save()
            await screen(ctx, uid, "Link dipadam.", kb([[("⬅ Senarai", "links:" + k)]]))
        return

    if data.startswith("manage:"):
        action = data.split(":")[1]
        await screen(ctx, uid, "Pilih pakej:", kb(
            [[(k, f"edit:{action}:{k}")] for k in LEVELS]
            + [[("⬅ Admin Studio", "admin")]]
        ))
        return

    if data.startswith("edit:"):
        _, action, k = data.split(":")
        if k not in LEVELS:
            return
        if action == "delete":
            await screen(ctx, uid, f"Padam kandungan {k}?", kb([
                [("Ya, padam", "delcontent:" + k)],
                [("Batal", "admin")]
            ]))
        elif action == "promo":
            await screen(ctx, uid, f"Promosi {k}", kb([
                [("✏ Teks", "promotext:" + k)],
                [("🖼 Foto", "promophoto:" + k)],
                [("⬅ Admin", "admin")]
            ]))
        else:
            u["mode"] = action + ":" + k
            await screen(ctx, uid, {
                "price": "Hantar harga dalam RM.",
                "days": "Hantar tempoh dalam hari.",
                "upload": "Hantar foto atau video."
            }.get(action, "Hantar input."), back())
        return

    if data.startswith("delcontent:"):
        k = data.split(":")[1]
        if k in LEVELS:
            db["content"][k] = []
            save()
            await screen(ctx, uid, "Kandungan dipadam.", back())
        return

    if data.startswith(("promotext:", "promophoto:", "exupload:")):
        u["mode"] = data
        await screen(ctx, uid, "Sila hantar teks atau media.", back())
        return

    if data == "exprice":
        await screen(ctx, uid, "Harga Pesanan Khas", kb([
            [("Video", "exprice:video")],
            [("Foto", "exprice:photo")],
            [("⬅ Admin", "admin")]
        ]))
        return

    if data.startswith("exprice:"):
        u["mode"] = data
        await screen(ctx, uid, "Hantar harga dalam RM.", back())
        return

    if data == "exdelete":
        await screen(ctx, uid, "Padam semua stok tambahan?", kb([
            [("Padam Video", "exclear:video")],
            [("Padam Foto", "exclear:photo")],
            [("Batal", "admin")]
        ]))
        return

    if data.startswith("exclear:"):
        k = data.split(":")[1]
        if k in ["video", "photo"]:
            db["extra_content"][k] = []
            save()
            await screen(ctx, uid, "Stok dipadam.", back())
        return

    if data == "promoedit":
        await screen(ctx, uid, "🎉 Banner Promosi", kb([
            [("✏ Edit Teks", "bannertext")],
            [("🖼 Edit Foto", "bannerphoto")],
            [("⬅ Admin", "admin")]
        ]))
        return

    if data in [
        "qr", "paytext", "welcomephoto", "welcometext",
        "homephoto", "hometext", "hours", "offline_text",
        "faqedit", "bannertext", "bannerphoto"
    ]:
        u["mode"] = data
        await screen(ctx, uid, "Sila hantar foto atau teks yang diminta.", back())
        return


# ================ TERIMA PESAN ================

async def receive(update, ctx):
    uid = update.effective_user.id
    msg = update.effective_message
    u = ctx.user_data
    mode = u.get("mode", "")

    action = db.get("keyboard_actions", {}).get(str(uid), {}).get(msg.text or "")
    if action is not None:
        await delete_msg(ctx.bot, uid, msg.message_id)
        async def answer():
            pass
        q = SimpleNamespace(from_user=update.effective_user, data=action,
                            message=msg, answer=answer)
        proxy = SimpleNamespace(callback_query=q)
        await button(proxy, ctx)
        return

    if not allowed(uid):
        return

    if db["maintenance"] and not is_admin(uid):
        return

    if str(uid) not in db["customers"]:
        db["customers"][str(uid)] = True
        save()
        await notify(ctx, f"👤 Pelanggan baru: {uid}")

    if await extra_receive(update, ctx, uid, mode):
        return

    if is_admin(uid) and mode == "broadcast":
        u.pop("mode", None)
        u["draft"] = msg.message_id
        await screen(ctx, uid, "📢 Sahkan broadcast?", kb([
            [("✅ Hantar", "broadcastsend")],
            [("Batal", "admin")]
        ]))
        return

    if is_admin(uid) and mode:
        try:
            text = (msg.text or "").strip()

            if mode.startswith(("bulkcount:", "bulklinkadd:")):
                action, k = mode.split(":")
                if k not in ("video", "photo"):
                    raise ValueError()
                if action == "bulkcount":
                    if not text.isdigit() or int(text) > 1000000:
                        raise ValueError()
                    db["bulk_display"][k] = int(text)
                else:
                    p = urlparse(text)
                    if p.scheme != "https" or not p.hostname or len(text) > 2000 or any(c.isspace() for c in text):
                        raise ValueError()
                    if text in db["bulk_links"][k]:
                        raise ValueError()
                    db["bulk_links"][k].append(text)
            elif mode.startswith(("linkadd:", "linkedit:")):
                parts = mode.split(":")
                k = parts[1]
                p = urlparse(text)
                if k not in LEVELS or p.scheme != "https" or p.hostname not in (
                    "t.me", "telegram.me"
                ) or not p.path.strip("/"):
                    raise ValueError()

                links = db["video_links"][k]
                if parts[0] == "linkadd":
                    if text in links:
                        raise ValueError()
                    links.append(text)
                else:
                    links[int(parts[2])] = text

            elif mode in ["qr", "welcomephoto", "homephoto", "bannerphoto"]:
                if not msg.photo:
                    raise ValueError()
                file_id = msg.photo[-1].file_id
                if mode == "qr":
                    db["qr"] = file_id
                elif mode == "welcomephoto":
                    db["welcome"]["photo"] = file_id
                elif mode == "homephoto":
                    db["home_menu"]["photo"] = file_id
                else:
                    db["promo_banner"]["photo"] = file_id

            elif mode in [
                "paytext", "welcometext", "hometext", "offline_text",
                "faqedit", "bannertext"
            ]:
                if not text or len(text) > 700:
                    raise ValueError()
                if mode == "paytext":
                    db["payment_text"] = text
                elif mode == "welcometext":
                    db["welcome"]["text"] = text
                elif mode == "hometext":
                    db["home_menu"]["text"] = text
                elif mode == "offline_text":
                    db["offline_text"] = text
                elif mode == "faqedit":
                    db["faq"] = text
                else:
                    db["promo_banner"]["text"] = text

            elif mode == "hours":
                a, b = text.split("-")
                datetime.strptime(a, "%H:%M")
                datetime.strptime(b, "%H:%M")
                db["hours"] = text

            elif mode in ["ban", "unban"]:
                if not text.isdigit() or is_admin(int(text)):
                    raise ValueError()
                if mode == "ban" and text not in db["banned"]:
                    db["banned"].append(text)
                if mode == "unban" and text in db["banned"]:
                    db["banned"].remove(text)

            elif mode == "search":
                oid = text.lstrip("#")
                if oid not in db["orders"]:
                    raise ValueError()
                u.pop("mode", None)
                await screen(ctx, uid, "Pesanan ditemui.", kb([
                    [("📦 Lihat #" + oid, "order:" + oid)],
                    [("⬅ Admin", "admin")]
                ]))
                return

            elif mode.startswith("reply:"):
                target = int(mode.split(":")[1])
                await ctx.bot.copy_message(target, uid, msg.message_id)
                u.pop("mode", None)
                await screen(ctx, uid, "Jawapan dihantar.", back())
                return

            else:
                action, k = mode.split(":", 1)

                if action in ["price", "days", "exprice"]:
                    val = float(text)
                    if not 0 < val <= 1000000:
                        raise ValueError()
                    if action == "days":
                        if not val.is_integer() or val > 3650:
                            raise ValueError()
                        val = int(val)
                    target = {
                        "price": "prices", "days": "days",
                        "exprice": "extra_prices"
                    }[action]
                    db[target][k] = val

                elif action == "promotext":
                    if not text or len(text) > 700:
                        raise ValueError()
                    db["promo"][k]["text"] = text

                elif action == "promophoto":
                    if not msg.photo:
                        raise ValueError()
                    db["promo"][k]["photo"] = msg.photo[-1].file_id

                elif action in ["upload", "exupload"]:
                    if msg.photo:
                        item = {"type": "photo", "file_id": msg.photo[-1].file_id}
                    elif msg.video:
                        item = {"type": "video", "file_id": msg.video.file_id}
                    else:
                        raise ValueError()

                    if action == "upload":
                        db["content"][k].append(item)
                    else:
                        if item["type"] != k:
                            raise ValueError()
                        db["extra_content"][k].append(item)
                        db["notified_stock"].pop(k, None)
                else:
                    raise ValueError()

            save()
            u.pop("mode", None)
            await delete_msg(ctx.bot, uid, msg.message_id)
            await screen(ctx, uid, "✅ Berjaya disimpan.", admin_kb())

        except (ValueError, TypeError, KeyError, IndexError):
            await screen(ctx, uid, "❌ Input tidak sah. Cuba semula.", back())
        return

    if mode == "chat":
        db["chat"][str(uid)] = {
            "name": update.effective_user.full_name,
            "time": time.time()
        }
        save()

        vip = "♛ VIP PRIORITY\n" if "VIP" in active(uid) else ""

        try:
            await ctx.bot.send_message(
                ADMIN_ID,
                f"{vip}💬 Mesej pelanggan\nID: {uid}\n"
                f"Nama: {update.effective_user.full_name}",
                reply_markup=kb([[("💬 Balas", "reply:" + str(uid))]])
            )
            await ctx.bot.copy_message(ADMIN_ID, uid, msg.message_id)
            await screen(ctx, uid, "✅ Mesej dihantar kepada admin.", home_back())
        except TelegramError as e:
            logging.warning("Chat admin gagal: %s", e)
            await screen(ctx, uid, "Mesej gagal dihantar. Cuba semula.", home_back())

        u.pop("mode", None)
        return

    if mode == "review":
        text = (msg.text or "").strip()
        if not text or len(text) > 500 or text[0] not in "12345":
            await screen(ctx, uid, "Masukkan rating 1–5 dan ulasan.", home_back())
            return
        db["reviews"][str(uid)] = text
        save()
        u.pop("mode", None)
        await screen(ctx, uid, "⭐ Terima kasih atas ulasan anda.", home_back())
        return

    # ================ BUKTI PEMBAYARAN ================

    payment = u.get("payment")
    if not payment:
        saved = db["pending_payments"].get(str(uid))
        if saved:
            payment = saved["payment"]

    if payment and (msg.photo or msg.video or msg.document):
        if payment["kind"] == "extra" and not active(uid):
            u.pop("payment", None)
            db["pending_payments"].pop(str(uid), None)
            save()
            await screen(ctx, uid, "Langganan tidak aktif.", home_back())
            return

        for oid, o in db["orders"].items():
            if (
                o["uid"] == uid
                and o["status"] == "pending"
                and product_name(o) == product_name(payment)
            ):
                await screen(ctx, uid, f"⚠ Pesanan #{oid} masih menunggu.", home_back())
                return

        oid = str(db["next_order"])
        while oid in db["orders"]:
            db["next_order"] += 1
            oid = str(db["next_order"])

        db["next_order"] += 1

        if msg.photo:
            proof_type = "photo"
            proof = msg.photo[-1].file_id
        elif msg.video:
            proof_type = "video"
            proof = msg.video.file_id
        else:
            proof_type = "document"
            proof = msg.document.file_id

        db["orders"][oid] = {
            **payment,
            "cost": db["costs"].get(payment.get("level"), 0),
            "warranty_days": db["warranties"].get(payment.get("level"), 0),
            "uid": uid,
            "status": "pending",
            "proof": proof,
            "proof_type": proof_type,
            "created_at": time.time()
        }

        db["pending_payments"].pop(str(uid), None)
        u.pop("payment", None)
        save()

        # Kirim bukti ke chat pribadi admin terlebih dahulu
        user = update.effective_user
        caption = (
            f"💰 PESANAN BARU #{oid}\n\n"
            f"👤 {user.full_name}\n"
            f"🆔 {uid}\n"
            f"📦 {product_name(payment)}\n"
            f"💵 RM {payment['price']:.2f}\n"
            f"⏳ Menunggu pengesahan"
        )

        markup = kb([
            [("📦 Lihat Pesanan", "order:" + oid)],
            [("Semua Pesanan", "orders")]
        ])

        try:
            if proof_type == "photo":
                await ctx.bot.send_photo(
                    ADMIN_ID, proof, caption=caption, reply_markup=markup
                )
            elif proof_type == "video":
                await ctx.bot.send_video(
                    ADMIN_ID, proof, caption=caption, reply_markup=markup
                )
            else:
                await ctx.bot.send_document(
                    ADMIN_ID, proof, caption=caption, reply_markup=markup
                )
        except TelegramError as e:
            logging.warning("Notifikasi admin gagal: %s", e)

        await delete_msg(ctx.bot, uid, msg.message_id)
        await screen(ctx, uid,
                     f"⏳ Pesanan #{oid} diterima.\nSila tunggu pengesahan admin.",
                     home_back())
        return

    await delete_msg(ctx.bot, uid, msg.message_id)
    await screen(ctx, uid, "Sila pilih menu.", home(uid))


# ================ PENGINGAT OTOMATIS ================

async def background_job(ctx):
    now = time.time()

    # Ingatkan pelanggan selepas 30 minit
    for ident, p in list(db["pending_payments"].items()):
        if ident in db["banned"]:
            continue
        if not p.get("reminded") and now - p["time"] >= 1800:
            try:
                await ctx.bot.send_message(
                    int(ident),
                    "⏰ Peringatan: Sila hantar bukti pembayaran "
                    "jika anda sudah membuat bayaran."
                )
                p["reminded"] = True
            except TelegramError:
                pass

    # Salinan harian tempatan; memerlukan bot berjalan.
    day = datetime.now().strftime("%Y-%m-%d")
    if db.get("backup_day") != day:
        try:
            backup_dir = os.path.join(BASE, "backups")
            os.makedirs(backup_dir, exist_ok=True)
            shutil.copy2(DB_FILE, os.path.join(backup_dir, "database_" + day + ".json"))
            db["backup_day"] = day
            save()
        except OSError as e:
            logging.warning("Backup gagal: %s", e)

    # Laporan harian pada jam 23:00 waktu komputer
    dt = datetime.now()
    today = dt.strftime("%Y-%m-%d")

    if dt.hour == 23 and db["last_report"] != today:
        paid = [
            o for o in db["orders"].values()
            if o["status"] in ["approved", "completed"]
            and o.get("paid_at")
            and datetime.fromtimestamp(o["paid_at"]).date() == dt.date()
        ]
        try:
            await ctx.bot.send_message(
                ADMIN_ID,
                f"📅 LAPORAN HARIAN {today}\n"
                f"📦 Pesanan dibayar: {len(paid)}\n"
                f"💰 Jualan: RM {sum(o['price'] for o in paid):.2f}"
            )
            db["last_report"] = today
        except TelegramError:
            pass

    save()


# ================ JALANKAN BOT ================

async def set_commands(app):
    await app.bot.set_my_commands([BotCommand("start", "Mulakan AWEKVIRALBOT")])
    await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())


def main():
    app = Application.builder().token(TOKEN).post_init(set_commands).build()

    for name, fn in [
        ("start", start),
        ("admin", admin),
        ("cancel", cancel),
        ("getid", getid)
    ]:
        app.add_handler(CommandHandler(name, fn))

    app.add_handler(CallbackQueryHandler(button))

    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE
        & (filters.TEXT | filters.PHOTO | filters.VIDEO | filters.Document.ALL)
        & ~filters.COMMAND,
        receive
    ))

    if app.job_queue is None:
        raise RuntimeError('Pasang: python -m pip install "python-telegram-bot[job-queue]"')
    app.job_queue.run_repeating(background_job, interval=60, first=10)

    print("AWEKVIRALBOT berjalan...")
    app.run_polling()


# ================ PENGURUSAN TAMBAHAN ================
def is_admin(uid):
    return uid == ADMIN_ID or str(uid) in db.get('staff', [])

def pkg_label(k):
    return db.get('package_names', {}).get(k, LABEL[k])

def sale_price(k):
    sale = db.get('sales', {}).get(k)
    if sale and sale['until'] > time.time():
        return sale['price']
    return db['prices'][k]

def extra_init():
    for k, v in {'staff': [], 'package_names': {}, 'catalog_counts': {},
                 'sales': {}, 'costs': {}, 'tickets': {}, 'warranties': {},
                 'audit': [], 'next_ticket': 1, 'backup_day': ''}.items():
        db.setdefault(k, v)

def audit(uid, action):
    db['audit'].append({'uid': uid, 'action': action, 'time': time.time()})
    db['audit'] = db['audit'][-500:]

def extra_menu():
    return kb([[('✏ Nama pakej', 'x:name')], [('🎬 Jumlah video', 'x:count')],
               [('🖼 Foto pakej', 'x:photo')], [('💸 Kos pakej', 'x:cost')],
               [('⚡ Flash sale', 'x:sale')], [('🛡 Waranti', 'x:warranty')],
               [('📈 Laporan keuntungan', 'x:profit')], [('📜 Aktiviti admin', 'x:audit')],
               [('👥 Senarai pengguna', 'x:users')], [('👤 Urus admin', 'x:staff')],
               [('🎫 Tiket bantuan', 'x:tickets')], [('⬅ Admin Studio', 'admin')]])

async def extra_button(update, ctx, data, uid):
    u = ctx.user_data
    if data in ('helpdesk', 'warrantyhelp'):
        u['mode'] = 'x:ticketnew' if data == 'helpdesk' else 'x:claim'
        await screen(ctx, uid, '🎫 Hantar mesej bantuan.' if data == 'helpdesk' else '🛡 Hantar nombor pesanan dan masalah waranti.', home_back())
        return True
    if not data.startswith('x:'):
        return False
    parts = data.split(':')
    a = parts[1]
    if a == 'ticketreply' and len(parts) == 3:
        if not is_admin(uid): return True
        u['mode'] = data
        await screen(ctx, uid, 'Sila taip jawapan kepada pelanggan.', back())
        return True
    if not is_admin(uid): return True
    if a == 'menu':
        await screen(ctx, uid, '🛠 Pengurusan Tambahan', extra_menu())
    elif a == 'tickets':
        rows = [[(f"🎫 #{i} · {t['status']}", 'x:ticketreply:'+i)] for i,t in list(db['tickets'].items())[-60:]]
        await screen(ctx, uid, '🎫 Tiket bantuan — pilih untuk membalas.', kb(rows + [[('⬅ Kembali','x:menu')]]))
    elif a == 'staff':
        if uid != ADMIN_ID: return True
        await screen(ctx, uid, 'Admin tambahan: '+(', '.join(db['staff']) or 'Tiada'), kb([[('➕ Tambah','x:staffadd')],[('➖ Buang','x:staffdel')],[('⬅ Kembali','x:menu')]]))
    elif a in ('staffadd','staffdel'):
        if uid != ADMIN_ID: return True
        u['mode'] = data
        await screen(ctx, uid, 'Hantar ID Telegram admin.', back())
    elif a == 'users':
        lines = ['👥 Pengguna berdaftar']
        for ident in db['customers']:
            lines.append(f"{ident} @{db.get('usernames',{}).get(ident,'tiada')}")
        await screen(ctx, uid, '\n'.join(lines)[:3900], extra_menu())
    elif a == 'audit':
        lines = [f"{datetime.fromtimestamp(e['time']):%d/%m %H:%M} · {e['uid']} · {e['action']}" for e in db['audit'][-30:]]
        await screen(ctx, uid, '📜 Aktiviti admin\n'+('\n'.join(lines) or 'Tiada rekod.'), extra_menu())
    elif a == 'profit':
        paid = [o for o in db['orders'].values() if o['status'] in ('approved','completed')]
        revenue = sum(o['price'] for o in paid)
        cost = sum(o.get('cost',0) for o in paid)
        await screen(ctx, uid, f'📈 Jualan RM {revenue:.2f}\nKos direkod RM {cost:.2f}\nUntung kasar RM {revenue-cost:.2f}\nKos lama yang tiada rekod dikira RM 0.', extra_menu())
    elif a in ('name','count','photo','cost','sale','warranty') and len(parts)==2:
        await screen(ctx, uid, 'Pilih pakej:', kb([[(pkg_label(k),f'x:{a}:{k}')] for k in reversed(LEVELS)] + [[('⬅ Kembali','x:menu')]]))
    elif len(parts)==3 and a in ('name','count','photo','cost','sale','warranty') and parts[2] in LEVELS:
        u['mode'] = data
        prompts = {'name':'Hantar nama pakej baharu.', 'count':'Hantar jumlah video yang dipaparkan (0–1000000).', 'photo':'Hantar foto pakej.', 'cost':'Hantar kos seunit dalam RM.', 'sale':'Hantar harga dan tempoh jam, contoh: 9.90 24. Hantar 0 untuk tamatkan.', 'warranty':'Hantar tempoh waranti dalam hari (0 untuk tiada).'}
        await screen(ctx, uid, prompts[a], back())
    return True

async def extra_receive(update, ctx, uid, mode):
    if not mode.startswith('x:'): return False
    msg = update.effective_message
    u = ctx.user_data
    parts = mode.split(':')
    a = parts[1]
    text = (msg.text or '').strip()
    try:
        if a in ('ticketnew','claim'):
            if not text or len(text)>1500: raise ValueError()
            if a == 'claim':
                oid = text.split()[0].lstrip('#')
                o = db['orders'].get(oid)
                if not o or o['uid'] != uid or o['status'] not in ('approved','completed') or time.time() > o.get('paid_at',0)+o.get('warranty_days',0)*86400: raise ValueError()
            i = str(db['next_ticket']); db['next_ticket'] += 1
            db['tickets'][i] = {'uid':uid,'text':text,'status':'Terbuka','time':time.time(),'kind':a}
            save(); u.pop('mode',None)
            await notify(ctx, f'🎫 Tiket #{i} daripada {uid}\n{text}', kb([[('💬 Balas','x:ticketreply:'+i)]]))
            await screen(ctx, uid, f'✅ Tiket #{i} diterima.', home_back())
            return True
        if not is_admin(uid): return True
        if a == 'ticketreply':
            t = db['tickets'][parts[2]]
            if not text or len(text)>2000: raise ValueError()
            await ctx.bot.send_message(t['uid'], '💬 Jawapan admin untuk tiket #'+parts[2]+'\n'+text)
            t['status']='Dijawab'
        elif a in ('staffadd','staffdel'):
            if uid != ADMIN_ID or not text.isdigit() or int(text)==ADMIN_ID: raise ValueError()
            if a=='staffadd' and text not in db['staff']: db['staff'].append(text)
            if a=='staffdel' and text in db['staff']: db['staff'].remove(text)
        else:
            k = parts[2]
            if k not in LEVELS: raise ValueError()
            if a == 'name':
                if not text or len(text)>45: raise ValueError()
                db['package_names'][k]=text
            elif a == 'count':
                if not text.isdigit() or int(text)>1000000: raise ValueError()
                db['catalog_counts'][k]=int(text)
            elif a == 'photo':
                if not msg.photo: raise ValueError()
                db['promo'][k]['photo']=msg.photo[-1].file_id
            elif a == 'cost':
                v=float(text)
                if not 0<=v<=1000000: raise ValueError()
                db['costs'][k]=v
            elif a == 'warranty':
                if not text.isdigit() or int(text)>3650: raise ValueError()
                db['warranties'][k]=int(text)
            elif a == 'sale':
                if text=='0': db['sales'].pop(k,None)
                else:
                    price,hours=map(float,text.split())
                    if not 0<price<=db['prices'][k] or not 0<hours<=720: raise ValueError()
                    db['sales'][k]={'price':price,'until':time.time()+hours*3600}
            else: raise ValueError()
        audit(uid, mode); save(); u.pop('mode',None)
        await delete_msg(ctx.bot, uid, msg.message_id)
        await screen(ctx, uid, '✅ Berjaya disimpan.', extra_menu())
    except (ValueError, KeyError, IndexError, TypeError, OverflowError, TelegramError):
        await screen(ctx, uid, '❌ Input tidak sah atau tindakan gagal. Cuba semula.', back())
    return True

extra_init()


if __name__ == "__main__":
    main()