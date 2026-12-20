"""Exercise search and custom exercises."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.catalogue import pushdown_exercises, search_exercise_catalogue
from ..domain.muscles import EXERCISE_OVERRIDES, GROUPS, PUSHDOWN_NAME, canonical_muscle, exercise_display_name, group_for
from ..models import CalendarAssignment, Exercise, RoutineExercise
from ..schemas import CustomExerciseIn, ExerciseOut
from ..serializers import exercise_out, saved_response
from .dependencies import ActorContext, get_actor_context

router = APIRouter()


@router.get("/api/v1/exercises", response_model=list[ExerciseOut])
def search_exercises(q: str = Query(""), related_to: Optional[int] = Query(None), db: Session = Depends(get_db)):
    # A select, unlike db.get, always applies the account's exercise scope.
    source = db.scalar(select(Exercise).where(Exercise.id == related_to)) if related_to is not None else None
    limit = 30 if q.strip().lower() in ("bodyweight", "calisthenics") else 12
    return search_exercise_catalogue(db, q, limit=limit, related_to=source)


@router.post("/api/v1/exercises/custom", response_model=ExerciseOut)
def create_custom_exercise(payload: CustomExerciseIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    name = exercise_display_name(payload.name.strip())
    if name == PUSHDOWN_NAME:
        matches = pushdown_exercises(db)[:1]
    else:
        # Exact, case-insensitive match. LIKE would treat % and _ in a name as wildcards.
        matches = db.scalars(select(Exercise).where(func.lower(Exercise.name) == name.lower()).order_by(Exercise.id)).all()
    exercise = next((item for item in matches if item.owner_email == actor.owner_email), None)
    if exercise is None and matches:
        # An exercise everyone shares already has this name. Use it unchanged.
        return saved_response(exercise_out(matches[0]))
    if exercise is None:
        muscle = canonical_muscle(payload.primary_muscle)
        primary, group = EXERCISE_OVERRIDES.get(name.lower(), (muscle, group_for(muscle)))
        exercise = Exercise(name=name, equipment=payload.equipment or "Other", primary_muscle=primary,
                            muscle_group=group, secondary_muscles="", muscle_data_synced=True)
        db.add(exercise)
    if payload.primary_muscle in GROUPS:
        exercise.primary_muscle = payload.primary_muscle
        exercise.muscle_group = payload.primary_muscle
    db.commit(); db.refresh(exercise)
    return saved_response(exercise_out(exercise))


@router.delete("/api/v1/exercises/custom/{exercise_id}")
def delete_custom_exercise(exercise_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise or exercise.wger_id is not None or exercise.owner_email != actor.owner_email:
        raise HTTPException(404, "Custom exercise not found")
    in_routine = db.scalar(select(RoutineExercise.id).where(RoutineExercise.exercise_id == exercise_id).limit(1))
    if in_routine is not None:
        raise HTTPException(409, "Remove this exercise from your workout days before deleting it.")
    overrides = db.scalars(select(CalendarAssignment.workout_override).where(CalendarAssignment.workout_override.is_not(None)))
    if any(item["exercise_id"] == exercise_id for override in overrides for item in json.loads(override).get("exercises", [])):
        raise HTTPException(409, "Remove this exercise from your planned workouts before deleting it.")
    db.delete(exercise); db.commit()
    return {"deleted": True, "saved": True}
