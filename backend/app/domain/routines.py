"""Routines (reusable workout days): saving their exercises, importing shared copies, and removing them from the schedule."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import CalendarAssignment, Exercise, Routine, RoutineExercise, RoutineFolder, WeeklyPlanDay
from ..schemas import ExerciseChoice, RoutineIn, SharedWorkoutImportIn
from .catalogue import pushdown_exercises
from .muscles import PUSHDOWN_NAME, canonical_muscle, exercise_display_name, group_for


def populate_routine(routine: Routine, payload: RoutineIn, db: Session):
    if payload.folder_id is not None and db.get(RoutineFolder, payload.folder_id) is None:
        raise HTTPException(404, "Folder not found")
    routine.name, routine.folder_id = payload.name, payload.folder_id
    routine.exercises.clear()
    for pos, choice in enumerate(payload.exercises):
        if not db.get(Exercise, choice.exercise_id): raise HTTPException(404, "Exercise not found")
        if choice.target_reps_min and choice.target_reps_max and choice.target_reps_min > choice.target_reps_max:
            raise HTTPException(422, "Minimum reps cannot be greater than maximum reps")
        routine.exercises.append(RoutineExercise(exercise_id=choice.exercise_id, position=pos, target_seconds=choice.target_seconds, planned_sets=choice.planned_sets, target_reps=choice.target_reps_min or choice.target_reps, target_reps_min=choice.target_reps_min or choice.target_reps, target_reps_max=choice.target_reps_max or choice.target_reps, target_weight=choice.target_weight, rest_seconds=choice.rest_seconds, set_types=choice.set_types or None))


def import_routine_copy(payload: SharedWorkoutImportIn, db: Session):
    # Resolve portable exercise names locally. Never trust IDs from another tracker.
    folder = db.get(RoutineFolder, payload.folder_id) if payload.folder_id else None
    if payload.folder_id and not folder:
        raise HTTPException(404, "Folder not found")
    if folder is None:
        folder = RoutineFolder(name=payload.folder_name)
        db.add(folder)
        db.flush()
    choices = []
    for item in payload.exercises:
        name = exercise_display_name(item.name)
        if name == PUSHDOWN_NAME:
            exercise = next(iter(pushdown_exercises(db)), None)
        else:
            exercise = db.scalar(select(Exercise).where(
                func.lower(Exercise.name) == name.lower(), func.lower(Exercise.equipment) == item.equipment.lower()
            ).order_by(Exercise.id))
        if exercise is None:
            # Do not update existing catalogue metadata from a shared link.
            muscle = canonical_muscle(item.primary_muscle)
            exercise = Exercise(name=name, equipment=item.equipment,
                                primary_muscle=muscle, muscle_group=group_for(muscle))
            db.add(exercise)
            db.flush()
        choices.append(ExerciseChoice(exercise_id=exercise.id, **item.model_dump(exclude={"name", "equipment", "primary_muscle"})))
    routine = Routine()
    populate_routine(routine, RoutineIn(name=payload.name, folder_id=folder.id, exercises=choices), db)
    db.add(routine)
    db.flush()
    return routine


def clear_routine_schedule(db: Session, routine_ids: list[int]) -> None:
    if routine_ids:
        db.execute(delete(CalendarAssignment).where(CalendarAssignment.routine_id.in_(routine_ids)))
        db.execute(delete(WeeklyPlanDay).where(WeeklyPlanDay.routine_id.in_(routine_ids)))
