# TESTER-07 — Alert Sending Resilience (offline FakeBot)

| Field | Value |
|---|---|
| Date | 2026-12-13 |
| Tester | tester-07 (subagent, offline) |
| Scope | `bot/alerts.py::send_deal_alert` — photo→text fallback, exception propagation, caption cap, slow-bot behaviour |
| Method | FakeBot objects only; **no Telegram network, no token, no source edits, no commits, no real DB** |
| Probe | `…/AppData/Local/hermes/cache/scratch/tester07_probe.py` → `tester07_results.json` |
| Interpreter | `.venv/Scripts/python.exe` (Python 3.13.14) |
| Bot live PID 3440 | **not touched** (probe never connects to Telegram) |
| Production caller | `main.py:150` inside `scan_once()` nested loops; outer `run()` loop catches `Exception` only around whole `scan_once()` (line 192) — **no try around `send_deal_alert`** |

## Verdict (short)

Fallback photo→text works for generic errors and `telegram.error.BadRequest`.
**But the same function lets a `send_message` failure propagate out** — variant (e)
fails the requirement "exception TIDAK boleh propagate". In production that aborts
the *entire* scan cycle at `main.py:150` (outer loop logs "Scan cycle failed" and
restarts after `SCAN_INTERVAL_SECONDS`). One bad listing alert can skip the rest of
the cycle's deals. → **FAIL on (e); HIGH severity.**

## Per-variant results

Notation: *calls recorded* = FakeBot log. Caption/text length 301 for base listing.

### (a) `send_photo` raises generic `RuntimeError` → must fallback to text — ✅ PASS

- Calls: `send_photo(chat_id=999, photo=https://img.example/broken.jpg, caption_len=301, parse_mode=HTML, reply_markup=✓)` → raised `RuntimeError("bad photo url: 404")`
- Then: `send_message(chat_id=999, text_len=301, parse_mode=HTML, disable_web_page_preview=True, reply_markup=✓)`
- `fallback_text_equals_caption = True` (text card identical to photo caption)
- Warning logged: `send_photo failed for olx:123, fallback to text: bad photo url: 404`
- Outcome: `ok`, no exception escapes. **Fallback works.**

### (b) `send_photo` raises `telegram.error.BadRequest` (parse error) → fallback — ✅ PASS (with caveat)

- Calls: `send_photo(...)` → raised `BadRequest("Bad Request: can't parse entities: Unsupported start tag")`
- Then: `send_message(...)` with same 301-char text. Outcome `ok`.
- Caveat: fallback re-sends the **same HTML** that just failed parsing. If the parse
  error is caused by the caption HTML itself (not the photo URL), the fallback
  `send_message` will raise the same `BadRequest` → see (e2). In this probe the
  fallback bot accepted the text, so only the photo-path failure was exercised.

### (c) `send_photo` succeeds → no duplicate text — ✅ PASS

- Calls: exactly one `send_photo(chat_id=999, photo=https://img.example/x.jpg, caption_len=301, parse_mode=HTML, reply_markup=✓)`
- `send_message` calls: **0**. No warnings. Outcome `ok`.

### (d) `image_url` empty / `None` / whitespace → straight to text — ✅ PASS (all three)

| Variant | Calls | Outcome |
|---|---|---|
| `image_url=""` | 1× `send_message(text_len=301, …)` | `ok` |
| `image_url=None` (non-string) | 1× `send_message(...)` | `ok` — `(listing.image_url or "").strip()` guards it |
| `image_url="   "` | 1× `send_message(...)` | `ok` — `.strip()` check |

No `send_photo` attempted in any sub-case. No warnings.

### (e) `send_message` raises → exception must NOT propagate — ❌ **FAIL (HIGH)**

**(e1) photo fails AND fallback text fails**

- Calls: `send_photo(...)` → `RuntimeError("photo down")` → warning logged →
  `send_message(...)` → `RuntimeError("telegram unreachable")`
- **Outcome: `raised` — `RuntimeError: telegram unreachable` propagates out of
  `send_deal_alert`.** The `send_message` at `alerts.py:255-261` sits *outside* the
  try/except (which wraps only `send_photo`).

**(e2) no image, `send_message` raises `BadRequest` (parse error)**

- Calls: 1× `send_message(...)` → `BadRequest`
- **Outcome: `raised` — propagates out.** No warning logged (silent escape).

**(e3) scanner-loop impact demo** — mimics `main.py:144-156` (loop over listings,
no try around the send):

- Listing 0 → `send_message` raises → **loop aborted**; listings 1 and 2 never
  reached (`reached=[0]`, `never_reached=[1,2]`).
- In production `main.py` has no per-listing try around `send_deal_alert`;
  the outer `run()` try (line 192) catches it only after aborting the whole
  `scan_once()` — remaining keywords/platforms/listings of that cycle are skipped
  until the next interval.

→ Requirement (e) **not met** for both paths (fallback-text failure and text-only
failure). This is the headline finding.

### (f) Caption >1024 with very long photo listing → must truncate safely — ⚠️ PARTIAL (MEDIUM)

**(f1) Long title** (`title` = 5000 chars): caption length **390**, HTML intact
(anchor closed, `</a>` present). Title is `_short(…,120)`-capped and the
oversize-branch re-cuts the title blockquote. ✅ for this shape.

**(f2) Extreme URL** (`url` = `https://example.com/` + 3000×`a`):

- Caption length exactly **1000** (`DEAL_CAPTION_MAX`) — under Telegram's 1024 cap. ✅ length
- **But HTML is broken:** `<a ` open count 1, `</a>` count **0**, the `href="…"`
  closing quote never appears; message ends mid-URL with bare `aaaa…`.
  Root cause (`alerts.py:227-237` `format_deal_alert`): the oversize branch only
  shrinks the *title blockquote*; when `budget < 10` (URL line itself huge) it
  falls through to the hard `return text[:DEAL_CAPTION_MAX]`, slicing through the
  anchor tag.
- Real Telegram would reject this with `Bad Request: can't parse entities`
  (unclosed tag / unterminated attribute) → photo path fails → fallback re-sends
  the same broken HTML → `send_message` raises → propagates (see e2). **Double failure.**
- Boundary probe: URL suffix ≤700 chars → total ≤981, anchor closed ✅;
  ≥750 chars → total pinned at 1000, anchor broken ❌. (Real marketplace URLs are
  rarely >700 chars, hence MEDIUM not HIGH.)
- Quote-injection check (`url` containing `"`): `html.escape(url, quote=True)`
  neutralises it (`&quot;`) — no attribute breakout. ✅

Related note: the final hard slice can also cut mid-entity (e.g. `&amp;` → `&am…`)
when the oversize branch isn't entered — same class of defect, lower likelihood.

### (g) Slow bot → must not hang forever — ⚠️ PARTIAL (LOW; behaviour documented)

- **(g1)** `send_photo` sleeps 3s, caller wraps with `asyncio.wait_for(…, 2.0)`:
  outcome `timeout` at **2.004s**; only the `send_photo` call was recorded; no
  fallback attempted. The function itself has **no internal timeout** — protection
  exists only if the caller adds one. `main.py` does not wrap `send_deal_alert`.
- **(g2)** `send_photo` sleeps 0.4s, no timeout: completes in **0.407s**, outcome `ok`.
  A slow-but-finite Telegram RTT just delays the scan; nothing hangs internally.
- Real-world hang risk: python-telegram-bot's default httpx timeouts apply to the
  *real* bot (not exercised here — fake bot). Inside `scan_once`, alerts are sent
  **sequentially** per listing, so a slow send delays all remaining sends in the
  cycle; it cannot deadlock. LOW.

## Severity summary

| # | Finding | Severity | Evidence |
|---|---|---|---|
| 1 | `send_message` failure propagates out of `send_deal_alert` (both fallback and text-only paths); aborts remaining deals in the scan cycle | **HIGH** | (e1) raised `RuntimeError`, (e2) raised `BadRequest`, (e3) loop aborted at listing 0/3 |
| 2 | Oversize-URL truncation slices mid-anchor → invalid HTML → guaranteed `BadRequest` on both photo and fallback sends | **MEDIUM** | (f2): len 1000, `</a>`=0, no closing quote; boundary ≥750-char URL suffix |
| 3 | No internal timeout in `send_deal_alert`; relies on (absent) caller wrapper | **LOW** | (g1) only external `wait_for` stopped it; (g2) 0.4s sleep completed fine |

## Verdict

**FAIL — (e) requirement not met.** Photo→text fallback (a–d) is solid, caption
length cap works (f1), but a failing `send_message` escapes `send_deal_alert` and,
given `main.py:150` has no per-listing guard, kills the rest of the scan cycle.
(f2) adds a MEDIUM invalid-HTML truncation path that feeds directly into finding 1.

## Suggested fixes (for the owner; not applied — read-only task)

1. Wrap the `send_message` call in `send_deal_alert` (`alerts.py:255`) in
   `try/except Exception` + `logger.warning(...)`, mirroring the photo branch —
   alerting must never break scanning.
2. In `format_deal_alert`, cap/shrink the URL line (e.g. `_short(url, ~400)`)
   before the hard `text[:DEAL_CAPTION_MAX]` slice, or drop the anchor line
   entirely when `budget < 10` instead of slicing through `<a href=…>`.
3. Optional defence-in-depth: `asyncio.wait_for` around sends in `main.py:150`
   (e.g. 15–30s) so a hung Telegram RTT can't stall a cycle indefinitely.

## Reproduction

```
.venv/Scripts/python.exe <scratch>/tester07_probe.py
# writes tester07_results.json; boundary probe inline in report session
```

All variants ran offline against FakeBot; existing suite patterns in
`tests/test_telegram_format.py` (`FakeBot(photo_fails=…)`) cover only (a)/(c)/(d).
Variants (e)/(f2)/(g) are uncovered by the current tests.
