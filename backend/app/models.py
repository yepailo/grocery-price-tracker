from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    store: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(300), index=True)

    price_eur: Mapped[float] = mapped_column(Float)
    source_url: Mapped[str] = mapped_column(String(800))

    scraped_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, index=True
    )

