from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel


class OfferOut(BaseModel):
    id: int
    store: str
    title: str
    price_eur: float
    source_url: str
    scraped_at: datetime

    model_config = {"from_attributes": True}
