"""Exercise progress and personal records."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..domain.catalogue import pushdown_exercises
from ..domain.muscles import PUSHDOWN_NAME, exercise_display_name
from ..domain.progress import exercise_progress_out, exercise_progress_sessions, legacy_exercise_ids, progress_workouts, sessions_for_exercise
from ..domain.workouts import workout_volume
from ..models import Exercise, Workout, WorkoutExercise

router = APIRouter()


@router.get("/api/v1/exercises/{exercise_id}/progress")
def exercise_progress(exercise_id: int, exclude_workout_id: Optional[int] = None, db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise: raise HTTPException(404, "Exercise not found")
    return exercise_progress_out(exercise, sessions_for_exercise(db, exercise, progress_workouts(db, exclude_workout_id)))


@router.get("/api/v1/workouts/{workout_id}/exercise-progress")
def workout_exercise_progress(workout_id: int, db: Session = Depends(get_db)):
    """Return progress for every exercise in a workout with one history query."""
    current = db.get(Workout, workout_id)
    if not current: raise HTTPException(404, "Workout not found")
    legacy_ids = legacy_exercise_ids(db, {
        item.name.strip().lower() for item in current.exercises if exercise_display_name(item.name) != PUSHDOWN_NAME
    })
    exercise_ids = {item.cached_exercise_id if item.cached_exercise_id is not None else legacy_ids.get(item.name.strip().lower()) for item in current.exercises} - {None}
    exercises = {exercise.id: exercise for exercise in db.scalars(select(Exercise).where(Exercise.id.in_(exercise_ids))).all()}
    pushdowns = pushdown_exercises(db) if any(
        exercise_display_name(item.name) == PUSHDOWN_NAME for item in (*current.exercises, *exercises.values())
    ) else []
    pushdown_ids = {item.id for item in pushdowns}
    unlinked_pushdown = any(item.cached_exercise_id is None and exercise_display_name(item.name) == PUSHDOWN_NAME for item in current.exercises)
    if pushdowns and unlinked_pushdown and pushdown_ids.isdisjoint(exercises):
        exercises[pushdowns[0].id] = pushdowns[0]
    identities = {exercise_id: PUSHDOWN_NAME if exercise_id in pushdown_ids else exercise_id for exercise_id in exercises}
    sessions = exercise_progress_sessions(progress_workouts(db, workout_id), set(identities.values()), legacy_ids, pushdown_ids)
    return {
        str(exercise_id): exercise_progress_out(exercise, sessions[identities[exercise_id]])
        for exercise_id, exercise in exercises.items()
    }


@router.get("/api/v1/workouts/{workout_id}/volume-record")
def workout_volume_record(workout_id: int, name: Optional[str] = Query(None, max_length=120), db: Session = Depends(get_db)):
    """Return the highest total volume among other completed sessions of the same workout day.

    A routine workout is compared with that routine's sessions. An empty workout is
    compared with empty workouts of the same name; `name` passes a name not yet saved.
    """
    current = db.get(Workout, workout_id)
    if not current: raise HTTPException(404, "Workout not found")
    query = select(Workout).where(Workout.completed == True, Workout.id != workout_id)
    query = query.where(Workout.routine_id == current.routine_id if current.routine_id is not None else Workout.routine_id.is_(None))
    workouts = db.scalars(query.options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets))).all()
    if current.routine_id is None:
        # Python compares names, since SQLite lowercases ASCII letters only.
        key = (current.name if name is None else name).strip().lower()
        workouts = [workout for workout in workouts if workout.name.strip().lower() == key]
    best = max(((workout_volume(workout), workout) for workout in workouts), key=lambda row: row[0], default=None)
    return {"best_volume": best[0] if best else 0, "performed_on": best[1].performed_on if best else None, "sessions": len(workouts)}
