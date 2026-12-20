"""Exercise-specific tracking rules and the load used for training volume."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BodyweightEntry
from ..schemas import CalisthenicsIn, Tracking


@dataclass(frozen=True)
class Movement:
    name: str
    tracking: Tracking
    equipment: str
    primary: str
    secondary: str
    aliases: tuple[str, ...] = ()


MOVEMENTS = (
    Movement("Pull-up", "full", "Pull-up bar", "Lats", "Biceps|Forearms"),
    Movement("Chin-up", "full", "Pull-up bar", "Biceps", "Lats|Forearms"),
    Movement("Dip", "full", "Parallel bars", "Triceps", "Chest|Shoulders", ("Parallel bar dip",)),
    Movement("Ring dip", "full", "Rings", "Triceps", "Chest|Shoulders"),
    Movement("Push-up", "partial", "Bodyweight", "Chest", "Triceps|Shoulders"),
    Movement("Incline push-up", "partial", "Bench", "Chest", "Triceps|Shoulders", ("Push-ups | Incline",)),
    Movement("Decline push-up", "partial", "Bench", "Chest", "Triceps|Shoulders", ("Push-ups | Decline",)),
    Movement("Ring push-up", "partial", "Rings", "Chest", "Triceps|Shoulders"),
    Movement("Diamond push-up", "partial", "Bodyweight", "Triceps", "Chest|Shoulders"),
    Movement("Pike push-up", "partial", "Bodyweight", "Shoulders", "Triceps"),
    Movement("Inverted row", "partial", "Bar", "Lats", "Biceps|Trapezius", ("Australian pull-up",)),
    Movement("Ring row", "partial", "Rings", "Lats", "Biceps|Trapezius"),
    Movement("Hanging knee raise", "partial", "Pull-up bar", "Abs", "Forearms"),
    Movement("Pistol squat", "full", "Bodyweight", "Quads", "Glutes|Hamstrings"),
    Movement("Plank", "hold", "Bodyweight", "Abs", "Shoulders"),
    Movement("Side plank", "hold", "Bodyweight", "Abs", "Shoulders"),
    Movement("L-sit", "hold", "Bodyweight", "Abs", "Triceps|Quads"),
)


def key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower()).removesuffix("s")


BY_NAME = {key(name): movement for movement in MOVEMENTS for name in (movement.name, *movement.aliases)}


def tracking_for(name: str) -> Tracking | None:
    movement = BY_NAME.get(key(name))
    return movement.tracking if movement else None


def weigh_in(db: Session, day: date) -> float | None:
    return db.scalar(select(BodyweightEntry.weight).where(BodyweightEntry.recorded_on <= day)
                     .order_by(BodyweightEntry.recorded_on.desc()).limit(1))


def set_load(tracking: Tracking, body_weight: float | None, details: CalisthenicsIn) -> tuple[float, dict]:
    # A band has no reliable kg equivalent. Partial movements only count external load.
    data = {"mode": details.mode, "body_kg": body_weight}
    if tracking == "hold":
        return 0, {"mode": "bodyweight", "seconds": details.seconds, "body_kg": body_weight}
    if details.mode == "band":
        return 0, {**data, "band": details.band}
    base = body_weight if tracking == "full" and body_weight else 0
    adjustment = 0
    if details.mode in ("added", "assisted"):
        data["kg"] = details.kg
        adjustment = details.kg if details.mode == "added" else -details.kg
    return max(0, round(base + adjustment, 4)), data
