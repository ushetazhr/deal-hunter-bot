"""Entrypoint: async scanner loop + Telegram C2 polling, concurrently.

Run ``login_setup.py`` once first so browser scrapers inherit real cookies,
then start this module with a populated ``.env``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from bot.alerts import send_deal_alert
from bot.c2_handlers import build_application
from core.database import Database
from core.filters import evaluate_listing
from core.logger import DealLogger, get_logger
from scrapers.base import AuthExpiredError, BaseScraper
from scrapers.browser_manager import BrowserManager
from scrapers.facebook import FacebookScraper
from scrapers.olx import OlxScraper
from scrapers.shopee import ShopeeScraper
from scrapers.threads import ThreadsScraper
from scrapers.tokopedia import TokopediaScraper

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "deal_hunter.db"
LOG_DIR = BASE_DIR / "logs"
PROFILE_DIR = BASE_DIR / "browser_profiles" / "meta_session"
SCAN_INTERVAL_SECONDS = 90

logger = get_logger("deal_hunter.main")


class DealHunterApp:
    """Owns the database, scrapers, logger, and the Telegram application."""

    def __init__(self) -> None:
        load_dotenv(BASE_DIR / ".env")
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id_raw = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id_raw:
            raise RuntimeError(
                "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set in .env"
            )
        self.token = token
        self.chat_id = int(chat_id_raw)

        self.db = Database(DB_PATH)
        self.deal_logger = DealLogger(LOG_DIR)
        self.browser_manager = BrowserManager(PROFILE_DIR)
        self.scrapers: dict[str, BaseScraper] = {
            "olx": OlxScraper(self.db, self.browser_manager),
            "tokopedia": TokopediaScraper(self.db, self.browser_manager),
            "facebook": FacebookScraper(self.db, self.browser_manager),
            "threads": ThreadsScraper(self.db, self.browser_manager),
            "shopee": ShopeeScraper(self.db, self.browser_manager),
        }
        self.telegram_app = build_application(
            token=self.token,
            authorized_chat_id=self.chat_id,
            db=self.db,
            log_dir=LOG_DIR,
        )
        self._auth_notified_at: dict[str, float] = {}

    async def _notify_auth_expired(self, bot, platform: str, error: str) -> None:
        """Silent Telegram alert, at most once per hour per platform."""
        import html as _html
        import time

        now = time.monotonic()
        last = self._auth_notified_at.get(platform, 0.0)
        if now - last < 3600:
            return
        self._auth_notified_at[platform] = now
        label = _html.escape(str(platform).title())
        detail = _html.escape((error or "")[:200])
        try:
            await bot.send_message(
                chat_id=self.chat_id,
                text=(
                    f"🔐 <b>Sesi {label} kedaluwarsa</b>\n"
                    "<blockquote>Jalankan <code>login_setup.py</code> lalu restart bot.</blockquote>\n"
                    f"<i>{detail}</i>"
                ),
                parse_mode="HTML",
                disable_notification=True,
            )
        except Exception as exc:
            logger.warning("Failed to send AUTH_EXPIRED alert: %s", exc)

    async def scan_once(self) -> None:
        """Run one full sweep across every active rule and platform."""
        cycle_started = time.monotonic()
        blocked = await self.db.get_blocked_seller_keys()
        rules = await self.db.list_rules(active_only=True)
        bot = self.telegram_app.bot
        logger.info("Scan cycle started (%d active rule(s))", len(rules))
        found_total = 0
        new_total = 0

        for rule in rules:
            rule_id = int(rule["id"])
            rule_name = str(rule["name"])
            keywords: list[str] = rule.get("keywords") or []
            platforms: list[str] = rule.get("platforms") or []

            for platform_name in platforms:
                scraper = self.scrapers.get(platform_name)
                if scraper is None:
                    continue

                for keyword in keywords:
                    logger.info("Scanning %s for %r", platform_name, keyword)
                    search_started = time.monotonic()
                    try:
                        listings = await scraper.search(keyword, rule)
                    except AuthExpiredError as exc:
                        await scraper.record_health("AUTH_EXPIRED", str(exc))
                        await self._notify_auth_expired(bot, platform_name, str(exc))
                        continue
                    except Exception as exc:
                        logger.exception(
                            "Scraper %s failed for keyword %r", platform_name, keyword
                        )
                        await scraper.record_health("ERROR", str(exc))
                        continue

                    found_total += len(listings)
                    logger.info(
                        "%s %r: %d listing(s) in %.1fs",
                        platform_name,
                        keyword,
                        len(listings),
                        time.monotonic() - search_started,
                    )
                    for listing in listings:
                        if not evaluate_listing(listing, rule, blocked):
                            continue
                        if await self.db.add_listing(listing, rule):
                            new_total += 1
                            self.deal_logger.log_discovery(listing, rule_name)
                            await send_deal_alert(
                                bot=self.telegram_app.bot,
                                chat_id=self.chat_id,
                                listing=listing,
                                rule_name=rule_name,
                                rule_id=rule_id,
                            )

        logger.info(
            "Scan cycle finished: %d found, %d new in %.1fs",
            found_total,
            new_total,
            time.monotonic() - cycle_started,
        )

    async def run(self) -> None:
        await self.db.init()
        logger.info("Database initialised at %s", DB_PATH)

        await self.telegram_app.initialize()
        await self.telegram_app.start()
        await self.telegram_app.updater.start_polling(drop_pending_updates=True)
        logger.info("Telegram C2 polling started")

        stop_event = asyncio.Event()

        def _request_stop() -> None:
            stop_event.set()

        loop = asyncio.get_running_loop()
        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    loop.add_signal_handler(sig, _request_stop)
                except (NotImplementedError, ValueError, RuntimeError):
                    pass  # Windows signal handlers are limited; Ctrl+C still works.

        try:
            while not stop_event.is_set():
                try:
                    await self.scan_once()
                except Exception:
                    logger.exception("Scan cycle failed; continuing")
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=SCAN_INTERVAL_SECONDS
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.info("Shutting down...")
            try:
                await self.telegram_app.updater.stop()
            except Exception:
                pass
            try:
                await self.telegram_app.stop()
            except Exception:
                pass
            try:
                await self.telegram_app.shutdown()
            except Exception:
                pass
            await self.browser_manager.close()
            await self.db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    app = DealHunterApp()
    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)


if __name__ == "__main__":
    main()
