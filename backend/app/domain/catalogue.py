"""The exercise catalogue: the shared Wger exercises plus each account's custom exercises.

A background thread refreshes the shared exercises from Wger. Search reads only
the local copy, so it keeps working while Wger is unavailable.
"""
from __future__ import annotations

import logging
import threading
from typing import Optional

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import database
from ..models import Exercise
from ..serializers import exercise_out
from .calisthenics import BY_NAME, MOVEMENTS, key
from .muscles import EXERCISE_OVERRIDES, PUSHDOWN_NAME, PUSHDOWN_NAMES, _PUSHDOWN_SHORT_NAMES, canonical_muscle, exercise_display_name, group_for


LOGGER = logging.getLogger(__name__)
CATALOGUE_REFRESH_LOCK = threading.Lock()
CATALOGUE_REFRESH_THREAD: threading.Thread | None = None


def ensure_calisthenics():
    """Fill gaps in the shared cache even when Wger is offline."""
    with database.SessionLocal() as db:
        names = db.scalars(select(Exercise.name).where(Exercise.owner_email.is_(None)))
        present = {BY_NAME.get(key(name)) for name in names}
        for movement in MOVEMENTS:
            if movement in present:
                continue
            statement = database.dialect_insert(db)(Exercise).values(
                wger_id=f"jern:{key(movement.name)}", name=movement.name, equipment=movement.equipment,
                primary_muscle=movement.primary, secondary_muscles=movement.secondary,
                muscle_group=group_for(movement.primary), muscle_data_synced=True,
            ).on_conflict_do_nothing(index_elements=["wger_id"])
            db.execute(statement)
        db.commit()


def store_exercise(db: Session, name: str, equipment: str = "Bodyweight", muscle: Optional[str] = None, secondary_muscles: list[str] = [], wger_id: Optional[str] = None, aliases: str = "") -> Exercise:
    normalized_muscle = canonical_muscle(muscle)
    normalized_secondary = [canonical_muscle(item) for item in secondary_muscles if canonical_muscle(item)]
    corrected_muscle, corrected_group = EXERCISE_OVERRIDES.get(name.strip().lower(), (normalized_muscle, group_for(normalized_muscle)))
    existing = db.scalar(select(Exercise).where(Exercise.wger_id == wger_id)) if wger_id else db.scalar(select(Exercise).where(Exercise.name.ilike(name)))
    if existing:
        if aliases: existing.search_aliases = aliases
        existing.primary_muscle, existing.muscle_group = corrected_muscle, corrected_group
        existing.secondary_muscles, existing.muscle_data_synced = "|".join(normalized_secondary), True
        return existing
    exercise = Exercise(wger_id=wger_id, name=name, equipment=equipment or "Bodyweight", primary_muscle=corrected_muscle, muscle_group=corrected_group, secondary_muscles="|".join(normalized_secondary), muscle_data_synced=True, search_aliases=aliases)
    db.add(exercise); db.flush(); return exercise


def pushdown_exercises(db: Session) -> list[Exercise]:
    # Keep both catalogue IDs valid for saved routines and workouts, and prefer
    # the shared, short-name entry when offering a new selection.
    matches = db.scalars(select(Exercise).where(func.lower(func.trim(Exercise.name)).in_(PUSHDOWN_NAMES)))
    return sorted(matches, key=lambda item: (
        item.owner_email is not None, item.name.strip().lower() not in _PUSHDOWN_SHORT_NAMES, item.id,
    ))


def search_exercise_catalogue(db: Session, query: str, limit: int, related_to: Optional[Exercise] = None) -> list[dict]:
    """Search by name. With related_to, exercises for the same muscle rank first and the exercise itself is left out."""
    words = query.lower().split()
    statement = select(Exercise)
    if words:
        word_matches = and_(*(or_(Exercise.name.ilike(f"%{word}%"), Exercise.search_aliases.ilike(f"%{word}%")) for word in words))
        if any(all(word in name for word in words) for name in PUSHDOWN_NAMES):
            word_matches = or_(word_matches, func.lower(func.trim(Exercise.name)).in_(PUSHDOWN_NAMES))
        # Match spelling variants and aliases against existing catalogue rows too.
        term = key(query)
        related = {movement for alias, movement in BY_NAME.items() if term and term in alias}
        if term in ("calisthenic", "bodyweight"):
            related = set(MOVEMENTS)
        if related:
            compact = func.lower(Exercise.name)
            for separator in (" ", "-", "|"):
                compact = func.replace(compact, separator, "")
            names = [alias + suffix for alias, movement in BY_NAME.items() if movement in related for suffix in ("", "s")]
            word_matches = or_(word_matches, compact.in_(names))
        statement = statement.where(word_matches)
    normalized = " ".join(words)
    def relevance(exercise: Exercise):
        name = exercise_display_name(exercise.name).lower()
        if normalized in ("bodyweight", "calisthenics") and key(name) in BY_NAME: return (0, len(name))
        if name == PUSHDOWN_NAME.lower() and normalized in PUSHDOWN_NAMES: return (0, len(name))
        aliases = exercise.search_aliases.lower()
        if key(normalized) in BY_NAME and BY_NAME.get(key(name)) == BY_NAME[key(normalized)]: return (0, len(name))
        if name == normalized: return (0, len(name))
        if name.startswith(normalized): return (1, len(name))
        if normalized in name: return (2, len(name))
        if any(alias.strip().lower() == normalized for alias in aliases.split(" ")): return (3, len(name))
        return (4, len(name))
    source_muscle = canonical_muscle(related_to.primary_muscle) if related_to else ""
    source_group = (related_to.muscle_group or group_for(source_muscle)) if related_to else None
    def relation(exercise: Exercise) -> int:
        muscle = canonical_muscle(exercise.primary_muscle)
        if source_muscle and muscle == source_muscle: return 0
        if source_group and (exercise.muscle_group or group_for(muscle)) == source_group: return 1
        return 2
    def rank(exercise: Exercise):
        # An exact name match stays first. Otherwise related exercises come before closer name matches.
        text = relevance(exercise)
        return (text[0] != 0, relation(exercise), *text)
    matches = list(db.scalars(statement))
    # Keep earlier IDs selectable when a later refresh downloads the same movement.
    distinct = {}
    for item in sorted(matches, key=lambda entry: entry.id):
        movement = BY_NAME.get(key(item.name)) if item.owner_email is None else None
        distinct.setdefault(movement or item.id, item)
    matches = list(distinct.values())
    matched_pushdowns = [item for item in matches if exercise_display_name(item.name) == PUSHDOWN_NAME]
    if matched_pushdowns:
        representative = next(iter(pushdown_exercises(db)), matched_pushdowns[0])
        matches = [item for item in matches if item not in matched_pushdowns] + [representative]
    if related_to:
        replaced_name = exercise_display_name(related_to.name).lower()
        matches = [item for item in matches if item.id != related_to.id and exercise_display_name(item.name).lower() != replaced_name]
    return [exercise_out(item) for item in sorted(matches, key=rank)[:limit]]


def sync_wger_catalogue(db: Session):
    cached_count = len(list(db.scalars(select(Exercise.id).where(Exercise.wger_id.is_not(None), ~Exercise.wger_id.startswith("jern:")))))
    needs_muscle_refresh = db.scalar(select(Exercise.id).where(Exercise.wger_id.is_not(None), Exercise.muscle_data_synced == False).limit(1)) is not None
    if cached_count >= 800 and not needs_muscle_refresh:
        return
    with httpx.Client(timeout=12) as client:
        offset = 0
        while True:
            response = client.get("https://wger.de/api/v2/exerciseinfo/", params={"limit": 100, "offset": offset})
            response.raise_for_status(); payload = response.json()
            for item in payload.get("results", []):
                translations = item.get("translations") or []
                english = next((x for x in translations if x.get("language") == 2 and x.get("name")), None)
                chosen = english or next((x for x in translations if x.get("name")), None)
                if not chosen: continue
                aliases = " ".join([x.get("alias", "") for x in chosen.get("aliases", [])] + [x.get("name", "") for x in translations])
                muscles = item.get("muscles") or []
                primary = (muscles[0].get("name_en") or muscles[0].get("name")) if muscles else None
                secondary = [(x.get("name_en") or x.get("name")) for x in item.get("muscles_secondary") or []]
                equipment = (item.get("equipment") or [{}])[0]
                store_exercise(db, chosen["name"], equipment.get("name", "Other") if isinstance(equipment, dict) else str(equipment), primary, secondary, str(item.get("uuid") or item["id"]), aliases)
            db.commit()
            if not payload.get("next"): break
            offset += 100


def refresh_wger_catalogue_background():
    """Refresh the shared catalogue without delaying API requests or startup."""
    if not CATALOGUE_REFRESH_LOCK.acquire(blocking=False):
        return
    try:
        with database.SessionLocal() as db:
            try:
                sync_wger_catalogue(db)
            except (httpx.HTTPError, ValueError, KeyError, SQLAlchemyError):
                db.rollback()
                LOGGER.exception("The background Wger catalogue refresh failed; cached exercises remain available")
    finally:
        CATALOGUE_REFRESH_LOCK.release()


def start_catalogue_refresh_background() -> threading.Thread:
    """Start at most one daemon refresh thread per backend process."""
    global CATALOGUE_REFRESH_THREAD
    if CATALOGUE_REFRESH_THREAD and CATALOGUE_REFRESH_THREAD.is_alive():
        return CATALOGUE_REFRESH_THREAD
    CATALOGUE_REFRESH_THREAD = threading.Thread(
        target=refresh_wger_catalogue_background,
        name="wger-catalogue-refresh",
        daemon=True,
    )
    CATALOGUE_REFRESH_THREAD.start()
    return CATALOGUE_REFRESH_THREAD
