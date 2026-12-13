# TESTER-04 — Telegram HTML Formatting Fuzz

- **Tanggal:** 2026-12-13
- **Target:** `bot.alerts.format_deal_alert` (jalur foto `sendPhoto` caption ≤1024 & teks `sendMessage` ≤4096), `bot.alerts.summarize_listing`/`summarize_text`, `bot.c2_handlers.HELP_TEXT` (+ semua `HELP_PAGES`)
- **Metode:** probe offline (import saja) dari folder scratch — **tanpa jaringan, tanpa `sendMessage`/`sendPhoto`, tanpa DB, tanpa edit source**. Bot live PID 3440 tidak disentuh.
- **Probe:** `scratch/tester04/probe.py` (79 kasus terstruktur + 300 kasus acak seeded), `probe2.py`–`probe4.py` (pembuktian mekanisme), log `run1.log`–`run4.log`, `results.json`.
- **Cakupan cek per output:** (a) tidak ada exception, (b) tag Telegram seimbang & tidak ada tag liar tak ter-escape (`html.parser` + cek bare-`&`), (c) caption ≤1024 / teks ≤4096, (d) `summarize_*` tidak crash untuk deskripsi kosong/`None`/aneh.

---

## Verdict: **FAIL (bersyarat) — 2 bug reachable, 1 kelas hardening**

Fuzzing tidak menemukan celah escaping pada **field-field yang benar-benar dikontrol seller** (title, location, seller, description, rule) — semuanya lolos. Dua cacat terkonfirmasi ada di **jalur pemotongan akhir** dan **satu field yang tidak di-escape**, keduanya **tidak reachable dari scraper normal hari ini** (platform di-hardcode literal per scraper; URL nyata jauh di bawah ambang) sehingga tidak ada dampak produksi sekarang — tetapi keduanya adalah bom waktu yang meledak begitu sumber data berubah. Satu exception tambahan (`price` string) bersifat fail-fast yang aman.

| # | Temuan | Severity | Reachable hari ini? |
|---|--------|----------|---------------------|
| F-1 | URL panjang → `text[:1000]` memotong di tengah `<a href>…</a>` → HTML invalid, Telegram menolak kartu (`BadRequest: can't parse entities`) | **Medium** | Tidak (URL marketplace nyata ≪754 char) |
| F-2 | `platform` tidak di-escape di header kartu → injeksi tag mentah (`<b>evil</b>`, `<a href=…>`) & bare-`&` | **Medium** | Tidak (semua scraper hardcode `"olx"/"tokopedia"/…`) |
| F-3 | `price` string → `ValueError` dari `core.logger.format_rupiah` | Low | Tidak (semua scraper meng-coerce `int`) |
| F-4 | Worst-case astral-plane menembus batas UTF-16 Telegram 1024 (python `len` 681 → 1157 unit UTF-16) | Low | Tidak (butuh kartu yang sudah terpotong) |
| F-5 | `_short(x, limit<=0)` mengembalikan `"…"` (1 char) alih-alih `""` | Info | Tidak (limit selalu ≥40 di pemakaian nyata) |

Nilai tambah: **HELP_TEXT dan semua HELP_PAGES bersih** (tag seimbang, ≤617 char ≪4096, tidak ada interpolasi input pengguna — dikirim verbatim, jadi tidak ada permukaan injeksi). `summarize_text`/`summarize_listing` **tidak pernah crash** untuk `None`/kosong/50.000 char/tag palsu/newline — semua lolos (check d).

---

## F-1 — Pemotongan akhir `text[:1000]` merusak tag `<a>` untuk URL panjang · Medium

**Mekanisme** (`bot/alerts.py:187-202`): field `url` tidak dibatasi panjangnya. Bila total kartu >1000, kode memangkas **hanya judul** (`budget` dari sisa); bila `budget < 10` atau judul sudah pendek, pemotongan jatuh ke `return text[:DEAL_CAPTION_MAX]` — potong mentah di tengah baris URL terakhir.

**Bukti** (probe3/probe4, sweep `url = "https://x.example/" + "a"*n`, judul normal):

- Ambang persis: `</a>` hilang mulai **n=735** (panjang URL total **754 char**); di bawahnya utuh.
- Pada n=735: `outlen=1000`, tail = `…aaaa">Buka listi` — tag `<a>` **tidak tertutup**.
- Pada n≥~745: potongan jatuh **di tengah atribut** `href="…aaaa` (quote tak tertutup) — HTML parser Telegram menolak seluruh pesan.
- Sweep 700–890: 16 dari 20 kasus (n≥740) menghasilkan `</a>` hilang. Kasus acak run1: 3 dari 300 gagal persis karena ini (`unclosed-at-EOF ['a']`).

**Dampak produksi:** jalur foto (`send_photo`, `alerts.py:242`) maupun teks (`send_message`, `:254`) mengirim `parse_mode="HTML"` → Telegram Bot API membalas 400 `can't parse entities` → **kartu deal hilang** (dan untuk foto, fallback ke teks juga gagal karena teksnya sama). URL listing marketplace nyata (Tokopedia/OLX/Shopee/FB) umumnya 100–300 char, jadi tidak terpicu hari ini. Input jahat yang dibutuhkan hanya URL ≥754 char dari sumber listing mana pun.

**Fix yang disarankan (tidak diterapkan — tester read-only):** potong per-baris dari bawah (buang baris URL/rentan terpotong utuh) sebelum fallback `text[:1000]`; atau batasi `url` via `_short(url, 400)` dengan ellipsis di dalam atribut; atau naikkan DEAL_CAPTION_MAX dan potong pada batas baris terakhir yang muat.

## F-2 — `platform` tidak di-escape di header kartu · Medium

**Mekanisme** (`bot/alerts.py:151-154, 170`): `_platform_label()` mengembalikan platform apa adanya (kapitalisasi huruf pertama saja), lalu header memakai `_short(platform, 30)` **tanpa `html.escape`** — satu-satunya field kartu yang tidak di-escape (title/location/seller/summary/rule/url semua di-escape).

**Bukti** (probe2/probe3):

- `platform="<b>evil</b>"` → header: `🔥 <b>DEAL BARU</b> · <b>evil</b>` — **tag mentah lolos ke Telegram**.
- `platform='<a href="https://evil.example">x</a>'` → tautan palsu sungguhan di header.
- `platform="a & b"` → bare-`&` (1 kemunculan `&` mentah di header) — Telegram menolak entitas `&` telanjang.
- `platform="<b>"+"P"*986+"</b>"` (993 char) → lolos `_short(...,30)`? Tidak: dipotong menjadi `<b>ppp…` (29 p + `…`) sehingga `</b>` hilang → `unclosed-at-EOF ['b']` (fail terstruktur run1 `platform-990`).

**Reachability:** semua scraper meng-hardcode literal — `olx.py:150 platform="olx"`, `tokopedia.py:156`, `shopee.py:138`, `facebook.py:96`, `threads.py:74` — jadi tidak ada jalur seller→platform hari ini. `render_log` di `c2_handlers.py:423` justru **sudah** meng-escape platform (`html.escape(str(...platform...).title())`), jadi `/log` aman; hanya `format_deal_alert` yang bolong.

**Fix yang disarankan:** bungkus header dengan `html.escape(_short(platform, 30))` (satu baris).

## F-3 — `price` string meledak di `format_rupiah` · Low

`format_deal_alert` memanggil `core.logger.format_rupiah(price)` yang melakukan f-string `f"{price:,}"` → `ValueError: Cannot specify ',' with 's'.` untuk `price="1850000"`. Ini satu-satunya **exception** dari 79+300 kasus. Semua jalur nyata meng-coerce lebih dulu (`int(raw_price)` di olx/shopee/tokopedia, `extract_indonesian_price` mengembalikan int, dan `render_log` memakai `int(item.get("price") or 0)`) — jadi fail-fast yang aman, bukan crash produksi. Tetap dicatat: bila suatu scraper baru lupa coerce, kartu pertama yang terformat akan membunuh alert (bukan pesan Telegram yang ditolak, melainkan exception Python di worker).

Hasil price lain (semua OK, tidak ada exception):
`None`/`0`/`False` → baris harga disembunyikan (falsy) · `-5` → `Rp-5` · `10**15` → `Rp1.000.000.000.000.000` · `10**30` → benar · `1850000.5` → `Rp1.850.000.5` · `True` → `Rp1` · `inf`/`nan` → `Rpinf`/`Rpnan` (teoretis; tidak reachable dari int-coercion).

## F-4 — Batas Telegram dihitung per UTF-16 code unit, kode memotong per code point · Low

Batas caption Telegram 1024 dihitung dalam **unit UTF-16**: karakter astral (emoji di luar BMP, mis. 👨 U+1F468) = 2 unit, keluarga ZWJ 👨‍👩‍👧‍👦 = 11 unit dari 7 code point. `DEAL_CAPTION_MAX=1000` memotong `len(str)` Python (code point).

**Bukti** (probe4): kartu terburuk (semua field diisi 👨 berulang, URL tetap pendek agar tidak kena F-1) menghasilkan python `len=681` (≤1000 ✓) tetapi **1157 unit UTF-16 > 1024** → Telegram menolak caption jalur foto. Sweep judul-ZWJ saja tidak menembus (title dibatasi `_short(...,120)` code point), jadi butuh kombinasi multi-field — tidak terpicu data nyata. Dicatat sebagai catatan presisi; fix termurahnya: turunkan `DEAL_CAPTION_MAX` ke ~900 atau potong dengan anggaran UTF-16.

## F-5 — `_short(limit<=0)` mengembalikan `"…"` · Info

`_short("abc", 0)` → `"…"` (len 1), `_short("abc", -5)` → `"…"` karena `text[:max(limit-1,0)]` = `""` lalu `+ "…"`. Semua pemanggilan nyata memakai limit ≥40 (`alerts.py:167,170,177,180,184,186`; `summarize_*:144,148`) sehingga tidak berpengaruh. `_short(None, 200)` → `""` aman.

---

## Hasil lolos (penting — regression guard)

- **Escaping field seller:** `title` (`<b>fake</b>`, `<script>`, `</b></i></a>evil`, `&amp &lt &unknown;`, quotes, `%s {0}`), `location`, `seller_name`, `raw_description` (termasuk 10.000–50.000 char, newline+kontrol `\x00\x01\x07\x1b[31m`, hanya newline) — **semua ter-escape sempurna**, tag seimbang (b),(c).
- **Judul kosong/`None`/whitespace** → `(tanpa judul)`, tidak crash. **Emoji ZWJ 10k & campuran** → OK.
- **Boundary entity:** judul 10.000 char dengan `&` tepat di batas potong 120 maupun 1000 — pemotongan selalu terjadi **sebelum** escaping (`_short` pada teks mentah lalu `html.escape`), jadi entitas tidak pernah terbelah. 16 kasus pad `197–204` (amp & lt) lolos.
- **`url` jahat:** quote-break (`" onclick="`), query `&`/`<script>`, scheme `javascript:`, newline di URL — semua ter-escape (`html.escape(url, quote=True)`); hanya panjangnya yang bermasalah (F-1).
- **`summarize_text`/`summarize_listing`:** `None`, `""`, 50.000×`A`, `<b>minus lcd</b>…`, 5.000 newline, judul `None` — **tidak ada exception**; output mentah hanya diteruskan ke kartu lewat `html.escape(summary)` (mis. `Minus: lcd</b> garansi…` menjadi aman di kartu). (d) hijau penuh.
- **Harga ekstrem:** `10**15`, `10**30`, negatif, float — terformat tanpa exception (F-3 hanya untuk string).
- **HELP_TEXT:** len 474, tag seimbang (`b/blockquote/code/i`), ≤4096; tidak ada interpolasi input pengguna (dikirim verbatim dari `start_command`/`help_command`, `c2_handlers.py:454-463`), halaman menu dari dict statis `HELP_PAGES` dengan fallback `start` — tidak ada permukaan injeksi. `render_log` smoke-test bersih (platform & summary ter-escape).
- **Random sweep:** 300/300 tanpa exception; 3 gagal = kelas F-1 yang sama (URL panjang).

## Ringkasan angka

| Suite | Total | Lolos | Gagal |
|-------|-------|-------|-------|
| Terstruktur (`format_deal_alert`) | 64 | 61 | 3 (`price-string`, `platform-amp`, `platform-990`) |
| `summarize_*` langsung | 8 | 8 | 0 |
| `HELP_TEXT`/`HELP_PAGES` | 5 | 5 | 0 |
| Acak seeded (300) | 300 | 297 | 3 (semua F-1) |
| Probe lanjutan (probe2–4) | — | mekanisme F-1/F-2/F-4 terbukti presisi | — |

**Rekomendasi tindak lanjut (prioritas):** (1) escape platform di header — satu baris; (2) potong kartu per-baris agar tidak pernah memotong tag `<a>`; keduanya murah dan menutup kelas bug yang sama untuk sumber listing masa depan. F-3 cukup dijaga konvensi coerce-int di scraper (sudah konsisten). F-4/F-5 catatan presisi, boleh ditunda.
