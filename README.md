# deal-hunter-bot

Bot Telegram pemantau marketplace Indonesia. Ia memindai listing terbaru di
OLX, Tokopedia, Facebook, Threads, dan Shopee secara async, menyaringnya
berdasarkan target harga dan kata kunci, lalu mengirim deal alert ke
Telegram. Semua kendali bot — membuat target, melihat listing terbaru,
blacklist penjual, sampai status kesehatan scraper — dilakukan langsung dari
chat Telegram. Tanpa dependensi AI/LLM saat runtime.

Spec lengkap ada di [`BUILD_SPEC.md`](BUILD_SPEC.md).

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2EAD33?logo=playwright&logoColor=white)
![Tests](https://img.shields.io/badge/tests-128%20passed-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

## Fitur

- **5 sumber marketplace** — OLX dan Tokopedia lewat API publik; Facebook,
  Threads, dan Shopee lewat browser Playwright (Chromium persisten).
- **Filter harga 4 tahap** — parser harga Indonesia (`jt/juta/k/rb`) ditambah
  filter keyword, rentang harga, dan riwayat dedupe di SQLite.
- **Deal alert Telegram** — kartu HTML dengan foto, tombol buka listing, jeda
  target, dan blokir penjual.
- **Kontrol penuh via Telegram** — buat target harga, lihat log listing
  terbaru, export CSV, blacklist kata/penjual, dan pantau kesehatan worker
  per platform.
- **Tahan login wall** — sesi browser habis terdeteksi sebagai
  `AUTH_EXPIRED`, diberi notifikasi senyap maksimal 1x/jam/platform.
- **Siap VPS 24/7** — auto-start saat boot dan auto-restart saat crash lewat
  systemd, PM2, atau cron watchdog (lihat [Deploy di VPS](#deploy-di-vps)).

## Prasyarat

- Python 3.11 atau lebih baru
- Git
- Token bot Telegram dari [@BotFather](https://t.me/BotFather)
- (Untuk Facebook/Threads/Shopee) akun yang bisa login manual sekali di
  browser; tidak ada kredensial yang disimpan di kode

## Quick Start

### Linux / macOS

```bash
git clone https://github.com/ushetazhr/deal-hunter-bot.git
cd deal-hunter-bot

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
# Di VPS Linux, tambahkan dependensi sistem bila perlu:
# python -m playwright install --with-deps chromium

cp .env.example .env
# Isi .env:
#   TELEGRAM_BOT_TOKEN=...
#   TELEGRAM_CHAT_ID=...        (chat id pemilik bot)

python login_setup.py     # login browser sekali (Facebook, Threads, Shopee)
python main.py            # scanner loop + Telegram C2 polling
```

### Windows

```powershell
git clone https://github.com/ushetazhr/deal-hunter-bot.git
cd deal-hunter-bot

py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium

Copy-Item .env.example .env
# Isi .env dengan TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID

.\.venv\Scripts\python.exe login_setup.py
.\.venv\Scripts\python.exe main.py
```

> `login_setup.py` membuka browser headed sekali jalan agar kamu bisa login
> manual ke Facebook/Threads/Shopee. Sesi disimpan di profil persisten
> `browser_profiles/meta_session/` — folder ini **tidak pernah** di-commit;
> perlakukan seperti cookie sesi dan pindahkan hanya lewat saluran aman.

## Konfigurasi

Semua kredensial lewat file `.env` (lihat `.env.example`). File `.env` asli
di-ignore oleh git dan tidak pernah ikut ter-commit.

| Variabel             | Wajib | Keterangan                                   |
|----------------------|-------|----------------------------------------------|
| `TELEGRAM_BOT_TOKEN` | Ya    | Token bot dari @BotFather                    |
| `TELEGRAM_CHAT_ID`   | Ya    | Chat ID pemilik — hanya chat ini yang dilayani |

## Perintah Telegram

Hanya chat id di `TELEGRAM_CHAT_ID` yang dilayani; chat lain diabaikan.

| Perintah                    | Fungsi                                                        |
|-----------------------------|---------------------------------------------------------------|
| `/start`, `/help`           | Menu utama dan bantuan                                        |
| `/watch Nama \| kata kunci \| min-max` | Buat target baru (min-max = rentang harga, mis. `800000-2000000`) |
| `/list`                     | Lihat semua target + tombol Jeda/Hapus                        |
| `/log [platform]`           | Listing terbaru (opsional: hanya satu platform)               |
| `/filter`                   | Saring tampilan `/log` sementara                              |
| `/export`                   | Unduh CSV semua listing tersimpan                             |
| `/blacklist kata1, kata2`   | Blokir kata/penjual agar tidak muncul lagi                    |
| `/status`                   | Kesehatan worker per platform (🟢 sehat · 🟡 perlu login · 🔴 error) |

Deal alert dilengkapi tombol inline: 🔗 Buka Listing, ⏸️ Jeda Target Ini,
dan 🚫 Blokir Penjual.

## Deploy di VPS

Bot disiapkan untuk jalan terus-menerus di VPS: auto-start saat boot dan
auto-restart saat crash. Panduan lengkap — termasuk systemd (direkomendasikan),
PM2, cron watchdog, Task Scheduler Windows, dan rotasi log — ada di
[`deploy/README.md`](deploy/README.md).

Prinsipnya: pilih **satu** supervisor. Scan loop sudah bawaan di `main.py`
(interval 90 detik), jadi cron/watchdog tidak perlu menjalankan `main.py`
per menit.

## Struktur Proyek

```text
main.py               Entrypoint: scanner loop + polling Telegram concurrent
login_setup.py        Login browser headed sekali jalan
core/
  database.py         SQLite async: rules, listings, blocked_sellers, worker_health
  filters.py          Parser harga Indonesia + filter 4 tahap
  logger.py           Log harian + all_discoveries.csv
scrapers/
  base.py             BaseScraper (ABC) + UnifiedListing
  olx.py              REST API (urutan listing terbaru)
  tokopedia.py        Search API (mode terbaru)
  facebook.py         Playwright persistent profile
  threads.py          Playwright persistent profile + ekstraksi harga dari caption
  shopee.py           Playwright network interceptor (search API)
  browser_manager.py  Satu konteks browser persisten + asyncio.Lock()
bot/
  c2_handlers.py      CommandHandler Telegram (/start … /status)
  callbacks.py        Callback tombol inline (pause/resume/delete/block, menu)
  alerts.py           Format deal alert HTML + InlineKeyboardMarkup
deploy/               Template systemd/PM2/cron + panduan VPS
scripts/              Helper PowerShell (start/stop/status/watchdog) Windows
tests/                Suite pytest (7 file)
reports/              Laporan pengujian 2026-12-13
setup_autostart.ps1   Auto-start Windows (Task Scheduler)
```

## Testing

```bash
# Linux/macOS
.venv/bin/python -m pytest -q

# Windows
.\.venv\Scripts\python.exe -m pytest -q
```

Suite saat ini: **128 test lulus** mencakup core (DB/filter), format alert
Telegram, callback/filter, browser manager, kesehatan scraper, dan regresi.

## Keamanan

- `.env`, database, log, dan profil browser di-ignore oleh `.gitignore`
  dan tidak pernah ter-commit.
- Perintah Telegram hanya dilayani untuk `TELEGRAM_CHAT_ID` yang terdaftar.
- Jalankan bot di VPS sebagai user non-root; simpan `.env` dengan mode `600`.
- Jangan commit token, cookie sesi, atau profil browser ke git dalam bentuk
  apa pun.

## Catatan Desain

- Scraper browser berbagi satu `launch_persistent_context` ke
  `browser_profiles/meta_session` dan diserialisasi dengan `asyncio.Lock()`
  agar tidak bentrok lock Chromium.
- Login wall terdeteksi → status `AUTH_EXPIRED` di tabel `worker_health` +
  notifikasi Telegram senyap (`disable_notification=True`), maksimal
  1x/jam/platform.
- Rule bawaan dibuat otomatis saat database pertama kali dibuat; detailnya
  di `BUILD_SPEC.md` §4.

## Lisensi

[MIT](LICENSE)
