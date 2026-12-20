"""Turn database rows into the JSON the API returns."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Optional

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import object_session

from .domain.calisthenics import tracking_for
from .domain.muscles import canonical_muscle, exercise_display_name, stored_secondary_muscles
from .domain.workouts import tracks_completion
from .models import HEALTH_COACH_CONTEXT_SEPARATOR, AIChangeProposal, AIConversation, AIMessage, CalendarLabel, Exercise, Routine, WeeklyPlan, Workout, WorkoutExercise
from .schemas import AIHealthContextIn


def saved_response(payload: dict) -> dict:
    """Add the explicit persistence acknowledgement expected by write clients."""
    return {**payload, "saved": True}


def _muscle_display(primary_muscle: Optional[str], secondary_muscles: Optional[str]) -> tuple[str, list[str]]:
    """The "Primary: … · Secondary: …" label shown for an exercise, and its secondary muscles."""
    primary = canonical_muscle(primary_muscle) or "Unmapped"
    secondary = [name for name in stored_secondary_muscles(secondary_muscles) if name != primary]
    display = f"Primary: {primary}" + (f" · Secondary: {', '.join(secondary)}" if secondary else "")
    return display, secondary


def exercise_out(exercise: Exercise) -> dict:
    display, secondary = _muscle_display(exercise.primary_muscle, exercise.secondary_muscles)
    return {"tracking": tracking_for(exercise.name), "id": exercise.id, "name": exercise_display_name(exercise.name), "equipment": exercise.equipment, "primary_muscle": display, "secondary_muscles": secondary, "muscle_group": exercise.muscle_group}


def routine_out(routine: Routine) -> dict:
    return {"id": routine.id, "name": routine.name, "folder_id": routine.folder_id, "version": routine.version, "exercises": [{"id": item.id, "position": item.position, "planned_sets": item.planned_sets, "target_seconds": item.target_seconds, "target_reps": item.target_reps, "target_reps_min": item.target_reps_min or item.target_reps, "target_reps_max": item.target_reps_max or item.target_reps, "target_weight": item.target_weight, "rest_seconds": item.rest_seconds, "set_types": item.set_types or [], "exercise": exercise_out(item.exercise)} for item in routine.exercises if item.exercise is not None]}


def workout_out(workout: Workout) -> dict:
    # SQLite stores these legacy timestamps without timezone metadata. They are
    # created in UTC, so mark them explicitly before sending them to browsers;
    # otherwise JavaScript interprets a bare ISO datetime as local time.
    def timestamp_out(value: Optional[datetime]) -> Optional[str]:
        if value is None:
            return None
        aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return aware.isoformat()

    duration_seconds = int((workout.completed_at - workout.started_at).total_seconds()) if workout.started_at and workout.completed_at else None
    def exercise_payload(e: WorkoutExercise):
        display, secondary = _muscle_display(e.primary_muscle, e.secondary_muscles)
        payload = {"tracking": e.tracking, "id": e.id, "cached_exercise_id": e.cached_exercise_id, "name": exercise_display_name(e.name), "primary_muscle": display, "secondary_muscles": secondary, "muscle_group": e.muscle_group, "position": e.position, "note": e.note, "rest_seconds": e.rest_seconds, "superset_id": e.superset_id, "target_reps_min": e.target_reps_min, "target_reps_max": e.target_reps_max, "sets": [{"id": s.id, **({"calisthenics": s.calisthenics} if s.calisthenics else {}), "weight": s.weight, "reps": s.reps, "exertion": s.exertion, "completed": s.completed, "is_warmup": s.is_warmup, "set_type": s.set_type or "normal", "position": s.position} for s in e.sets]}
        if not e.tracking and (tracking := tracking_for(e.name)):
            payload["repeat_tracking"] = tracking
        if e.substituted_from is not None:
            payload["substituted_from"] = e.substituted_from
        return payload
    return {"body_weight": workout.body_weight, "id": workout.id, "revision": workout.revision, "routine_id": workout.routine_id, "name": workout.name, "performed_on": workout.performed_on, "note": workout.note, "completed": workout.completed, "tracks_set_completion": tracks_completion(workout), "started_at": timestamp_out(workout.started_at), "completed_at": timestamp_out(workout.completed_at), "duration_seconds": duration_seconds, "exercises": [exercise_payload(e) for e in workout.exercises]}


def weekly_plan_out(plan: WeeklyPlan) -> dict:
    return {"id": plan.id, "name": plan.name, "starts_on": plan.starts_on, "days": [{"weekday": item.weekday, "routine_id": item.routine_id, "routine_name": item.routine.name} for item in plan.days if item.routine is not None]}


def calendar_label_out(label: CalendarLabel) -> dict:
    return {"id": label.id, "name": label.name, "color": label.color}


def ai_proposal_out(item: AIChangeProposal) -> dict:
    payload = json.loads(item.payload)

    def exercise_ids(value) -> set[int]:
        if isinstance(value, dict):
            own = {value["exercise_id"]} if isinstance(value.get("exercise_id"), int) else set()
            return own.union(*(exercise_ids(child) for child in value.values()))
        if isinstance(value, list):
            return set().union(*(exercise_ids(child) for child in value))
        return set()

    ids = exercise_ids(payload)
    db = object_session(item)
    exercise_names = {
        exercise.id: exercise.name
        for exercise in db.scalars(select(Exercise).where(Exercise.id.in_(ids))).all()
    } if db is not None and ids else {}
    return {"id": item.id, "message_id": item.message_id, "operation": item.operation, "payload": payload, "exercise_names_by_id": exercise_names, "summary": item.summary, "reasoning": item.reasoning, "target_routine_id": item.target_routine_id, "target_version": item.target_version, "status": item.status, "created_at": item.created_at, "resolved_at": item.resolved_at}


def _ai_message_display_content(message: AIMessage) -> str:
    if message.role == "user":
        # Earlier Health prompts stored the question and the readings together.
        question, separator, readings = message.content.rpartition(HEALTH_COACH_CONTEXT_SEPARATOR)
        if question and separator:
            try:
                AIHealthContextIn.model_validate_json(readings)
            except ValidationError:
                pass
            else:
                return question
    return message.content


def ai_conversation_out(item: AIConversation, include_messages: bool = True) -> dict:
    result = {"id": item.id, "title": item.title, "status": item.status, "created_at": item.created_at, "updated_at": item.updated_at}
    if include_messages:
        result["messages"] = [
            {"id": message.id, "role": message.role, "content": _ai_message_display_content(message),
             "status": message.status, "created_at": message.created_at}
            for message in item.messages
        ]
        result["proposals"] = [ai_proposal_out(proposal) for proposal in item.proposals]
    return result
