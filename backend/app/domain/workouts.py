"""Logged workouts: saving their exercises and sets, rejecting stale saves, and counting training sets."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from ..models import Exercise, Workout, WorkoutExercise, WorkoutSet
from ..schemas import CalisthenicsIn, WorkoutDraftIn, WorkoutIn
from .calisthenics import set_load, weigh_in
from .muscles import group_for, stored_secondary_muscles


def tracks_completion(workout: Workout) -> bool:
    # Older logs predate set checkboxes. Any checked set identifies a log that used them.
    return workout.tracks_set_completion or any(entry.completed for exercise in workout.exercises for entry in exercise.sets)


def training_sets(exercise: WorkoutExercise, checked_only: bool) -> list[WorkoutSet]:
    return [entry for entry in exercise.sets if not entry.is_warmup and (entry.completed or not checked_only)]


def populate_workout(workout: Workout, payload: WorkoutIn | WorkoutDraftIn, db: Session):
    if workout.id is None or workout.performed_on != payload.performed_on:
        workout.body_weight = weigh_in(db, payload.performed_on)
    workout.tracks_set_completion = tracks_completion(workout) or any(entry.completed for exercise in payload.exercises for entry in exercise.sets)
    workout.name, workout.performed_on, workout.note = payload.name, payload.performed_on, payload.note; workout.exercises.clear()
    for pos, item in enumerate(payload.exercises):
        cached = db.get(Exercise, item.exercise_id) if item.exercise_id else None
        if item.exercise_id and not cached: raise HTTPException(404, "Exercise not found")
        primary = cached.primary_muscle if cached else (item.primary_muscle or "")
        secondary = cached.secondary_muscles if cached else "|".join(stored_secondary_muscles("|".join(item.secondary_muscles)))
        wex = WorkoutExercise(cached_exercise_id=cached.id if cached else None, name=cached.name if cached else (item.name or "Exercise"), primary_muscle=primary, secondary_muscles=secondary, muscle_group=cached.muscle_group if cached else (item.muscle_group or group_for(primary)), position=pos, note=item.note, rest_seconds=item.rest_seconds, superset_id=item.superset_id, target_reps_min=item.target_reps_min, target_reps_max=item.target_reps_max)
        if not workout.completed and item.substituted_from is not None:
            wex.substituted_from = item.substituted_from.model_dump(exclude_none=True)
        # Only explicitly tracked rows use the snapshot. Preserve older kg/reps logs on edits.
        wex.tracking = item.tracking
        for index, entry in enumerate(item.sets):
            weight, details = entry.weight, None
            if item.tracking:
                weight, details = set_load(item.tracking, workout.body_weight, entry.calisthenics or CalisthenicsIn())
            wex.sets.append(WorkoutSet(
                position=index, weight=weight, calisthenics=details, reps=0 if item.tracking == "hold" else entry.reps,
                exertion=entry.exertion, completed=entry.completed, is_warmup=entry.is_warmup,
                set_type="normal" if entry.is_warmup else entry.set_type,
            ))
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
