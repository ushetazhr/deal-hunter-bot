# LAPORAN MASTER — Brutal Non-Destructive Testing
## Deal-Hunter Bot (`deal-hunter-bot`)

- **Tanggal:** 2026-12-13, sesi testing 19:12–19:27 WIB
- **Metode:** 12 tester paralel (subagent), tiap tester menulis laporan sendiri (`tester-01` s.d. `tester-12`), laporan ini konsolidasi + verifikasi silang oleh koordinator
- **Guardrail yang dijaga semua tester:** bot live PID 3440/31580 tidak disentuh/dikill/restart (terverifikasi tetap hidup dgn CreationDate sama 19:06:49 di akhir sesi) · DB asli read-only (semua tulis ke copy di scratch) · tanpa `getUpdates` (tidak mencuri update dari poller) · tanpa edit source · tanpa commit · tanpa mencetak secret (hanya format-check) · jaringan Telegram asli hanya Tester-09 (maks 3 `sendMessage` probe)

## Verdict keseluruhan: **PASS dengan 3 temuan HIGH** (semua *fail-soft hilang*: satu item rusak dapat menggugurkan satu siklus penuh)

Fondasi sehat: 86/86 unit test hijau · auth C2 kedap (foreign chat silent-ignore total) · DB integrity `ok` · tidak ada secret ter-track git · bot live single-poller, 0 error sejak restart 19:06:51, cycle sehat · 2.940 iterasi stress offline 0 exception · live API Telegram OK (commands termasuk `/filter`).

## Tabel verdict per tester

| Tester | Area | Verdict | Temuan teratas |
|---|---|---|---|
| 01 | Unit suite | ✅ PASS | 86/86 pass; 2 LOW (warning asyncio-mark redundan; 4 test scraper lambat ~3s karena `sleep` produksi) |
| 02 | Static & secrets | ✅ PASS WITH FINDINGS | `py_compile` 24/24; import 16/16 offline; **0 secret ter-track** — MEDIUM preventif `.gitignore` belum cover `.env.local`/`.env.bak` |
| 03 | DB integrity (copy) | ✅ PASS WITH OBSERVATIONS | `integrity_check`=ok; kolom `image_url`/`raw_description` ada; `listings=0` baris (lihat catatan); 2 LOW (tanpa index `discovered_at`, FK vakum) |
| 04 | Format fuzz HTML | ❌ FAIL bersyarat | 2 MEDIUM: URL ≥754 char → anchor terpotong → kartu ditolak Telegram; field `platform` tidak di-escape (`alerts.py:170`) — keduanya belum reachable dari scraper nyata |
| 05 | C2 auth & abuse | ✅ PASS with notes | Foreign chat: **nol reply/nol exception/nol tulis DB** untuk semua command+callback; 8 LOW/INFO (overflow int64 callback, reply>4096, sufiks `@BotName`, tanpa global error handler) |
| 06 | Callback & filter | ✅ PASS | 22 callback × 27 langkah toggle 0 crash; isolasi antar-chat PASS; 5 LOW (tanpa whitelist nilai → state bisa diisi sampah) |
| 07 | Alert resilience | ❌ FAIL | **HIGH: `send_message` raise → exception propagate keluar `send_deal_alert` → loop `main.py:150` abort, sisa listing siklus itu tidak terkirim** · MEDIUM truncate URL (koroborasi T04) · LOW tanpa timeout internal |
| 08 | Scraper fuzz offline | ❌ FAIL dengan catatan | **2 HIGH** (Shopee harga NaN/inf/10\*\*400 bunuh seluruh scan; 1 kartu FB detached bunuh seluruh scan) · 3 MEDIUM (judul/lokasi FB ter-rotate; judul Threads=username; harga int Shopee salah skala 1000×) · 5 LOW · 3 INFO |
| 09 | Live smoke Telegram | ✅ PASS | `@AscenvyBot`, webhook kosong (polling benar), 9 commands incl. `/filter`, 3 probe terkirim (id 77–79); 1 LOW latensi `getWebhookInfo` 11,1s (transient) |
| 10 | Process & log | ✅ PASS HEALTHY | Single poller (launcher+child), 0 ERROR/Traceback/Conflict sejak restart, 4/4 cycle started↔finished (~47s), `bot.pid` valid |
| 11 | Config/env/scripts | ✅ PASS with MEDIUM | `.env` format benar & ignored; commands terdaftar sebelum polling ✅ · **MEDIUM: `stop_bot.ps1` kill by PID-file tanpa verifikasi command-line; `start_bot.ps1` bisa spawn dobel poller untuk bot via task/manual** |
| 12 | Stress offline | ✅ PASS | 2.940 iterasi 0 exception/hang; format mean 0,085ms; handler mean 0,033ms; 2 LOW/INFO concurrency (last-writer-wins, aman di GIL) |

## Temuan HIGH (perbaiki pertama)

| # | Temuan | Lokasi | Dampak |
|---|---|---|---|
| H-1 | `send_message` gagal → exception propagate; tidak ada try per-listing | `bot/alerts.py::send_deal_alert` + loop `main.py:150` | Satu kirim gagal (rate-limit/jaringan) → seluruh sisa alert siklus itu hilang |
| H-2 | Harga item `NaN`/`Infinity`/`10**400` → `ValueError`/`OverflowError` di `_to_listing`, `search()` raise | `scrapers/shopee.py` (json.loads terima literal `NaN` default) | **Satu item rusak membunuh seluruh hasil scan Shopee** |
| H-3 | Satu kartu Facebook detached (`inner_text()` gagal) tanpa guard per-kartu | `scrapers/facebook.py` | **Seluruh scan Facebook `[]`** |

## Temuan MEDIUM

| # | Temuan | Lokasi |
|---|---|---|
| M-1 | URL ≥~750 char: hard-slice `text[:1000]` memotong di tengah `<a href>` → HTML invalid, kartu ditolak *(ditemukan independen oleh T04 & T07)* | `bot/alerts.py:202` |
| M-2 | Field `platform` satu-satunya yang tidak di-escape di kartu (`<b>evil</b>` lolos mentah, `&` bare) — belum reachable (semua scraper hardcode literal) | `bot/alerts.py:170` |
| M-3 | Judul/lokasi Facebook ter-rotate: `title=lines[-1]`, `location=lines[1]` pada kartu `[harga, judul, lokasi]` → judul jadi lokasi | `scrapers/facebook.py` |
| M-4 | Judul Threads = username baris pertama, bukan isi posting | `scrapers/threads.py` (ekstraksi inline di `search()`) |
| M-5 | Harga int mentah Shopee di luar band heuristik salah skala 1000× (`1500000→15`, `99999→99999` diskontinu); string numerik tidak diskala; negatif jadi positif | `scrapers/shopee.py` |
| M-6 | `.gitignore`: varian `.env.local`/`.env.bak` tidak ter-ignore (preventif, belum ada kebocoran) | `.gitignore` |
| M-7 | `stop_bot.ps1` target hanya dari PID-file tanpa verifikasi command-line (risiko salah-kill saat PID reuse; bot yatim tak tersentuh); `start_bot.ps1` guard PID-file saja → risiko dobel poller | `scripts/start_bot.ps1`, `scripts/stop_bot.ps1` |

## LOW/INFO (ringkas — detail di laporan per tester)

- **Format/alerts:** `price` string → `ValueError` fail-fast (aman, semua scraper coerce int) · batas caption dihitung per code-point, Telegram per UTF-16 (emoji astral worst-case 1157>1024) · tanpa timeout internal di `send_*`
- **C2/filter:** callback `delete:` 30-digit → `OverflowError` tanpa toast · arg raksasa → reply >4096 ditolak Telegram · sufiks `@BotName` mencemari nama Rule · `block::Seller` (platform kosong) diterima · `_apply_filter_action` tanpa whitelist (`platform="garbage"`dst.) · `value=="reset"` di field apa pun = reset total · fallback `chat_id=None` menulis bucket pemilik · callback >64 byte diterima
- **Scraper:** `image_url` sampah dari non-string · entitas `&amp;` tak di-unescape (3 platform) · `itemid=0` dibuang senyap · duplikat Shopee lolos `search()` (tertahan PK) · skema `HTTP://`/`//cdn` dirusak · testability: ekstraksi Threads inline tak bisa diuji parsial; tak ada parser HTML-string
- **DB:** tanpa index `listings(discovered_at)`; FK vakum (`rule_id` tak terproteksi) — tak terasa di 0 baris
- **Static/config:** `*.log` global & sidecar `-wal/-shm` belum ter-ignore · `aiohttp` yatim di requirements · `setup_autostart.ps1` argument tanpa quoting & tak menulis `bot.pid`
- **Tests:** 12 warning `PytestWarning` asyncio-mark redundan · 4 test scraper menyentuh `asyncio.sleep` produksi (~87% waktu suite)
- **Live:** latensi `getWebhookInfo` 11,1s (LOW, transient)

## Catatan koordinator (di luar temuan tester)

1. **DB produksi `listings=0` baris** padahal scan cycle sehat berjalan (T03 vs T10) — bot belum pernah meng-insert listing (hasil scan selalu kosong/dedupe?), atau DB baru saja direset. Layak dicek owner, bukan kerusakan.
2. **Koroborasi:** bug truncate-URL ditemukan dua tester independen (T04+T07) — kepercayaan tinggi.
3. Semua tester menegaskan source tidak diubah; status git `M` pada 8 file + 1 test baru adalah pekerjaan sesi sebelumnya (preview format + help/filter), bukan dari sesi testing.

## Rekomendasi urutan perbaikan

1. **H-1** — bungkus kirim per-listing di try/except (+ try per-listing di loop `main.py`): satu alert gagal ≠ siklus mati
2. **H-2/H-3** — guard per-item di `_to_listing`/loop kartu FB: item rusak di-skip + di-log, scan lanjut
3. **M-1/M-2** — cap URL sebelum slice & escape `platform` (2 baris, murah)
4. **M-3/M-4/M-5** — perbaiki mapping field FB/Threads & skala harga int Shopee
5. **M-6/M-7** — `.gitignore` `.env*`, verifikasi command-line di start/stop scripts
6. LOW batch menyusul (whitelist filter, index DB, cleanup warning test)

## Rincian per tester

`reports/testing-2026-12-13/tester-01-unit-suite.md` … `tester-12-stress.md` (12 file, ~150KB total) — berisi tabel kasus, severity, dan command reproduksi persis per area.
