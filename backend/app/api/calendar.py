"""Calendar routes: the weekly plan, day labels, and workouts planned, moved, or removed on a date."""
from __future__ import annotations

from datetime import date, timedelta
import json
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from ..database import dialect_insert, get_db
from ..domain.calendar import CANCELLED_CALENDAR_WORKOUT, apply_weekly_plan, assignment_for_day, calendar_schedule, completed_calendar_workouts, latest_weekly_plan, planned_override
from ..domain.routines import populate_routine
from ..models import CalendarAssignment, CalendarDayLabel, CalendarLabel, Routine, WeeklyPlanDay, Workout
from ..schemas import CalendarDayLabelIn, CalendarLabelIn, CalendarMoveIn, CalendarWorkoutIn, RoutineIn, WeeklyPlanIn
from ..serializers import calendar_label_out, saved_response, weekly_plan_out
from .dependencies import request_today

router = APIRouter()


@router.get("/api/v1/calendar/plan")
def get_weekly_plan(db: Session = Depends(get_db)):
    plan = latest_weekly_plan(db)
    return weekly_plan_out(plan) if plan else None


@router.post("/api/v1/calendar/plan")
def save_weekly_plan(payload: WeeklyPlanIn, db: Session = Depends(get_db)):
    plan = apply_weekly_plan(payload, db)
    db.commit(); db.refresh(plan)
    return saved_response(weekly_plan_out(plan))


@router.get("/api/v1/calendar/labels")
def list_calendar_labels(db: Session = Depends(get_db)):
    return [calendar_label_out(label) for label in db.scalars(select(CalendarLabel).order_by(CalendarLabel.name, CalendarLabel.id))]


@router.post("/api/v1/calendar/labels")
def create_calendar_label(payload: CalendarLabelIn, db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Enter a label name")
    label = CalendarLabel(name=name, color=payload.color)
    db.add(label)
    db.commit()
    db.refresh(label)
    return saved_response(calendar_label_out(label))


@router.patch("/api/v1/calendar/labels/{label_id}")
def update_calendar_label(label_id: int, payload: CalendarLabelIn, db: Session = Depends(get_db)):
    label = db.get(CalendarLabel, label_id)
    if not label:
        raise HTTPException(404, "Label not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Enter a label name")
    label.name, label.color = name, payload.color
    db.commit()
    return saved_response(calendar_label_out(label))


@router.delete("/api/v1/calendar/labels/{label_id}")
def delete_calendar_label(label_id: int, db: Session = Depends(get_db)):
    label = db.get(CalendarLabel, label_id)
    if not label:
        raise HTTPException(404, "Label not found")
    db.delete(label)
    db.commit()
    return {"saved": True, "deleted": True}


@router.put("/api/v1/calendar/{day}/label")
def assign_calendar_label(day: date, payload: CalendarDayLabelIn, db: Session = Depends(get_db)):
    if not 2000 <= day.year <= 2100:
        raise HTTPException(422, "Choose a date between 2000 and 2100")
    label = db.get(CalendarLabel, payload.label_id)
    if not label:
        raise HTTPException(404, "Label not found")
    assignment = db.scalar(select(CalendarDayLabel).where(CalendarDayLabel.day == day))
    if not assignment:
        assignment = CalendarDayLabel(day=day)
        db.add(assignment)
    assignment.label_id = label.id
    db.commit()
    return saved_response(calendar_label_out(label))


@router.delete("/api/v1/calendar/{day}/label")
def clear_calendar_label(day: date, db: Session = Depends(get_db)):
    assignment = db.scalar(select(CalendarDayLabel).where(CalendarDayLabel.day == day))
    if assignment:
        db.delete(assignment)
        db.commit()
    return {"saved": True, "deleted": True}


@router.put("/api/v1/calendar/{day}/workout")
def assign_calendar_workout(day: date, payload: CalendarWorkoutIn, db: Session = Depends(get_db)):
    if not 2000 <= day.year <= 2100:
        raise HTTPException(422, "Choose a date between 2000 and 2100")
    routine = db.get(Routine, payload.routine_id)
    if routine is None:
        raise HTTPException(404, "Routine not found")

    occupied = "That day already has a workout. Choose an empty day."
    completed_id = db.scalar(select(Workout.id).where(Workout.completed == True, Workout.performed_on == day).limit(1))
    if completed_id is not None or isinstance(calendar_schedule(db, day), WeeklyPlanDay):
        raise HTTPException(409, occupied)

    insert = dialect_insert(db)
    statement = insert(CalendarAssignment).values(owner_email=routine.owner_email, day=day, routine_id=routine.id)
    owned_routine_ids = select(Routine.id).where(Routine.owner_email == routine.owner_email)
    # The calendar treats cancelled assignments and references to deleted routines as empty dates.
    result = db.execute(statement.on_conflict_do_update(
        index_elements=[CalendarAssignment.owner_email, CalendarAssignment.day],
        set_={"routine_id": routine.id, "workout_override": None},
        where=or_(
            CalendarAssignment.workout_override == CANCELLED_CALENDAR_WORKOUT,
            CalendarAssignment.routine_id.not_in(owned_routine_ids),
            and_(CalendarAssignment.routine_id == routine.id, CalendarAssignment.workout_override.is_(None)),
        ),
    ))
    if result.rowcount == 0:
        raise HTTPException(409, occupied)
    db.commit()
    return {"saved": True}


@router.post("/api/v1/calendar/move")
def move_calendar_workout(payload: CalendarMoveIn, db: Session = Depends(get_db)):
    if payload.source == payload.target:
        return {"saved": True}
    if not 2000 <= payload.target.year <= 2100:
        raise HTTPException(422, "Choose a date between 2000 and 2100")
    completed = db.scalars(select(Workout).where(Workout.completed == True, Workout.performed_on == payload.source)).all()
    scheduled = calendar_schedule(db, payload.source)
    workout = next((item for item in completed if item.id == payload.workout_id), None) if payload.workout_id is not None else None
    if payload.workout_id is not None and workout is None:
        raise HTTPException(409, "Workout date changed. Refresh the calendar and try again.")
    if payload.workout_id is None and len(completed) > 1:
        raise HTTPException(409, "This day has multiple logged workouts; edit their dates individually")
    if not completed and not scheduled:
        raise HTTPException(404, "Workout no longer exists on this day")
    if calendar_schedule(db, payload.target) or db.scalar(select(Workout).where(Workout.completed == True, Workout.performed_on == payload.target)):
        raise HTTPException(409, "That day already has a workout. Choose an empty day.")
    if completed:
        workout = workout or completed[0]
        moved = db.execute(update(Workout).where(Workout.id == workout.id,
            Workout.owner_email == workout.owner_email, Workout.revision == workout.revision)
            .values(performed_on=payload.target, revision=Workout.revision + 1, last_writer_id=None),
            execution_options={"synchronize_session": False}).rowcount
        if not moved:
            db.rollback()
            raise HTTPException(409, "This workout changed. Reload the calendar before moving it.")
    else:
        target = assignment_for_day(db, payload.target, scheduled.routine_id)
        target.routine_id = scheduled.routine_id
        target.workout_override = scheduled.workout_override if isinstance(scheduled, CalendarAssignment) else None
    if scheduled and len(completed) <= 1:
        assignment_for_day(db, payload.source, scheduled.routine_id).workout_override = CANCELLED_CALENDAR_WORKOUT
    db.commit()
    return {"saved": True}


@router.delete("/api/v1/calendar/{day}")
def remove_calendar_workout(day: date, workout_id: Optional[int] = None, db: Session = Depends(get_db)):
    # Suppress this occurrence so the weekly plan cannot fill it back in.
    scheduled = calendar_schedule(db, day)
    completed = db.scalars(select(Workout).where(Workout.completed == True, Workout.performed_on == day)).all()
    if workout_id is not None:
        workout = db.get(Workout, workout_id)
        if workout and (not workout.completed or workout.performed_on != day):
            raise HTTPException(409, "Workout date changed. Refresh the calendar and try again.")
    elif len(completed) > 1:
        raise HTTPException(409, "Select a specific completed workout to remove")
    else:
        workout = completed[0] if completed else None
    if scheduled and len(completed) <= 1:
        assignment_for_day(db, day, scheduled.routine_id).workout_override = CANCELLED_CALENDAR_WORKOUT
    if workout:
        db.delete(workout)
    db.commit()
    return {"deleted": True, "saved": True}


@router.put("/api/v1/calendar/{day}/routine/{routine_id}")
def save_planned_workout(day: date, routine_id: int, payload: RoutineIn, db: Session = Depends(get_db)):
    if not db.get(Routine, routine_id):
        raise HTTPException(404, "Routine not found")
    populate_routine(Routine(), payload, db)
    assignment = assignment_for_day(db, day, routine_id)
    assignment.routine_id = routine_id
    assignment.workout_override = payload.model_dump_json()
    db.commit()
    return {"saved": True}


@router.get("/api/v1/calendar")
def calendar_month(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), db: Session = Depends(get_db), today: Annotated[date | None, Depends(request_today)] = None):
    from calendar import monthrange
    today = today or date.today()
    plan = latest_weekly_plan(db)
    first = date(year, month, 1); last = date(year, month, monthrange(year, month)[1])
    completed = completed_calendar_workouts(db, first, last)
    planned = {item.weekday: item for item in plan.days if item.routine is not None} if plan else {}
    assignments = {item.day: item for item in db.scalars(select(CalendarAssignment).where(CalendarAssignment.day >= first, CalendarAssignment.day <= last)).all() if item.routine is not None}
    labels = {item.day: item.label for item in db.scalars(select(CalendarDayLabel).where(CalendarDayLabel.day >= first, CalendarDayLabel.day <= last)).all() if item.label is not None}
    result = []
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        scheduled = assignments.get(day) or (planned.get(day.weekday()) if plan and day >= plan.starts_on else None)
        if isinstance(scheduled, CalendarAssignment) and scheduled.workout_override and json.loads(scheduled.workout_override).get("cancelled"):
            scheduled = None
        workouts = completed.get(day, [])
        workout = workouts[0] if workouts else None
        result.append({"date": day, "routine_id": scheduled.routine_id if scheduled else None, "routine_name": (json.loads(scheduled.workout_override)["name"] if isinstance(scheduled, CalendarAssignment) and scheduled.workout_override else scheduled.routine.name) if scheduled else None, "routine_override": planned_override(scheduled, db), "status": "completed" if workout else ("upcoming" if scheduled and day >= today else ("missed" if scheduled else "empty")), "workout_id": workout.id if workout else None, "workout_name": workout.name if workout else None, "workouts": [{"id": entry.id, "name": entry.name} for entry in workouts], "label": calendar_label_out(labels[day]) if day in labels else None})
    return {"plan": weekly_plan_out(plan) if plan else None, "days": result}
