# TESTER-06 — Callback & Filter State Machine

- **Proyek:** `deal-hunter-bot`
- **Tanggal uji:** 2026-12-13 (offline, tanpa jaringan/Telegram; bot live PID 3440 tidak disentuh)
- **Sumber dibaca:** `bot/callbacks.py` (163 baris), `bot/c2_handlers.py` — `_filter_state` (baris 179–197), `_apply_filter_action` (200–216), `render_filter_page` (271–280), `build_filter_keyboard` (283–326), `build_help_keyboard` (143–156), `build_main_menu_keyboard` (119–140); `tests/test_telegram_help_filter.py`
- **Metode:** probe offline di folder scratch (`.../cache/scratch/tester06/`, interpreter `.venv/Scripts/python.exe` Python 3.13.14) — fake `Update`/`CallbackQuery`/`Context` meniru harness test resmi, DB palsu in-memory. **0 exception** dari 27 transisi sekuensial + 22 callback malformed/asing + 10 panggilan langsung `_apply_filter_action`.
- **Tidak ada source yang diubah, tidak ada commit.** Laporan ini satu-satunya artefak baru di repo.

---

## 1. Enumerasi semua `callback_data`

Total **22 callback unik** dihasilkan keyboard (semua ≤ 25 byte, jauh di bawah batas Telegram 64 byte). 16 dari filter keyboard, 4 dari help keyboard (tumpang-tindih 2 dgn main), 8 dari main menu.

### `build_filter_keyboard(state)` — 16 tombol, baris [3, 3, 4, 3, 2, 1]

| callback_data | Label (default) | Label (state `olx`/`1jt`/`clean`) |
|---|---|---|
| `filter:platform:all` | ✅ Semua | Semua |
| `filter:platform:olx` | OLX | ✅ OLX |
| `filter:platform:tokopedia` | Tokopedia | Tokopedia |
| `filter:platform:shopee` | Shopee | Shopee |
| `filter:platform:facebook` | Facebook | Facebook |
| `filter:platform:threads` | Threads | Threads |
| `filter:max_price:all` | ✅ Semua | Semua |
| `filter:max_price:1000000` | Rp1jt | ✅ Rp1jt |
| `filter:max_price:2000000` | Rp2jt | Rp2jt |
| `filter:max_price:5000000` | Rp5jt | Rp5jt |
| `filter:condition:all` | ✅ Semua | Semua |
| `filter:condition:clean` | Mulus | ✅ Mulus |
| `filter:condition:minus` | Ada Minus | Ada Minus |
| `filter:reset:all` | ♻️ Reset | ♻️ Reset |
| `menu:log` | 🗂️ Lihat Listing | sama |
| `menu:home` | 🏠 Menu Utama | sama |

Penanda ✅ berpindah tepat mengikuti state (diverifikasi untuk state default & state terisi penuh). Maks panjang: `filter:platform:tokopedia` = 25 byte.

### `build_help_keyboard()` — 4 tombol

`menu:home`, `menu:filter`, `help:target`, `help:data`

### `build_main_menu_keyboard()` — 8 tombol

`menu:list`, `menu:status`, `menu:log`, `menu:filter`, `help:target`, `help:data`, `help:filter`, `menu:home`

Catatan: `help:start` dan `help:<halaman>` lain tidak dihasilkan tombol mana pun, tetapi handler menerima & memetakannya ke halaman start (lihat §3). `pause:N`/`resume:N`/`delete:N`/`block:...` bukan bagian tiga keyboard ini (dari `/list` & kartu listing) — diuji hanya sebagai callback asing di §3 untuk jalur error-nya.

---

## 2. Simulasi toggle berurutan (fake context, chat 111)

27 callback dikirim berurutan ke satu context; state dibaca setelah tiap langkah, dan teks edit dibandingkan byte-for-byte dengan `render_filter_page(state)` terkini.

### Tabel transisi state

| # | callback | state sesudahnya `{platform, max_price, condition}` | ✅ tercentang di keyboard edit | render == state? |
|---|---|---|---|---|
| 1 | `filter:platform:olx` | `{olx, None, None}` | OLX, Semua(harga), Semua(kondisi) | ✅ |
| 2 | `filter:platform:tokopedia` | `{tokopedia, None, None}` | Tokopedia, … | ✅ |
| 3 | `filter:platform:shopee` | `{shopee, None, None}` | Shopee, … | ✅ |
| 4 | `filter:platform:facebook` | `{facebook, None, None}` | Facebook, … | ✅ |
| 5 | `filter:platform:threads` | `{threads, None, None}` | Threads, … | ✅ |
| 6 | `filter:platform:all` | `{None, None, None}` | Semua ×3 | ✅ |
| 7 | `filter:max_price:1000000` | `{None, 1000000, None}` | Semua, Rp1jt, Semua | ✅ |
| 8 | `filter:max_price:2000000` | `{None, 2000000, None}` | Semua, Rp2jt, Semua | ✅ |
| 9 | `filter:max_price:5000000` | `{None, 5000000, None}` | Semua, Rp5jt, Semua | ✅ |
| 10 | `filter:max_price:all` | `{None, None, None}` | Semua ×3 | ✅ |
| 11 | `filter:condition:clean` | `{None, None, clean}` | Semua, Semua, Mulus | ✅ |
| 12 | `filter:condition:minus` | `{None, None, minus}` | Semua, Semua, Ada Minus | ✅ |
| 13 | `filter:condition:all` | `{None, None, None}` | Semua ×3 | ✅ |
| 14 | `filter:platform:olx` | `{olx, None, None}` | OLX, … | ✅ |
| 15 | `filter:max_price:1000000` | `{olx, 1000000, None}` | OLX, Rp1jt, Semua | ✅ |
| 16 | `filter:condition:clean` | `{olx, 1000000, clean}` | OLX, Rp1jt, Mulus | ✅ |
| 17 | **`filter:reset:all`** | **`{None, None, None}`** | Semua ×3 | ✅ |
| 18 | `menu:filter` | tidak berubah | Semua ×3 | ✅ |
| 19 | `menu:home` | tidak berubah | (keyboard main) | — |
| 20 | `menu:log` | tidak berubah | (log terfilter) | — |
| 21 | `menu:list` | tidak berubah | (daftar rule) | — |
| 22 | `menu:status` | tidak berubah | (status) | — |
| 23 | `help:target` | tidak berubah | (hal. target) | — |
| 24 | `help:data` | tidak berubah | (hal. data) | — |
| 25 | `help:filter` | tidak berubah | (hal. filter) | — |
| 26 | `help:start` | tidak berubah | (hal. start) | — |
| 27 | `menu:home` | tidak berubah | (main) | — |

Hasil: **dimensi-dimensi independen** (mengubah platform tidak menyentuh harga/kondisi — langkah 14–16), **`all` mengosongkan hanya dimensinya sendiri**, **reset mengosongkan ketiganya sekaligus**, navigasi menu/help tidak memutasi state. Setiap langkah menghasilkan tepat 1× `answer()` + 1× `edit_message_text()`. **Konsistensi render (tugas 5): terpenuhi di semua 18 langkah halaman-filter** — teks edit identik dengan `render_filter_page(state)` terbaru dan penanda ✅ selalu cocok dengan state.

---

## 3. Callback rusak / asing — tidak crash

Baseline simulasi: `{olx, 2000000, None}`. 22 data dikirim; **0 crash**, semua mendapat `answer()`.

| callback | hasil | state berubah? |
|---|---|---|
| `""` (kosong) | answer `❓ Aksi tidak dikenal.`, tanpa edit | tidak |
| `filter:garbage` (2 segmen) | edit halaman filter apa adanya | tidak |
| `filter:garbage:xyz` | edit halaman filter apa adanya (field tak dikenal diabaikan diam-diam) | tidak |
| `menu:xxx` | edit → main menu (fallback `else` di `_edit_menu`) | tidak |
| `help:garbage` / `help:` | edit → halaman help start (fallback `.get(page) or HELP_PAGES["start"]`) | tidak |
| `filter:` | edit halaman filter apa adanya | tidak |
| `filter:platform:` | **platform → `None`** (nilai `""` diperlakukan sebagai "all") | ya (dimensi itu saja) |
| `filter:max_price:abc` | **max_price → `None`** (`int()` gagal → None) | ya (dimensi itu saja) |
| `filter:condition:weird` | **condition → `"weird"`** (diterima mentah, lihat F-06) | ya |
| `filter:platform:OLX` | platform → `olx` (di-`lower()`) | ya |
| `filter:unknown:reset` | **reset total** — cek `value == "reset"` mendahului validasi field | ya (semua) |
| `filter:platform:yyyy…` (216 byte) | platform → string 200-char mentah (lihat F-05) | ya |
| `filter:platform:olx:extra:more` | platform → `olx` (segmen ke-4+ diabaikan) | ya |
| `filter:reset` (2 segmen) | handler butuh `len(parts) >= 3` → tidak ada aksi, hanya edit ulang | tidak |
| `unknown:foo`, `:`, `::`, `"x"×500` | answer `❓ Aksi tidak dikenal.` | tidak |
| `pause` / `pause:abc` | answer error validasi (`❌ …`), DB tak tersentuh | tidak |
| `menu:` | edit → main menu | tidak |

Semua jalur malformed berakhir dengan `answer()` (tidak ada tombol menggantung) dan tidak ada exception yang lolos dari `handle_callback_query`.

---

## 4. Isolasi antar-chat

Satu `bot_data`, dua chat (111 & 222):

- Chat 111 diset `{olx, 1000000, clean}` → chat 222 diset `{shopee, 5000000, None}` → **state 111 tidak berubah sama sekali** (identik sebelum/sesudah operasi 222).
- `filter:reset:all` di chat 222 mengosongkan hanya 222; 111 tetap `{olx, 1000000, clean}`.
- **Fallback chat tak dikenal:** update dengan `effective_chat = None` menulis ke bucket `authorized_chat_id` (111) — platform 111 berubah `olx → threads`, dimensi lain utuh. Ini perilaku terdokumentasi di `_filter_state` (fallback bucket pemilik), bukan kebocoran antar-chat; di produksi handler dibungkus guard `authorized_only` sehingga hanya chat pemilik yang sampai ke sini.

**Kesimpulan isolasi: PASS** — state tersimpan per `int(chat_id)` di `bot_data["user_data"][chat_id]["filter_state"]`, tidak ada tumpang-tindih.

---

## 5. Render setelah toggle

`render_filter_page(state)` selalu cocok dengan state pasca-toggle (18/18 langkah halaman-filter, perbandingan string penuh). Ringkasan `_filter_summary_text` juga konsisten: label platform dikenal → nama resmi; tak dikenal → `.title()` ter-escape HTML (`<b>evil</b>` → `&lt;B&gt;Evil&lt;/B&gt;`, **tidak ada injeksi HTML** — terverifikasi). Kondisi tak dikenal dirender sebagai "Semua" (lihat F-06 untuk sisi gelapnya).

---

## 6. Temuan (severity)

**Critical: 0 · High: 0 · Medium: 0 · Low: 5 · Info: 3**

### LOW-1 — `_apply_filter_action` menerima nilai sembarang tanpa whitelist
`bot/c2_handlers.py:205-216`. `platform`/`condition` disimpan mentah (setelah `lower()`); `max_price` menerima int apa pun termasuk negatif & raksasa. Callback keyboard resmi hanya menghasilkan nilai sah, tetapi callback asing dapat mengisi state dengan nilai sampah (dibuktikan §3: `condition=weird`, `platform=yyyy…`, `max_price=-5`/`0`/`999999999999999999`).

Dampak nyata (diverifikasi):
- `platform="garbage"` → `_filter_recent` menyaring **semua** baris keluar; keyboard tidak menandai tombol mana pun (hanya ✅ Semua harga/kondisi yang muncul — tidak ada ✅ di baris platform) → `/log` kosong tanpa penjelasan yang cocok dengan tombol.
- `condition="weird"` → `_filter_recent` tidak menerapkan filter apa pun (hanya `clean`/`minus` yang disaring) **tetapi** `_filter_is_active` = True dan ringkasan menampilkan "Kondisi: Semua" → perilaku tak terlihat, membingungkan.
- `max_price=-5` → ringkasan "Rp-5", semua listing tersaring keluar; `max_price=0` → falsy sehingga `_filter_is_active` False & filter diam-diam mati total (kept=1) padahal state berisi 0.

Tidak crash dan tidak menyentuh DB/rule (display-only), karena itu Low. Perbaikan yang diusulkan: whitelist-kan nilai terhadap `_FILTER_PLATFORMS` / `_FILTER_CONDITIONS` / `_FILTER_MAX_PRICES`(+`all`), selainnya abaikan atau reset dimensi itu.

### LOW-2 — `value == "reset"` pada field apa pun memicu reset total
`bot/c2_handlers.py:202`. `filter:unknown:reset` (dan `filter:platform:reset` bersama dimensi lain yang terisi) mengosongkan **seluruh** filter, bukan satu dimensi. Bukan tombol resmi mana pun yang menghasilkan ini selain `filter:reset:all`, jadi dampaknya hanya pada callback asing — namun semantika "reset dimensi" yang tersirat dari cabang `value in ("all","","reset")` per-field menjadi ambigu. Rekomendasi: batasi jalur reset-total pada `field == "reset"`.

### LOW-3 — `filter:max_price:abc` diam-diam mengosongkan dimensi
`bot/c2_handlers.py:211-214`. Nilai non-numerik → `max_price=None` tanpa sinyal. Konsisten dengan semangat "jangan crash", tetapi callback rusak terasa seperti reset parsial. Cukup dicatat; perilaku saat ini aman.

### LOW-4 — Fallback `chat_id=None` menulis ke bucket pemilik
`bot/c2_handlers.py:186-191`. Update tanpa `effective_chat` (atau context tanpa `_chat_id`) bermutasi ke bucket `authorized_chat_id`. Terdokumentasi & aman di balik guard `authorized_only`, tetapi berarti dua sumber update berbeda tanpa chat bisa berbagi satu state. Info-desain, bukan bug aktif.

### LOW-5 — Callback >64 byte diterima handler
Telegram membatasi `callback_data` yang **dibuat bot** ≤64 byte (semua tombol resmi ≤25 byte ✅), tetapi handler tidak menolak data lebih panjang dari klien aneh (216 byte & 500 byte diuji, keduanya ditangani tanpa crash — yang 500 byte jatuh ke "aksi tidak dikenal"). Tidak ada risiko crash; hanya catatan: tidak ada validasi panjang di sisi handler.

### INFO-1 — `filter:garbage:xyz` & field tak dikenal diabaikan diam-diam, halaman tetap di-edit ulang
`bot/callbacks.py:121-124` + `_apply_filter_action` tanpa cabang default. Perilaku "no-op + re-render" yang wajar.

### INFO-2 — `menu:xxx`/`help:garbage`/`menu:` jatuh ke halaman aman
Fallback eksplisit di `_edit_menu` (`else` → main menu) dan `_edit_help_page` (→ start). Baik.

### INFO-3 — Segmen berlebih diabaikan
`filter:platform:olx:extra:more` → `platform=olx` (hanya `parts[1]`/`parts[2]` dibaca). Beda dengan `block:` yang menggabung sisa segmen — untuk filter ini sudah benar karena nilai tidak mengandung `:`.

---

## 7. Verdict

**PASS (dengan catatan Low).** State machine filter berfungsi benar untuk semua callback resmi:
22 callback terenumerasi, 27 transisi sekuensial tanpa satu pun exception, reset & `all` berperilaku tepat per-dimensi, render selalu konsisten dengan state, isolasi antar-chat sempurna, dan 22 callback malformed/asing tidak ada yang crash — semuanya diakhiri `answer()` yang rapi.

Satu-satunya pekerjaan rumah: whitelist nilai di `_apply_filter_action` (LOW-1) agar callback asing tidak dapat mengisi state dengan platform/kondisi/harga sampah yang menghasilkan `/log` kosong membingungkan. Tidak mendesak untuk bot single-owner, tetapi murah untuk ditutup.

### Cakupan vs tugas

| Tugas | Status |
|---|---|
| (1) Enumerasi semua callback keyboard | ✅ 22 unik (§1) |
| (2) Simulasi toggle tiap dimensi, harga, kondisi, reset, back | ✅ 27 langkah (§2) |
| (3) Callback rusak/asing tidak crash | ✅ 22 kasus (§3) |
| (4) Isolasi dua chat | ✅ PASS (§4) |
| (5) `render_filter_page` konsisten tiap toggle | ✅ 18/18 (§2, §5) |

Prosedur probe (dapat dijalankan ulang): scratch tester06 — `probe06.py` (utama) + `probe06b.py` (tepi harga/platform + panjang byte); hasil mentah `results.json`.
