"""Logged workouts: saving their exercises and sets, rejecting stale saves, and counting training sets."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from ..models import Exercise, Workout, WorkoutExercise, WorkoutSet
from ..schemas import WorkoutDraftIn, WorkoutIn
from .muscles import canonical_muscle, group_for, stored_secondary_muscles


def tracks_completion(workout: Workout) -> bool:
    # Older logs predate set checkboxes. Any checked set identifies a log that used them.
    return workout.tracks_set_completion or any(entry.completed for exercise in workout.exercises for entry in exercise.sets)


def training_sets(exercise: WorkoutExercise, checked_only: bool) -> list[WorkoutSet]:
    return [entry for entry in exercise.sets if not entry.is_warmup and (entry.completed or not checked_only)]


def populate_workout(workout: Workout, payload: WorkoutIn | WorkoutDraftIn, db: Session):
    workout.tracks_set_completion = tracks_completion(workout) or any(entry.completed for exercise in payload.exercises for entry in exercise.sets)
    workout.name, workout.performed_on, workout.note = payload.name, payload.performed_on, payload.note; workout.exercises.clear()
    for pos, item in enumerate(payload.exercises):
        cached = db.get(Exercise, item.exercise_id) if item.exercise_id else None
        if item.exercise_id and not cached: raise HTTPException(404, "Exercise not found")
        primary = cached.primary_muscle if cached else canonical_muscle(item.primary_muscle)
        secondary = cached.secondary_muscles if cached else "|".join(stored_secondary_muscles("|".join(item.secondary_muscles)))
        wex = WorkoutExercise(cached_exercise_id=cached.id if cached else None, name=cached.name if cached else (item.name or "Exercise"), primary_muscle=primary, secondary_muscles=secondary, muscle_group=cached.muscle_group if cached else (item.muscle_group or group_for(primary)), position=pos, note=item.note, rest_seconds=item.rest_seconds, superset_id=item.superset_id, target_reps_min=item.target_reps_min, target_reps_max=item.target_reps_max)
        if not workout.completed and item.substituted_from is not None:
            wex.substituted_from = item.substituted_from.model_dump(exclude_none=True)
        wex.sets = [WorkoutSet(position=i, weight=s.weight, reps=s.reps, exertion=s.exertion, completed=s.completed, is_warmup=s.is_warmup, set_type="normal" if s.is_warmup else s.set_type) for i, s in enumerate(item.sets)]
        workout.exercises.append(wex)


def claim_workout(workout_id: int, payload: WorkoutIn, db: Session):
    workout = db.get(Workout, workout_id)
    if workout is None:
        raise HTTPException(404, "Workout not found")
    if payload.revision is None:
        raise HTTPException(409, "Reload this workout before saving. A revision is required.")
    current = Workout.revision == payload.revision
    if payload.writer_id:
        # Every save the server accepts either matches the latest revision or
        # comes from the device that wrote the latest revision. So when this
        # device made the latest save, the server holds nothing it has not
        # seen. Its revision can still be older: Android may suspend or close
        # the app after a save reaches the server but before the response is
        # read. Accept that save instead of rejecting the device's own work.
        current = or_(current, Workout.last_writer_id == payload.writer_id)
    conditions = [Workout.id == workout_id, Workout.owner_email == workout.owner_email, current]
    if payload.intent == "draft":
        conditions.append(Workout.completed == False)
    claimed = db.execute(update(Workout).where(*conditions).values(revision=Workout.revision + 1, last_writer_id=payload.writer_id),
                         execution_options={"synchronize_session": False}).rowcount
    if not claimed:
        db.rollback()
        raise HTTPException(409, "This workout changed. Reload it before saving again.")
    db.refresh(workout)
    return workout


def workout_volume(workout: Workout) -> float:
    checked_only = tracks_completion(workout)
    return sum(entry.weight * entry.reps for item in workout.exercises for entry in training_sets(item, checked_only))
