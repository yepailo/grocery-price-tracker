from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session, init_db
from .models import Offer
from .schemas import OfferOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ---- Startup ----
    await init_db()
    yield
    # ---- Shutdown ----
    # (nothing to clean up yet, but this is where it would go)


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def root():
    return {"message": "Grocery Price Tracker API is running. Visit /docs"}


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/offers", response_model=list[OfferOut])
async def list_offers(session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(Offer).order_by(Offer.scraped_at.desc()))
    return result.scalars().all()
