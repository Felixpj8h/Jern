"""Public training projection. Never authenticate a visitor as the source owner."""
from calendar import monthrange
from datetime import date, timedelta
import json
from pathlib import Path
import os
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine, event, select, func, or_, and_
from sqlalchemy.orm import Session, with_loader_criteria, selectinload

from . import database, models
from .api.dependencies import request_today
from .api.progress import exercise_progress, workout_exercise_progress
from .domain.analytics import exercise_body_map, training_body_map, training_dashboard
from .domain.calendar import completed_calendar_workouts
from .domain.muscles import ARTWORK_OVERRIDES, canonical_muscle, exercise_display_name, stored_secondary_muscles
from .domain.workouts import tracks_completion
from .serializers import exercise_out

router = APIRouter(prefix="/api/v1/demo")
_pool_lock = Lock()
_engine = None
_database_url = None
# Public artwork metadata keeps the read-only demo independent of private traffic.
BUNDLED_MUSCLES = json.loads((Path(__file__).parent / "data" / "muscles.json").read_text(encoding="utf-8"))


def demo_enabled():
    return os.getenv("DEMO_ENABLED", "false").lower() == "true" and bool(os.getenv("DEMO_OWNER_EMAIL", "").strip())


class ReadOnlySession(Session):
    def flush(self, objects=None):
        if self.new or self.dirty or self.deleted:
            raise PermissionError("Demo sessions cannot write")


@event.listens_for(ReadOnlySession, "do_orm_execute")
def restrict_demo_queries(state):
    if not state.is_select:
        raise PermissionError("Demo sessions only allow SELECT")
    owner = state.session.info["owner_email"]
    statement = state.statement
    # Independently enforce ownership even if a caller uses skip_tenant_scope.
    for model in models.TENANT_MODELS:
        statement = statement.options(with_loader_criteria(model, lambda cls: cls.owner_email == owner, include_aliases=True))
    statement = statement.options(with_loader_criteria(models.Workout, lambda cls: cls.completed == True, include_aliases=True))
    state.statement = statement


def readonly_engine():
    global _engine, _database_url
    with _pool_lock:
        url = str(database.engine.url)
        if database.engine.dialect.name != "sqlite":
            raise HTTPException(503, "Demo requires a read-only database configuration.")
        if _engine is None or _database_url != url:
            if _engine is not None:
                _engine.dispose()
            _engine = create_engine(database.engine.url, connect_args={"check_same_thread": False})
            _database_url = url

            @event.listens_for(_engine, "connect")
            def query_only(connection, _record):
                connection.execute("PRAGMA query_only=ON")
                connection.create_function("casefold", 1,
                    lambda value: value.casefold() if value is not None else None, deterministic=True)
    return _engine


def trusted_artwork(url: str) -> bool:
    """Muscle artwork the public demo may show: wger's over HTTPS, or Jern's own."""
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc == "wger.de") or url in ARTWORK_OVERRIDES.values()


def require_demo():
    if not demo_enabled():
        raise HTTPException(404, "Demo unavailable.")


def demo_db():
    require_demo()
    owner = os.environ["DEMO_OWNER_EMAIL"].strip().lower()
    with ReadOnlySession(bind=readonly_engine(), autoflush=False, info={"owner_email": owner, "history_limit": 100}) as db:
        yield db


class PublicModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Exercise(PublicModel):
    tracking: str | None = None
    id: int
    name: str
    equipment: str
    primary_muscle: str | None
    secondary_muscles: list[str]
    muscle_group: str | None


class RoutineExercise(PublicModel):
    target_seconds: int | None = None
    exercise: Exercise
    planned_sets: int
    target_reps: int | None
    target_reps_min: int | None
    target_reps_max: int | None
    target_weight: float | None
    rest_seconds: int
    set_types: list[str] = []


class Routine(PublicModel):
    id: int
    name: str
    folder_id: int | None = None
    exercises: list[RoutineExercise]


class Folder(PublicModel):
    id: int
    name: str
    routines: list[Routine]


class PublicAdjustment(BaseModel):
    # Exclude free-form band descriptions from the public demo.
    mode: Literal["bodyweight", "added", "assisted", "band"]
    kg: float | None = None
    seconds: int | None = None
    body_kg: float | None = None


class LoggedSet(PublicModel):
    calisthenics: PublicAdjustment | None = None
    completed: bool = False
    is_warmup: bool = False
    set_type: str = "normal"
    weight: float
    reps: int
    exertion: float | None


class LoggedExercise(PublicModel):
    tracking: str | None = None
    cached_exercise_id: int | None
    name: str
    primary_muscle: str | None
    secondary_muscles: list[str]
    muscle_group: str | None
    rest_seconds: int
    sets: list[LoggedSet]


class Workout(PublicModel):
    id: int
    name: str
    performed_on: date
    completed: Literal[True] = True
    tracks_set_completion: bool = False
    duration_seconds: int | None
    exercises: list[LoggedExercise]


class PlanDay(PublicModel):
    weekday: int
    routine_id: int
    routine_name: str


class Plan(PublicModel):
    name: str
    starts_on: date
    days: list[PlanDay]


class CalendarLabel(PublicModel):
    id: int
    name: str
    color: str


class CalendarWorkout(PublicModel):
    id: int
    name: str


class CalendarDay(PublicModel):
    date: date
    routine_id: int | None
    routine_name: str | None
    routine_override: Routine | None
    status: Literal["completed", "upcoming", "missed", "empty"]
    workout_id: int | None
    workout_name: str | None
    workouts: list[CalendarWorkout]
    label: CalendarLabel | None


class CalendarMonth(PublicModel):
    plan: Plan | None
    days: list[CalendarDay]


class MuscleVolume(PublicModel):
    name: str
    current_week_volume: float
    last_week_volume: float
    current_week_sets: float
    last_week_sets: float


class MuscleSets(PublicModel):
    name: str
    current_week_sets: float
    last_week_sets: float


class Bodyweight(PublicModel):
    recorded_on: date
    weight: float


class RecentMuscleVolume(PublicModel):
    name: str
    volume: float


class RecentMuscleSets(PublicModel):
    name: str
    sets: int


class SevenDayTotals(PublicModel):
    sessions: int
    volume: float
    volume_by_muscle_group: list[RecentMuscleVolume]
    sets_by_muscle: list[RecentMuscleSets]


class Dashboard(PublicModel):
    latest_weight: Bodyweight | None
    weight_series: list[Bodyweight]
    current_sessions: float = 0
    previous_sessions: float = 0
    current_week_start: date
    previous_week_start: date
    total_current_volume: float
    total_previous_volume: float
    last_seven_days: SevenDayTotals | None
    volume_by_muscle_group: list[MuscleVolume]
    sets_by_muscle: list[MuscleSets]


class BodyMuscle(PublicModel):
    id: int
    name: str
    volume: float
    intensity: float
    is_front: bool
    image_url: str
    role: Literal["primary", "secondary", "tertiary"]
    is_primary: bool


class BodyMap(PublicModel):
    muscles: list[BodyMuscle]
    showing_last_seven_days: bool


class ExerciseMuscle(PublicModel):
    id: int
    name: str
    is_front: bool
    image_url: str
    role: Literal["primary", "secondary"]


class ExerciseBodyMap(PublicModel):
    primary: list[str]
    secondary: list[str]
    muscles: list[ExerciseMuscle]


class ProgressSession(PublicModel):
    workout_id: int
    performed_on: date
    workout_name: str
    sets: list[LoggedSet]
    volume: float
    best_weight: float
    estimated_1rm: float


class Progress(PublicModel):
    exercise: Exercise
    sessions: list[ProgressSession]
    personal_best_weight: float
    personal_best_1rm: float


def public_exercise(item):
    return Exercise(**exercise_out(item))


def public_routine(item):
    return Routine(id=item.id, name=item.name, folder_id=item.folder_id, exercises=[RoutineExercise(
        exercise=public_exercise(e.exercise), target_seconds=e.target_seconds, planned_sets=e.planned_sets, target_reps=e.target_reps,
        target_reps_min=e.target_reps_min or e.target_reps, target_reps_max=e.target_reps_max or e.target_reps,
        target_weight=e.target_weight, rest_seconds=e.rest_seconds, set_types=e.set_types or [],
    ) for e in item.exercises])


def public_workout(item):
    return Workout(id=item.id, name=item.name, performed_on=item.performed_on, tracks_set_completion=tracks_completion(item),
        duration_seconds=int((item.completed_at - item.started_at).total_seconds()) if item.completed_at and item.started_at else None,
        exercises=[LoggedExercise(tracking=e.tracking, cached_exercise_id=e.cached_exercise_id, name=exercise_display_name(e.name),
            primary_muscle=canonical_muscle(e.primary_muscle), secondary_muscles=stored_secondary_muscles(e.secondary_muscles),
            muscle_group=e.muscle_group, rest_seconds=e.rest_seconds,
            sets=[LoggedSet(calisthenics=s.calisthenics, weight=s.weight, reps=s.reps, exertion=s.exertion, completed=s.completed, is_warmup=s.is_warmup, set_type=s.set_type or "normal") for s in e.sets]) for e in item.exercises])


@router.get("/folders", response_model=list[Folder])
def folders(db: Session = Depends(demo_db)):
    return [Folder(id=f.id, name=f.name, routines=[public_routine(r) for r in f.routines])
            for f in db.scalars(select(models.RoutineFolder).order_by(models.RoutineFolder.id))]


@router.get("/routines/{routine_id:int}", response_model=Routine)
def routine(routine_id: int, db: Session = Depends(demo_db)):
    item = db.get(models.Routine, routine_id)
    if item is None:
        raise HTTPException(404, "Routine not found")
    return public_routine(item)


@router.get("/workouts")
def workouts(limit: int = Query(25, ge=1, le=100), cursor: str | None = None,
             q: str = Query("", max_length=180), month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
             week: date | None = None,
             db: Session = Depends(demo_db)):
    query = select(models.Workout)
    if week is not None:
        if not 2000 <= week.year <= 2100:
            raise HTTPException(422, "Choose a week between 2000 and 2100")
        query = query.where(models.Workout.performed_on >= week, models.Workout.performed_on < week + timedelta(days=7))
    if q.strip():
        term = "%" + q.strip().casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(func.casefold(models.Workout.name).like(term, escape="\\"),
            models.Workout.exercises.any(func.casefold(models.WorkoutExercise.name).like(term, escape="\\"))))
    if month:
        query = query.where(func.strftime("%Y-%m", models.Workout.performed_on) == month)
    filtered = query.with_only_columns(models.Workout.id).subquery()
    total = db.scalar(select(func.count()).select_from(filtered)) or 0
    volume = db.scalar(select(func.sum(models.WorkoutSet.weight * models.WorkoutSet.reps))
        .join(models.WorkoutExercise, models.WorkoutSet.workout_exercise_id == models.WorkoutExercise.id)
        .where(models.WorkoutExercise.workout_id.in_(select(filtered.c.id)), models.WorkoutSet.is_warmup == False)) or 0
    if cursor:
        try:
            day, identity = cursor.split(":", 1)
            anchor, identity = date.fromisoformat(day), int(identity)
        except (ValueError, TypeError):
            raise HTTPException(422, "Invalid history cursor")
        query = query.where(or_(models.Workout.performed_on < anchor,
            and_(models.Workout.performed_on == anchor, models.Workout.id < identity)))
    items = list(db.scalars(query.order_by(models.Workout.performed_on.desc(), models.Workout.id.desc()).limit(limit + 1)
        .options(selectinload(models.Workout.exercises).selectinload(models.WorkoutExercise.sets))))
    more = len(items) > limit
    items = items[:limit]
    months = list(db.scalars(select(func.strftime("%Y-%m", models.Workout.performed_on)).distinct().order_by(func.strftime("%Y-%m", models.Workout.performed_on).desc())))
    return {"items": [public_workout(w) for w in items],
        "next_cursor": f"{items[-1].performed_on}:{items[-1].id}" if more else None,
        "months": months, "total_sessions": total, "total_volume": volume}


def completed_workout(db, workout_id):
    item = db.scalar(select(models.Workout).where(models.Workout.id == workout_id).options(selectinload(models.Workout.exercises).selectinload(models.WorkoutExercise.sets)))
    if item is None:
        raise HTTPException(404, "Workout not found")
    return item


@router.get("/workouts/{workout_id:int}", response_model=Workout)
def workout(workout_id: int, db: Session = Depends(demo_db)):
    return public_workout(completed_workout(db, workout_id))


@router.get("/dashboard", response_model=Dashboard)
def dashboard(selected_week: date | None = None, comparison: Literal['previous', 'average', 'custom'] = 'previous', compare_week: date | None = None, through_today: bool = False, db: Session = Depends(demo_db), today: date = Depends(request_today)):
    data = training_dashboard(db, include_bodyweight=True, selected_week=selected_week, comparison=comparison, compare_week=compare_week, through_today=through_today, local_today=today)
    return Dashboard(current_sessions=data["current_sessions"], previous_sessions=data["previous_sessions"], latest_weight=Bodyweight(**data["latest_weight"]) if data["latest_weight"] else None,
        weight_series=[Bodyweight(**entry) for entry in data["weight_series"]],
        current_week_start=data["current_week_start"], previous_week_start=data["previous_week_start"],
        total_current_volume=data["total_current_volume"], total_previous_volume=data["total_previous_volume"],
        last_seven_days=SevenDayTotals(**data["last_seven_days"]) if data["last_seven_days"] is not None else None,
        volume_by_muscle_group=[MuscleVolume(**v) for v in data["volume_by_muscle_group"]],
        sets_by_muscle=[MuscleSets(**v) for v in data["sets_by_muscle"]])


@router.get("/dashboard/body-map", response_model=BodyMap)
def body_map(selected_week: date | None = None, through_today: bool = False, period: Literal['auto', 'week', 'last_seven_days'] = 'auto', db: Session = Depends(demo_db), today: date = Depends(request_today)):
    data = training_body_map(db, allow_remote=False, selected_week=selected_week, through_today=through_today, muscle_catalogue=BUNDLED_MUSCLES, period=period, local_today=today)
    return BodyMap(
        muscles=[BodyMuscle(**v) for v in data["muscles"]
            if trusted_artwork(v["image_url"])],
        showing_last_seven_days=data["showing_last_seven_days"],
    )


@router.get("/dashboard/exercise-body-map", response_model=ExerciseBodyMap, dependencies=[Depends(require_demo)])
def exercise_map(name: str = Query("", max_length=180), primary: str | None = Query(None, max_length=200), secondary: list[str] = Query([], max_length=12), group: str | None = Query(None, max_length=40)):
    data = exercise_body_map(name=name, primary=primary, secondary=secondary, group=group, allow_remote=False, muscle_catalogue=BUNDLED_MUSCLES)
    return ExerciseBodyMap(primary=data["primary"], secondary=data["secondary"],
        muscles=[ExerciseMuscle(**v) for v in data["muscles"] if trusted_artwork(v["image_url"])])


def public_plan(item):
    return Plan(name=item.name, starts_on=item.starts_on, days=[PlanDay(weekday=d.weekday,
        routine_id=d.routine_id, routine_name=d.routine.name) for d in item.days if d.routine is not None]) if item else None


@router.get("/calendar/plan", response_model=Plan | None)
def plan(db: Session = Depends(demo_db)):
    return public_plan(db.scalar(select(models.WeeklyPlan).order_by(models.WeeklyPlan.id.desc())))


def public_override(assignment, data, db):
    exercises = []
    for e in data["exercises"]:
        exercise = db.get(models.Exercise, e["exercise_id"])
        if exercise is None:
            continue
        exercises.append(RoutineExercise(exercise=public_exercise(exercise), target_seconds=e.get("target_seconds"), planned_sets=e["planned_sets"],
            target_reps=e.get("target_reps"), target_reps_min=e.get("target_reps_min"),
            target_reps_max=e.get("target_reps_max"), target_weight=e.get("target_weight"), rest_seconds=e.get("rest_seconds", 90),
            set_types=e.get("set_types") or []))
    return Routine(id=assignment.routine_id, name=data["name"], exercises=exercises)


@router.get("/calendar", response_model=CalendarMonth)
def calendar(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), db: Session = Depends(demo_db), today: date = Depends(request_today)):
    item = db.scalar(select(models.WeeklyPlan).order_by(models.WeeklyPlan.id.desc()))
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])
    completed = completed_calendar_workouts(db, first, last)
    weekly = {d.weekday: d for d in item.days if d.routine is not None} if item else {}
    assignments = {a.day: a for a in db.scalars(select(models.CalendarAssignment).where(models.CalendarAssignment.day >= first, models.CalendarAssignment.day <= last)) if a.routine is not None}
    labels = {entry.day: entry.label for entry in db.scalars(select(models.CalendarDayLabel).where(models.CalendarDayLabel.day >= first, models.CalendarDayLabel.day <= last)) if entry.label is not None}
    days = []
    for offset in range(last.day):
        day = first + timedelta(days=offset)
        scheduled = assignments.get(day) or (weekly.get(day.weekday()) if item and day >= item.starts_on else None)
        workouts = completed.get(day, [])
        done = workouts[0] if workouts else None
        override = None
        if isinstance(scheduled, models.CalendarAssignment) and scheduled.workout_override:
            data = json.loads(scheduled.workout_override)
            if not isinstance(data, dict):
                raise ValueError("Invalid planned workout override")
            if data.get("cancelled"):
                scheduled = None
            else:
                override = public_override(scheduled, data, db)
        days.append(CalendarDay(date=day, routine_id=scheduled.routine_id if scheduled else None,
            routine_name=override.name if override else scheduled.routine.name if scheduled else None,
            routine_override=override, status="completed" if done else ("upcoming" if day >= today else "missed") if scheduled else "empty",
            workout_id=done.id if done else None, workout_name=done.name if done else None,
            workouts=[CalendarWorkout(id=workout.id, name=workout.name) for workout in workouts],
            label=CalendarLabel(id=labels[day].id, name=labels[day].name, color=labels[day].color) if day in labels else None))
    return CalendarMonth(plan=public_plan(item), days=days)


def public_progress(exercise_id, db, exclude_workout_id=None):
    # Do not expose arbitrary entries from the shared custom exercise catalogue.
    referenced = db.scalar(select(models.Workout.id).join(models.WorkoutExercise).where(models.WorkoutExercise.cached_exercise_id == exercise_id).limit(1))
    if referenced is None:
        raise HTTPException(404, "Exercise not found")
    return Progress(**exercise_progress(exercise_id, exclude_workout_id, db))


@router.get("/exercises/{exercise_id:int}/progress", response_model=Progress)
def progress(exercise_id: int, exclude_workout_id: int | None = None, db: Session = Depends(demo_db)):
    if exclude_workout_id is not None:
        completed_workout(db, exclude_workout_id)
    return public_progress(exercise_id, db, exclude_workout_id)


@router.get("/workouts/{workout_id:int}/exercise-progress", response_model=dict[str, Progress])
def workout_progress(workout_id: int, db: Session = Depends(demo_db)):
    item = completed_workout(db, workout_id)
    published_ids = {str(exercise.cached_exercise_id) for exercise in item.exercises
                     if exercise.cached_exercise_id is not None}
    return {key: Progress(**value) for key, value in workout_exercise_progress(workout_id, db).items()
            if key in published_ids}
