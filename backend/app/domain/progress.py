"""Exercise progress: each earlier session's working sets, best weight, and estimated one-rep max."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..models import Exercise, Workout, WorkoutExercise
from ..serializers import exercise_out
from .catalogue import pushdown_exercises
from .muscles import PUSHDOWN_NAME, exercise_display_name
from .workouts import tracks_completion, training_sets


def legacy_exercise_ids(db: Session, names: set[str]) -> dict[str, int]:
    """Resolve unlinked historical names only when the catalogue match is unique."""
    if not names:
        return {}
    candidates: dict[str, list[int]] = defaultdict(list)
    for exercise in db.scalars(select(Exercise).where(func.lower(func.trim(Exercise.name)).in_(names))):
        candidates[exercise.name.strip().lower()].append(exercise.id)
    return {name: ids[0] for name, ids in candidates.items() if len(ids) == 1}


def progress_identity(item: WorkoutExercise, legacy_ids: dict[str, int], pushdown_ids: set[int]) -> int | str | None:
    if item.cached_exercise_id is not None:
        return PUSHDOWN_NAME if item.cached_exercise_id in pushdown_ids else item.cached_exercise_id
    if pushdown_ids and exercise_display_name(item.name) == PUSHDOWN_NAME:
        return PUSHDOWN_NAME
    return legacy_ids.get(item.name.strip().lower())


def exercise_progress_sessions(workouts, identities: set[int | str], legacy_ids: dict[str, int], pushdown_ids: set[int]) -> dict:
    sessions = {identity: [] for identity in identities}
    for workout in workouts:
        checked_only = tracks_completion(workout)
        rows = []
        pushdown_sets = []
        for item in workout.exercises:
            identity = progress_identity(item, legacy_ids, pushdown_ids)
            if identity not in sessions:
                continue
            sets = [{**({"calisthenics": s.calisthenics} if s.calisthenics else {}), "weight": s.weight, "reps": s.reps, "exertion": s.exertion, "set_type": s.set_type or "normal"} for s in training_sets(item, checked_only)]
            if not sets:
                continue
            if identity == PUSHDOWN_NAME:
                pushdown_sets.extend(sets)
            else:
                rows.append((identity, sets))
        if pushdown_sets:
            rows.append((PUSHDOWN_NAME, pushdown_sets))
        for identity, sets in rows:
            sessions[identity].append({
                "workout_id": workout.id, "performed_on": workout.performed_on, "workout_name": workout.name,
                "sets": sets, "volume": sum(s["weight"] * s["reps"] for s in sets),
                "best_weight": max((s["weight"] for s in sets), default=0),
                "estimated_1rm": max((s["weight"] * (1 + s["reps"] / 30) for s in sets if s["reps"] > 0 and "calisthenics" not in s), default=0),
            })
    return sessions


def exercise_progress_out(exercise: Exercise, sessions: list[dict]) -> dict:
    return {
        "exercise": exercise_out(exercise), "sessions": sessions,
        "personal_best_weight": max((row["best_weight"] for row in sessions), default=0),
        "personal_best_1rm": max((row["estimated_1rm"] for row in sessions), default=0),
    }


def sessions_for_exercise(db: Session, exercise: Exercise, workouts) -> list[dict]:
    legacy_ids = legacy_exercise_ids(db, {exercise.name.strip().lower()})
    is_pushdown = exercise_display_name(exercise.name) == PUSHDOWN_NAME
    pushdown_ids = {exercise.id, *(item.id for item in pushdown_exercises(db))} if is_pushdown else set()
    identity = PUSHDOWN_NAME if is_pushdown else exercise.id
    return exercise_progress_sessions(workouts, {identity}, legacy_ids, pushdown_ids)[identity]


def progress_workouts(db: Session, exclude_workout_id: Optional[int] = None, limit: Optional[int] = None):
    query = select(Workout).where(Workout.completed == True)
    if exclude_workout_id is not None:
        query = query.where(Workout.id != exclude_workout_id)
    return db.scalars(query.order_by(Workout.performed_on.desc(), Workout.completed_at.desc(), Workout.created_at.desc(), Workout.id.desc()).limit(db.info.get("history_limit", limit)).options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets))).all()
