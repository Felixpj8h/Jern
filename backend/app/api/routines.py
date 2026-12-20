"""Folders and routines (reusable workout days), sharing them, and starting a workout from one."""
from __future__ import annotations

from datetime import date, datetime
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.calisthenics import set_load, tracking_for, weigh_in
from ..domain.routines import clear_routine_schedule, import_routine_copy, populate_routine
from ..models import CalendarAssignment, Exercise, Routine, RoutineFolder, Workout, WorkoutExercise, WorkoutSet
from ..schemas import CalisthenicsIn, FolderIn, RoutineIn, SharedFolderImportIn, SharedWorkoutImportIn
from ..serializers import routine_out, saved_response, workout_out
from .dependencies import request_today

router = APIRouter()


@router.post("/api/v1/folders")
def create_folder(payload: FolderIn, db: Session = Depends(get_db)):
    folder = RoutineFolder(name=payload.name); db.add(folder); db.commit(); db.refresh(folder); return {"id": folder.id, "name": folder.name, "routines": [], "saved": True}


@router.put("/api/v1/folders/{folder_id}")
def rename_folder(folder_id: int, payload: FolderIn, db: Session = Depends(get_db)):
    folder = db.get(RoutineFolder, folder_id)
    if not folder: raise HTTPException(404, "Folder not found")
    folder.name = payload.name; db.commit(); return {"id": folder.id, "name": folder.name, "saved": True}


@router.delete("/api/v1/folders/{folder_id}")
def delete_folder(folder_id: int, db: Session = Depends(get_db)):
    folder = db.get(RoutineFolder, folder_id)
    if not folder: raise HTTPException(404, "Folder not found")
    clear_routine_schedule(db, [routine.id for routine in folder.routines])
    db.delete(folder); db.commit(); return {"deleted": True, "saved": True}


@router.get("/api/v1/folders")
def list_folders(include_unfiled: bool = False, db: Session = Depends(get_db)):
    folders = db.scalars(select(RoutineFolder)).all()
    result = [{"id": f.id, "name": f.name, "routines": [routine_out(r) for r in f.routines]} for f in folders]
    if include_unfiled:
        unfiled = db.scalars(select(Routine).where(Routine.folder_id.is_(None)).order_by(Routine.id)).all()
        if unfiled:
            result.insert(0, {"id": None, "name": "Standalone workouts", "routines": [routine_out(r) for r in unfiled]})
    return result


@router.post("/api/v1/routines/import")
def import_routine(payload: SharedWorkoutImportIn, db: Session = Depends(get_db)):
    routine = import_routine_copy(payload, db)
    # The folder, custom exercises, and workout are saved together or rolled back.
    db.commit()
    db.refresh(routine)
    return saved_response(routine_out(routine))


@router.post("/api/v1/folders/import")
def import_shared_folder(payload: SharedFolderImportIn, db: Session = Depends(get_db)):
    folder = RoutineFolder(name=payload.folder_name)
    db.add(folder)
    db.flush()
    for workout in payload.routines:
        import_routine_copy(SharedWorkoutImportIn(**workout.model_dump(), folder_id=folder.id), db)
    # Save the entire folder atomically, including exercise resolution.
    db.commit()
    return saved_response({"name": folder.name, "folder_id": folder.id,
                           "routines": [routine_out(routine) for routine in folder.routines]})


@router.post("/api/v1/routines")
def create_routine(payload: RoutineIn, db: Session = Depends(get_db)):
    if payload.folder_id and not db.get(RoutineFolder, payload.folder_id): raise HTTPException(404, "Folder not found")
    routine = Routine(); populate_routine(routine, payload, db); db.add(routine); db.commit(); db.refresh(routine); return saved_response(routine_out(routine))


@router.put("/api/v1/routines/{routine_id}")
def update_routine(routine_id: int, payload: RoutineIn, db: Session = Depends(get_db)):
    routine = db.get(Routine, routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    populate_routine(routine, payload, db); routine.version += 1; db.commit(); db.refresh(routine); return saved_response(routine_out(routine))


@router.delete("/api/v1/routines/{routine_id}")
def delete_routine(routine_id: int, db: Session = Depends(get_db)):
    routine = db.get(Routine, routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    clear_routine_schedule(db, [routine.id])
    db.delete(routine); db.commit(); return {"deleted": True, "saved": True}


@router.post("/api/v1/routines/{routine_id}/start")
def start_routine(routine_id: int, day: Optional[date] = None, db: Session = Depends(get_db), today: date = Depends(request_today)):
    routine = db.get(Routine, routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day)) if day else None
    if assignment and assignment.routine_id == routine_id and assignment.workout_override and not json.loads(assignment.workout_override).get("cancelled"):
        payload = RoutineIn.model_validate_json(assignment.workout_override)
        routine = Routine(id=routine_id)
        populate_routine(routine, payload, db)
        for item in routine.exercises:
            item.exercise = db.get(Exercise, item.exercise_id)
    if any(item.exercise is None for item in routine.exercises):
        raise HTTPException(409, "Open this workout day and save it to remove unavailable exercises before starting.")
    workout = Workout(routine_id=routine.id, name=routine.name, performed_on=day or today, started_at=datetime.utcnow())
    workout.body_weight = weigh_in(db, workout.performed_on)
    for pos, item in enumerate(routine.exercises):
        workout_exercise = WorkoutExercise(cached_exercise_id=item.exercise.id, name=item.exercise.name, primary_muscle=item.exercise.primary_muscle, secondary_muscles=item.exercise.secondary_muscles, muscle_group=item.exercise.muscle_group, position=pos, rest_seconds=item.rest_seconds,
            target_reps_min=item.target_reps_min or item.target_reps, target_reps_max=item.target_reps_max or item.target_reps)
        set_types = item.set_types or []
        tracking = tracking_for(item.exercise.name)
        workout_exercise.tracking = tracking
        weight, details = item.target_weight or 0, None
        reps = item.target_reps_min or item.target_reps or 0
        if tracking:
            details_in = CalisthenicsIn(mode="added" if weight else "bodyweight", kg=weight, seconds=item.target_seconds or 30)
            weight, details = set_load(tracking, workout.body_weight, details_in)
            if tracking == "hold":
                reps = 0
        workout_exercise.sets = [
            WorkoutSet(position=i, weight=weight, reps=reps, calisthenics=details,
                       set_type=set_types[i] if i < len(set_types) else "normal")
            for i in range(item.planned_sets)
        ]
        workout.exercises.append(workout_exercise)
    db.add(workout); db.commit(); return saved_response(workout_out(workout))
