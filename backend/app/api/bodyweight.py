"""Logged bodyweight."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.analytics import bodyweight_series
from ..models import BodyweightEntry
from ..schemas import WeightIn

router = APIRouter()


@router.post("/api/v1/bodyweight")
def save_weight(payload: WeightIn, db: Session = Depends(get_db)):
    entry = db.scalar(select(BodyweightEntry).where(BodyweightEntry.recorded_on == payload.recorded_on))
    if entry: entry.weight = payload.weight
    else: entry = BodyweightEntry(recorded_on=payload.recorded_on, weight=payload.weight); db.add(entry)
    db.commit(); return {"recorded_on": entry.recorded_on, "weight": entry.weight, "saved": True}


@router.get("/api/v1/bodyweight")
def list_weights(db: Session = Depends(get_db)):
    return bodyweight_series(db)
