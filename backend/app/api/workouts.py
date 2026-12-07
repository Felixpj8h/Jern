"""Logging workouts: drafts, autosaves, finishing, and history."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.workouts import claim_workout, populate_workout
from ..models import Workout
from ..schemas import WorkoutDraftIn, WorkoutIn
from ..serializers import saved_response, workout_out

router = APIRouter()


@router.post("/api/v1/workouts")
def create_workout(payload: WorkoutIn, db: Session = Depends(get_db)):
    now = datetime.utcnow()
    checked = any("completed" in entry.model_fields_set for exercise in payload.exercises for entry in exercise.sets)
    workout = Workout(completed=True, tracks_set_completion=checked, started_at=now, completed_at=now); populate_workout(workout, payload, db); db.add(workout); db.commit(); return saved_response(workout_out(workout))


@router.post("/api/v1/workouts/draft")
def create_workout_draft(payload: WorkoutDraftIn, db: Session = Depends(get_db)):
    workout = Workout(name=payload.name, performed_on=payload.performed_on, completed=False, started_at=datetime.utcnow())
    populate_workout(workout, payload, db)
    db.add(workout); db.commit(); db.refresh(workout)
    return saved_response(workout_out(workout))


@router.put("/api/v1/workouts/{workout_id}")
def finish_workout(workout_id: int, payload: WorkoutIn, db: Session = Depends(get_db)):
    workout = claim_workout(workout_id, payload, db)
    if not workout.completed:
        workout.completed_at = datetime.utcnow()
        if payload.tracks_set_completion:
            workout.tracks_set_completion = True
    workout.completed = True
    populate_workout(workout, payload, db)
    db.commit(); return saved_response(workout_out(workout))


@router.patch("/api/v1/workouts/{workout_id}")
def update_workout(workout_id: int, payload: WorkoutIn, db: Session = Depends(get_db)):
    workout = claim_workout(workout_id, payload, db)
    populate_workout(workout, payload, db)
    db.commit(); db.refresh(workout)
    return saved_response(workout_out(workout))


@router.delete("/api/v1/workouts/{workout_id}")
def delete_workout(workout_id: int, db: Session = Depends(get_db)):
    workout = db.get(Workout, workout_id)
    # Retrying a cancellation after a lost response is already successful.
    if workout:
        db.delete(workout); db.commit()
    return {"deleted": True, "saved": True}


@router.get("/api/v1/workouts")
def list_workouts(db: Session = Depends(get_db)):
    return [workout_out(w) for w in db.scalars(select(Workout).order_by(Workout.completed.asc(), Workout.performed_on.desc(), Workout.created_at.desc())).all()]


@router.get("/api/v1/workouts/active")
def list_active_workouts(db: Session = Depends(get_db)):
    return [workout_out(w) for w in db.scalars(select(Workout).where(Workout.completed == False).order_by(Workout.created_at.desc())).all()]


@router.get("/api/v1/workouts/{workout_id}")
def get_workout(workout_id: int, db: Session = Depends(get_db)):
    workout = db.get(Workout, workout_id)
    if workout is None:
        raise HTTPException(404, "Workout not found")
    return workout_out(workout)
