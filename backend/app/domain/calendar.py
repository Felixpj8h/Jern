"""The training calendar: the weekly plan, workouts assigned to single dates, and logged workouts by date."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import json

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CalendarAssignment, Exercise, Routine, WeeklyPlan, WeeklyPlanDay, Workout
from ..schemas import WeeklyPlanIn
from ..serializers import exercise_out


# Saved as a date's workout override when its planned workout is moved or removed,
# so the weekly plan cannot fill that date back in.
CANCELLED_CALENDAR_WORKOUT = json.dumps({"cancelled": True})


def latest_weekly_plan(db: Session) -> WeeklyPlan | None:
    """The account's current weekly plan, the most recently created one."""
    return db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))


def replace_weekly_plan(db: Session, name: str, starts_on: date, days: list[tuple[int, int]]) -> WeeklyPlan:
    """Set the weekly plan's name, start date, and (weekday, routine ID) days, creating the plan if needed."""
    plan = latest_weekly_plan(db)
    if not plan:
        plan = WeeklyPlan()
        db.add(plan)
    plan.name, plan.starts_on = name, starts_on
    plan.days.clear()
    for weekday, routine_id in days:
        plan.days.append(WeeklyPlanDay(weekday=weekday, routine_id=routine_id))
    return plan


def apply_weekly_plan(payload: WeeklyPlanIn, db: Session) -> WeeklyPlan:
    """Check a weekly plan and make it the account's plan. The caller commits."""
    if len({item.weekday for item in payload.days}) != len(payload.days): raise HTTPException(422, "Each weekday can only have one workout")
    for item in payload.days:
        if not db.get(Routine, item.routine_id): raise HTTPException(404, "Routine not found")
    return replace_weekly_plan(db, payload.name, payload.starts_on, [(item.weekday, item.routine_id) for item in payload.days])


def calendar_schedule(db, day):
    assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day))
    if assignment and assignment.routine is not None:
        return None if assignment.workout_override and json.loads(assignment.workout_override).get("cancelled") else assignment
    plan = latest_weekly_plan(db)
    return next((item for item in plan.days if item.weekday == day.weekday() and item.routine is not None), None) if plan and day >= plan.starts_on else None


def assignment_for_day(db: Session, day: date, routine_id: int) -> CalendarAssignment:
    """The date's calendar assignment. When the date has none, add one for routine_id."""
    assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day))
    if not assignment:
        assignment = CalendarAssignment(day=day, routine_id=routine_id)
        db.add(assignment)
    return assignment


def planned_override(assignment, db):
    if not isinstance(assignment, CalendarAssignment) or not assignment.workout_override:
        return None
    payload = json.loads(assignment.workout_override)
    return {**payload, "id": assignment.routine_id, "exercises": [
        {**item, "exercise": exercise_out(exercise)}
        for item in payload["exercises"] if (exercise := db.get(Exercise, item["exercise_id"])) is not None
    ]}


def completed_calendar_workouts(db: Session, first: date, last: date) -> dict[date, list[Workout]]:
    query = select(Workout).where(Workout.completed == True, Workout.performed_on.between(first, last))
    workouts = defaultdict(list)
    for workout in db.scalars(query.order_by(Workout.completed_at.desc().nulls_last(), Workout.id.desc())):
        workouts[workout.performed_on].append(workout)
    return workouts
