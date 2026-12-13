# TESTER-08 — Scraper parsing fuzz (offline): Shopee / Facebook / Threads

| Field | Nilai |
|---|---|
| Tester | TESTER-08 (subagent, offline fuzz) |
| Tanggal | 2026-12-13 |
| Proyek | `deal-hunter-bot` |
| Mode | **OFFLINE penuh** — tidak ada browser nyata, tidak ada network ke marketplace. Semua input adalah fixture HTML/JSON buatan; `search()` dijalankan dengan objek page/browser palsu (pola `FakePage/FakeLock/FakeBrowserManager` dari `tests/test_scrapers_browser.py`). `BrowserManager` asli tidak pernah di-launch (PID 3440 bot live & browser Playwright-nya tidak disentuh). |
| Interpreter | `.venv/Scripts/python.exe` (Python 3.13.14) |
| Probe | `scratch/tester08_fuzz.py` + `scratch/tester08_fuzz2.py` (di `$TMPDIR` = `C:/Users/.../hermes/cache/scratch/`) |
| Kode sumber | **Tidak diedit, tidak di-commit.** Laporan ini satu-satunya artefak proyek yang ditulis. |

## Verdict ringkas

Parser **bertahan** pada input rusak normal (JSON korup, payload kosong, HTML kosong, string acak, entri sampah) — hasil kosong rapi, tanpa crash proses. Namun ditemukan:

- **1 bug HIGH**: satu item Shopee dengan harga `NaN`/`Infinity`/`10**400` **membatalkan seluruh hasil scan** Shopee (exception di `search()` → `[]`, semua listing lain ikut hilang).
- **1 bug HIGH (temuan baru, di luar cakupan awal)**: kartu Facebook dengan satu node DOM yang sudah detached (`inner_text()` gagal) **membatalkan seluruh hasil scan** Facebook (`[]`).
- **2 bug MEDIUM**: judul/lokasi Facebook ter-rotate (judul = baris terakhir) dan judul Threads = username baris pertama — field terisi salah secara sistematis; harga Shopee int mentah di luar band heuristik jadi salah 1000× (int `1500000` → Rp15).
- **Beberapa LOW**: `image_url` sampah dari nilai non-string (Shopee), `item_id=0` dibuang senyap (Shopee), entitas HTML `&amp;` tidak di-unescape di ketiga platform, duplikat Shopee lolos dari `search()` (tertahan DB, bukan alert ganda).

| Severity | Jumlah | ID |
|---|---|---|
| HIGH | 2 | F-01, F-02 |
| MEDIUM | 3 | F-03, F-04, F-05 |
| LOW | 5 | F-06 … F-10 |
| INFO / testability | 3 | T-01 … T-03 |

**Status akhir: FAIL dengan catatan** — parser tidak crash pada fuzz normal, tetapi dua jalur "satu item rusak membunuh seluruh scan" wajib diperbaiki sebelum dianggap robust. Detail & reproduksi di bawah; tidak ada perbaikan kode yang dilakukan tester (aturan: jangan edit source).

---

## 1. Metode & permukaan yang diuji

Sumber dibaca dulu: `scrapers/shopee.py` (151 baris), `scrapers/facebook.py` (104), `scrapers/threads.py` (100), `tests/test_scrapers_browser.py` (150), plus `core/filters.py` (`extract_indonesian_price`), `scrapers/base.py` (kontrak `UnifiedListing`), `scrapers/browser_manager.py` (untuk memastikan fake tidak menyentuh browser asli).

| Platform | Fungsi parsing murni yang bisa dipanggil offline | Terikat browser |
|---|---|---|
| Shopee | `_extract_items(payload)`, `_to_listing(item)` — `@staticmethod` | `search()` (response handler Playwright) — diuji via fake page |
| Facebook | `_card_to_listing(item_id, url, text, image_url)` — `@staticmethod` | selektor `a[href*="/marketplace/item/"]` + `img` di `search()` — diuji via fake element |
| Threads | `_extract_post_id(url)` — `@staticmethod` **satu-satunya** | seluruh ekstraksi (author/link/img/price/title) inline di `search()` — diuji via fake `article` |

Uji terbagi dua lapisan: (a) panggilan langsung ke fungsi murni dengan dict/string buatan; (b) `search()` penuh dengan `FakePage`/`FakeEl`/`FakeResp` yang meniru kontrak `page.goto/on("response")/query_selector_all/inner_text/query_selector/get_attribute`. Konsistensi lapisan (a) vs (b) dicek silang.

Total kasus: **~75** (24 harga, 31 Shopee, 16 Facebook, 10 search-level, 7 Threads-ID, sisanya konfirmasi/testability).

---

## 2. Hasil per skenario yang diminta

### (1) Fixture normal dengan gambar → `image_url` terambil ✅ (ketiga platform)

- **Shopee** `SH01/SHS1`: `image: "hashABC"` → `https://cf.shopee.co.id/file/hashABC` ✅; URL http penuh diteruskan apa adanya (`SH02`) ✅.
- **Facebook** `FB01/FBS1`: kartu dengan `img src` → `image_url` terisi ✅; **fallback `data-src`** terbukti bekerja (`FBS1` kartu 222: `src` absen, `data-src` terambil) ✅.
- **Threads** `THS1`: `img src` pada article → `image_url` terisi ✅.

Catatan: tidak ada validasi skema URL — string apa pun diterima (lihat F-06).

### (2) Tanpa gambar → `image_url` kosong, tanpa crash ✅ (ketiga platform)

- **Shopee**: key `image` tidak ada / `""` / `None` / spasi-saja → `image_url=""` (`SH03`, `SH04`) ✅. (Tipe non-string *tidak* kosong — lihat F-06.)
- **Facebook**: `img` absen, `src`/`data-src` `None`, bahkan argumen `image_url=None` → `""` (`FB04b`, `FBS1` kartu 333) ✅.
- **Threads**: article tanpa `img` → `""` (`THS1` artikel ke-2) ✅.

### (3) JSON rusak / HTML kosong / string acak → kosong rapi, bukan crash (sebagian ⚠️)

| Input | Hasil |
|---|---|
| Body JSON korup `{"data": broken` (SHS2) | `[]` ✅ |
| Payload `{}` / `data=None` / `items=None|string` (SH26a) | `[]` ✅ |
| Entri sampah `[None,42,"x",[],{item_basic:None},{item_basic:"str"},{}]` (SH26b/c) | dilewati → `[None, None]` ✅ |
| HTML kosong / tanpa kartu (FBS4, THS2) | `[]` ✅ |
| Teks kartu kosong/spasi (FB05/FB06, FBS1 kartu 444) | dilewati di `search()`; `_card_to_listing` langsung → listing bertitel kosong (tidak crash) |
| String acak sebagai teks harga → `extract_indonesian_price` | `0` ✅ (`PR03/PR04/PR15`) |
| **Fungsi murni dipanggil dengan tipe salah** (`_extract_items(None/list/str)`, `_to_listing(None/str/int)`, `_card_to_listing(text=None)`, `_extract_post_id(int)`, `extract_indonesian_price(int/bytes)`) | **AttributeError/TypeError** — tapi jalur produksi tidak pernah memberi tipe salah *kecuali* jalur F-01/F-02. Dinilai INFO (kontrak implisit, bukan bug produksi). |
| **Harga NaN/Inf/10**400 pada satu item Shopee** | **EXC ValueError/OverflowError → seluruh `search()` = `[]`** ❌ (F-01) |
| **Satu kartu Facebook beracun** (inner_text gagal) | **seluruh `search()` = `[]`** ❌ (F-02) |

### (4) Harga format aneh

`extract_indonesian_price` (dipakai Facebook, Threads, dan fallback nama Shopee) **kuat**: `Rp1.500.000`→1500000 ✅, `1500000`→1500000 ✅, `Rp1,850,000`→1850000 ✅, `1,85jt`/`1.85jt`→1850000 ✅, `1850k`→1850000 ✅, `Gratis`→0 ✅, `""`/`None`→0 ✅ (PR01–PR22). Ambang `>=10000` menahan false-positive baterai (`Baterai 10000mAh`→0, PR16) ✅.

Kelemahan harga ada di **jalur int mentah Shopee** (`_to_listing` cabang `isinstance(price, int)`), bukan di `extract_indonesian_price`:

| Input harga (int) | Hasil `_to_listing` | Kebenaran | ID |
|---|---|---|---|
| `275000000000` (format asli API, ×100000) | `2750000` | ✅ benar | — |
| `1500000` (rupiah mentah) | **`15`** | ❌ salah 100.000× | F-05 |
| `100000` / `999999` / `150000000` | `1` / `9` / `1500` | ❌ salah | F-05 |
| `99999` (di bawah band) | `99999` | ⚠️ tidak konsisten dengan baris di atas | F-05 |
| `1`, `10000` | `1`, `10000` | ⚠️ lolos apa adanya | F-05 |
| string `"275000000000"` | `275000000000` | ⚠️ tidak diskala (beda jalur dengan int) | F-05 |
| `-150000000000` | `150000000000` (positif!) | ❌ tanda hilang | F-05 |
| `True` (bool) | `1` | ⚠️ bool adalah subclass int | F-05 |
| `NaN` / `inf` / `10**400` | **EXC** | ❌ membunuh scan (F-01) | F-01 |

`Gratis` pada Shopee: string tidak ter-parse → fallback ke teks nama (`SH11` nama berisi `Rp1.750.000` → harga 1750000 ✅; `SH12` tanpa angka → 0 ✅). Facebook/Threads: `Gratis` → harga 0 → Threads membuang artikel (`price <= 0`), Facebook tetap membuat listing harga 0 yang nanti ditolak `evaluate_listing` (guard `allow_zero_price`) — perilaku wajar.

### (5) Judul dengan entitas HTML (`&amp;`) ❌ tidak di-unescape (LOW, F-07)

- Ketiga platform mempertahankan entitas mentah: Shopee `ThinkPad &amp; Lenovo &lt;Termurah&gt;` (SH20), Facebook `ThinkPad &amp; SSD` (FB08), URL slug ikut tercemar (`thinkpad-amp-lenovo-lt-termurah-gt-…`). Tidak ada `html.unescape`/`BeautifulSoup` di `scrapers/` maupun `core/` (grep: 0 hit).
- Dampak: judul tampil mentah di alert DB/Telegram; keyword rule `&` tidak akan match. Harga tetap ter-parse benar di sekeliling entitas (PR17, SH21).

---

## 3. Temuan terurut severity

### F-01 — HIGH — Satu item Shopee berharga NaN/Inf/raksasa membatalkan SELURUH scan

- **Bukti**: `SH16` (price=`NaN`) → `EXC ValueError: cannot convert float NaN to integer`; `SH17` (`inf`) → `OverflowError: cannot convert float infinity to integer`; `SH18` (`10**400`) → `OverflowError: integer division result too large for a float`. Level search: `SHS6` (body JSON berisi `NaN` — sah menurut `json.loads` Python) → `search()` **raise** ValueError, bukan `[]`. Di produksi, `main.py:129-134` menangkap exception umum → mencatat health ERROR dan `continue` — artinya **seluruh hasil keyword itu hilang untuk siklus itu**, termasuk listing sehat lain pada payload yang sama.
- **Akar masalah**: `_to_listing` melakukan aritmetika float (`price / 100000`) tanpa `try/except`; handler `on_response` hanya membungkus `json.loads` dalam try, konversi harga terjadi nanti di list-comprehension `search()` tanpa per-item guard. (Lightning-path: `json.loads` Python memang menerima literal `NaN`/`Infinity` secara default, jadi payload "korup" ini lolos tahap parse.)
- **Arah perbaikan** (tidak dilakukan tester): bungkus konversi per-item dengan `try/except (ValueError, OverflowError)` → lewati item atau harga=0; atau validasi `math.isfinite()` sebelum `int()`.

### F-02 — HIGH — Satu kartu Facebook beracun membatalkan SELURUH scan Facebook

- **Bukti**: `FBS5` — kartu pertama valid, kartu kedua `inner_text()` raise `RuntimeError("DOM node detached")` → warning `Facebook search failed for 'thinkpad': DOM node detached` → `search()` mengembalikan **`[]`**; listing valid ikut hilang. Mekanisme sama untuk `get_attribute("href")` yang gagal (baris sebelum try).
- **Akar masalah**: tidak ada `try/except` per-kartu; blok try `search()` membungkus seluruh loop. Pola "satu elemen DOM rusak membunuh batch" adalah mode kegagalan realistis di halaman Marketplace yang terus berubah (FB sangat dinamis).
- **Arah perbaikan**: `try/except` per-kartu (`continue` ke kartu berikutnya). Catatan: programmer sudah menyadari risiko parser rapuh — komentar inline `facebook.py:72-73` ("A bad card must not kill the whole batch.") tetapi guard-nya hanya untuk kartu kosong, bukan untuk exception DOM.

### F-03 — MEDIUM — Facebook: judul/lokasi ter-rotate (judul = baris terakhir, lokasi = baris kedua)

- **Bukti** (`FB01b`, `FB01c`, `FB01d`): teks kartu 3-baris standar Marketplace `[harga, judul, lokasi]` menghasilkan `title="Purwokerto"` (lokasi!), `location="ThinkPad T480 i5"` (judul!), harga benar. Kartu 4-baris `[harga, judul, lokasi, ekstra]` → judul=`Baru`. Kartu 2-baris `[judul, harga]` → **title = teks harga** (`FB04a2`: title `"Rp1.500.000"`). Urutan apa pun menghasilkan rotasi yang sama karena kode mengambil `lines[-1]` sebagai judul dan `lines[1]` sebagai lokasi.
- **Kecuali**: kartu 1-baris → judul benar (`FB03`); kartu 2-baris `[harga, judul]` → judul benar (`FB02`).
- **Dampak**: kolom `title` di DB/alert berisi kota atau teks harga; keyword stage-2 `evaluate_listing` kebetulan masih menjangkau judul asli lewat `raw_description` (seluruh teks kartu), jadi deal tidak hilang — tetapi tampilan alert menyesatkan dan filter lokasi (bila ada) menembak field yang salah. Severity MEDIUM, bukan HIGH, karena harga + keyword tetap jalan.
- **Arah perbaikan**: petakan baris berdasarkan pola (baris harga = baris yang mengandung angka harga; judul = baris terpanjang/proximate), bukan posisi tetap dari akhir.

### F-04 — MEDIUM — Threads: judul = username baris pertama (bukan isi posting)

- **Bukti**: `THS1` artikel `@sellerjogja` + teks *"Jual ThinkPad T480 Rp2.500.000 mulus"* → `title="sellerjogja"`, `seller_name="sellerjogja"`, `location=""`, `raw_description` utuh ✔, `url="/@sellerjogja/post/XYZ123"` (relatif, dari `href`) ✔ sebagian. Artikel tanpa author-link postingan (a3) → `title` = teks penuh ✔ benar.
- **Penyebab**: `title` diambil dari baris pertama `inner_text` — pada artikel Threads baris pertama adalah nama pengguna. Akibatnya sama seperti F-03: keyword tetap kena via `raw_description`, tetapi `title` yang tampil di alert adalah nama penjual, dan listing Threads akan selalu terlihat identik judulnya dengan seller-nya.
- **Arah perbaikan**: lewati baris yang sama dengan teks author-link saat memilih judul (atau ambil baris terpanjang berikutnya).

### F-05 — MEDIUM — Shopee: heuristik harga int salah 1000×–100000× di luar band ×100000

- **Bukti**: tabel di §2(4). int `1500000` → **15**, `100000` → 1, `999999` → 9, `150000000` → 1500. Band di mana `/100000` tidak diterapkan (`<= 99999`?) menyimpan nilai mentah → diskontinuitas: `99999`→99999 tetapi `100000`→1. String numerik tidak pernah diskala (`"275000000000"` → 275000000000, ekonomi kacau vs jalur int). Negatif menjadi positif (`-150000000000` → `150000000000`: `abs()` implisit — lihat `SHB-neg`).
- **Konteks server nyata**: API Shopee mengembalikan `price = rupiah × 100000`, jadi jalur utama benar untuk payload asli (`SH01` 2750000 ✔). Bug hanya muncul bila API berubah format / harga satuan kecil (< Rp100.000) / upstream mengembalikan rupiah mentah. Dinilai MEDIUM karena jalur produksi saat ini benar, tetapi heuristiknya rapuh dan diskontinuitasnya membingungkan debugging.
- **Arah perbaikan**: tentukan skala dari magnitude secara eksplisit (mis. `>= 10**9` → bagi 100000) atau pakai field harga terformat API bila tersedia; tolak/tandai int < 100000.

### F-06 — LOW — Shopee membangun `image_url` sampah dari nilai non-string

- **Bukti**: `image=12345` → `https://cf.shopee.co.id/file/12345`; `image=["x"]` → `.../file/['x']`; `image=True` → `.../file/True` (SH08/SHI-*). Akibat `str(...)` implisit tanpa cek tipe. URL sampah seperti ini akan mengotori DB dan gagal dimuat `send_photo` di bot alert (fallback teks sudah ada di `bot/alerts.py:252`, jadi dampak terbatas).
- **Dampak kecil**: tidak crash. Perbaikan: `isinstance(image, str)` sebelum dipakai.

### F-07 — LOW — Entitas HTML tidak pernah di-unescape (ketiga platform)

Lihat §2(5). Judul mentah `&amp;` tampil di alert/DB; slug URL tercemar (`-amp-`, `-lt-`, `-gt-`). Perbaikan: `html.unescape()` pada judul/titel di ketiga parser (Shopee JSON jarang berentitas, tetapi Facebook/Threads DOM `inner_text` bisa memuatnya dari konten penjual).

### F-08 — LOW — Shopee membuang item sah dengan `itemid=0` secara senyap

- **Bukti**: `SH31` `itemid=0` → `None`; `SH22` itemid kosong/spasi/nama hilang → `None`. Guard `if not item_id_str or not name: return None` memperlakukan `"0"` sebagai falsy-string… benarnya: `str(0)="0"` lolos, tetapi `0 or ""` di jalur `item.get("itemid") or item.get("id")` memilih fallback — hasil akhirnya tetap `None` karena urutan `or` dan strip. Item asli ber-ID 0 praktis tidak ada, jadi dampak LOW; tetap dicatat karena pembuangan senyap tanpa log menyulitkan diagnosis "kenapa listing ini hilang".

### F-09 — LOW — Duplikat Shopee lolos dari `search()` (ditahan DB, bukan dibuang di parser)

- **Bukti**: `SHDUP` — dua entry identik (`itemid 111`) → dua `UnifiedListing` dengan `unique_key` sama. Kode `shopee.py` memang tidak punya dedupe set (bandingkan Facebook yang dedupe di loop).
- **Dampak**: **bukan alert ganda** — `add_listing()` (`core/database.py:260-290`) menangkap `IntegrityError` pada PK `unique_key` dan mengembalikan `False`, sehingga `main.py:147-149` hanya mengirim alert sekali. Biaya: evaluasi+insert ganda (murah). Dicatat sebagai catatan efisiensi/robustness, bukan bug fungsional. `listing_exists()` ada tetapi tidak dipakai di jalur ini (grep: hanya didefinisikan).

### F-10 — LOW — `image_url` Shopee: skema huruf besar & protocol-relative dirusak

- **Bukti**: `image="HTTP://EXAMPLE.COM/X.JPG"` → `https://cf.shopee.co.id/file/HTTP://EXAMPLE.COM/X.JPG`; `image="//cdn.example.com/x.jpg"` → `https://cf.shopee.co.id/file///cdn.example.com/x.jpg` (SH06/SH07). Cek `startswith("http")` case-sensitive. Dampak minimal (API asli selalu lowercase hash/URL), dicatat untuk kelengkapan.

### T-01 — INFO (testability) — Shopee & Facebook: parser murni bagus; Threads: hampir tidak ada

- Shopee `_extract_items`/`_to_listing` dan Facebook `_card_to_listing` adalah `@staticmethod` murni (dict→listing, string→listing) — **sangat mudah di-fuzz offline**; seluruh skenario 1–5 bisa diuji tanpa browser (terbukti). `tests/test_scrapers_browser.py` saat ini hanya menguji OLX/Tokopedia — tidak ada satu pun tes untuk Shopee/Facebook/Threads (grep tanggal laporan: file tes itu 150 baris, 4 tes, semua OLX/Tokopedia). **Rekomendasi**: tambahkan tes fixture berikut pola yang sama (fake page sudah ada polanya).
- Threads hanya punya `_extract_post_id`. Seluruh logika ekstraksi (author, link, harga, judul, gambar) menempel di `search()` → **tidak bisa diuji parsial offline** tanpa membangun fake DOM lengkap (tester harus membuat 3 kelas fake hanya untuk menguji 1 baris judul). Ini temuan testability utama tugas ini.
- **Arah perbaikan**: ekstrak `_article_to_listing(...)`/`_extract_price(...)` sebagai staticmethod murni (sama seperti Facebook), dan sisakan `search()` hanya untuk loop DOM.

### T-02 — INFO — Tidak ada parser HTML string di mana pun (arsitektur)

Tidak ada `BeautifulSoup`/`html.parser` di proyek (grep `scrapers/`+`core/`: 0 hit; `requirements.txt` tidak memuat bs4/lxml). Facebook/Threads membaca **DOM live** via Playwright (`query_selector_all`, `inner_text`, `get_attribute`); tidak ada fungsi "HTML string → listing". Konsekuensi: (a) fixture HTML benar-benar hanya bisa diuji lewat fake-element (yang tester lakukan), bukan lewat file `.html`; (b) `HS01` membuktikan bila suatu hari teks HTML mentah masuk ke `_card_to_listing`, harga tetap ter-parse tetapi judul = seluruh markup. Ini bukan bug hari ini — ini batas arsitektur yang harus diketahui tester berikutnya.

### T-03 — INFO — Perilaku `search()` yang ter-verifikasi baik (fake page)

- Korup JSON, payload kosong, URL respons tak dikenal (SHS2/3/4), nol kartu/artikel (FBS4/THS2), dedupe Facebook (kartu duplikat dibuang — FBS1), fallback `data-src` Facebook (FBS1) — semua berperilaku benar (kecuali F-02).
- Fake-page pattern tidak menyentuh `BrowserManager` asli: `FakeBM.lock` adalah lock palsu, `acquire_page()` mengembalikan halaman palsu. **Tidak ada proses browser yang diluncurkan tester** (bukti: PID pythonw 3440 tidak berubah; tidak ada `chrome-headless-shell` baru milik tester).

---

## 4. Tabel kasus lengkap (ringkas)

| ID | Skenario | Hasil | Status |
|---|---|---|---|
| PR01–PR22 | harga: `Rp1.500.000`, `1500000`, `Gratis`, kosong, `None`, US-style, `jt/rb/k`, ambang 10000, false-positive baterai, entitas, tipe salah, monster number | benar kecuali tipe salah & monster (EXC) | ✅/⚠️ |
| SH01–SH02 | Shopee normal w/ gambar (hash & URL) | image_url benar | ✅ |
| SH03–SH04 | Shopee tanpa gambar | `""`, tanpa crash | ✅ |
| SH05–SH10 | gambar padded/uppercase/protocol-relative/int/list/bool; harga string | URL rusak (F-06/F-10); harga string benar | ⚠️ |
| SH11–SH12 | harga `Gratis`/kosong + fallback nama | benar | ✅ |
| SH13–SH15, SH19 | int mentah di luar band; float; bool | salah skala / 1 (F-05) | ❌ |
| SH16–SH18 | NaN / inf / 10**400 | **EXC** (F-01) | ❌ |
| SH20–SH21 | entitas `&amp;` di nama | mentah (F-07) | ⚠️ |
| SH22–SH24, SH29, SH31 | itemid/nama hilang, simbol, unicode, 0 | `None`/bersih, tanpa crash | ✅/⚠️ F-08 |
| SH25–SH28 | payload normal/kosong/sampah/tipe-salah | kosong rapi; tipe-salah EXC (INFO) | ✅/⚠️ |
| FB01–FB04 | kartu normal 3-baris/2-baris/1-baris; gambar `""`/`None`/padded | harga benar; **judul/lokasi rotate** | ❌ F-03 |
| FB05–FB07 | teks kosong/spasi/`None` | kosong/ws → aman; `None` EXC | ✅/⚠️ |
| FB08–FB11 | entitas, `Gratis`, `1,5jt`, kosong, monster | entitas mentah; harga ok; monster EXC (akar sama F-01) | ⚠️ |
| HS01 | HTML mentah sebagai teks kartu | harga ok, judul = markup | ⚠️ |
| TH01–TH07 | `_extract_post_id` normal/query/empty/nested/tipe-salah | benar; `""` fallback; int EXC | ✅/⚠️ |
| SHS1–SHS6 | Shopee `search()` fake: normal/korup/kosong/salah-url/NaN | benar kecuali NaN mengangkat (F-01) | ✅/❌ |
| FBS1/FBS4/FBS5 | Facebook `search()` fake: gabungan/racun/kosong | dedupe+data-src benar; **racun membunuh batch** | ✅/❌ F-02 |
| THS1–THS2 | Threads `search()` fake: normal/tanpa-harga/tanpa-media/kosong | harga+img benar; **judul=username** | ⚠️ F-04 |
| TS01–TS03 | permukaan testability | Shopee/FB murni; Threads tidak | ⚠️ T-01 |

**Jumlah**: ~75 kasus · lulus bersih ~50 · cacat terkonfirmasi 10 temuan (2 HIGH, 3 MEDIUM, 5 LOW) + 3 INFO.

---

## 5. Reproduksi & batasan

**Reproduksi** (offline, tanpa browser/network):

```bash
cd deal-hunter-bot
.venv/Scripts/python.exe <scratch>/tester08_fuzz.py
.venv/Scripts/python.exe <scratch>/tester08_fuzz2.py
```

Probe menanamkan `sys.path` proyek lalu memanggil fungsi statis secara langsung dan `search()` dengan fake browser (`FakeBM`/`FakePage`/`FakeEl`/`FakeResp`). Tidak ada `async_playwright().start()`, tidak ada `page.goto` ke URL nyata, tidak ada socket.

**Regresi yang ada tetap hijau**: `.venv/Scripts/python.exe -m pytest tests/test_scrapers_browser.py -q` → `4 passed`.

**Batasan** (dinyatakan jujur):

1. Fixture HTML adalah *string* yang dimasukkan ke fake element `inner_text()` — bentuk baris kartu Facebook/Threads **diasumsikan** dari cara kode membacanya (`lines[-1]`, `lines[1]`), bukan dari capture DOM asli (dilarang network). Bila DOM asli Facebook mengembalikan urutan baris berbeda (mis. harga bukan baris pertama), F-03/F-04 bisa lebih buruk atau lebih baik dari laporan ini — tetapi logika posisi-tetapnya tetap rapuh terhadap perubahan apa pun.
2. Fake `inner_text` tidak melakukan pembersihan whitespace/entity seperti browser asli — temuan entitas (F-07) untuk Facebook/Threads bergantung pada apakah `inner_text` asli mengembalikan `&amp;` atau `&`; browser biasanya mengembalikan teks ter-decode (`&`), sehingga F-07 di lapangan mungkin tidak muncul untuk dua platform itu. Untuk Shopee (JSON), entitas adalah teks mentah dari API — tetap berlaku.
3. Tidak ada HTML file-statis yang bisa diuji (T-02): proyek tidak punya parser HTML-string.

---

## 6. Rekomendasi prioritas (untuk pemilik proyek — tester tidak mengedit kode)

1. **F-01 & F-02 (HIGH)**: guard per-item/per-kartu (`try/except` + `continue`) di loop konversi `search()` Shopee dan loop kartu Facebook. Hilang satu item rusak tidak boleh membunuh satu siklus scan.
2. **F-03 & F-04 (MEDIUM)**: pilih judul/lokasi/username berdasarkan isi baris (baris harga, baris == author), bukan posisi tetap.
3. **F-05 (MEDIUM)**: perjelas skala harga int Shopee (band eksplisit + tangani string numerik sama seperti int).
4. **T-01**: ekstrak parser Threads menjadi staticmethod murni; tambahkan tes fixture Shopee/Facebook/Threads ke `tests/test_scrapers_browser.py` mengikuti pola fake-page yang sudah ada.
5. **F-06/F-07/F-10 (LOW)**: `isinstance(str)` guard untuk gambar, `html.unescape` untuk judul, lowercase-check untuk skema URL.
