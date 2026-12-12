"""One-time headed browser login for Facebook, Threads, and Shopee.

Usage:
    python login_setup.py

Opens Chromium (headless=False) on the persistent profile
``./browser_profiles/meta_session`` with one tab per platform. Log in
manually in each tab, then close the browser window; cookies persist for
the headless browser scrapers in main.py.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

PROFILE_DIR = Path(__file__).resolve().parent / "browser_profiles" / "meta_session"

LOGIN_URLS = [
    ("Facebook", "https://www.facebook.com/login"),
    ("Threads", "https://www.threads.net/login"),
    ("Shopee", "https://shopee.co.id/account/signin"),
]


async def main() -> None:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Profil browser: {PROFILE_DIR}")
    print("Login manual di setiap tab, lalu TUTUP jendela browser untuk selesai.")

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            locale="id-ID",
            viewport={"width": 1365, "height": 900},
        )

        pages = []
        for label, url in LOGIN_URLS:
            page = await context.new_page()
            pages.append(page)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                print(f"[{label}] terbuka: {url}")
            except Exception as exc:
                print(f"[{label}] gagal membuka {url}: {exc}", file=sys.stderr)

        if pages:
            await pages[0].bring_to_front()

        # Wait until the user closes the browser window.
        try:
            await context.pages[0].wait_for_event("close", timeout=0)
        except Exception:
            # Fallback: poll until every page is closed.
            while context.pages:
                await asyncio.sleep(1)

        await context.close()
        print("Sesi tersimpan. Sekarang jalankan: python main.py")


if __name__ == "__main__":
    asyncio.run(main())
