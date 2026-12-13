"""Dual-file discovery logger: daily human-readable log + cumulative CSV."""

from __future__ import annotations

import csv
import logging
import math
from datetime import datetime
from pathlib import Path

from scrapers.base import UnifiedListing

_CSV_HEADERS = [
    "discovered_at",
    "platform",
    "rule_name",
    "title",
    "price",
    "location",
    "seller_name",
    "url",
    "unique_key",
    "item_id",
]


def format_rupiah(amount: int) -> str:
    """Format an integer amount as ``Rp1.850.000`` (Indonesian grouping).

    Fail-soft: numeric strings are coerced, and None / NaN / Inf / bools /
    other garbage render as ``Rp0`` instead of raising (TESTER-04 F-3).
    """
    try:
        value = int(amount)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return "Rp0"
    if isinstance(amount, float) and not math.isfinite(amount):
        return "Rp0"
    return "Rp" + f"{value:,}".replace(",", ".")


class DealLogger:
    """Writes discoveries to today's ``.log`` file and ``all_discoveries.csv``."""

    def __init__(self, log_dir: str | Path = "logs") -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._logger = logging.getLogger("deal_hunter.discoveries")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        if not self._logger.handlers:
            console = logging.StreamHandler()
            console.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
            self._logger.addHandler(console)

    @property
    def csv_path(self) -> Path:
        return self.log_dir / "all_discoveries.csv"

    def today_log_path(self, when: datetime | None = None) -> Path:
        stamp = (when or datetime.now()).strftime("%Y-%m-%d")
        return self.log_dir / f"new_listings_{stamp}.log"

    def log_discovery(self, listing: UnifiedListing, rule_name: str) -> None:
        now = datetime.now()
        line = (
            f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] NEW | {listing.platform} | "
            f"rule={rule_name} | {listing.title} | "
            f"{format_rupiah(listing.price)} | {listing.location} | "
            f"seller={listing.seller_name} | {listing.url}"
        )
        self._logger.info(line)

        with self.today_log_path(now).open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

        write_header = not self.csv_path.exists()
        with self.csv_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=_CSV_HEADERS)
            if write_header:
                writer.writeheader()
            writer.writerow(
                {
                    "discovered_at": now.isoformat(timespec="seconds"),
                    "platform": listing.platform,
                    "rule_name": rule_name,
                    "title": listing.title,
                    "price": int(listing.price),
                    "location": listing.location,
                    "seller_name": listing.seller_name,
                    "url": listing.url,
                    "unique_key": listing.unique_key,
                    "item_id": listing.item_id,
                }
            )


def get_logger(name: str = "deal_hunter") -> logging.Logger:
    """Console + daily-file logger for application events."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
    )
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    try:
        log_dir = Path("logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        file_path = log_dir / f"app_{datetime.now().strftime('%Y-%m-%d')}.log"
        file_handler = logging.FileHandler(file_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass
    return logger
