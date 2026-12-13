# Tester-02 — Static Hygiene & Secrets Scan

- **Proyek:** `deal-hunter-bot`
- **Tanggal audit:** 2026-12-13 (+07:00, SE Asia Standard Time)
- **Interpreter:** `.venv/Scripts/python.exe` → Python 3.13.14
- **HEAD saat audit:** `9c4a4c1 feat(bot): rapikan format Telegram — kartu HTML, menu /, foto, /start buttons`
- **Aturan dipatuhi:** bot live PID 3440 tidak disentuh; tidak ada `getUpdates`; tidak ada kirim Telegram; tidak edit source; tidak `git commit`; nilai secret/token tidak dicetak (hanya format-check: ada/tidaknya `:` dan panjang).
- **Cakupan:** 24 file `.py` proyek di luar `.venv/`, `.git/`, `__pycache__/`.

## Verdict

**PASS WITH FINDINGS — tidak ada kebocoran secret yang ter-track; tidak ada temuan CRITICAL/HIGH.**

- `py_compile`: **24/24 lolos**.
- Import smoke modul utama: **16/16 lolos** tanpa koneksi jaringan saat import.
- Scan pola secret: hanya 2 hit mentah — 1 di `.env` lokal (ignored, sesuai desain) dan 1 false-positive dummy di test. **Tidak ada hardcoded token/API key riil di source yang ter-track.**
- `.env` tidak ter-track dan tidak pernah masuk history git.
- Temuan pencegahan tersisa terutama kelengkapan `.gitignore` (varian nama `.env*`, `*.log` global, sidecar SQLite) — lihat §5.

---

## 1. py_compile (semua `.py`, abaikan `.venv`)

Hasil akhir terverifikasi dua cara: (a) loop `py_compile` atas hasil `find` proyek, (b) satu command eksplisit dengan daftar 24 file → `PY_COMPILE_24_OK`, exit 0, tanpa error sintaks.

Daftar unik yang dikompilasi (24):

```
bot/__init__.py
bot/alerts.py
bot/c2_handlers.py
bot/callbacks.py
core/__init__.py
core/database.py
core/filters.py
core/logger.py
login_setup.py
main.py
scrapers/__init__.py
scrapers/base.py
scrapers/browser_manager.py
scrapers/facebook.py
scrapers/olx.py
scrapers/shopee.py
scrapers/threads.py
scrapers/tokopedia.py
scripts/preview_telegram_format.py
tests/test_browser_manager.py
tests/test_core.py
tests/test_scrapers_browser.py
tests/test_telegram_format.py
tests/test_telegram_help_filter.py
```

Catatan higiene: `py_compile`/import hanya menyegarkan `__pycache__/` (sudah di-`.gitignore`); tidak ada source yang diubah oleh audit ini.

## 2. Import smoke tanpa side-effect jaringan

### Pra-cek statis (sebelum import)

Pola berbahaya dicari lebih dulu (`run_polling`, `Updater(`, `Application.builder`, `Bot(`, `asyncio.run`, `get_updates`/`getUpdates`, `send_message`, `httpx.`, `requests.`, `urllib`):

- `bot/*`, `core/*`, `scrapers/*`, `login_setup.py`, `scripts/*`: **tidak ada `__main__` block** dan tidak ada konstruksi/polling aplikasi di top-level. Satu-satunya `send_message` di modul target berada di dalam fungsi: `bot/alerts.py:254`. Import `urllib.parse` di scraper adalah impor util parsing (bukan I/O).
- Entrypoint berperilaku benar dan **tidak diimpor** pada smoke test ini (hanya `py_compile`): `main.py` menjalankan `asyncio.run(app.run())` di `main.py:222` di bawah guard `if __name__ == "__main__":` (`main.py:228`); `login_setup.py:67` dan `scripts/preview_telegram_format.py:140` juga `__main__`-guarded.

### Eksekusi import smoke

`socket.socket.connect` dan `socket.create_connection` diganti stub yang melempar error, lalu 16 modul diimpor. **Tidak ada percobaan koneksi saat import** (kalau ada, stub akan gagalkan import):

```
OK   bot.c2_handlers
OK   bot.alerts
OK   bot.callbacks
OK   core.database
OK   core.filters
OK   core.logger
OK   scrapers.base
OK   scrapers.browser_manager
OK   scrapers.facebook
OK   scrapers.olx
OK   scrapers.shopee
OK   scrapers.threads
OK   scrapers.tokopedia
OK   scrapers.__init__
OK   bot.__init__
OK   core.__init__
import_smoke_done
```

**Severity: INFO (lolos).** Modul utama aman diimpor tanpa jaringan; risiko polling-at-import tidak ditemukan pada modul target.

## 3. Grep hardcoded token / API key (nilai diredaksi)

Pola yang dicari pada file teks proyek (di luar `.venv/`, `.git/`, `browser_profiles/`, cache, biner/DB/gambar):

- Telegram token: `[0-9]{8,10}:[A-Za-z0-9_-]{30,}`
- `sk-…` (OpenAI-style), `gh[pousr]_…` (GitHub-style), `AKIA[0-9A-Z]{16}` (AWS), pola JWT `eyJ…`
- Assignment generik `api_key|secret|password|passwd|token = "…"`

Hasil mentah: **2 hit**, keduanya terklasifikasi:

| Lokasi | Pola | Klasifikasi | Severity |
|---|---|---|---|
| `.env:1` | `telegram_token`, match_len=46, has_colon=True | Secret runtime pada file yang memang untuk itu; file ter-ignore dan tidak ter-track (lihat §4). Nilai tidak dicetak. | **INFO** (lokasi benar) |
| `tests/test_telegram_format.py:351` | assignment generik cocok pola token | **False positive**: nilai adalah dummy hasil konstruksi ekspresi (`"123456789:" + "A" * 35`, 9 digit + `:` + 35×`A`) untuk menguji bentuk token PTB tanpa pernah diinisialisasi sebagai bot riil. Bukan secret. | **INFO** |

Tidak ditemukan hit pola `sk-`, `gh*_`, `AKIA…`, maupun JWT di kode/dokumen yang dipindai.

### Audit assignment token (konfirmasi “tidak ada hardcode”)

Satu-satunya assignment terkait token di luar test dummy adalah pembacaan environment, bukan literal:

- `main.py:46` — `token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()` (via `load_dotenv`)
- `main.py:52` — `self.token = token`
- `main.py:66` — `token=self.token` (pass-through ke builder)
- `scripts/preview_telegram_format.py:44` — `token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()`
- `scripts/preview_telegram_format.py:50` — `bot = Bot(token=token)` (di dalam fungsi; file `__main__`-guarded)
- `bot/c2_handlers.py:690` — `token: str,` adalah anotasi parameter fungsi, bukan nilai.

Pengguna env hanya di `main.py` dan `scripts/preview_telegram_format.py` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `load_dotenv`/`getenv`/`environ`). Sesuai desain.

### Format-check `.env` (tanpa nilai)

File `.env` ada (94 bytes). Isi hanya dicek formatnya:

| Key | value_len | has_colon | is_digits | empty |
|---|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | 46 | True | False | False |
| `TELEGRAM_CHAT_ID` | 10 | False | True | False |

Artinya token berbentuk `<digits>:<secret>` dengan panjang total 46 — konsisten dengan format token Telegram. `.env.example` yang ter-track hanya berisi dua nama key dengan nilai kosong — benar.

## 4. Git: `.env` / log / DB / venv tidak ter-track

- `git ls-files` = **39 path ter-track**. Satu-satunya path `.env*` yang ter-track adalah `.env.example`. **Tidak ada** `.env`, `*.db`, `*.sqlite3`, file log, isi `browser_profiles/`, maupun `.venv/` yang ter-track (hanya `.gitkeep` pada `browser_profiles/` dan `logs/`).
- Scan “tracked sensitive” atas `git ls-files`: **none_tracked_sensitive**.
- History: `git log --all --oneline -- .env .env.local .env.production` kosong; scan semua nama path yang pernah ter-track untuk `.env`/`*.db`/`*.sqlite3`/`*.log`: **tidak ada yang pernah ter-commit**.
- Artefak sensitif memang ada di disk tetapi semuanya ignored (terverifikasi `git check-ignore -v`):

| Path di disk | Ukuran | Diabaikan oleh |
|---|---|---|
| `.env` | 94 B | `.gitignore:1:.env` |
| `deal_hunter.db` | 36,864 B | `.gitignore:8:*.db` |
| `browser_profiles/` (isi) | 764M | `.gitignore:2:browser_profiles/*` |
| `logs/` (isi) | 801K | `.gitignore:4:logs/*` |
| `.venv/` | 165M | `.gitignore:10:.venv/` |

Status working tree saat audit (INFO, bukan temuan tester): 9 file termodifikasi (`bot/alerts.py`, `bot/c2_handlers.py`, `bot/callbacks.py`, `core/database.py`, `scrapers/facebook.py`, `scrapers/shopee.py`, `scrapers/threads.py`, `scripts/preview_telegram_format.py`, `tests/test_telegram_format.py`) dan untracked `reports/` + `tests/test_telegram_help_filter.py`. Scan §3 dilakukan atas working tree (termasuk file untracked), bukan hanya HEAD.

## 5. Kelengkapan `.gitignore`

Isi saat ini (11 baris):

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

### Yang sudah baik

- `.env` exact-match, profil browser, isi log, DB/SQLite, venv, `__pycache__`, `.pytest_cache`, `*.pyc` — semua ter-cover dan terverifikasi via `git check-ignore`. Pengecualian `.gitkeep` untuk `browser_profiles/` dan `logs/` tepat.

### Temuan kelengkapan

| # | Temuan | Bukti | Severity | Rekomendasi |
|---|---|---|---|---|
| F1 | Hanya `.env` exact yang diabaikan; varian nama secret **tidak** ter-ignore | Probe: `.env.local` → NOT_IGNORED, `.env.bak` → NOT_IGNORED | **MEDIUM (preventif; belum ada kebocoran)** | Ganti/tambah menjadi `.env*` dengan `!.env.example`, atau daftar eksplisit `.env.*`. Saat ini tidak ada file seperti itu yang ter-track/ada, jadi ini murni pencegahan kecelakaan `git add .` di masa depan. |
| F2 | Log di luar direktori `logs/` tidak ter-cover pola global | Probe: `app.log` (root) → NOT_IGNORED; yang terproteksi hanya `logs/*` | **LOW** | Tambah `*.log` (atau `*.log` + `logs/*` tetap). Log rawan memuat URL sesi, chat id, atau cuplikan error. |
| F3 | Sidecar SQLite (`-wal`/`-shm`/`-journal`) tidak terdaftar | `.gitignore` hanya `*.db`, `*.sqlite3`; file sidecar `deal_hunter.db-wal` dll akan NOT_IGNORED bila muncul | **LOW** | Tambah `*.db-*`, `*.sqlite3-*` (atau `*-wal`, `*-shm`, `*-journal`). Saat ini di disk hanya `deal_hunter.db`. |
| F4 | Direktori `reports/` tidak di-ignore (probe `reports/testing-2026-12-13/x.md` → NOT_IGNORED) dan saat audit berstatus untracked | `git status`: `?? reports/` | **INFO** | Dua pilihan sadar: (a) bila laporan memang deliverable repo — biarkan, tapi review/redaksi isi sebelum commit; (b) bila hanya artefak audit lokal — tambah `reports/` ke `.gitignore`. Jangan commit laporan mentah tanpa review. |
| F5 | Higiene Python tambahan belum terdaftar (`.mypy_cache/`, `.ruff_cache/`, `.coverage`, `htmlcov/`, `.tox/`, `.idea/`, `.vscode/`) | Tidak ada di `.gitignore` | **INFO (opsional)** | Boleh ditambah bila tool tersebut dipakai; tidak ada risiko secret dari celah ini saat ini. |

Catatan: pola `browser_profiles/*` sudah cukup (mengabaikan direktori anak beserta isinya), dan `.env.example` aman karena pola lama exact `.env` tidak cocok dengannya — bila F1 diterapkan dengan `.env*`, pengecualian `!.env.example` wajib ditambah agar contoh tetap ter-track.

## 6. Tabel severity (ringkas)

| ID | Area | Temuan | Severity |
|---|---|---|---|
| S1 | Secrets di source ter-track | Tidak ada hardcoded token/API key riil; satu-satunya hit test adalah dummy `tests/test_telegram_format.py:351` | INFO |
| S2 | `.env` lokal | Token ada di `.env:1` (len 46, ber-`:`), file ignored + tidak ter-track + tidak pernah ter-commit | INFO |
| S3 | Git history | Tidak ada `.env`/DB/log/isi profil yang pernah ter-track | INFO |
| S4 | py_compile | 24/24 file proyek lolos | INFO |
| S5 | Import smoke | 16/16 modul utama lolos, nol koneksi jaringan saat import | INFO |
| F1 | `.gitignore` | Varian `.env.local`/`.env.bak` tidak ter-ignore | MEDIUM (preventif) |
| F2 | `.gitignore` | `*.log` global tidak ter-cover (hanya `logs/*`) | LOW |
| F3 | `.gitignore` | Sidecar SQLite `-wal/-shm/-journal` tidak ter-cover | LOW |
| F4 | `reports/` | Tidak di-ignore; untracked — perlu keputusan sadar sebelum commit | INFO |
| F5 | `.gitignore` | Cache tool Python opsional belum terdaftar | INFO |

**Tidak ada temuan CRITICAL atau HIGH.**

## 7. Verdict akhir

**PASS WITH FINDINGS.** Scan statis bersih dari kebocoran secret: tidak ada token/API key hardcoded di source ter-track, `.env` tidak ter-track dan tidak pernah masuk history, artefak berat/sensitif (DB 36 KB, `browser_profiles/` 764M, log, `.venv/` 165M) semuanya ter-ignore, `py_compile` 24/24 dan import smoke 16/16 lolos tanpa jaringan.

Satu-satunya perbaikan yang direkomendasikan sebelum commit berikutnya adalah pengerasan `.gitignore` F1 (MEDIUM preventif: `.env*` + `!.env.example`), disusul F2/F3 (LOW). Tidak diperlukan rotasi token berdasarkan temuan ini, karena tidak ada bukti token pernah ter-commit/terekspos di repo.
