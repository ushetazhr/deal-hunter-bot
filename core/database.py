"""Async SQLite persistence layer (rules, listings, blocked sellers, health)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from scrapers.base import UnifiedListing

SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    keywords TEXT NOT NULL,
    min_price INTEGER DEFAULT 0,
    max_price INTEGER NOT NULL,
    blacklist TEXT NOT NULL DEFAULT '[]',
    platforms TEXT NOT NULL DEFAULT '["olx", "tokopedia", "facebook", "threads", "shopee"]',
    is_active INTEGER DEFAULT 1,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS listings (
    unique_key TEXT PRIMARY KEY,
    platform TEXT,
    rule_id INTEGER,
    rule_name TEXT,
    title TEXT,
    price INTEGER,
    location TEXT,
    seller_name TEXT,
    url TEXT,
    image_url TEXT DEFAULT '',
    raw_description TEXT DEFAULT '',
    discovered_at TEXT
);

CREATE TABLE IF NOT EXISTS blocked_sellers (
    seller_key TEXT PRIMARY KEY,
    reason TEXT,
    blocked_at TEXT
);

CREATE TABLE IF NOT EXISTS worker_health (
    platform TEXT PRIMARY KEY,
    last_run_at TEXT,
    status TEXT,
    last_error TEXT,
    items_found_total INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_listings_discovered_at
    ON listings(discovered_at DESC);

CREATE INDEX IF NOT EXISTS idx_listings_platform_discovered
    ON listings(platform, discovered_at DESC);

CREATE INDEX IF NOT EXISTS idx_listings_rule_discovered
    ON listings(rule_id, discovered_at DESC);

CREATE INDEX IF NOT EXISTS idx_listings_price
    ON listings(price);
"""

DEFAULT_RULE_NAME = "Samsung S22+ Under 2Jt"
DEFAULT_RULE_KEYWORDS = ["samsung s22+", "samsung s22 plus"]
DEFAULT_RULE_MIN_PRICE = 800000
DEFAULT_RULE_MAX_PRICE = 2000000
DEFAULT_RULE_BLACKLIST = [
    "case",
    "casing",
    "tempered",
    "anti gores",
    "box",
    "dus",
    "minus",
    "matot",
    "lcd",
    "greenline",
    "shadow",
    "kanibalan",
    "tukar tambah",
]
DEFAULT_RULE_PLATFORMS = ["olx", "tokopedia", "facebook", "threads", "shopee"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _decode_row(row: dict[str, Any]) -> dict[str, Any]:
    """Decode JSON text columns back into Python lists."""
    decoded = dict(row)
    for column in ("keywords", "blacklist", "platforms"):
        value = decoded.get(column)
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                parsed = []
            decoded[column] = parsed if isinstance(parsed, list) else []
    return decoded


class Database:
    """Thin async wrapper around aiosqlite with row_factory = dict rows."""

    def __init__(self, path: str | Path = "deal_hunter.db") -> None:
        self.path = Path(path)
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._migrate_listings_columns()
        await self._conn.commit()
        await self._seed_default_rule()

    async def _migrate_listings_columns(self) -> None:
        """Idempotent: older DBs lack image_url/raw_description columns."""
        conn = self._connection()
        cursor = await conn.execute("PRAGMA table_info(listings)")
        rows = await cursor.fetchall()
        existing = {str(row[1]) for row in rows}
        for column in ("image_url", "raw_description"):
            if column not in existing:
                await conn.execute(
                    f"ALTER TABLE listings ADD COLUMN {column} TEXT DEFAULT ''"
                )

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not initialised; call await init() first")
        return self._conn

    async def _seed_default_rule(self) -> None:
        conn = self._connection()
        cursor = await conn.execute("SELECT COUNT(*) AS n FROM rules")
        row = await cursor.fetchone()
        if row is not None and int(row["n"]) == 0:
            await self.add_rule(
                DEFAULT_RULE_NAME,
                DEFAULT_RULE_KEYWORDS,
                DEFAULT_RULE_MIN_PRICE,
                DEFAULT_RULE_MAX_PRICE,
                DEFAULT_RULE_BLACKLIST,
                DEFAULT_RULE_PLATFORMS,
            )

    # ------------------------------------------------------------------
    # Rules
    # ------------------------------------------------------------------

    async def add_rule(
        self,
        name: str,
        keywords: list[str],
        min_price: int,
        max_price: int,
        blacklist: list[str],
        platforms: list[str],
    ) -> int:
        conn = self._connection()
        cursor = await conn.execute(
            """
            INSERT INTO rules (name, keywords, min_price, max_price,
                               blacklist, platforms, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                name,
                json.dumps(list(keywords), ensure_ascii=False),
                int(min_price),
                int(max_price),
                json.dumps(
                    [str(w).lower() for w in blacklist], ensure_ascii=False
                ),
                json.dumps(list(platforms), ensure_ascii=False),
                _utc_now(),
            ),
        )
        await conn.commit()
        return int(cursor.lastrowid)

    async def get_rule(self, rule_id: int) -> Optional[dict[str, Any]]:
        conn = self._connection()
        cursor = await conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,))
        row = await cursor.fetchone()
        return _decode_row(dict(row)) if row is not None else None

    async def list_rules(
        self, active_only: bool = False
    ) -> list[dict[str, Any]]:
        conn = self._connection()
        if active_only:
            cursor = await conn.execute(
                "SELECT * FROM rules WHERE is_active = 1 ORDER BY id"
            )
        else:
            cursor = await conn.execute("SELECT * FROM rules ORDER BY id")
        rows = await cursor.fetchall()
        return [_decode_row(dict(row)) for row in rows]

    async def set_rule_active(self, rule_id: int, active: bool) -> bool:
        conn = self._connection()
        cursor = await conn.execute(
            "UPDATE rules SET is_active = ? WHERE id = ?",
            (1 if active else 0, rule_id),
        )
        await conn.commit()
        return cursor.rowcount > 0

    async def delete_rule(self, rule_id: int) -> bool:
        conn = self._connection()
        cursor = await conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        await conn.commit()
        return cursor.rowcount > 0

    async def append_blacklist_to_active_rules(self, words: list[str]) -> int:
        """Append lower-cased words to every active rule's blacklist."""
        clean = [w.strip().lower() for w in words if w and w.strip()]
        if not clean:
            return 0
        conn = self._connection()
        cursor = await conn.execute(
            "SELECT id, blacklist FROM rules WHERE is_active = 1"
        )
        rows = await cursor.fetchall()
        updated = 0
        for row in rows:
            try:
                current = json.loads(row["blacklist"] or "[]")
            except json.JSONDecodeError:
                current = []
            if not isinstance(current, list):
                current = []
            merged = [str(w).lower() for w in current]
            for word in clean:
                if word not in merged:
                    merged.append(word)
            await conn.execute(
                "UPDATE rules SET blacklist = ? WHERE id = ?",
                (json.dumps(merged, ensure_ascii=False), row["id"]),
            )
            updated += 1
        await conn.commit()
        return updated

    # ------------------------------------------------------------------
    # Listings
    # ------------------------------------------------------------------

    async def listing_exists(self, unique_key: str) -> bool:
        conn = self._connection()
        cursor = await conn.execute(
            "SELECT 1 FROM listings WHERE unique_key = ? LIMIT 1", (unique_key,)
        )
        return await cursor.fetchone() is not None

    async def add_listing(self, listing: UnifiedListing, rule: dict) -> bool:
        """Insert a listing; return False when it is a duplicate."""
        conn = self._connection()
        try:
            await conn.execute(
                """
                INSERT INTO listings (unique_key, platform, rule_id, rule_name,
                                      title, price, location, seller_name, url,
                                      image_url, raw_description, discovered_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    listing.unique_key,
                    listing.platform,
                    rule.get("id") if isinstance(rule, dict) else getattr(rule, "id", None),
                    rule.get("name") if isinstance(rule, dict) else getattr(rule, "name", ""),
                    listing.title,
                    int(listing.price),
                    listing.location,
                    listing.seller_name,
                    listing.url,
                    str(listing.image_url or ""),
                    str(listing.raw_description or ""),
                    _utc_now(),
                ),
            )
            await conn.commit()
            return True
        except aiosqlite.IntegrityError:
            await conn.rollback()
            return False

    async def get_recent_listings(
        self, limit: int = 15, platform: Optional[str] = None
    ) -> list[dict[str, Any]]:
        conn = self._connection()
        if platform:
            cursor = await conn.execute(
                """
                SELECT * FROM listings WHERE platform = ?
                ORDER BY discovered_at DESC LIMIT ?
                """,
                (platform.lower(), limit),
            )
        else:
            cursor = await conn.execute(
                "SELECT * FROM listings ORDER BY discovered_at DESC LIMIT ?",
                (limit,),
            )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Blocked sellers
    # ------------------------------------------------------------------

    async def block_seller(
        self, platform: str, seller_name: str, reason: str = "blocked via Telegram"
    ) -> str:
        seller_key = f"{platform.strip().lower()}:{seller_name.strip().lower()}"
        conn = self._connection()
        await conn.execute(
            """
            INSERT INTO blocked_sellers (seller_key, reason, blocked_at)
            VALUES (?, ?, ?)
            ON CONFLICT(seller_key) DO UPDATE SET reason = excluded.reason,
                                                  blocked_at = excluded.blocked_at
            """,
            (seller_key, reason, _utc_now()),
        )
        await conn.commit()
        return seller_key

    async def get_blocked_seller_keys(self) -> set[str]:
        conn = self._connection()
        cursor = await conn.execute("SELECT seller_key FROM blocked_sellers")
        rows = await cursor.fetchall()
        keys = {str(row["seller_key"]).strip().lower() for row in rows}
        # Also expose the bare (unprefixed) seller names for filter convenience.
        bare_names = [key.split(":", 1)[1] for key in keys if ":" in key]
        keys.update(bare_names)
        return keys

    async def list_blocked_sellers(self) -> list[dict[str, Any]]:
        conn = self._connection()
        cursor = await conn.execute(
            "SELECT * FROM blocked_sellers ORDER BY blocked_at DESC"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Worker health & stats
    # ------------------------------------------------------------------

    async def update_worker_health(
        self, platform: str, status: str, last_error: str = "", items_found: int = 0
    ) -> None:
        conn = self._connection()
        await conn.execute(
            """
            INSERT INTO worker_health (platform, last_run_at, status, last_error,
                                       items_found_total)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(platform) DO UPDATE SET
                last_run_at = excluded.last_run_at,
                status = excluded.status,
                last_error = excluded.last_error,
                items_found_total = worker_health.items_found_total
                                    + excluded.items_found_total
            """,
            (platform.strip().lower(), _utc_now(), status, last_error, int(items_found)),
        )
        await conn.commit()

    async def get_worker_health(self) -> list[dict[str, Any]]:
        conn = self._connection()
        cursor = await conn.execute(
            "SELECT * FROM worker_health ORDER BY platform"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_stats(self) -> dict[str, Any]:
        conn = self._connection()
        stats: dict[str, Any] = {}
        cursor = await conn.execute("SELECT COUNT(*) AS n FROM listings")
        row = await cursor.fetchone()
        stats["total_listings"] = int(row["n"]) if row else 0
        cursor = await conn.execute(
            "SELECT COUNT(*) AS n FROM rules WHERE is_active = 1"
        )
        row = await cursor.fetchone()
        stats["active_rules"] = int(row["n"]) if row else 0
        cursor = await conn.execute("SELECT COUNT(*) AS n FROM rules")
        row = await cursor.fetchone()
        stats["total_rules"] = int(row["n"]) if row else 0
        cursor = await conn.execute("SELECT COUNT(*) AS n FROM blocked_sellers")
        row = await cursor.fetchone()
        stats["blocked_sellers"] = int(row["n"]) if row else 0
        return stats
