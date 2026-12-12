"""Telegram C2 handlers, guarded by a chat-id allowlist decorator."""

from __future__ import annotations

import html
import logging
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

from core.database import Database
from core.logger import format_rupiah

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "<b>DEAL HUNTER BOT — C2</b>\n"
    "\n"
    "Perintah yang tersedia:\n"
    "<code>/start</code> — tampilkan bantuan ini\n"
    "<code>/help</code> — tampilkan bantuan ini\n"
    "<code>/watch &lt;Nama&gt; | &lt;kw1, kw2&gt; | &lt;min&gt;-&lt;max&gt;</code>\n"
    "Contoh: <code>/watch Samsung S22 | samsung s22+, s22 plus | 800000-2000000</code>\n"
    "<code>/list</code> — daftar semua rule (dengan tombol jeda/lanjut/hapus)\n"
    "<code>/log [platform]</code> — 15 listing terbaru (opsional filter platform)\n"
    "<code>/export</code> — kirim CSV + log harian sebagai dokumen\n"
    "<code>/blacklist &lt;word1, word2&gt;</code> — tambah kata ke blacklist semua rule aktif\n"
    "<code>/status</code> — kesehatan worker + statistik"
)


def authorized_only(authorized_chat_id: int) -> Callable:
    """Decorator: silently ignore every chat except the configured owner."""

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
            chat = update.effective_chat
            if chat is None or chat.id != authorized_chat_id:
                return None  # Silent: no reply, no log noise for strangers.
            return await func(update, context, *args, **kwargs)

        return wrapper

    return decorator


def _rule_keyboard(rule: dict[str, Any]) -> InlineKeyboardMarkup:
    rule_id = int(rule["id"])
    is_active = int(rule.get("is_active", 1)) == 1
    toggle = (
        InlineKeyboardButton("⏸️ Jeda", callback_data=f"pause:{rule_id}")
        if is_active
        else InlineKeyboardButton("▶️ Lanjut", callback_data=f"resume:{rule_id}")
    )
    return InlineKeyboardMarkup(
        [
            [
                toggle,
                InlineKeyboardButton(
                    "🗑️ Hapus", callback_data=f"delete:{rule_id}"
                ),
            ]
        ]
    )


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode="HTML")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode="HTML")


async def watch_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.application.bot_data["db"]
    raw = (update.effective_message.text or "").split(maxsplit=1)
    payload = raw[1] if len(raw) > 1 else ""
    parts = [p.strip() for p in payload.split("|")]

    if len(parts) != 3 or not parts[0] or not parts[1]:
        await update.message.reply_text(
            "Format salah. Contoh:\n"
            "<code>/watch Samsung S22 | samsung s22+, s22 plus | 800000-2000000</code>",
            parse_mode="HTML",
        )
        return

    name = parts[0]
    keywords = [k.strip() for k in parts[1].split(",") if k.strip()]
    minmax = parts[2].replace(" ", "")
    try:
        min_str, max_str = minmax.split("-", 1)
        min_price = int(min_str)
        max_price = int(max_str)
    except (ValueError, TypeError):
        await update.message.reply_text(
            "Range harga harus format <code>min-max</code>, contoh: "
            "<code>800000-2000000</code>",
            parse_mode="HTML",
        )
        return

    if max_price < min_price:
        await update.message.reply_text("Harga maks tidak boleh lebih kecil dari harga min.")
        return

    rule_id = await db.add_rule(
        name=name,
        keywords=keywords,
        min_price=min_price,
        max_price=max_price,
        blacklist=[],
        platforms=["olx", "tokopedia", "facebook", "threads", "shopee"],
    )
    await update.message.reply_text(
        f"✅ Rule <b>{html.escape(name)}</b> dibuat (ID {rule_id}).",
        parse_mode="HTML",
    )


async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.application.bot_data["db"]
    rules = await db.list_rules()
    if not rules:
        await update.message.reply_text("Belum ada rule. Gunakan /watch untuk membuat.")
        return

    for rule in rules:
        status = "🟢 Aktif" if int(rule.get("is_active", 1)) == 1 else "⏸️ Jeda"
        lines = [
            f"<b>#{rule['id']} {html.escape(str(rule['name']))}</b> — {status}",
            f"KW: {html.escape(', '.join(rule.get('keywords') or []))}",
            f"Harga: {format_rupiah(int(rule.get('min_price', 0)))} - "
            f"{format_rupiah(int(rule.get('max_price', 0)))}",
            f"Platform: {html.escape(', '.join(rule.get('platforms') or []))}",
            f"Blacklist: {html.escape(', '.join(rule.get('blacklist') or []))}",
        ]
        await update.message.reply_text(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=_rule_keyboard(rule),
        )


async def log_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.application.bot_data["db"]
    args = context.args or []
    platform = args[0].strip().lower() if args else None
    entries = await db.get_recent_listings(limit=15, platform=platform)
    if not entries:
        suffix = f" untuk platform {platform}" if platform else ""
        await update.message.reply_text(f"Belum ada listing tercatat{suffix}.")
        return

    lines = [f"<b>15 listing terbaru</b>{' — ' + html.escape(platform) if platform else ''}:"]
    for entry in entries:
        lines.append(
            f"• [{html.escape(str(entry.get('platform') or '-'))}] "
            f"{html.escape(str(entry.get('title') or '-'))} — "
            f"{format_rupiah(int(entry.get('price') or 0))} "
            f"({html.escape(str(entry.get('discovered_at') or '')[:16])})"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_dir = Path(context.application.bot_data.get("log_dir", "logs"))
    csv_path = log_dir / "all_discoveries.csv"
    today_path = log_dir / f"new_listings_{datetime.now().strftime('%Y-%m-%d')}.log"

    sent = False
    for path in (csv_path, today_path):
        if not path.exists():
            continue
        with path.open("rb") as handle:
            await update.message.reply_document(
                document=handle, filename=path.name
            )
        sent = True

    if not sent:
        await update.message.reply_text("File log belum tersedia.")


async def blacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.application.bot_data["db"]
    args = context.args or []
    if not args:
        await update.message.reply_text(
            "Format: <code>/blacklist word1, word2</code>", parse_mode="HTML"
        )
        return
    text = " ".join(args)
    words = [w.strip() for w in text.split(",") if w.strip()]
    if not words:
        await update.message.reply_text("Tidak ada kata yang ditambahkan.")
        return
    updated = await db.append_blacklist_to_active_rules(words)
    await update.message.reply_text(
        f"✅ Kata {html.escape(', '.join(words))} ditambahkan ke blacklist "
        f"{updated} rule aktif."
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.application.bot_data["db"]
    health = await db.get_worker_health()
    stats = await db.get_stats()

    lines = ["<b>Status Worker</b>"]
    if health:
        for row in health:
            lines.append(
                f"• <b>{html.escape(str(row['platform']))}</b>: "
                f"{html.escape(str(row['status'] or '-'))} | "
                f"terakhir: {html.escape(str(row['last_run_at'] or '-')[:16])} | "
                f"total: {row['items_found_total']}"
            )
            if row.get("last_error"):
                lines.append(f"  error: {html.escape(str(row['last_error'])[:160])}")
    else:
        lines.append("• Belum ada data worker.")

    lines.append("")
    lines.append(f"Total listing ditemukan: <b>{stats['total_listings']}</b>")
    lines.append(f"Rule aktif: <b>{stats['active_rules']}</b>")
    lines.append(f"Penjual diblokir: <b>{stats['blocked_sellers']}</b>")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


def build_application(
    token: str,
    authorized_chat_id: int,
    db: Database,
    log_dir: str | Path = "logs",
) -> Application:
    """Build the Telegram Application with every C2 handler registered."""
    app = Application.builder().token(token).build()
    app.bot_data["db"] = db
    app.bot_data["log_dir"] = Path(log_dir)
    app.bot_data["authorized_chat_id"] = authorized_chat_id

    guard = authorized_only(authorized_chat_id)

    app.add_handler(CommandHandler("start", guard(start_command)))
    app.add_handler(CommandHandler("help", guard(help_command)))
    app.add_handler(CommandHandler("watch", guard(watch_command)))
    app.add_handler(CommandHandler("list", guard(list_command)))
    app.add_handler(CommandHandler("log", guard(log_command)))
    app.add_handler(CommandHandler("export", guard(export_command)))
    app.add_handler(CommandHandler("blacklist", guard(blacklist_command)))
    app.add_handler(CommandHandler("status", guard(status_command)))

    from bot.callbacks import handle_callback_query

    app.add_handler(
        CallbackQueryHandler(guard(handle_callback_query), pattern=r"^(pause|resume|delete|block):")
    )
    return app


__all__ = [
    "HELP_TEXT",
    "authorized_only",
    "blacklist_command",
    "build_application",
    "export_command",
    "help_command",
    "list_command",
    "log_command",
    "start_command",
    "status_command",
    "watch_command",
]
