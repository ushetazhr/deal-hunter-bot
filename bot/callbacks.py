"""Inline-button callbacks: pause/resume/delete/block toasts + main-menu edits."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


async def _edit_menu(query, db) -> None:
    """Edit the message behind a menu:* tap to that section (HTML)."""
    from bot.c2_handlers import (
        HELP_TEXT,
        build_main_menu_keyboard,
        render_list,
        render_log,
        render_status,
    )

    section = (query.data or "").split(":", 1)[1] if ":" in (query.data or "") else ""
    if section == "list":
        text = render_list(await db.list_rules(active_only=False))
        markup = None
    elif section == "status":
        text = render_status(await db.get_worker_health(), await db.get_stats())
        markup = None
    elif section == "log":
        text = render_log(await db.get_recent_listings(limit=15, platform=None), None)
        markup = None
    else:  # menu:help and menu:home fall back to the main menu
        text = HELP_TEXT
        markup = build_main_menu_keyboard()
    try:
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=markup)
    except Exception:  # noqa: BLE001 - message may be identical / too old
        logger.debug("menu edit skipped for %s", query.data, exc_info=True)


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None:
        return
    db = context.application.bot_data["db"]

    parts = query.data.split(":")
    action = parts[0] if parts else ""

    if action == "menu":
        await query.answer()
        await _edit_menu(query, db)
        return

    if action in ("pause", "resume", "delete"):
        if len(parts) < 2:
            await query.answer("❌ Data tidak valid.")
            return
        try:
            rule_id = int(parts[1])
        except ValueError:
            await query.answer("❌ ID rule tidak valid.")
            return

        if action == "pause":
            await db.set_rule_active(rule_id, False)
            await query.answer(f"⏸️ Rule #{rule_id} dijeda.")
        elif action == "resume":
            await db.set_rule_active(rule_id, True)
            await query.answer(f"▶️ Rule #{rule_id} dilanjutkan.")
        else:
            await db.delete_rule(rule_id)
            await query.answer(f"🗑️ Rule #{rule_id} dihapus.")
        return

    if action == "block":
        # format: block:{platform}:{seller_name} (seller may contain ':')
        if len(parts) < 3:
            await query.answer("❌ Data penjual tidak valid.")
            return
        platform = parts[1]
        seller_name = ":".join(parts[2:]).strip()
        if not seller_name:
            await query.answer("❌ Nama penjual kosong.")
            return
        key = await db.block_seller(platform, seller_name, reason="blocked via Telegram C2")
        await query.answer(f"🚫 Penjual diblokir: {key}")
        logger.info("Seller blocked via C2: %s", key)
        return

    await query.answer("❓ Aksi tidak dikenal.")
