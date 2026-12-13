# TESTER-11 — Config / Env / Scripts Audit

- **Tanggal:** 2026-12-13
- **Proyek:** `deal-hunter-bot`
- **Metode:** baca statis `.env` (format-check saja, tanpa mencetak nilai secret), `scripts/*.ps1`, `setup_autostart.ps1`, `main.py`, `bot/c2_handlers.py`, `requirements.txt`, `pytest.ini`, `.gitignore`; cek git-ignore/tracked untuk `.env`/DB; inventaris import aktual vs `requirements.txt`. **Tidak menjalankan start/stop script apa pun** (bot live PID 3440 per context; `logs/bot.pid` ada dan numerik). Tidak ada edit kode, tidak ada commit, tidak ada jaringan.
- **Catatan keamanan laporan:** hanya nama KEY, ada/tidak, format (mengandung `:` / numerik), dan panjang kasar yang dicatat — **tidak ada nilai token/key/chat_id**.

---

## 1. `.env` — format check (tanpa print secret)

| KEY | Ada? | Kosong? | Format | Panjang kasar |
|---|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ya | tidak | mengandung `:` ✅ (format token BotFather `<id>:<hash>`) | 46 karakter |
| `TELEGRAM_CHAT_ID` | ya | tidak | numerik ✅ (hanya digit) | 10 karakter |

- **Tidak ada KEY kosong yang mencurigakan.** Kedua KEY yang dibutuhkan `main.py` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) ada dan terisi.
- Tidak ada KEY duplikat, tidak ada baris tanpa `=` (dari parse per baris).
- `.env.example` hanya berisi dua KEY yang sama dengan nilai kosong — konsisten dengan `.env` aktual (tidak ada KEY wajib yang hilang dari template).
- `main.py` memvalidasi dengan benar: `load_dotenv(BASE_DIR/".env")`, `.strip()`, reject kosong dengan `RuntimeError`, `int(chat_id_raw)` (akan gagal keras bila non-numerik). Urutan fail-fast ini sehat.
- **`.env` ter-ignore git** (`.gitignore:1:.env`, terverifikasi via `git check-ignore`) dan **tidak ter-track** (`git ls-files .env` kosong). ✅

**Catatan minor (INFO):** panjang token 46 konsisten dengan token standar; tidak diverifikasi online (memang dilarang jaringan) — validitas/keaktifan token hanya bisa dikonfirmasi dari log bot live.

---

## 2. `scripts/start_bot.ps1` — bisa spawn dobel poller?

**Jawaban singkat: guard ada, tapi berbasis PID-file saja — race/drift masih mungkin.**

| Aspek | Temuan |
|---|---|
| Path hardcode | ❌ Tidak ada. `$ProjectDir = Split-Path -Parent $PSScriptRoot`, lalu `Join-Path` untuk `.venv\Scripts\pythonw.exe`, `main.py`, `logs`, `.env`. Pindah folder tetap jalan. ✅ |
| Prasyarat | Gagal keras bila `pythonw.exe` tidak ada, `main.py` tidak ada, atau `.env` tidak ada (3× `throw`). ✅ |
| Duplicate guard | `Get-RunningBotPid`: baca `logs\bot.pid` → harus `^\d+$` → `Get-Process -Id` harus hidup **dan** `ProcessName -match 'python'`. Bila hidup → `Write-Host "...refusing duplicate start"; exit 0`. ✅ untuk kasus normal. |
| Task Scheduler | `-RegisterTaskScheduler` mendaftarkan task `DealHunterBot` dengan `MultipleInstances IgnoreNew`, `RestartCount 999`, `ExecutionTimeLimit 0`. Task level aman dari dobel. ✅ |

**Kelemahan (MEDIUM):**
1. **PID-reuse false-positive/negative:** guard hanya percaya PID-file + nama proses `python`. Jika PID bot lama sudah mati dan PID yang sama dipakai proses python lain, start ditolak palsu. Sebaliknya (lebih berbahaya):
2. **Bot yang di-start manual di luar script** (`python main.py` di terminal, atau via `setup_autostart.ps1`/Task Scheduler) tidak menulis `logs\bot.pid` ⇒ `start_bot.ps1` tidak melihatnya ⇒ **bisa spawn poller kedua** bersamaan. PTB `start_polling` pada token yang sama: Telegram akan mengantarkan update ke salah satu poller (atau konflik `Conflict: terminated by other getUpdates request` tergantung timing) — gejala: handler hilang-nyangkut, duplikasi respons, atau polling saling bunuh. Ini jalur dobel yang realistis karena ada **tiga jalan start** (`start_bot.ps1`, `setup_autostart.ps1`, manual).
3. **Race TOCTOU:** cek `Get-RunningBotPid` lalu `Start-Process` tidak atomik; dua `start_bot.ps1` yang dipanggil hampir bersamaan bisa sama-sama lolos cek sebelum salah satu menulis PID-file.
4. Bila `logs\bot.pid` korup/terpotong tidak numerik → `Get-RunningBotPid` return `$null` → start lanjut (OK), tapi tidak membersihkan file — hanya ditimpa setelah start sukses. Dapat diterima.

**Rekomendasi:** tambahkan deteksi command-line (`Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'"` + `CommandLine -match 'main\.py'`) sebagai lapisan kedua di `start_bot.ps1` **dan** di `stop_bot.ps1` (lihat §3); atau tulis PID-file dari dalam `main.py` sendiri (single source of truth untuk semua jalur start).

---

## 3. `scripts/stop_bot.ps1` — by command-line atau PID stale saja?

**Jawaban singkat: PID-file saja untuk root; command-line TIDAK dipakai untuk menemukan root. Tapi: kill tree-nya bagus.**

| Aspek | Temuan |
|---|---|
| Sumber target | Hanya `logs\bot.pid`. Bila PID-file tidak ada → "bot is not tracked as running" & exit 0 (proses yatim tanpa PID-file **tidak tersentuh**). |
| Validasi PID | Harus `^\d+$`; bila tidak → hapus PID-file (stale) & exit. Bila proses mati → hapus PID-file stale. ✅ penanganan stale sudah benar. |
| **Verifikasi identitas** | ⚠️ **Tidak ada.** Root PID langsung di-kill (tree) hanya berdasarkan `Get-Process -Id` hidup — **tanpa cek `ProcessName`/`CommandLine`** (berbeda dengan `start_bot.ps1`/`status_bot.ps1` yang cek `python`). Bila PID-file stale menunjuk PID yang sudah dipakai ulang proses lain, `stop_bot.ps1` akan **membunuh tree proses yang salah**. |
| Kill tree | ✅ Unggul: `Get-DescendantPids` membangun peta parent→child dari `Win32_Process` (BFS dari root), lalu `Stop-Process -Force` untuk semua descendant + root (di-unique-kan). Orphan Playwright node/chrome-headless-shell ikut bersih — sesuai komentar script. |
| Task Scheduler | Bila task `DealHunterBot` ada & `Running` → `Stop-ScheduledTask` dulu. ✅ (TTapi: hanya stop instance task, **tidak unregister** — by design; task tetap ada untuk start manual berikutnya. OK.) |
| Path hardcode | ❌ Tidak ada (relatif `$PSScriptRoot`). ✅ |

**Severity: MEDIUM** (resiko salah-kill saat PID reuse + bot yatim tak terdeteksi). Urutan stop task-dulu-baru-PID juga berarti: bila bot jalan via `start_bot.ps1` **dan** task scheduler ter-register tapi tidak sedang running, tidak ada masalah; bila bot jalan via task (tanpa PID-file, karena task meluncurkan `pythonw main.py` langsung — lihat `setup_autostart.ps1:41`), `Stop-ScheduledTask` yang bekerja — tetapi proses anak (browser) dari instance task **tidak** dibersihkan oleh `stop_bot.ps1` karena kill-tree hanya jalan dari PID-file. ⚠️

Detail jalur task: `setup_autostart.ps1` meluncurkan `pythonw.exe main.py` via Scheduled Task **tanpa menulis `logs\bot.pid`** (tidak ada penulisan PID di `setup_autostart.ps1`). Akibatnya:
- `stop_bot.ps1` → hanya `Stop-ScheduledTask` (anak browser bisa yatim).
- `start_bot.ps1` → tidak melihat instance task ⇒ bisa dobel (lihat §2 butir 2).

**Rekomendasi (gabungan §2+§3):** satu mekanisme pelacakan untuk semua jalur — idealnya `main.py` menulis/menghapus `logs\bot.pid` saat start/exit, plus verifikasi `CommandLine -match 'main\.py'` sebelum kill di `stop_bot.ps1`, plus fallback sweep command-line bila PID-file hilang.

---

## 4. `scripts/status_bot.ps1` (bonus, terbaca sekilas)

- Pola sama dengan start: PID-file + `ProcessName -match 'python'`. Menampilkan status proses, status task `DealHunterBot`, dan 15 baris terakhir log `app_*.log` terbaru. Tidak ada hardcode path. **Tidak diverifikasi command-line** ⇒ bot via task/manual tanpa PID-file akan tampil `STOPPED` padahal mungkin jalan — tampilannya bisa menipu, bukan risiko operasional langsung. **LOW/INFO.**

---

## 5. `setup_autostart.ps1` (di root, bukan `scripts/`)

- Path relatif (`$PSScriptRoot`) ✅, prasyarat sama dengan start (venv/main/.env) ✅, `MultipleInstances IgnoreNew` + restart 999× ✅.
- `New-ScheduledTaskAction -Execute $PythonW -Argument $MainPy` — **argument tanpa quoting** (`$MainPy` tidak dibungkus `"..."`, berbeda dengan `start_bot.ps1:57` yang memakai ``"`"$MainPy`""``). Path proyek saat ini tanpa spasi jadi aman sekarang, tetapi akan patah bila proyek dipindah ke path berspasi. **LOW.**
- Tidak menulis `logs\bot.pid` (lihat §3). **MEDIUM** (dampaknya sudah dicakup di §2/§3).

---

## 6. `main.py` — urutan init & `set_my_commands` vs polling

Urutan di `DealHunterApp.run()` (`main.py:165-172`):

```
await self.db.init()                                                  # 1. DB
await self.telegram_app.initialize()                                  # 2. initialize()
await self.telegram_app.start()                                       # 3. start()
await self.telegram_app.updater.start_polling(drop_pending_updates=True)  # 4. polling
logger.info("Telegram C2 polling started")
```

`set_my_commands` **terdaftar sebelum polling** ✅ — mekanismenya: `bot/c2_handlers.py:703` `.post_init(_set_bot_commands)`, dan `_set_bot_commands` (baris 329-335) memanggil `application.bot.set_my_commands(BOT_COMMANDS)` (9 command: start/help/filter/watch/list/status/log/export/blacklist). Dalam lifecycle PTB, `post_init` dijalankan saat `initialize()` — yaitu **sebelum** `start_polling`. Jadi command menu ter-publish sebelum polling pertama, sesuai kebutuhan. Kegagalan `set_my_commands` di-swallow (`logger.warning(... exc_info=True)`) — menu bersifat kosmetik, tidak memblokir startup. Pilihan yang benar.

Catatan urutan lain:
- **DB sebelum Telegram** ✅ — handler tidak akan menerima update sebelum DB siap.
- `DealHunterApp.__init__` membangun `Database`, `DealLogger`, `BrowserManager`, 5 scraper, lalu `build_application(...)` (yang memasang `post_init` + semua handler). `telegram_app.initialize()` baru dipanggil di `run()` — `post_init` berjalan di sana, bukan di `__init__`. ✅ konsisten.
- `build_application` juga meng-`set` `bot_data["authorized_chat_id"]` dan memasang guard `authorized_only(chat_id)` pada setiap handler ✅ (authz per-chat, bukan per-user — sesuai desain C2 pribadi).
- `import time` ganda di `_notify_auth_expired` (`main.py:76` lokal, selain `main.py:14` global) — kosmetik, bukan bug. **INFO.**

**Verdict untuk poin ini: PASS** — `set_my_commands` via `post_init` terdaftar dan tereksekusi sebelum `start_polling`.

---

## 7. `requirements.txt` vs import aktual

`requirements.txt` (8 baris): `aiohttp`, `aiosqlite`, `playwright`, `playwright-stealth`, `python-telegram-bot>=21.6`, `python-dotenv`, `pytest`, `pytest-asyncio`.

Import pihak-ketiga aktual (inventaris AST atas semua `*.py` di luar `.venv`): `telegram` (6 file), `playwright` (2), `dotenv` (2), `pytest` (4), `aiosqlite` (1), `playwright_stealth` (1). Sisanya stdlib + paket lokal (`bot`, `core`, `scrapers`).

| Paket | Terdaftar? | Dipakai aktual? |
|---|---|---|
| `python-telegram-bot` (`telegram`) | ✅ `>=21.6` | ✅ luas (bot/c2_handlers, alerts, callbacks) |
| `python-dotenv` (`dotenv`) | ✅ | ✅ main.py, login_setup.py |
| `playwright` | ✅ | ✅ browser_manager/scrapers |
| `playwright-stealth` (`playwright_stealth`) | ✅ | ✅ 1 file |
| `aiosqlite` | ✅ | ✅ core/database |
| `aiohttp` | ✅ | ⚠️ **hanya disebut di komentar migrasi** (`scrapers/olx.py`, `tokopedia.py` docstring: "Migrated from bare aiohttp") — tidak ada `import aiohttp` aktual. Paket yatim di requirements; tidak berbahaya (mungkin transitive untuk playwright), tapi sebaiknya dibuang dari daftar langsung. **LOW.** |
| `pytest`, `pytest-asyncio` | ✅ | ✅ tests/ |

- **Tidak ada import pihak-ketiga yang hilang dari requirements.** ✅
- Batas versi bawah semua (`>=`) tanpa cap atas — risiko jangka panjang bila PTB v22+ mengubah API, tetapi di luar cakupan audit ini. **INFO.**

---

## 8. `pytest.ini` — sane?

```ini
[pytest]
asyncio_mode = auto
asyncio_default_fixture_loop_scope = function
testpaths = tests
```

✅ **Sane.** `asyncio_mode=auto` cocok dengan suite async (test_telegram_format dll.), `testpaths=tests` membatasi discovery ke folder yang benar. Tidak ada `pythonpath`/`addopts` eksentrik. Satu-satunya catatan: tidak ada `-q` default — murni kosmetik. **PASS.**

---

## 9. `.gitignore`

```
.env
browser_profiles/*
!browser_profiles/.gitkeep
logs/*
!logs/.gitkeep
__pycache__/
.pytest_cache/
*.db
*.sqlite3
.venv/
*.pyc
```

- ✅ `.env` ter-ignore (dan terverifikasi tidak ter-track).
- ✅ `*.db`/`*.sqlite3` — `deal_hunter.db` (37 KB di root) ter-ignore & tidak ter-track.
- ✅ `logs/*` (termasuk `logs/bot.pid` & file log) dan `browser_profiles/*` (cookie sesi) ter-ignore, dengan negasi `.gitkeep` agar folder tetap ada di repo.
- ⚠️ **`bot.pid` tidak perlu masuk gitignore khusus** — sudah tercover `logs/*`. ✅
- ⚠️ Yang **belum** ter-ignore tapi berpotensi sensitif bila kelak dibuat: tidak ada pola untuk `*.env.local` / `.env.*` selain `.env` persis. `git check-ignore` lulus untuk `.env` aktual, jadi risiko saat ini nihil. **LOW/INFO** — pertimbangkan pola `.env.*` + `!.env.example` bila tim mulai membuat varian env.
- `git status` menunjukkan working-tree kotor (9 file modified + 1 test baru) — itu kondisi pengembangan normal, bukan temuan config. (Tester ini tidak commit apa pun, sesuai aturan.)

---

## Ringkasan severity

| # | Temuan | Severity |
|---|---|---|
| 1 | `.env` format OK (token `:` 46 char, chat_id numerik 10 char), tidak ada KEY kosong, `.env` ter-ignore & tidak ter-track | ✅ PASS |
| 2 | `start_bot.ps1` guard hanya PID-file+nama proses; bot via task/manual/`setup_autostart.ps1` tak terlihat ⇒ **bisa spawn dobel poller**; race TOCTOU antar-dua-start | **MEDIUM** |
| 3 | `stop_bot.ps1` target root hanya dari PID-file, **tanpa verifikasi CommandLine/nama proses** ⇒ risiko salah-kill bila PID reuse; bot yatim (task/manual, tanpa PID-file) tak terdeteksi; kill-tree descendant sendiri ✅ bagus | **MEDIUM** |
| 4 | `setup_autostart.ps1` tidak menulis `logs\bot.pid` (akar penyebab #2/#3 untuk jalur task) | **MEDIUM** |
| 5 | `setup_autostart.ps1:41` argument `$MainPy` tanpa quoting — aman di path sekarang, patah di path berspasi | LOW |
| 6 | `aiohttp` terdaftar tapi tak lagi di-import (sisa migrasi) | LOW |
| 7 | `.gitignore` belum punya pola `.env.*` (nihil risiko saat ini) | LOW |
| 8 | `main.py`: DB→initialize(post_init: set_my_commands)→start→polling — **set_my_commands sebelum polling ✅**; kegagalan menu tidak memblokir startup ✅ | ✅ PASS |
| 9 | `requirements.txt`: PTB terdaftar & semua import aktual tercover ✅ | ✅ PASS |
| 10 | `pytest.ini` sane (`asyncio_mode=auto`, `testpaths=tests`) | ✅ PASS |
| 11 | Tidak ada path hardcode absolut di `scripts/` maupun `setup_autostart.ps1` — semua relatif `$PSScriptRoot` | ✅ PASS |
| 12 | Import `time` lokal redundan di `main.py:76` | INFO |

---

## Verdict

**Config & dependensi: lolos.** `.env` berformat benar dan terisolasi dari git, `requirements.txt`/`pytest.ini` bersih, tidak ada hardcode path, dan urutan init `main.py` benar — `set_my_commands` terdaftar via `post_init` dan tereksekusi pada `initialize()`, **sebelum** `start_polling`.

**Scripts start/stop: satu perbaikan MEDIUM yang perlu dilakukan sebelum dianggap aman penuh** — pelacakan prosesnya rapuh karena tiga jalur start tidak berbagi satu sumber kebenaran: `stop_bot.ps1` membunuh berdasarkan PID-file tanpa verifikasi command-line (risiko salah-kill saat PID reuse, dan gagal menyentuh bot tanpa PID-file), sedangkan `start_bot.ps1` bisa spawn poller kedua bila instance sudah jalan lewat Task Scheduler/manual. Perbaikan yang disarankan: (a) `main.py` menulis `logs\bot.pid` saat `run()` mulai dan menghapusnya saat shutdown; (b) `stop_bot.ps1` verifikasi `CommandLine` mengandung `main.py` sebelum kill + fallback sweep command-line bila PID-file tidak ada; (c) `start_bot.ps1` tambahkan deteksi command-line sebagai lapisan kedua. Selama bot hanya di-start lewat `scripts/start_bot.ps1`, risiko dobel/salah-kill kecil — tetapi jangan campur jalur start.

**Tidak ada blocker.** Tidak ada secret yang dicetak dalam audit ini; tidak ada file kode yang diubah; tidak ada script start/stop yang dijalankan.
