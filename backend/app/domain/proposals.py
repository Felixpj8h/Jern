"""Applying a Coach proposal after the user confirms it.

Each operation changes rows in the caller's session without committing. The
confirm route commits the whole change, or rolls it back if any step fails.
"""
from __future__ import annotations

import json

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import AIChangeProposal, Routine, RoutineFolder
from ..schemas import RoutineIn, TrainingProgramIn, WeeklyPlanIn
from .calendar import apply_weekly_plan, assignment_for_day, replace_weekly_plan
from .routines import clear_routine_schedule, populate_routine


def _create_routine(proposal: AIChangeProposal, raw: dict, db: Session) -> None:
    payload = RoutineIn.model_validate(raw)
    if payload.folder_id and not db.get(RoutineFolder, payload.folder_id): raise HTTPException(404, "Folder not found")
    routine = Routine(); populate_routine(routine, payload, db); db.add(routine)


def _update_routine(proposal: AIChangeProposal, raw: dict, db: Session) -> None:
    routine = db.get(Routine, proposal.target_routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    if routine.version != proposal.target_version: raise HTTPException(409, "Routine changed since this proposal was created")
    # Older proposals wrote a null folder when the coach omitted it.
    # Keep the current folder unless removal was explicitly requested.
    if raw.get("folder_id") is None and not raw.get("_folder_id_explicit"):
        raw["folder_id"] = routine.folder_id
    payload = RoutineIn.model_validate(raw)
    populate_routine(routine, payload, db); routine.version += 1


def _delete_routine(proposal: AIChangeProposal, raw: dict, db: Session) -> None:
    routine = db.get(Routine, proposal.target_routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    if routine.version != proposal.target_version: raise HTTPException(409, "Routine changed since this proposal was created")
    clear_routine_schedule(db, [routine.id])
    db.delete(routine)


def _update_weekly_plan(proposal: AIChangeProposal, raw: dict, db: Session) -> None:
    apply_weekly_plan(WeeklyPlanIn.model_validate(raw), db)


def _create_training_program(proposal: AIChangeProposal, raw: dict, db: Session) -> None:
    payload = TrainingProgramIn.model_validate(raw)
    if payload.weekly_plan and len({day.weekday for day in payload.weekly_plan.days}) != len(payload.weekly_plan.days):
        raise HTTPException(422, "Each weekday can only have one workout")
    if len({entry.date for entry in payload.dates}) != len(payload.dates):
        raise HTTPException(422, "Each date can only have one workout")
    folder = RoutineFolder(name=payload.folder_name)
    db.add(folder); db.flush()
    created = []
    for item in payload.routines:
        routine = Routine()
        item.folder_id = folder.id
        populate_routine(routine, item, db)
        db.add(routine); db.flush(); created.append(routine)
    if payload.weekly_plan:
        if any(day.routine_index >= len(created) for day in payload.weekly_plan.days): raise HTTPException(422, "Invalid routine index")
        replace_weekly_plan(db, payload.weekly_plan.name, payload.weekly_plan.starts_on,
                            [(day.weekday, created[day.routine_index].id) for day in payload.weekly_plan.days])
    for entry in payload.dates:
        if entry.routine_index >= len(created): raise HTTPException(422, "Invalid routine index")
        routine_id = created[entry.routine_index].id
        assignment_for_day(db, entry.date, routine_id).routine_id = routine_id


OPERATIONS = {
    "create_routine": _create_routine,
    "update_routine": _update_routine,
    "delete_routine": _delete_routine,
    "update_weekly_plan": _update_weekly_plan,
    "create_training_program": _create_training_program,
}


def apply_proposal(proposal: AIChangeProposal, db: Session) -> None:
    """Make the change the proposal describes, without committing."""
    raw = json.loads(proposal.payload)
    operation = OPERATIONS.get(proposal.operation)
    if operation is None: raise HTTPException(422, "Unsupported proposal operation")
    operation(proposal, raw, db)
