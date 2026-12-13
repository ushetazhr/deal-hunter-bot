# TESTER-12 — Concurrency & Stress Offline (2026-12-13)

Probe offline total: fake bot/context/update/DB saja, tanpa jaringan, tanpa DB asli,
tanpa edit source, bot live PID 3440 tidak disentuh. Probe: scratch `tester12_probe.py`,
seed acak tetap `20261213`, interpreter `.venv/Scripts/python.exe`, runtime < 1 detik.

## Hasil per tugas

| # | Tugas | Iterasi | Exception | Mean (ms) | p95 (ms) | Max (ms) | Total |
|---|-------|---------|-----------|-----------|----------|----------|-------|
| 1 | `format_deal_alert` input acak (judul/desk kosong, None, `<b>` injection, harga 0/negatif/raksasa, URL ber-kutip, string 500 char) | 1000 | 0 | 0.085 | 0.456 | 0.854 | 0.091 s |
| 2a | Toggle filter `_apply_filter_action`, 4 thread × state terpisah | 200 | 0 | — | — | — | 0.001 s |
| 2b | Toggle filter, 4 thread × state bersama yang sama | 200 | 0 | — | — | — | 0.001 s |
| 2c | Lazy-init `_filter_state` 4 thread pada context kosong | 200 | 0 | — | — | — | — |
| 3 | Fake handlers `/start /help /filter /list /log /status` ×50 + `/start` tak-terotorisasi ×30 + chat `None` ×10 | 340 | 0 | 0.033 | 0.076 | 0.110 | — |
| 4 | Fuzz `summarize_text`/`summarize_listing` dari kata kunci minus/sein/inter/resmi/baterai (+ defect words, `%`, string 5000 digit, `<script>`, "minus "×50) | 1000 | 0 | 0.073 | 0.430 | 1.450 | 0.077 s |

**Total: 2.940 iterasi, 0 exception, 0 hang, 0 crash.**

Detail handler (mean ms/call): `/status` 0.005 · `/log` 0.024 · `/help` 0.036 · `/list` 0.037 · `/start` 0.040 · `/filter` 0.074 (terberat: render + keyboard). Semua output handler berisi reply; wrapper `authorized_only` membuang diam-diam chat tak dikenal (30/30 tanpa reply, tanpa exception) dan aman untuk `effective_chat=None` (10/10).

Invariant format terverifikasi di 1000/1000 panggilan: output selalu `str` dan ≤ 1000 char (`DEAL_CAPTION_MAX`). Fuzz ringkasan: 1000/1000 output `str`, tidak ada yang > 300 char.

## Severity & catatan

- **CRITICAL/HIGH/MEDIUM: tidak ada.**
- **LOW (INFO) — state bersama tanpa lock:** 4 thread menulis dict filter yang sama selesai tanpa korupsi (kunci & tipe selalu valid, GIL membuat assignment atomik), tetapi secara semantik ini *last-writer-wins* — toggle yang bersamaan bisa saling menimpa (bukan race crash). Tidak teramati kegagalan pada 200 op. Di produksi handler PTB berjalan di satu event loop asyncio, jadi jalur thread tidak tercapai; bila suatu hari filter-state diakses dari thread, tambahkan `threading.Lock`.
- **LOW (INFO) — lazy-init check-then-set:** pola `get` → buat → simpan di `_filter_state` secara teoretis bisa membuat dua dict berbeda di bawah thread race; tidak teramati dalam 200 op (setdefault + GIL). Risiko sama dengan di atas: tidak tercapai di model event-loop saat ini.

## Verdict

**PASS.** Formatter, filter toggle (termasuk akses multi-thread), fake handlers, dan fuzz `summarize_*` tahan 2.940 iterasi offline tanpa exception/hang; latensi kasar semuanya sub-milidetik (max 1.45 ms pada input fuzz ekstrem). Tidak ada temuan yang menghalangi; dua catatan LOW bersifat preventif untuk perubahan arsitektur di masa depan.
