from __future__ import annotations

import argparse
import csv
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import AsyncSessionLocal, DATA_DIR
from app.models import Offer

REPORTS_DIR = DATA_DIR / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

# --- Heuristics / rules ---
UNIT_PRICE_PAT = re.compile(r"\b1\s*(kg|g|l|ml)\s*=\s*\d+[.,]\d{2}\b", re.IGNORECASE)
JE_LINE_PAT = re.compile(r"^\s*je\b", re.IGNORECASE)

JUNK_EXACT = {
    "nur",
    "oder",
    "kl. i",
    "kl.i",
    "kl i",
    "knüller",
    "knüller-preis",
    "aktions-",
    "aktionspreis",
    "z. b.",
    "z.b.",
}

JUNK_CONTAINS = [
    "gültig",
    "druckfehler",
    "irrtum",
    "abgaben",
    "vorrat",
    "filiale.kaufland.de",
    "kaufland.de",
    "alle angebote",
    "ohne deko",
]

PACKAGING_ONLY_PAT = re.compile(
    r"\b(\d+\s*-\s*)?(g|kg|ml|l)\b|packg|fl\.|dose|btl|beutel",
    re.IGNORECASE,
)

MIN_PRICE = 0.05
MAX_PRICE = 200.00


@dataclass
class FlagResult:
    reason: str


def normalize_title(t: str) -> str:
    t = t.strip()
    t = re.sub(r"\s+", " ", t)
    return t


def should_delete(offer: Offer) -> FlagResult | None:
    title = normalize_title(offer.title)
    low = title.lower()

    # Price sanity
    if offer.price_eur is None or offer.price_eur < MIN_PRICE or offer.price_eur > MAX_PRICE:
        return FlagResult("price_out_of_range")

    # Unit-price lines
    if UNIT_PRICE_PAT.search(title):
        return FlagResult("unit_price_line")

    # Starts with "je ..." -> delete ONLY if it's basically packaging-only junk
    # (So "K-PURLAND ... je 600-g-Packg." will NOT be deleted)
    if JE_LINE_PAT.search(title):
        letters = sum(ch.isalpha() for ch in title)
        if letters < 10:  # very short, likely not a real product
            return FlagResult("starts_with_je_packaging_only")

    # Exact junk
    if low in JUNK_EXACT:
        return FlagResult("junk_exact")

    # Contains junk markers
    for marker in JUNK_CONTAINS:
        if marker in low:
            return FlagResult("junk_contains")

    # Too short (often "nur", "oder", "kl.")
    if len(low) <= 4:
        return FlagResult("too_short")

    # Packaging-only: if it looks like only units/packaging and has very few letters
    letters = sum(ch.isalpha() for ch in title)
    if PACKAGING_ONLY_PAT.search(title) and letters < 6:
        return FlagResult("packaging_only")

    return None


async def load_offers(session: AsyncSession, store: str | None) -> list[Offer]:
    stmt = select(Offer).order_by(Offer.scraped_at.desc())
    if store:
        stmt = stmt.where(Offer.store == store)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def delete_offers(session: AsyncSession, ids: list[int]) -> int:
    if not ids:
        return 0
    stmt = delete(Offer).where(Offer.id.in_(ids))
    res = await session.execute(stmt)
    await session.commit()
    return res.rowcount or 0


def write_report(rows: list[dict]) -> Path:
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    out = REPORTS_DIR / f"clean_report_{ts}.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "store", "price_eur", "title", "reason", "source_url", "scraped_at"],
        )
        w.writeheader()
        w.writerows(rows)
    return out


async def run(store: str | None, apply: bool) -> None:
    async with AsyncSessionLocal() as session:
        offers = await load_offers(session, store=store)

        to_delete: list[int] = []
        report_rows: list[dict] = []

        for o in offers:
            flag = should_delete(o)
            if flag:
                to_delete.append(o.id)
                report_rows.append(
                    {
                        "id": o.id,
                        "store": o.store,
                        "price_eur": o.price_eur,
                        "title": o.title,
                        "reason": flag.reason,
                        "source_url": o.source_url,
                        "scraped_at": o.scraped_at.isoformat() if o.scraped_at else "",
                    }
                )

        report_path = write_report(report_rows)

        print(f"[clean] scanned offers: {len(offers)}")
        print(f"[clean] flagged as junk: {len(to_delete)}")
        print(f"[clean] report written: {report_path}")

        if apply:
            deleted = await delete_offers(session, to_delete)
            print(f"[clean] deleted rows: {deleted}")
        else:
            print("[clean] dry-run only (no deletes). Use --apply to delete flagged rows.")


def main():
    p = argparse.ArgumentParser(description="Clean junk offers from DB (rule-based)")
    p.add_argument("--store", type=str, default=None, help="Filter by store (e.g. kaufland)")
    p.add_argument("--apply", action="store_true", help="Actually delete flagged offers")
    args = p.parse_args()

    import asyncio
    asyncio.run(run(store=args.store, apply=args.apply))


if __name__ == "__main__":
    main()
