"""Inline-button callbacks: pause/resume/delete/block toasts + menu/help/filter."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


# Telegram callback toasts cap at 200 chars; keep answers well below.
TOAST_MAX = 150

# SQLite INTEGER range: larger rule IDs can never exist, so treat them as
# invalid input instead of letting the overflow reach the DB (TESTER-05 F-02).
_INT64_MAX = 2**63 - 1


def _chat_id(update: Update) -> int | None:
    chat = getattr(update, "effective_chat", None)
    return int(chat.id) if chat is not None else None


async def _edit_menu(query, db, context: ContextTypes.DEFAULT_TYPE | None = None, chat_id: int | None = None) -> None:
    """Edit the message behind a menu:* tap to that section (HTML)."""
    from bot.c2_handlers import (
        HELP_TEXT,
        _filter_is_active,
        _filter_recent,
        _filter_state,
        build_filter_keyboard,
        build_help_keyboard,
        build_main_menu_keyboard,
        render_filter_page,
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
        rows = await db.get_recent_listings(limit=15, platform=None)
        if context is not None:
            state = _filter_state(context, chat_id)
            if _filter_is_active(state):
                rows = _filter_recent(rows, state)
        text = render_log(rows, None)
        markup = None
    elif section == "filter":
        if context is not None:
            state = _filter_state(context, chat_id)
            text = render_filter_page(state)
            markup = build_filter_keyboard(state)
        else:
            text = HELP_TEXT
            markup = build_help_keyboard()
    elif section == "help":
        text = HELP_TEXT
        markup = build_help_keyboard()
    else:  # menu:home and unknown fall back to the main menu
        text = HELP_TEXT
        markup = build_main_menu_keyboard()
    try:
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=markup)
    except Exception:  # noqa: BLE001 - message may be identical / too old
        logger.debug("menu edit skipped for %s", query.data, exc_info=True)


async def _edit_help_page(query, page: str) -> None:
    from bot.c2_handlers import HELP_PAGES, build_help_keyboard

    text = HELP_PAGES.get(page) or HELP_PAGES["start"]
    try:
        await query.edit_message_text(
            text=text, parse_mode="HTML", reply_markup=build_help_keyboard()
        )
    except Exception:  # noqa: BLE001 - message may be identical / too old
        logger.debug("help edit skipped for %s", query.data, exc_info=True)


async def _edit_filter_page(query, context: ContextTypes.DEFAULT_TYPE, chat_id: int | None) -> None:
    from bot.c2_handlers import _filter_state, build_filter_keyboard, render_filter_page

    state = _filter_state(context, chat_id)
    try:
        await query.edit_message_text(
            text=render_filter_page(state),
            parse_mode="HTML",
            reply_markup=build_filter_keyboard(state),
        )
    except Exception:  # noqa: BLE001 - message may be identical / too old
        logger.debug("filter edit skipped for %s", query.data, exc_info=True)


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None:
        return
    try:
        await _handle_callback_inner(query, update, context)
    except Exception:  # noqa: BLE001 - never let a callback kill the poller
        logger.exception("callback handler failed for %r", query.data)
        try:
            await query.answer("❌ Terjadi kesalahan. Coba lagi.")
        except Exception:  # noqa: BLE001 - already answered / stale query
            pass


async def _handle_callback_inner(query, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    chat_id = _chat_id(update)

    parts = query.data.split(":")
    action = parts[0] if parts else ""

    if action == "menu":
        await query.answer()
        await _edit_menu(query, db, context, chat_id)
        return

    if action == "help":
        await query.answer()
        page = parts[1] if len(parts) > 1 else "start"
        await _edit_help_page(query, page)
        return

    if action == "filter":
        # format: filter:{field}:{value}  (display-only session filter)
        from bot.c2_handlers import _apply_filter_action, _filter_state

        await query.answer()
        if len(parts) >= 3:
            state = _filter_state(context, chat_id)
            _apply_filter_action(state, parts[1], parts[2])
        await _edit_filter_page(query, context, chat_id)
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
        if rule_id < 1 or rule_id > _INT64_MAX:
            await query.answer("❌ ID rule tidak valid.")
            return

        if action == "pause":
            await db.set_rule_active(rule_id, False)
            await query.answer(f"⏸️ Rule #{rule_id} dijeda."[:TOAST_MAX])
        elif action == "resume":
            await db.set_rule_active(rule_id, True)
            await query.answer(f"▶️ Rule #{rule_id} dilanjutkan."[:TOAST_MAX])
        else:
            await db.delete_rule(rule_id)
            await query.answer(f"🗑️ Rule #{rule_id} dihapus."[:TOAST_MAX])
        return

    if action == "block":
        # format: block:{platform}:{seller_name} (seller may contain ':')
        if len(parts) < 3:
            await query.answer("❌ Data penjual tidak valid.")
            return
        platform = parts[1].strip().lower()
        seller_name = ":".join(parts[2:]).strip()
        if platform not in ("olx", "tokopedia", "facebook", "threads", "shopee"):
            await query.answer("❌ Data penjual tidak valid.")
            return
        if not seller_name:
            await query.answer("❌ Nama penjual kosong.")
            return
        key = await db.block_seller(platform, seller_name, reason="blocked via Telegram C2")
        await query.answer(f"🚫 Penjual diblokir: {key}"[:TOAST_MAX])
        logger.info("Seller blocked via C2: %s", key)
        return

    await query.answer("❓ Aksi tidak dikenal.")
