# TESTER-10 — Process & Log Health (read-only)

- **Proyek:** `deal-hunter-bot`
- **Waktu uji:** 2026-12-13 19:13–19:15 WIB (snapshot final 19:14:37 / 19:15:24)
- **Restart terakhir (batas hitung):** 2026-12-13 **19:06:51** — log line 8335 `Telegram C2 polling started` (line 8334: `Database initialised …` 19:06:50,633)
- **Metode:** read-only total — PowerShell `Get-CimInstance Win32_Process` / `Get-Process`, `stat`/`grep`, probe hitung dengan `.venv/Scripts/python.exe`. Tidak ada getUpdates, tidak ada Telegram, tidak kill/restart/edit bot. Satu-satunya penulisan: laporan ini.

## Verdict: ✅ PASS — HEALTHY

Bot live sebagai **satu** poller (pasangan launcher+child), **nol error sejak restart 19:06:51**, scan cycle sehat berpasangan started/finished, log fresh, `bot.pid` valid (tidak stale). Tidak ada temuan severity HIGH/CRITICAL.

---

## 1. Verifikasi proses (command-line + RAM + uptime)

Snapshot final 2026-12-13 19:14:37 WIB:

| PID | Name | WS (RAM) | PM | CPU | Start | Uptime | Parent | CommandLine |
|-----|------|----------|-----|-----|-------|--------|--------|-------------|
| 3440 | `pythonw.exe` | 0,9 MB* | 1,9 MB | 0,03 s | 19:06:49 | 7,8 mnt | 20804 | `"…\.venv\Scripts\pythonw.exe" "…\deal-hunter-bot\main.py"` |
| 31580 | `pythonw3.13.exe` | 38,9 MB* | 61,9 MB | 4,16 s | 19:06:49 | 7,8 mnt | **3440** | `"…\.venv\Scripts\pythonw.exe" "…\deal-hunter-bot\main.py"` |

\* WS Windows berfluktuasi antar-snapshot (trimming working-set): PID 3440 teramati 0,9–7,7 MB; PID 31580 teramati 37,6–53,2 MB. PM stabil (1,9 MB + ±62 MB). Total footprint kecil (±64 MB private), CPU child hanya 4,16 s dalam 7,8 menit — tidak ada gejala spin/leak.

Interpretasi: 3440 = launcher stub `.venv\Scripts\pythonw.exe` (WS kecil, CPU ~0), 31580 = interpreter nyata `pythonw3.13` anaknya (berdasarkan `ParentProcessId=3440` dan path interpreter sistem Windows). Keduanya command-line identik menjalankan `main.py` proyek ini.

## 2. Single-poller check — ✅ PASS

Filter seluruh proses `python*` dengan `CommandLine` mengandung path proyek, lalu dipersempit ke `main.py`:

- Hanya **2 proses** menjalankan `…\deal-hunter-bot\main.py`: PID 3440 dan 31580 — dan keduanya **satu pohon induk→anak**, bukan dua poller independen.
- Tidak ada proses python `main.py` lain dari path ini. **Tidak ada duplikasi poller.**

Catatan (INFO): selama uji sempat terlihat proses venv yang sama dari tester lain — `tester09_smoke.py` (PID 38672/17172, ±19:14) dan `pytest tests/test_core.py -q` (PID 31224/71388, 19:14:39). Keduanya **bukan** `main.py`/poller bot; filter naif "python + path proyek" akan salah menghitung verifikasi ini. Filter yang benar adalah command-line `main.py`.

## 3. Log `logs/app_2026-12-13.log` — error sejak restart vs sebelum restart

File: 814.337 byte pada snapshot 19:15:24 (sedang tumbuh), 8.415 baris saat hitung akhir, dibuat 2026-12-13 00:03:10.

| Bucket | Baris | ERROR | Traceback | Conflict | WARNING | CRITICAL |
|--------|-------|-------|-----------|----------|---------|----------|
| **Sebelum** < 19:06:51 | 8.334 | **3** | **3** | 0 | 0 | 0 |
| **Sesudah** ≥ 19:06:51 | 81 | **0** | **0** | **0** | **0** | **0** |

- **Sesudah restart: bersih total** — 0 ERROR, 0 Traceback, 0 "Conflict" (termasuk case-insensitive; cek "409" juga 0). Tidak ada indikasi konflik getUpdates/poller ganda.
- **Sebelum restart: hanya 3 error, semuanya pukul 00:45:36** (awal hari, jauh sebelum restart):
  - `Scraper threads failed for keyword 'samsung s22 plus'` ×1
  - `Scraper shopee failed for keyword 'samsung s22+'` / `'samsung s22 plus'` ×2
  - Ketiganya `playwright._impl._errors.TargetClosedError: BrowserContext.new_page: Target page, context or browser has been closed` — race browser-context tertutup pada cycle pertama sesi 00:45. Tidak berulang sesudahnya sepanjang hari, dan **nol** kemunculan ulang setelah restart 19:06:51.
- False-positive terkontrol: 7 kemunculan substring `409` sebelum restart ternyata timestamp milidetik `,409`, bukan HTTP 409.
- Konteks pra-restart lain (bukan error): pukul 18:38–19:05 cycle berjalan dengan `0 active rule(s)` durasi 0,0 s; setelah restart kembali `1 active rule(s)`. Mulai/finish pra-restart 473/471 (selisih 2 = cycle terputus oleh restart 18:05 & 19:06), wajar.

## 4. Scan cycle sehat? — ✅ YA

Sesudah restart, started/finished berpasangan sempurna (**4 start / 4 finish**, tidak ada cycle menggantung):

| # | Started | Finished | Durasi | Hasil |
|---|---------|----------|--------|-------|
| 1 | 19:06:51,797 | 19:07:42,368 | 50,6 s | 0 found, 0 new |
| 2 | 19:09:12,375 | 19:09:54,416 | 42,0 s | 0 found, 0 new |
| 3 | 19:11:24,427 | 19:12:07,922 | 43,5 s | 0 found, 0 new |
| 4 | 19:13:37,941 | 19:14:30,079 | 52,1 s | 0 found, 0 new |

- Rata-rata durasi **47,1 s** (min 42,0 – max 52,1). Pra-restart rata-rata 38,3 s (n=471, min 0,0 – max 70,6) — tidak ada lonjakan durasi pasca-restart.
- Ritme start-to-start ±2,2 menit = durasi scan (±45 s) + `SCAN_INTERVAL_SECONDS=90` di `main.py` (± jeda polling). Konsisten.
- Setiap cycle lengkap 5 scraper × 2 keyword (`samsung s22+`, `samsung s22 plus`): olx, tokopedia, facebook, threads, shopee — masing-masing ter-log per sumber (1–9 s, 0 listing). Tidak ada scraper yang hilang/hang.

## 5. Freshness log — ✅ FRESH

- Snapshot 19:14:12: `LastWriteTime` log 19:14:08 (selisih 4 dtk).
- Snapshot 19:15:24: `LastWriteTime` 19:14:30 (selisih 54 dtk) — ini **normal**: selesai cycle ke-4 pukul 19:14:30 lalu bot tidur 90 dtk sebelum cycle berikutnya (±19:16:00). Bukan kelambatan/stale.
- Isi tail selalu bertambah antar-snapshot (812.384 → 814.337 byte selama uji).

## 6. `logs/bot.pid` vs proses aktual — ✅ VALID, tidak stale

- Isi: `3440\r` (6 byte), `LastWriteTime` 2026-12-13 19:06:49 — sama dengan `StartTime` PID 3440.
- PID 3440 hidup dan adalah akar pohon bot (launcher `.venv pythonw` → child 31580). File ditulis oleh `scripts/start_bot.ps1` (`$proc.Id | Set-Content logs\bot.pid`); `main.py` sendiri tidak menulis pid-file (terverifikasi via grep — tidak ada `bot.pid`/`getpid` di kode proyek di luar `.venv`).
- Semantik guard di `start_bot.ps1` memeriksa PID tercatat masih proses python hidup → menolak start duplikat. Karena `bot.pid`=3440 hidup, guard aktif benar. (Catatan INFO: yang tercatat adalah PID launcher, bukan child pelaksana 31580; `stop_bot.ps1` memang men-kill seluruh descendant tree, jadi konsisten.)

---

## Temuan per severity

| Severity | Temuan |
|----------|--------|
| CRITICAL | — tidak ada |
| HIGH | — tidak ada |
| MEDIUM | — tidak ada |
| LOW | 3× `TargetClosedError` Playwright pukul 00:45:36 (sesi lama; nol setelah restart). Pantau saja; tidak ada tindakan dari tester ini. |
| INFO | WS kedua PID berfluktuasi antar-snapshot (normal Windows). Proses tester lain (smoke/pytest) sempat memakai venv yang sama — filter poller harus pakai `main.py`. `bot.pid` menunjuk launcher 3440, bukan child 31580. |

## Kesimpulan

**PASS / HEALTHY.** Sejak restart 19:06:51 bot berjalan sebagai satu poller (3440→31580, start 19:06:49, RAM kecil, uptime bertambah), log tanpa satu pun ERROR/Traceback/Conflict, empat scan cycle selesai berpasangan (42–52 s), log fresh <1 menit, dan `logs/bot.pid` cocok dengan proses aktual. Tidak diperlukan intervensi; proses tidak disentuh selama pengujian.
