from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import pdfplumber

from app.db import AsyncSessionLocal, DATA_DIR
from app.models import Offer

# ---- Config ----
STORE_NAME = "kaufland"
CACHE_DIR = DATA_DIR / "cache"
DEBUG_DIR = DATA_DIR / "debug"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
DEBUG_DIR.mkdir(parents=True, exist_ok=True)

# Matches real prices like 4.99 / 1.29 / 12,99 (exactly one decimal separator)
# Avoids tokens like 00..9999 (double dots)
PRICE_RE = re.compile(r"\b(\d{1,3}[.,]\d{2})\b")

# Unit price patterns like: "1 kg = 2.48" or "1 l = 6.39"
UNIT_PRICE_PAT = re.compile(r"\b1\s*(kg|g|l|ml)\s*=\s*\d+[.,]\d{2}\b", re.IGNORECASE)


@dataclass
class OfferCandidate:
    title: str
    price_eur: float


def _to_float_eur(raw: str) -> float:
    # Convert "1,99" -> 1.99 ; Keep "0.99" -> 0.99
    raw = raw.strip().replace(",", ".")
    return float(raw)


def extract_text_from_pdf(pdf_path: Path, max_pages: int | None = None) -> str:
    texts: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        pages = pdf.pages if max_pages is None else pdf.pages[:max_pages]
        for i, page in enumerate(pages, start=1):
            page_text = page.extract_text() or ""
            texts.append(page_text)

            # Save per-page debug so you can inspect extraction quality
            (DEBUG_DIR / f"{pdf_path.stem}_page_{i}.txt").write_text(
                page_text, encoding="utf-8", errors="ignore"
            )
    return "\n".join(texts)


def looks_like_unit_price_or_meta(line: str) -> bool:
    """Filter out obvious non-title lines."""
    low = line.lower().strip()
    if not low:
        return True
    if ".." in low:
        return True
    if UNIT_PRICE_PAT.search(low):
        return True

    # very common flyer noise
    bad_markers = [
        "gültig",
        "vorrat",
        "aktionsware",
        "abgaben",
        "druckfehler",
        "irrtum",
        "nur",
        "aktion",
        "knüller",
        "preis",
        "montag",
        "dienstag",
        "mittwoch",
        "donnerstag",
        "freitag",
        "samstag",
        "sonntag",
        "kaufland.de",
        "filiale.",
        "alle angebote",
        "ohne deko",
    ]
    if low in bad_markers:
        return True

    return False


def cleanup_join(lines: list[str]) -> str:
    """Join lines into one title and de-hyphenate common flyer word breaks."""
    s = " ".join([re.sub(r"\s+", " ", x.strip()) for x in lines if x.strip()])
    # de-hyphenate "Hähnchen- brustfilet" -> "Hähnchenbrustfilet"
    s = re.sub(r"(\w)-\s+(\w)", r"\1\2", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s[:300]


def extract_offer_candidates(text: str, limit: int = 120) -> list[OfferCandidate]:
    """
    Improved MVP extraction for brochures:
    - find a price like 4.99 / 1,29
    - build a product title from a BLOCK of nearby lines (brand + product + pack size)
    - ignore placeholder codes like 00..9999
    - ignore meta lines and unit-price lines
    """
    lines = [ln.strip() for ln in text.splitlines()]
    candidates: list[OfferCandidate] = []

    for i, ln in enumerate(lines):
        if not ln or ".." in ln:
            continue

        matches = PRICE_RE.findall(ln)
        # Handle case where price is on its own line like "4.99"
        if not matches and PRICE_RE.fullmatch(ln):
            matches = [ln]

        if not matches:
            continue

        raw_price = matches[-1]
        try:
            price = _to_float_eur(raw_price)
        except ValueError:
            continue

        # sanity filter
        if price <= 0 or price > 200:
            continue

        # --- Build title block from surrounding lines ---
        block: list[str] = []

        # If same line contains useful text besides price, include it
        inline = ln.replace(raw_price, "").strip()
        if inline and not looks_like_unit_price_or_meta(inline):
            block.append(inline)

        # Look back a few lines for brand/product/pack info
        lookback = 10
        for j in range(i - 1, max(-1, i - lookback - 1), -1):
            prev = lines[j].strip()
            if not prev:
                continue

            # stop if we hit another price line (likely another product block)
            if PRICE_RE.search(prev) and ".." not in prev:
                break

            if looks_like_unit_price_or_meta(prev):
                continue

            # Add likely product lines (brand, product name, pack size)
            block.append(prev)

            # Usually enough after 3–4 lines
            if len(block) >= 4:
                break

        title = cleanup_join(list(reversed(block)))

        # Must contain some alphabetic content to be considered a title
        if sum(ch.isalpha() for ch in title) < 6:
            continue

        candidates.append(OfferCandidate(title=title, price_eur=price))

        if len(candidates) >= limit:
            break

    return candidates


async def save_offers(source_url: str, candidates: Iterable[OfferCandidate]) -> int:
    now = datetime.utcnow()
    offers = [
        Offer(
            store=STORE_NAME,
            title=c.title,
            price_eur=c.price_eur,
            source_url=source_url,
            scraped_at=now,
        )
        for c in candidates
    ]

    async with AsyncSessionLocal() as session:
        session.add_all(offers)
        await session.commit()

    return len(offers)


async def ingest_kaufland(pdf_path: str, max_pages: int | None) -> int:
    pdf_file = Path(pdf_path).resolve()
    if not pdf_file.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_file}")

    text = extract_text_from_pdf(pdf_file, max_pages=max_pages)

    # Save merged debug text
    (DEBUG_DIR / f"{pdf_file.stem}_merged.txt").write_text(
        text, encoding="utf-8", errors="ignore"
    )

    candidates = extract_offer_candidates(text, limit=200)

    if not candidates:
        raise RuntimeError(
            "No offers found. Text extraction worked, but price patterns/titles may differ.\n"
            f"Check debug text at: {DEBUG_DIR}"
        )

    inserted = await save_offers(source_url=str(pdf_file), candidates=candidates)
    return inserted


def main():
    parser = argparse.ArgumentParser(description="Ingest Kaufland brochure offers into DB")
    parser.add_argument("--pdf", required=True, type=str, help="Local brochure PDF path")
    parser.add_argument("--max-pages", type=int, default=6, help="Parse first N pages (MVP speed)")
    args = parser.parse_args()

    import asyncio

    inserted = asyncio.run(ingest_kaufland(pdf_path=args.pdf, max_pages=args.max_pages))
    print(f"[kaufland] inserted offers: {inserted}")
    print(f"[kaufland] debug outputs: {DEBUG_DIR}")


if __name__ == "__main__":
    main()
