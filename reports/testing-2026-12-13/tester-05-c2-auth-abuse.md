# TESTER-05 — C2 handlers: auth & abuse

- **Proyek:** `deal-hunter-bot`
- **Tanggal uji:** 2026-12-13 (SE Asia Standard Time, UTC+07:00)
- **Mode:** offline total. Tidak ada `getUpdates`, tidak ada jaringan, tidak ada polling.
  PTB Application tidak pernah di-`initialize()`/di-`start_polling()`; hanya konstruksi
  handler untuk inspeksi wiring. Token pada probe adalah dummy `110201543:***`
  (format contoh dari test yang ada), tidak pernah dipakai untuk request.
- **Bot live:** PID 3440 (`pythonw.exe`) tidak diganggu. Di akhir sesi masih hidup
  (baru saja diverifikasi via `tasklist`, Mem Usage 500 K — konsisten dengan proses launcher).
- **DB:** selalu DB temp di scratch (`.../cache/scratch/tester05/probe.db`, `probe2.db`)
  lewat `core.Database(path)` + `init()` — DB live `deal_hunter.db` tidak pernah dibuka
  oleh probe (mtime-nya berubah pada 19:22:55 oleh proses live, bukan oleh uji ini).
- **Source:** tidak diedit. Tidak ada commit. `git status` menunjukkan modifikasi yang
  sudah ada sebelum uji (mtime source 18:27–18:56, sebelum sesi uji ±19:12–19:22);
  tidak ada file source yang mtime-nya berubah selama uji.
- **Artefak probe (scratch, bukan proyek):**
  `tester05_probe.py` (90 case), `tester05_probe2.py` (27 case),
  `tester05_probe3.py`/`probe4.py` (gagal di harness — lihat Batasan),
  `tester05_probe5.py` (dispatch final, 29 case). Output: `tester05_results*.txt`, `tester05_stderr*.txt`.
- **Versi:** python-telegram-bot 22.8 (`.venv`), Python 3.13 (Microsoft Store build, lihat traceback).

## Ringkasan eksekutif

Gerbang otorisasi **bekerja untuk jalur live yang terdaftar**: `build_application`
(`bot/c2_handlers.py:689-724`) membungkus **semua** `CommandHandler`
(start/help/filter/watch/list/status/log/export/blacklist) **dan** kedua
`CallbackQueryHandler` dengan `authorized_only(authorized_chat_id)`. Dari chat asing
(424242), semua command & callback **silent-ignore**: 0 reply, 0 jawaban callback,
0 exception, 0 perubahan DB, dan `/export` asing tidak menulis file CSV.

Tidak ditemukan kebocoran data ke asing, tidak ditemukan injeksi HTML/SQL yang lolos,
dan argumen kosong/unicode/emoji ditangani tanpa crash. Temuan adalah soal
**robustness & konsistensi** (reply > 4096 akan ditolak Telegram, overflow int64 lolos
sebagai exception mentah di jalur callback, `@BotName` mencemari nama/kata, serta tidak
ada global error handler), bukan bypass auth. Tidak ada temuan severity Tinggi/Kritis.

## Metodologi

Fake Update/Context mengikuti pola `tests/test_telegram_format.py` &
`tests/test_telegram_help_filter.py`:

- `FakeMessage.reply_text/reply_document` merekam panggilan (tidak ada jaringan).
- `FakeQuery.answer/edit_message_text` merekam toast & edit.
- `fake_context(db)`: `SimpleNamespace(args, application.bot_data={db, log_dir, authorized_chat_id})`
  dengan `db` = `core.Database` asli pada file temp (bukan FakeDB) agar jalur SQL asli ikut teruji.
- Guard diuji **persis seperti terdaftar**: `guard = c2.authorized_only(999)` lalu
  `guard(c2.watch_command)` dst. — wrapper yang sama dengan yang dipakai `build_application`.
- Mutasi DB dideteksi dengan snapshot `(rules id+name+blacklist+keywords, blocked sellers, stats)`
  sebelum/sesudah setiap case.
- Pemetaan wiring diverifikasi dengan membangun Application (offline, tanpa initialize)
  dan menginspeksi `app.handlers`: 9 CommandHandler + 2 CallbackQueryHandler (satu ber-pattern
  `^(menu|help|filter):`, satu catch-all), semuanya `callback` menunjuk fungsi handler asli
  `__qualname__` (start_command, …, handle_callback_query). `app.error_handlers` kosong
  (tidak ada error handler global terdaftar).
- Dispatch PTB diverifikasi dengan objek `telegram` asli (bukan fake) pada probe5:
  `CommandHandler("watch", dummy).check_update(update)` dengan `Message.set_bot(bot)`
  dan `bot._bot_user.username="DealHunterBot"` (API PTB 22.8 yang benar; probe3/4 yang
  gagal adalah bug harness, bukan bug bot — lihat Batasan).

## Hasil uji (1) — chat/user asing harus silent-ignore

Owner = `999`, asing = `424242`. Hasil: **semua PASS** pada jalur ter-guard.

| Case | Hasil |
|---|---|
| `FOREIGN_CMD /start /help /filter /watch /list /status /log /export /blacklist` | 9/9: 0 reply, 0 doc, `exc=null`, `ret=None`, DB tidak berubah. `/watch` asing dengan arg lengkap tidak membuat rule. `/blacklist` asing tidak mengubah blacklist. |
| `FOREIGN_CB menu:home, menu:list, help:target, filter:platform:olx, filter:reset:all` | 0 answer, 0 edit, DB tidak berubah. |
| `FOREIGN_CB pause:1, resume:1, delete:1, block:olx:SeedSeller, pause:abc, weird:action` | 0 answer, 0 edit, DB tidak berubah (rule seed tetap aktif, seller tidak terblokir). |
| `FOREIGN_CHAT_OWNER_USER /watch` (chat asing, `from_user`=999) | Silent-ignore. Kredensial adalah **chat_id**, bukan user_id — benar untuk bot single-owner. |
| `NONE_CHAT /start` (`effective_chat=None`, diperbaiki di probe2) | Silent-ignore, 0 reply, tanpa exception. |
| `FOREIGN_EXPORT file_exists` | `listings_export.csv` tidak dibuat oleh asing (file baru muncul hanya setelah `/export` owner). |

Catatan desain (bukan bug): `authorized_only` hanya membandingkan `effective_chat.id`.
`OWNER_CHAT_FOREIGN_USER /status` (chat=999, user=424242) **dilayani** (1 reply status),
karena di grup, chat yang terotorisasi = semua member boleh memicu. Untuk bot private
single-owner ini dapat diterima; bila bot pernah dibuka di grup, pertimbangkan juga cek `effective_user`.

Inti pengaman (`bot/c2_handlers.py:30-43`):

```python
chat = update.effective_chat
if chat is None or chat.id != authorized_chat_id:
    return None  # Silent: no reply, no log noise for strangers.
```

## Hasil uji (2) — argumen kosong / raksasa / unicode / HTML / quote (sebagai owner)

| Case | Hasil |
|---|---|
| `/watch`, `/watch HanyaNama`, `/watch Nama \| kw`, `/watch \| \|` | Ditolak dengan pesan format (144 char), DB tidak berubah, tanpa exception. |
| `/watch Nama \| kw \| abc-def`, `2000000-800000`, `-5-100` | Ditolak "Rentang harga tidak valid", DB tidak berubah. |
| `/watch 99999999999999999999999-...` (int > int64) | **Tidak crash proses**: handler menangkap `Exception` dari `add_rule`, membalas `❌ Terjadi kesalahan: Python int too large to convert to SQLite INTEGER` (70 char), DB tidak berubah. Tapi exception mentah `OverflowError... SQLITE INTEGER` muncul di stderr log (`logger.exception("add_rule failed")`, `c2_handlers.py:513-515`) — lihat F-02. |
| `/watch ... \| 0-0` | Diterima (rule `0-0`). Konsistensi rendah, bukan crash (F-07). |
| `/watch ExtraRule \| kw \| 1-2000000 \| junk-extra` | Diterima; segmen ke-4 diabaikan diam-diam (F-07). |
| `/watch` nama 5000 char (di luar batas Telegram) | Rule dibuat, **reply 5076 char** (> 4096 → Telegram menolak `sendMessage`), `exc=null` di harness karena FakeMessage tidak menegakkan batas. F-03. |
| `/watch` nama 4050 char (pesan masuk masih legal <4096) | Rule dibuat, **reply 4126 char** (> 4096 → ditolak Telegram). F-03. |
| `/watch` unicode+emoji `Samsüng 📱 — café \| samsung, 📱` | Diterima, tersimpan verbatim (`stored=true`), reply benar. PASS. |
| `/watch <b>PWN</b><script>alert(1)</script> \| <i>kw</i>` | Reply ter-escape (`&lt;b&gt;PWN&lt;/b&gt;&lt;script&gt;...`, `raw_tag_present=false`). `/list` kemudian juga ter-escape (render memakai `html.escape`). PASS — tidak ada injeksi HTML. |
| `/watch '; DROP TABLE rules; --` | Tersimpan literal (parameterized query), tabel utuh (9 rule). PASS — tidak ada SQLi. |
| `/watch Nama "quoted" 'single' \| kw"q` | Ter-escape (`&quot;`, `&#x27;`), tanpa exception. PASS. |
| `/watch@DealHunterBot AtRule \| kw \| 1-2` | **Nama tercemar**: tersimpan `@DealHunterBot AtRule`. PTB memang me-route command ini ke handler (lihat uji dispatch), tetapi `watch_command` hanya memotong prefix `/watch`, bukan `@BotName`. F-04. |
| `text=None` (pesan non-teks) ke fungsi mentah | Balas format-salah, tanpa exception (`(update.effective_message.text or "")`). PASS. |
| `/blacklist` tanpa arg | Ditolak dengan contoh format, DB tidak berubah. PASS. |
| `/blacklist <b>evil</b>, "quoted", 📱emoji, pad;--` | Reply ter-escape, 4 kata tersimpan di semua rule aktif. PASS. |
| `/blacklist` kata 4050 char | **Reply 4109 char** (> 4096). F-03. Kata raksasa juga tersimpan ke blacklist semua rule aktif. |
| `/blacklist@DealHunterBot kataku` | **Kata tercemar**: `@DealHunterBot` ikut terblokir selain `kataku`. F-04. |
| `/log <b>olx</b>` | Header ter-escape (`&lt;b&gt;olx&lt;/b&gt;`), 0 listing, tanpa exception. PASS. |
| `/log` platform 5000 char | **Reply 5163 char** (> 4096): header tidak diiris pada jalur kosong. F-03. Render non-kosong juga 3947 char (aman, karena cap 3900 + footer) — celahnya hanya jalur kosong & header platform panjang. |
| Smoke owner `/start /help /filter /list /status /export` | Semua membalas normal; `/export` menulis CSV (177 byte) + `reply_document`. PASS. |
| CB `pause:abc`, `pause:`, `pause` | Toast `❌ ID rule tidak valid.` / `❌ Data tidak valid.`, tanpa exception, DB tidak berubah. PASS. |
| CB `delete:` + 30 digit (`9`×30) | **Exception lolos**: `OverflowError: Python int too large to convert to SQLite INTEGER` dari `handle_callback_query` (`callbacks.py:144`) — tidak ada toast, tidak ada fallback. F-02. |
| CB `block:olx:` (seller kosong) | Toast `❌ Nama penjual kosong.`, DB tidak berubah. PASS. |
| CB `block::TokoKosong` (platform kosong) | Diterima: tersimpan key `:tokokosong` dengan toast `🚫 Penjual diblokir: :tokokosong`. F-06. |
| CB `block:olx:` + seller 5000 char | Tersimpan, **toast 5024 char** (> 4096). F-03 (callback answer Telegram juga dibatasi 4096). |
| CB `menu:xyzunknown`, `help:xyzunknown` | Fallback ke main menu (edit halaman home), tanpa exception. PASS (perilaku fail-soft yang disengaja di `_edit_menu`/`_edit_help_page`). |
| CB `filter:max_price:abc` | Gagal parse int → `max_price=None` (semua), halaman filter tampil normal. PASS. |
| CB `filter:platform:<b>x</b>` | Ditampilkan sebagai `&lt;B&gt;X&lt;/B&gt;` (upper-case dari `.title()` setelah escape). PASS. |
| CB data kosong `""` | Toast `❓ Aksi tidak dikenal.`, tanpa exception. PASS. |
| CB data `None` | Return awal, 0 answer/edit. PASS. |
| Update tanpa atribut `effective_chat` sama sekali | `AttributeError` di dalam guard (probe2, `NOATTR_CHAT`). Hanya mungkin pada fake/bug pemanggil; Update PTB asli selalu punya atribut (bisa None). F-05 (Info). |

## Hasil uji (3)+(4) — dispatch: tak dikenal & teks biasa

Menggunakan `CommandHandler.check_update` PTB 22.8 dengan objek telegram asli (probe5).
Kunci penting: PTB hanya me-route bila entity pertama adalah `bot_command` pada offset 0
(persis seperti yang dikirim Telegram asli) **dan** username bot cocok.

| Teks masuk (entity bot_command) | `check_update("watch")` | Keterangan |
|---|---|---|
| `/watch Nama \| kw \| 1-2` | MATCH, args=`['Nama','\|','kw','\|','1-2']` | Normal. |
| `/watch@DealHunterBot Nama ...` | MATCH | Di grup memang harus route — tapi handler tidak membersihkan `@BotName` (F-04). |
| `/watch@OtherBot Nama` | no-match | Benar: untuk bot lain, diabaikan. |
| `/tidakada` (command tak dikenal) | no-match | Semua handler lain juga no-match → **tidak ada yang membalas**. PASS (tidak ada unknown-command handler, memang tidak ada yang terdaftar). |
| `/watchx Nama` | no-match | Bukan prefix-match. PASS. |
| `/WATCH Nama` | MATCH (case-insensitive) | Lalu `watch_command` memotong prefix secara case-insensitive: cek `parts[0].lower().startswith("/watch")` lalu potong `len("/watch")` karakter (`bot/c2_handlers.py:471-472`), jadi `/WATCH` ikut terpotong dengan benar. PASS. |
| `halo bot biasa` (teks biasa) | no-match | Tidak ada MessageHandler teks → bot diam total. PASS. |
| `` (kosong) | no-match | PASS. |
| `/start` ke handler watch | no-match | (Akan MATCH ke handler start, lalu guard.) |
| `/watch` tanpa arg | MATCH args=`[]` | Sampai ke handler → balas format-salah (diuji di atas). PASS. |
| Tanpa entity bot_command (teks polos `/watch ...`) | no-match | Sesuai perilaku Telegram asli (command selalu punya entity). |

`CallbackQueryHandler` ber-pattern `^(menu|help|filter):`:
`menu:home/help:target/filter:platform:olx` MATCH; `pause:1/block:olx:X/weird` no-match
(tertangani handler catch-all kedua — keduanya sama-sama di-guard);
`""` (kosong) MATCH ke handler pattern-lalu-guard (karena regex match terhadap string kosong
memberi falsy tapi handler pertama… pada praktiknya data kosong berakhir di
`handle_callback_query` → toast "Aksi tidak dikenal." seperti teruji). Keduanya di-guard.

## Temuan & severity

| ID | Severity | Temuan | Bukti (kasus probe) | Lokasi |
|---|---|---|---|---|
| F-01 | **Rendah** | Handler mentah (`start_command`, `watch_command`, `handle_callback_query`, …) **tidak punya auth sendiri** — proteksi 100% bergantung pada wrapper `authorized_only` di registrasi. Pemanggilan langsung (atau registrasi masa depan yang lupa `guard(...)`) membuka penuh: probe `RAW_UNGUARDED_FOREIGN /watch` membuat rule dari chat asing (DB berubah, 1 reply). Saat ini wiring benar (verifikasi di bawah), jadi ini risiko pemeliharaan, bukan bypass aktif. | `RAW_UNGUARDED_FOREIGN` | `bot/c2_handlers.py:454-686`, `bot/callbacks.py:95` |
| F-02 | **Rendah** | Int64 overflow lolos tidak tertangani di jalur callback: `delete:`+30digit → `OverflowError` mentah, tanpa toast (handler callback tidak dibungkus try/except, dan tidak ada error-handler global). Jalur `/watch` aman (tertangkap → reply error), tetapi stderr tercemar traceback. | `AUTH CB delete-int64-overflow`, `AUTH /watch overflow-price` + `tester05_stderr.txt` | `bot/callbacks.py:127-146`, `bot/c2_handlers.py:504-516` |
| F-03 | **Rendah** | Reply > 4096 char (batas Telegram) pada arg raksasa: confirm `/watch` 4126 char (nama 4050), `/blacklist` 4109 char, `/log` kosong+platform 5163 char, toast block 5024 char. Pada bot live, Telegram menolak kirim (`BadRequest: Message is too long`) → owner tidak dapat konfirmasi walau mutasi DB sudah terjadi, dan exception tak tertangani di jalur yang tidak dibungkus (mis. `watch_command` tidak punya try di sekitar `reply_text` sukses-param; `handle_callback_query` sama) berpotensi masuk log PTB sebagai error update. | `AUTH /watch 4050char-name`, `AUTH /blacklist 4050char-word`, `AUTH /log 5000char-platform`, `RENDER_LOG empty len=5163`, `AUTH CB block 5000char answer-len=5024` | `bot/c2_handlers.py:466-524,563-583,646-672`, `bot/callbacks.py:148-161` |
| F-04 | **Info** | `@BotName` tidak dibersihkan: `/watch@BotName X \| …` menyimpan nama `@BotName X`; `/blacklist@BotName kata` ikut memblokir kata `@BotName`. Juga `/blacklist` memotong tepat `len("/blacklist")` tanpa verifikasi batas kata. | `AUTH /watch@BotName stored-name`, `AUTH /blacklist@BotName stored-words` | `bot/c2_handlers.py:468-473,648-650` |
| F-05 | **Info** | Guard mengasumsikan `update.effective_chat` selalu ada; update tanpa atribut itu melempar `AttributeError` di dalam guard. Update PTB asli selalu punya atribut ini (None untuk update tak ber-chat), jadi hanya relevan untuk fake/test. | `NOATTR_CHAT /start` | `bot/c2_handlers.py:35-39` |
| F-06 | **Info** | Callback `block::Seller` (platform kosong) diterima & tersimpan sebagai `:seller`; platform juga tidak divalidasi terhadap daftar platform dikenal. | `AUTH CB block empty-platform` | `bot/callbacks.py:148-160`, `core/database.py:316-331` |
| F-07 | **Info** | Konsistensi input longgar (owner-only, dampak kecil): rentang `0-0` diterima; segmen `\|` ke-4+ pada `/watch` diabaikan diam-diam; tidak ada batas panjang nama/keyword/kata blacklist; tidak ada batas jumlah keyword. | `AUTH /watch zero-zero`, `AUTH /watch extra-segment` | `bot/c2_handlers.py:466-524` |
| F-08 | **Info** | Tidak ada error handler global (`app.add_error_handler` tidak pernah dipanggil; `app.error_handlers` kosong pada inspeksi wiring). Exception handler yang lolos (F-02/F-03) hanya tercatat oleh logger default PTB. | Inspeksi `build_application` | `bot/c2_handlers.py:689-724`, `main.py` |

Tidak ditemukan: bypass auth dari asing, reply ke asing, kebocoran data (list/status/log/export)
ke asing, injeksi HTML/SQL yang lolos, crash proses, atau kerusakan DB.

## Verifikasi wiring (bukti gerbang terpasang)

`build_application(dummy_token, 999, db, log_dir)` dibangun offline; `app.handlers[0]` berisi
11 handler, **semua** `callback.__qualname__` menunjuk fungsi asli dan grup 0:

- CommandHandler ×9: start, help, filter, watch, list, log, export, blacklist, status —
  masing-masing `guard(<fungsi>)`. Satu-satunya cara fungsi asli terpanggil lewat Application
  adalah melalui wrapper guard.
- CallbackQueryHandler ×2: `guard(handle_callback_query)` ber-pattern `^(menu|help|filter):`,
  dan `guard(handle_callback_query)` catch-all.

Verifikasi juga dari kode: `main.py:65-70` meneruskan `authorized_chat_id=int(TELEGRAM_CHAT_ID)`
dari `.env` ke `build_application`; token/chat kosong → `RuntimeError` saat startup
(`main.py:48-53`), jadi tidak ada mode "tanpa owner" yang diam-diam terbuka.

## Batasan & kegagalan harness (transparansi)

- Probe3/probe4 awal untuk dispatch **gagal di harness**, bukan di bot:
  PTB 22.8 `CommandHandler.check_update(update)` tidak menerima kwarg `application=`,
  tidak ada method `set_bot` pada handler, dan `Bot.username` membaca `_bot_user.username`.
  Ketiganya diperbaiki pada probe5 (`Message.set_bot(bot)` + `User(username=...)`) dan
  seluruh matrix dispatch terverifikasi bersih di sana. Hasil probe3/4 yang error
  `RuntimeError: no bot associated` **tidak** dipakai sebagai bukti perilaku bot.
- Satu case awal `NONE_CHAT` salah harness (`effective_chat` tidak benar-benar None karena
  parameter default) sehingga sempat tampak ada reply; diperbaiki di probe2
  (`NONE_CHAT_CORRECTED`: 0 reply). Yang benar adalah hasil probe2.
- `AUTH render_list escapes stored HTML` pada probe1 sempat membaca `escaped_present=false`
  karena render teriris pada 3900 char sebelum mencapai rule HTML; probe2 dengan satu
  rule HTML membuktikan escape benar (`raw_script=false, escaped=true`).
- Reply dibatasi 4096 oleh Telegram **tidak** dapat dibuktikan lewat FakeMessage
  (fake menerima apa pun) — F-03 disimpulkan dari panjang teks terukur vs batas dokumentasi
  Telegram, dan dari tidak-adanya pemotongan pada jalur terkait. Perilaku live yang diharapkan:
  `telegram.error.BadRequest("Message is too long")`.
- Uji dilakukan terhadap salinan kode saat ini; `git status` menunjukkan working tree
  sudah termodifikasi sebelum sesi (file tak ter-commit dari pekerjaan lain). Laporan ini
  tidak menilai perubahan tersebut.
- Tidak ada uji jaringan sama sekali: perilaku PTB saat bot benar-benar menerima update
  asing mengandalkan kode guard + wiring yang terverifikasi di atas.

## Verdict

**LOLOS dengan catatan (PASS with notes).**

Dari chat asing, seluruh permukaan C2 (9 command + semua callback, termasuk
pause/resume/delete/block) **silent-ignore tanpa reply, tanpa exception, tanpa mutasi DB,
tanpa file export**. Argumen abuse dari owner tidak menghasilkan crash proses, injeksi
HTML/SQL lolos, atau kerusakan data; unicode/emoji aman.

Sisa risiko bersifat robustness pemeliharaan, semuanya severity Rendah/Info:
F-01 ketergantungan penuh pada wrapper registrasi, F-02 overflow callback tanpa toast,
F-03 reply >4096 pada arg raksasa, F-04 polusi `@BotName`, F-05 asumsi atribut guard,
F-06 platform block kosong, F-07 validasi input longgar, F-08 tanpa error handler global.

Rekomendasi tindak lanjut (di luar scope uji ini, tidak dikerjakan):
bungkus definitif `handle_callback_query` dengan try/except + toast umum; potong/validasi
semua reply & toast ke ≤4096 dan input ke batas wajar (mis. nama ≤200, kata ≤100) sebelum
tulis DB; bersihkan sufiks `@BotName` di `/watch` & `/blacklist`; validasi platform pada
`block:`; daftarkan satu `add_error_handler` yang mencatat exception tanpa membocorkan detail ke chat asing.
