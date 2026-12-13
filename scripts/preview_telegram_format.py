"""One-off preview sender for the new Telegram format (no polling, no DB writes).

Reads TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID from the project .env, registers
the BotFather command menu, then sends:
  1. the /start menu (HELP_TEXT + inline main-menu keyboard)
  2. a sample deal card with photo (clearly marked as preview data)
  3. a sample deal card without photo (text only)

Uses Bot.send_* directly so the running bot's polling is untouched.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from dotenv import load_dotenv  # noqa: E402
from telegram import Bot  # noqa: E402

from bot.c2_handlers import BOT_COMMANDS, HELP_TEXT, build_main_menu_keyboard  # noqa: E402
from bot.alerts import send_deal_alert  # noqa: E402
from scrapers.base import UnifiedListing  # noqa: E402

load_dotenv(BASE_DIR / ".env")


async def main() -> None:
    import os

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id_raw = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id_raw.isdigit():
        raise SystemExit("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID tidak valid di .env")
    chat_id = int(chat_id_raw)

    bot = Bot(token=token)

    # 1) Register the "/" command menu (visible in the Telegram UI).
    await bot.set_my_commands(BOT_COMMANDS)
    print("set_my_commands OK:", [c.command for c in BOT_COMMANDS])

    # 2) /start menu preview.
    await bot.send_message(
        chat_id=chat_id,
        text=HELP_TEXT,
        parse_mode="HTML",
        reply_markup=build_main_menu_keyboard(),
    )
    print("menu /start terkirim")

    # 3) Sample deal card WITH photo (picsum placeholder, marked preview).
    photo_listing = UnifiedListing(
        item_id="preview-photo",
        platform="olx",
        title="(PREVIEW) Samsung Galaxy S22+ 256GB mulus — contoh format baru",
        price=1850000,
        url="https://example.com/deal-hunter/preview",
        seller_name="TokoPreview",
        location="Purwokerto",
        raw_description="Contoh kartu deal dengan foto",
        image_url="https://picsum.photos/640/420",
    )
    await send_deal_alert(
        bot,
        chat_id,
        photo_listing,
        "samsung s22+",
        rule_name="Samsung S22+ Under 2Jt (preview)",
        rule_id=1,
    )
    print("kartu deal foto terkirim")

    # 4) Sample deal card WITHOUT photo (text only).
    text_listing = UnifiedListing(
        item_id="preview-text",
        platform="tokopedia",
        title="(PREVIEW) Samsung Galaxy S22+ 128GB — contoh tanpa foto",
        price=1700000,
        url="https://example.com/deal-hunter/preview-text",
        seller_name="TokoPreview",
        location="Jakarta",
        raw_description="Contoh kartu deal tanpa foto",
        image_url="",
    )
    await send_deal_alert(
        bot,
        chat_id,
        text_listing,
        "samsung s22+",
        rule_name="Samsung S22+ Under 2Jt (preview)",
        rule_id=1,
    )
    print("kartu deal teks terkirim")
    print("PREVIEW_DONE")


if __name__ == "__main__":
    asyncio.run(main())
