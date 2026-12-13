# deal-hunter-bot

Bot Telegram pemantau marketplace Indonesia: scan listing baru secara async,
deduplikasi via SQLite, notifikasi deal alert, dan full C2 via Telegram.
Tanpa dependensi AI/LLM saat runtime.

Spec lengkap ada di `BUILD_SPEC.md` (sumber kebenaran §1–§8).

## Status

Scaffold kode selesai dan terverifikasi: suite test lulus, semua modul
import bersih, `py_compile` nol error.

## Deploy di VPS

Bot disiapkan untuk jalan terus-menerus di VPS: auto-start saat boot dan
auto-restart saat crash. Panduan lengkapnya di `deploy/README.md`:
systemd (Linux, direkomendasikan), PM2, atau cron watchdog.

Bot tetap bot yang sama (token Telegram sama) — hanya ada satu instance
aktif. Login Telegram lewat `.env` di server (`TELEGRAM_BOT_TOKEN` +
`TELEGRAM_CHAT_ID`, lihat `.env.example`; file `.env` asli **tidak pernah**
di-commit ke GitHub), dan login browser (Facebook/Threads/Shopee) sekali
lewat `login_setup.py` di server (VNC/RDP) atau dengan menyalin profil
`browser_profiles/meta_session` yang sudah login.

## Setup

```bash
# 1. Virtual environment + dependensi (termasuk Chromium Playwright)
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium

# 2. Kredensial Telegram di .env
#    TELEGRAM_BOT_TOKEN=...
#    TELEGRAM_CHAT_ID=...        (chat id pemilik bot)

# 3. Login manual sekali di browser persisten (Facebook, Threads, Shopee)
.\.venv\Scripts\python.exe login_setup.py

# 4. Jalankan bot (scanner loop + Telegram C2 polling)
.\.venv\Scripts\python.exe main.py
```

> Catatan mesin ini: Python 3.11 tidak tersedia; venv dibuat dengan
> Python 3.13.14 (memenuhi syarat 3.11+ pada spec §1).

## Struktur

```text
core/
  database.py    SQLite async: rules, listings, blocked_sellers, worker_health
  filters.py     Parser harga Indonesia (jt/juta/k/rb) + filter 4-stage
  logger.py      Log harian .log + all_discoveries.csv
scrapers/
  base.py        BaseScraper (ABC) + UnifiedListing
  olx.py         REST API (sorted desc-creation)
  tokopedia.py   Search API (ob=9 newest)
  facebook.py    Playwright persistent profile (creation_time_descend)
  threads.py     Playwright persistent profile + ekstraksi harga caption
  shopee.py      Playwright network interceptor (/api/v4/search/search_items)
  browser_manager.py  Satu konteks persisten + asyncio.Lock()
bot/
  c2_handlers.py /start /help /watch /list /log /export /blacklist /status
  callbacks.py   pause/resume/delete/block inline buttons
  alerts.py      Format deal alert HTML + InlineKeyboardMarkup
main.py          Entrypoint: scanner loop + C2 polling concurrent
login_setup.py   Launcher browser headed sekali jalan
tests/test_core.py
```

## Test

```bash
.\.venv\Scripts\python.exe -m pytest tests/test_core.py -q
```

## C2 (Telegram)

`/start` `/help` `/watch` `/list` `/log [platform]` `/export`
`/blacklist` `/status` — hanya chat id di `TELEGRAM_CHAT_ID` yang dilayani;
chat lain diabaikan diam-diam.

Deal alert: tombol 🔗 Buka Listing, ⏸️ Jeda Target Ini (`pause:{rule_id}`),
🚫 Blokir Penjual (`block:{platform}:{seller}`).

## Catatan desain

- Browser scrapers berbagi satu `launch_persistent_context` ke
  `browser_profiles/meta_session` dan diserialisasi dengan `asyncio.Lock()`
  agar tidak bentrok lock Chromium.
- Login wall terdeteksi → status `AUTH_EXPIRED` di `worker_health` +
  notifikasi Telegram senyap `disable_notification=True`, maks 1x/jam/platform.
- Rule bawaan saat database pertama kali dibuat: lihat `BUILD_SPEC.md` §4.
