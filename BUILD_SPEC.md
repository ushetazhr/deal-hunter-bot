Markdown
# PROJECT SPECIFICATION: DEAL HUNTER BOT & TELEGRAM C2 ECOSYSTEM

## 1. OBJECTIVE
Build a production-ready, asynchronous Python 3.11+ marketplace monitoring ecosystem (`deal-hunter-bot`) without AI/LLM runtime dependencies. The system continuously scans multiple Indonesian marketplaces and social platforms for newly listed items matching user-defined rules, deduplicates findings, writes structured logs, and provides full Command & Control (C2) via a Telegram Bot.

## 2. TECH STACK & DEPENDENCIES
Create `requirements.txt` with:
- `aiohttp>=3.9.0`
- `aiosqlite>=0.20.0`
- `playwright>=1.48.0`
- `playwright-stealth>=1.0.6`
- `python-telegram-bot>=21.6`
- `python-dotenv>=1.0.1`
- `pytest>=8.0.0`
- `pytest-asyncio>=0.24.0`

## 3. DIRECTORY STRUCTURE
```text
deal-hunter-bot/
├── .env.example              # TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
├── requirements.txt
├── login_setup.py            # One-time headed browser launcher to save cookies for FB, Threads, Shopee
├── main.py                   # Entrypoint: runs async scanner loop + Telegram C2 polling concurrently
├── core/
│   ├── __init__.py
│   ├── database.py           # Async SQLite layer (rules, listings, blocked_sellers, worker_health)
│   ├── filters.py            # Indonesian price parser (jt/juta/k/rb) & 4-stage quality filter
│   └── logger.py             # Dual-file logger: daily human-readable .log + cumulative .csv
├── scrapers/
│   ├── __init__.py
│   ├── base.py               # Abstract BaseScraper & UnifiedListing dataclass
│   ├── olx.py                # Fast REST API scraper (OLX Indonesia, sorted desc-creation)
│   ├── tokopedia.py          # Search API / Playwright fallback scraper (sorted newest ob=9)
│   ├── facebook.py           # Playwright persistent-profile scraper for FB Marketplace (creation_time_descend)
│   ├── threads.py            # Playwright persistent-profile scraper for Threads Recent search + caption price extraction
│   └── shopee.py             # Playwright persistent-profile network response interceptor (/api/v4/search/search_items)
├── bot/
│   ├── __init__.py
│   ├── c2_handlers.py        # Whitelisted Telegram commands (/watch, /list, /log, /export, /blacklist, /status)
│   └── callbacks.py          # Inline button handlers (pause_rule, resume_rule, delete_rule, block_seller)
├── browser_profiles/         # Gitignored persistent Chromium user_data_dir
├── logs/                     # Generated daily .log and all_discoveries.csv
└── tests/
    └── test_core.py          # Automated unit tests for price parsing, filtering, and DB deduplication
4. DATABASE SCHEMA (core/database.py - SQLite)
Initialize these 4 tables automatically on startup:

rules:

id INTEGER PRIMARY KEY AUTOINCREMENT

name TEXT NOT NULL

keywords TEXT NOT NULL (JSON array of strings, e.g., ["samsung s22+", "samsung s22 plus"])

min_price INTEGER DEFAULT 0

max_price INTEGER NOT NULL

blacklist TEXT NOT NULL (JSON array of strings)

platforms TEXT NOT NULL (JSON array, default ["olx", "tokopedia", "facebook", "threads", "shopee"])

is_active INTEGER DEFAULT 1

created_at TEXT

listings:

unique_key TEXT PRIMARY KEY ("{platform}:{item_id}")

platform TEXT

rule_id INTEGER

rule_name TEXT

title TEXT

price INTEGER

location TEXT

seller_name TEXT

url TEXT

discovered_at TEXT

blocked_sellers:

seller_key TEXT PRIMARY KEY ("{platform}:{seller_name_lower}")

reason TEXT

blocked_at TEXT

worker_health:

platform TEXT PRIMARY KEY

last_run_at TEXT

status TEXT ("OK", "AUTH_EXPIRED", "ERROR")

last_error TEXT

items_found_total INTEGER DEFAULT 0

Seed one default rule if rules table is empty:

Name: "Samsung S22+ Under 2Jt", Keywords: ["samsung s22+", "samsung s22 plus"], Min: 800000, Max: 2000000, Blacklist: ["case", "casing", "tempered", "anti gores", "box", "dus", "minus", "matot", "lcd", "greenline", "shadow", "kanibalan", "tukar tambah"].

5. FILTERING & PRICE PARSER (core/filters.py)
Implement extract_indonesian_price(text: str) -> int:

Must parse standard formats ("Rp 1.850.000", "Rp1,850,000", "1850000") AND informal social media formats ("1.85jt", "1,9 juta", "1850k", "1.750rb", "1,8 jt").

Return integer in Rupiah (e.g., "1.85jt" -> 1850000, "1850k" -> 1850000). Return 0 if no valid price found.
Implement 4-stage evaluate_listing(listing, rule, blocked_sellers) -> bool:

Seller not in blocked_sellers.

Positive keyword match (case-insensitive substring match against rule.keywords).

Price guardrails: rule.min_price <= listing.price <= rule.max_price (if listing.price == 0, reject unless explicitly allowed).

Blacklist check: reject if any word in rule.blacklist appears in listing.title or listing.raw_description.

6. SCRAPER WORKERS (scrapers/)
All scrapers inherit BaseScraper and implement async def search(self, keyword: str, rule: dict) -> list[UnifiedListing].

API scrapers (olx.py, tokopedia.py) use aiohttp with realistic headers, timeout 15s, and random jitter.

Browser scrapers (facebook.py, threads.py, shopee.py) share a single async Playwright manager using launch_persistent_context("./browser_profiles/meta_session", headless=True) with playwright_stealth so they never spawn conflicting Chromium locks simultaneously (use an asyncio.Lock() for browser context access).

If a browser scraper detects a login wall/checkpoint URL or selector, update worker_health status to "AUTH_EXPIRED" and notify Telegram silently (disable_notification=True) once per hour.

login_setup.py: Standalone script that opens Chromium with headless=False to ./browser_profiles/meta_session with tabs for Facebook, Threads, and Shopee so the user can manually log in once and close the browser.

7. TELEGRAM C2 SPECIFICATION (bot/)
Security: Middleware/decorator checking update.effective_chat.id == int(TELEGRAM_CHAT_ID). Silently ignore all unauthorized chats.

Deal Alert Message (HTML parse_mode) with InlineKeyboardMarkup:

Row 1: [🔗 Buka Listing] (URL button)

Row 2: [⏸️ Jeda Target Ini] (callback_data="pause:{rule_id}") | [🚫 Blokir Penjual] (callback_data="block:{platform}:{seller_name}")

Commands:

/start & /help: Show C2 command cheat sheet.

/watch <Nama> | <kw1, kw2> | <min>-<max>: Insert new active rule into SQLite.

/list: List all rules with inline buttons (Pause/Resume, Delete).

/log [platform]: Display latest 15 entries from listings table (optional filter by platform name).

/export: Send logs/all_discoveries.csv and today's logs/new_listings_YYYY-MM-DD.log as Telegram document attachments.

/blacklist <word1, word2>: Append words to all active rules' blacklist arrays.

/status: Show worker_health table status, last scan timestamps, and total discovered items.

8. EXECUTION & VERIFICATION CRITERIA
Before concluding the build, the agent MUST:

Create all directories and files cleanly with full type hints and proper error handling (no TODO stubs).

Install dependencies into a virtual environment (.venv).

Write comprehensive unit tests in tests/test_core.py covering extract_indonesian_price, evaluate_listing, SQLite CRUD, and deduplication.

Run pytest and verify 100% pass rate.

Verify that python -m py_compile main.py login_setup.py passes with zero syntax/import errors.


---
