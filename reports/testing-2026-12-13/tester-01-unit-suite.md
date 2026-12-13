# Tester-01 — Unit Suite Brutal (pytest full / per-file / durations)

- **Proyek:** `deal-hunter-bot`
- **Tanggal run:** 2026-12-13 19:14–19:16 +07:00 (SE Asia Standard Time)
- **Interpreter:** `.venv/Scripts/python.exe` → Python 3.13.14
- **pytest:** 9.2.0 · **pytest-asyncio:** 1.5.0 · **python-telegram-bot:** 22.8
- **Config (`pytest.ini`):** `asyncio_mode = auto`, `asyncio_default_fixture_loop_scope = function`, `testpaths = tests`
- **Aturan dipatuhi:** bot live PID 3440 (`pythonw`) + 31580 tidak disentuh/restart/kill (terverifikasi masih hidup setelah semua run); tidak ada `getUpdates`; tidak ada kirim pesan Telegram (test Telegram pakai `FakeBot`); tidak edit source code; tidak `git commit`; DB asli hanya dibaca (copy ke scratch + koneksi `mode=ro`).

---

## 1. Ringkasan Eksekutif

**86 passed, 0 failed, 0 error, 0 skipped, 0 xfailed — 12 warnings.**

Suite bersih secara fungsional di ketiga mode eksekusi (full, per-file, durations). Satu-satunya warning adalah keluarga yang sama: mark `@pytest.mark.asyncio` yang redundan pada test sinkron di `tests/test_telegram_help_filter.py`. Tidak ada temuan critical/high. Waktu suite didominasi 4 test scraper yang menjalankan `asyncio.sleep(2)` produksi nyata (~87% waktu suite) — lambat tapi stabil, bukan flaky saat tiga kali run berturut-turut.

---

## 2. Hasil per-File

Durasi = waktu internal pytest (`N passed in X.XXs`), bukan wall-clock proses.

| File | Passed | Failed | Error | Skipped | Warnings | Durasi pytest | Exit |
|---|---|---|---|---|---|---|---|
| `tests/test_browser_manager.py` | 3 | 0 | 0 | 0 | 0 | 0.36s | 0 |
| `tests/test_core.py` | 39 | 0 | 0 | 0 | 0 | 7.47s | 0 |
| `tests/test_scrapers_browser.py` | 4 | 0 | 0 | 0 | 0 | 6.70s | 0 |
| `tests/test_telegram_format.py` | 21 | 0 | 0 | 0 | 0 | 0.89s | 0 |
| `tests/test_telegram_help_filter.py` | 19 | 0 | 0 | 0 | 12 | 0.59s | 0 |
| **TOTAL (full suite)** | **86** | **0** | **0** | **0** | **12** | **16.92s** (run pertama) | **0** |

Jumlah per-file (3+39+4+21+19 = 86) cocok persis dengan `--collect-only`: `86 tests collected in 0.71s`. Tidak ada test hilang/tersembunyi.

Catatan: total durasi per-file (16.01s) < full-suite (16.92s) karena overhead import per-proses dihitung berulang pada mode per-file — wajar, bukan anomali.

### Run full-suite (3×, semua exit 0, semua 86 passed)

| Run | Command ringkas | Hasil |
|---|---|---|
| 1 | `pytest tests/ -q -p no:cacheprovider` | `86 passed, 12 warnings in 16.92s` |
| 2 | `… --durations=10` | `86 passed, 12 warnings in 14.26s` |
| 3 | `… --durations=0` (semua durasi) | `86 passed` (12 warnings, sama) |

---

## 3. `--durations=10` — 10 Terlambat

Dari run `--durations=10` (suite 14.26s):

| # | Durasi | Fase | Test |
|---|---|---|---|
| 1 | 3.26s | call | `test_core.py::test_olx_public_search_does_not_require_login` |
| 2 | 3.08s | call | `test_scrapers_browser.py::test_olx_search_uses_browser_manager_and_parses_response` |
| 3 | 3.04s | call | `test_scrapers_browser.py::test_tokopedia_search_uses_browser_manager_and_parses_response` |
| 4 | 3.01s | call | `test_core.py::test_tokopedia_public_search_does_not_require_login` |
| 5 | 0.81s | call | `test_telegram_format.py::test_build_application_registers_commands_and_menu_callback` |
| 6 | 0.08s | call | `test_telegram_help_filter.py::test_db_migration_adds_columns_to_old_schema` |
| 7 | 0.04s | setup | `test_core.py::test_database_seeds_default_rule` |
| 8 | 0.04s | call | `test_telegram_help_filter.py::test_db_persists_image_and_description` |
| 9 | 0.03s | setup | `test_core.py::test_database_blocked_seller_integration` |
| 10 | 0.03s | setup | `test_core.py::test_database_worker_health_upsert` |

**Akar penyebab 4 test teratas (~12.4s ≈ 87% suite):** fake page (`FakePage`/`_FakePage`) tetap melewati jalur produksi `OlxScraper.search()` / `TokopediaScraper.search()`, yang berisi `await asyncio.sleep(random.uniform(0.5, 2.0))` (`scrapers/olx.py:40`, `scrapers/tokopedia.py:42`) dan `await asyncio.sleep(2)` (`scrapers/olx.py:69`, `scrapers/tokopedia.py:77`). Jadi tiap test scraper membayar ~2.5–3.7s real-time. Run `--durations=0` menegaskan pola sama (2.67–3.37s untuk empat test itu; semua test lain ≤0.05s kecuali `test_build_application…` 0.80s). Ini bukan network — payload fake, offline — melainkan sleep produksi yang ikut tereksekusi di test.

---

## 4. Warning List (12) & Makna

Semua 12 warning identik jenisnya (`PytestWarning` dari pytest-asyncio), hanya beda test. Pesan persis:

> `The test <Function …> is marked with '@pytest.mark.asyncio' but it is not an async function. Please remove the asyncio mark.`

**Sebab tunggal:** `tests/test_telegram_help_filter.py:18` berisi `pytestmark = pytest.mark.asyncio` (berlaku ke seluruh file), sementara `pytest.ini` sudah `asyncio_mode = auto` — mark itu redundan untuk test async dan salah tempat untuk test sinkron.

| # | Test (semua di `tests/test_telegram_help_filter.py`) | Baris `def` |
|---|---|---|
| 1 | `test_summarize_extracts_minus_sein_inter_and_battery` | 43 |
| 2 | `test_summarize_no_minus_and_resmi` | 58 |
| 3 | `test_summarize_falls_back_to_title_when_no_description` | 67 |
| 4 | `test_format_deal_alert_includes_summary_block` | 73 |
| 5 | `test_format_deal_alert_without_description_has_no_summary_block` | 84 |
| 6 | `test_help_pages_are_clearer_and_cover_filter` | 95 |
| 7 | `test_bot_commands_include_filter` | 113 |
| 8 | `test_main_menu_has_filter_and_help_pages_buttons` | 118 |
| 9 | `test_session_filter_defaults_and_toggle` | 135 |
| 10 | `test_filter_only_keeps_matching_recent_rows` | 152 |
| 11 | `test_render_filter_page_shows_current_state` | 170 |
| 12 | `test_shopee_extracts_image_url` | 385 |

Warning yang sama muncul identik pada run full-suite, run per-file `test_telegram_help_filter.py`, dan run `--durations`. Tidak ada warning lain (tidak ada `DeprecationWarning`, `RuntimeWarning` coroutine tak pernah di-await, dsb.) di file mana pun. **Makna praktis:** warning-only hari ini — test tetap jalan & pass — tapi menandakan hygiene mark yang salah; bila kelak `filterwarnings = error` ditambahkan atau pytest-asyncio menaikkan levelnya, 12 test ini bisa berubah jadi error koleksi. Perbaikan yang benar (tidak dilakukan Tester-01 sesuai aturan): hapus `pytestmark` baris 18 (mode `auto` sudah menangani test async), atau tandai 12 test sinkron itu tanpa mark.

---

## 5. Temuan per Severity

### Critical — tidak ada
Tidak ada failure/error. Suite 86/86 pass tiga kali berturut-turut (full, per-file, durations).

### High — tidak ada
Tidak ada kegagalan, tidak ada test yang menyentuh DB asli / Telegram asli / network (terverifikasi di §6).

### Medium — tidak ada

### Low

| ID | Temuan | Bukti | Rekomendasi (untuk pemilik kode) |
|---|---|---|---|
| L-01 | 12 `PytestWarning` mark asyncio redundan pada test sinkron (satu sebab: `pytestmark` file-level) | §4; `tests/test_telegram_help_filter.py:18` vs `asyncio_mode = auto` | Hapus `pytestmark` baris 18; biarkan `asyncio_mode=auto`. Verifikasi ulang: target 0 warnings. |
| L-02 | 4 test scraper ≈3s masing-masing karena `asyncio.sleep` produksi tereksekusi terhadap fake page | §3; `scrapers/olx.py:40,69`, `scrapers/tokopedia.py:42,77` | Di test, monkeypatch sleep/delay (mis. injeksi `sleep` no-op) agar suite turun dari ~15s ke ~2–3s dan deterministik (tidak lagi bergantung rentang acak 0.5–2.0s). Jangan ubah perilaku produksi demi test. |

### Info

| ID | Temuan |
|---|---|
| I-01 | Coverage koleksi lengkap: 86 test terkoleksi = 86 ter-run; 0 skipped/xfailed/error di semua mode — tidak ada test yang diam-diam dilewati. |
| I-02 | Isolasi DB terverifikasi: fixture DB memakai `tmp_path / "test.db"` (`tests/test_core.py:179-180`), `tmp_path / "t.db"` & `tmp_path / "old.db"` (`tests/test_telegram_help_filter.py:338,359`); logger test memakai `tmp_path / "logs"` (`tests/test_core.py:313`). Hitungan baris DB asli identik sebelum/sesudah semua run (mode `ro`): `rules=1, listings=0, blocked_sellers=0, worker_health=5`. Hash/mtime `deal_hunter.db` berubah selama jendela run — konsisten dengan bot live yang sedang polling & menulis (PID 3440/31580), bukan efek test. |
| I-03 | Isolasi Telegram terverifikasi: test memakai `FakeBot`/`FakeCommandBot` dengan `send_message` tiruan (`tests/test_telegram_format.py:75,262…`); tidak ditemukan pemanggilan `getUpdates`/Bot token asli di `tests/`. |
| I-04 | `test_build_application_registers_commands_and_menu_callback` 0.81s adalah outlier terbesar di luar scraper — masih jauh di bawah ambang masalah; pantau saja bila suite bertambah besar. |
| I-05 | Mark `@pytest.mark.asyncio` eksplisit per-test di `test_core.py`/`test_browser_manager.py`/`test_scrapers_browser.py` juga redundan di bawah `asyncio_mode = auto`, tetapi tidak menimbulkan warning (memang test async). Konsistensi gaya saja. |

---

## 6. Kepatuhan Guardrail (bukti)

- **Bot live aman:** sebelum run terkonfirmasi `pythonw.exe PID 3440` (`…\.venv\Scripts\pythonw.exe`) + `pythonw3.13.exe PID 31580`; tidak ada perintah kill/restart yang dijalankan Tester-01 kapan pun.
- **DB asli read-only:** sebelum run, `deal_hunter.db` dicopy ke scratch `…\cache\scratch\tester01\deal_hunter_before.db`; pembacaan isi dilakukan dengan `sqlite3.connect("file:…?mode=ro", uri=True)`. Tidak ada test yang membuka DB asli (semua `tmp_path`, §I-02).
- **Tanpa Telegram keluar:** tidak ada `getUpdates`, tidak ada send; hanya suite offline dengan fake bot.
- **Tanpa edit source / tanpa commit:** satu-satunya file baru dari Tester-01 adalah laporan ini (+ artefak run di scratch di luar repo). `git status` menunjukkan perubahan pre-existing di working tree (bukan dari Tester-01) dan `reports/` yang memang belum ter-track.

---

## 7. Reproduksi — Command Persis

Jalankan dari dir proyek (bash/git-bash; path Python format `C:/…`/`D:/…` untuk argumen tool native bila perlu):

```bash
cd "deal-hunter-bot"

# (1) Full suite
.venv/Scripts/python.exe -m pytest tests/ -q -p no:cacheprovider
# → 86 passed, 12 warnings in 16.92s   (exit 0)

# (2) Per-file, satu-satu
.venv/Scripts/python.exe -m pytest tests/test_browser_manager.py -q -p no:cacheprovider
# → 3 passed in 0.36s
.venv/Scripts/python.exe -m pytest tests/test_core.py -q -p no:cacheprovider
# → 39 passed in 7.47s
.venv/Scripts/python.exe -m pytest tests/test_scrapers_browser.py -q -p no:cacheprovider
# → 4 passed in 6.70s
.venv/Scripts/python.exe -m pytest tests/test_telegram_format.py -q -p no:cacheprovider
# → 21 passed in 0.89s
.venv/Scripts/python.exe -m pytest tests/test_telegram_help_filter.py -q -p no:cacheprovider
# → 19 passed, 12 warnings in 0.59s

# (3) Durations
.venv/Scripts/python.exe -m pytest tests/ -q -p no:cacheprovider --durations=10
# → slowest-10 seperti §3; 86 passed, 12 warnings in 14.26s

# (bonus) Semua durasi + hitung koleksi
.venv/Scripts/python.exe -m pytest tests/ -q -p no:cacheprovider --durations=0
.venv/Scripts/python.exe -m pytest --collect-only -q -p no:cacheprovider
# → 86 tests collected in 0.71s
```

---

## 8. Verdict Area Tester-01

# ✅ PASS

86/86 test pass di full-suite, per-file, dan `--durations`; 0 failed/error/skipped; exit code 0 di semua run. Dua temuan Low (warning mark asyncio redundan; sleep produksi membuat 4 test scraper lambat) tidak menggugurkan area ini. **Tidak ada temuan Critical/High/Medium.**
