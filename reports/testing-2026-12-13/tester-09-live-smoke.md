# TESTER-09 Live Smoke Test (Terbatas)

- Proyek: `deal-hunter-bot`
- Waktu eksekusi (UTC): 2026-12-13T12:14:14Z sampai 2026-12-13T12:14:38Z
- Waktu lokal (WIB, UTC+7): sekitar 19:14
- Metode: HTTP langsung ke Telegram Bot API dari Python di `.venv` proyek. Token dan chat id dibaca dari `.env` di dalam Python; nilainya tidak dicetak dan tidak ditulis di laporan ini.
- Batasan yang dipatuhi: tanpa `getUpdates` (poller live di PID 3440 tidak diganggu), tanpa `sendPhoto`, tepat 3 `sendMessage` berlabel `TESTER-09`, sekuensial dengan jeda 2,5 detik antar kirim.

## Verdict

**PASS** - smoke live berhasil. Semua call API mengembalikan HTTP 200 dan `ok=true`. Webhook kosong (mode polling benar, tidak ada konflik webhook), daftar command lengkap, dan 3 pesan probe terkirim.

Satu observasi non-blokir (severity LOW) soal latensi `getWebhookInfo` yang jauh lebih lambat dibanding call lain. Lihat bagian Severity.

## Hasil per call

| # | Method | HTTP | ok | Latensi (ms) | Inti hasil |
|---|--------|------|----|--------------|------------|
| 1 | `getMe` | 200 | true | 1047,7 | Bot `@AscenvyBot` |
| 2 | `getWebhookInfo` | 200 | true | 11134,8 | URL kosong, pending 0, tanpa error terakhir |
| 3 | `getMyCommands` | 200 | true | 966,3 | 9 command, termasuk `filter` |
| 4 | `sendMessage` plain-1 | 200 | true | 2879,4 | `message_id` 77 |
| 5 | `sendMessage` html-2 | 200 | true | 1763,2 | `message_id` 78, `parse_mode=HTML` diterima |
| 6 | `sendMessage` plain-3 | 200 | true | 1000,1 | `message_id` 79 |

### 1. getMe

- `id`: 9022518852
- `username`: AscenvyBot
- `first_name`: Ascenvy
- `is_bot`: true
- `can_join_groups`: true
- `can_read_all_group_messages`: false

### 2. getWebhookInfo

- `url` kosong: ya (bot berjalan dalam mode polling, bukan webhook)
- `pending_update_count`: 0
- `last_error_date`: null
- `last_error_message`: null
- `max_connections`: null
- `allowed_updates`: null

URL webhook selalu kosong sehingga tidak ada nilai URL yang perlu disembunyikan di laporan ini. Pending 0 konsisten dengan poller yang sehat dan tidak ada antrean update yang menumpuk pada saat pengujian.

### 3. getMyCommands

Total 9 command, dan `filter` ada di daftar:

| Command | Deskripsi |
|---------|-----------|
| `start` | Buka menu utama |
| `help` | Lihat panduan lengkap |
| `filter` | Saring tampilan listing (sementara) |
| `watch` | Tambah target harga baru |
| `list` | Lihat semua target saya |
| `status` | Cek kesehatan worker |
| `log` | Lihat listing terbaru |
| `export` | Unduh CSV / log mentah |
| `blacklist` | Blokir kata / penjual |

(Karakter emoji pada deskripsi asli diringkas tanpa emoji di tabel ini agar encoding laporan tetap aman; nama command dan isi deskripsi sama.)

### 4. sendMessage probe (3 pesan, tidak lebih)

| Label | Isi probe | parse_mode | message_id | ok |
|-------|-----------|------------|------------|----|
| plain-1 | `TESTER-09 plain probe 1/3 smoke 2026-12-13` | - | 77 | true |
| html-2 | `TESTER-09 HTML probe 2/3 <b>test</b>` | HTML | 78 | true |
| plain-3 | `TESTER-09 plain probe 3/3 smoke done 2026-12-13` | - | 79 | true |

- `message_id` berurutan 77, 78, 79 pada chat yang sama, menguatkan bahwa ketiga pesan masuk ke chat owner yang benar dan berurutan.
- Probe HTML berisi tag `<b>test</b>` dengan `parse_mode=HTML` dan Telegram menerima tanpa error 400, sehingga jalur parse_mode HTML pada bot valid di sisi API.

## Severity findings

| Severity | Temuan | Bukti | Rekomendasi |
|----------|--------|-------|-------------|
| LOW | Latensi `getWebhookInfo` anomali tinggi: 11134,8 ms, sekitar 10 kali call termurah lain (`getMyCommands` 966,3 ms, `getMe` 1047,7 ms) dan jauh di atas `sendMessage` termahal (2879,4 ms). | Tabel hasil per call di atas. | Kemungkinan besar transient jaringan atau respons lambat sesaat dari Telegram, karena semua call lain normal dan `getWebhookInfo` tetap `ok=true`. Pantau pada smoke berikutnya; bila berulang di atas 10 detik, selidiki jaringan/host. Tidak memblokir verdict. |
| INFO | Tampilan visual bold pada probe HTML tidak diverifikasi langsung oleh tester. | `sendMessage` html-2 `ok=true` dengan `message_id` 78, tetapi tester dilarang membaca update/chat (`getUpdates` dilarang) sehingga tidak ada konfirmasi render dari sisi tester. | Konfirmasi visual oleh owner: kata `test` pada pesan TESTER-09 kedua (message_id 78) seharusnya tampil tebal. |
| INFO | Tidak ada webhook terdaftar dan tidak ada error webhook terakhir. | `url` kosong, `last_error_message` null, `pending_update_count` 0. | Tidak ada tindakan. Pertahankan mode polling selama bot berjalan sebagai proses yang selalu aktif. |

Tidak ditemukan temuan severity HIGH atau CRITICAL. Tidak ada error API (`ok=false`) pada call mana pun.

## Catatan metode dan batas pengujian

- Urutan eksekusi: `getMe`, `getWebhookInfo`, `getMyCommands`, lalu 3 `sendMessage` sekuensial dengan jeda 2,5 detik (di atas minimum 2 detik yang disyaratkan).
- Latensi diukur end-to-end per call dari sebelum request sampai respons selesai dibaca, dalam milidetik.
- Tester hanya mengirim pesan; membalas atau membaca pesan, menangani command dari user, dan perilaku poller di luar smoke ini berada di luar cakupan laporan.
- Karena batas maksimal 3 pesan sudah habis terpakai untuk pengujian ini, pengujian lanjutan yang butuh kirim pesan harus menunggu penugasan tester berikutnya.
