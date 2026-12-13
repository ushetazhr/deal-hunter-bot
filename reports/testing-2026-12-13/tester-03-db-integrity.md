# TESTER-03 — Database Integrity (copy, read-only)

- **Proyek:** `deal-hunter-bot`
- **DB asli:** `deal_hunter.db` (bot live PID 3440 — tidak dibuka untuk tulis, tidak di-lock lama)
- **Metode:** file disalin (`cp`) ke scratch `…/cache/scratch/dbtest-03/` dan snapshot kedua `.../dbtest-03b/`; semua query pada copy dengan URI `mode=ro`. Tidak ada `-wal`/`-shm`/`-journal` di source saat copy. Tidak ada getUpdates, tidak ada kirim Telegram, tidak ada edit source/DB asli, tidak ada commit.
- **Waktu uji (lokal):** 2026-12-13 ~19:12–19:14 +07:00

## Verdict ringkas

| Aspek | Hasil |
|---|---|
| `PRAGMA integrity_check` / `quick_check` | **PASS** — `ok` di kedua snapshot |
| `PRAGMA foreign_key_check` | **PASS (vakum)** — `[]`, lihat temuan LOW-2 |
| Kolom `image_url` & `raw_description` di `listings` | **PASS — ada** |
| Isi/time sampling `listings` | **TIDAK DAPAT DIVERIFIKASI** — tabel kosong (0 baris) |
| **Overall** | **PASS WITH OBSERVATIONS** — tidak ada kerusakan DB; tidak ada temuan HIGH/CRITICAL |

## 1. Ukuran file + timestamp

- Asli: **36.864 byte** (36K), page_size 4096 × page_count 9.
- Modify terakhir teramati saat uji: `2026-12-13 19:14:30 +0700` (mtime maju terus selama uji — bot live aktif menulis).
- Copy snapshot-2 SHA256: `c839affc0f96ed0c5afeb5105c798e99c9a49861aa5bee979ea10010c5cd0e15`. Hash file asli yang diambil terpisah berbeda — wajar, karena bot tetap menulis di antaranya (bukan bukti korupsi; kedua copy lolos `integrity_check`).

## 2. Integrity check

- `PRAGMA integrity_check` → `ok` (snapshot 1 & 2)
- `PRAGMA quick_check` → `ok`
- `PRAGMA foreign_key_check` → `[]` (kosong)
- `journal_mode=delete` (bukan WAL), `encoding=UTF-8`, `user_version=0`, `application_id=0`

## 3. Skema — `listings` punya `image_url` & `raw_description`: YA

Tabel (4 user + 1 internal): `blocked_sellers`, `listings`, `rules`, `worker_health`, `sqlite_sequence`.

`PRAGMA table_info(listings)` — 12 kolom:

| # | Kolom | Tipe | PK | Default |
|---|---|---|---|---|
| 1 | `unique_key` | TEXT | 1 | — |
| 2 | `platform` | TEXT | 0 | — |
| 3 | `rule_id` | INTEGER | 0 | — |
| 4 | `rule_name` | TEXT | 0 | — |
| 5 | `title` | TEXT | 0 | — |
| 6 | `price` | INTEGER | 0 | — |
| 7 | `location` | TEXT | 0 | — |
| 8 | `seller_name` | TEXT | 0 | — |
| 9 | `url` | TEXT | 0 | — |
| **10** | **`image_url`** | **TEXT** | 0 | `''` |
| **11** | **`raw_description`** | **TEXT** | 0 | `''` |
| 12 | `discovered_at` | TEXT | 0 | — |

Sesuai `SCHEMA` di `core/database.py:27-40`, plus migrasi idempotent `_migrate_listings_columns()` (`core/database.py:114-124`) yang menambah kolom bila DB lama belum punya. `add_listing()` (`core/database.py:260-290`) menulis `str(listing.image_url or "")` / `str(listing.raw_description or "")` — insert baru lewat kode ini tidak akan NULL.

## 4. Row count per tabel

| Tabel | Baris |
|---|---|
| `listings` | **0** |
| `rules` | 1 (`id=2`, "Samsung S22+ Under 2Jt", max_price 2000000, is_active=1) |
| `blocked_sellers` | 0 |
| `worker_health` | 5 (facebook/olx/shopee/threads/tokopedia) |
| `sqlite_sequence` | 2 (internal) |

Catatan observasi (bukan korupsi): `worker_health.facebook.items_found_total=24` tetapi `listings=0` — item terhitung ditemukan, tidak ada yang terpersist (kemungkinan terfilter/dedup oleh lapisan lain; di luar cakupan tester ini). Status saat snapshot-2: facebook/olx/tokopedia `ERROR`, shopee `AUTH_EXPIRED`, threads `OK`; `last_run_at` maju antar-snapshot (~12:11→12:13 UTC) membuktikan bot menulis selama uji.

## 5. Distribusi NULL `image_url` / `raw_description`

Tidak dapat dinilai: `listings` kosong → total 0, NULL 0, empty-string 0, terisi 0 untuk kedua kolom. Ini **bukan** bukti kolom bermasalah. Secara desain: kedua kolom `NOT NULL=0` (nullable) dengan `DEFAULT ''`, sehingga baris lama hasil `ALTER TABLE` migrasi akan terisi `''`, bukan NULL; dan jalur insert aplikasi memaksa `''` untuk nilai kosong.

## 6. Contoh 3 baris terbaru

Tidak ada — `SELECT ... ORDER BY discovered_at DESC LIMIT 3` mengembalikan 0 baris. Butuh listing nyata terpersist untuk memverifikasi isi `image_url`/`raw_description` per baris.

## 7. Index

Hanya autoindex dari PRIMARY KEY (`sqlite_autoindex_listings_1` pada `unique_key`, `blocked_sellers.seller_key`, `worker_health.platform`); `rules.id` adalah rowid alias. Tidak ada `CREATE INDEX` eksplisit di skema.

`EXPLAIN QUERY PLAN` pada copy:

- `listing_exists` (`WHERE unique_key=?`) → SEARCH via covering autoindex — efisien. ✅
- `get_recent_listings` (`ORDER BY discovered_at DESC LIMIT ?`, varian `WHERE platform=?`) → `SCAN listings` + `USE TEMP B-TREE FOR ORDER BY` — full scan tiap query.

## Temuan & severity

| Sev | Temuan | Bukti | Rekomendasi |
|---|---|---|---|
| LOW | Tidak ada index pada `listings(discovered_at)` / `(platform, discovered_at)`; query listing-terbaru full-scan | EXPLAIN di atas; belum terasa di 0 baris, akan memburuk seiring pertumbuhan tabel | Tambah `CREATE INDEX IF NOT EXISTS idx_listings_discovered ON listings(discovered_at DESC)` dan `idx_listings_platform_discovered ON listings(platform, discovered_at DESC)` |
| LOW | `foreign_key_check` vakum: skema tidak mendefinisikan FK apa pun (`foreign_key_list` kosong di semua tabel) dan kode tidak menyalakan `PRAGMA foreign_keys` — `listings.rule_id` tidak terproteksi referensial | `PRAGMA foreign_key_list` semua tabel = `[]`; grep tidak menemukan `PRAGMA foreign_keys` | Boleh diterima untuk desain saat ini; bila integritas relasi diinginkan, tambahkan FK `rule_id REFERENCES rules(id)` + nyalakan `foreign_keys=ON` per koneksi (perubahan skema = di luar wewenang tester) |
| INFO | `journal_mode=delete` + copy file biasa (bukan SQLite backup API): snapshot copy file saat writer aktif berisiko torn-copy | Kedua snapshot lolos `integrity_check`, jadi tidak terjadi di uji ini | Untuk uji berikutnya: pakai `VACUUM INTO`/backup API pada koneksi read-only, atau terima risiko lalu validasi `integrity_check` pada copy (seperti di sini) |
| INFO | `listings=0` padahal `items_found_total=24` (facebook) | `worker_health` snapshot-2 | Serahkan ke tester scraper/worker untuk penjelasan filter/dedup |
| INFO | `rules.id=2` (satu-satunya baris) dengan AUTOINCREMENT sequence 2 — konsisten dengan id=1 pernah ada lalu terhapus, atau seed ulang | `sqlite_sequence`, isi `rules` | Tidak ada tindakan; dicatat saja |

## Batasan uji

- File-copy snapshot dari DB yang sedang ditulis live; mtime/hash asli berubah selama uji. Validasi dilakukan pada copy dan dua snapshot konsisten (`ok`, counts sama).
- Karena `listings` kosong, populasi nyata `image_url`/`raw_description` (termasuklisting lama) belum terverifikasi — uji ulang setelah ada listing terpersist.
- Artefak kerja (copy DB + script) berada di scratch `dbtest-03/` & `dbtest-03b/`, bukan di proyek.
