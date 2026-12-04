from __future__ import annotations

from collections import defaultdict
from collections import deque
from datetime import date, datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlsplit
from typing import Annotated, Literal, Optional

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, and_, create_engine, event, false, func, select, or_, update, delete
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, object_session, relationship, sessionmaker, with_loader_criteria, selectinload

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")
DB_PATH = Path(__file__).resolve().parent.parent / "workout_tracker.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")
if DATABASE_URL.startswith("sqlite:///"):
    Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)
WGER_MUSCLES: list[dict] | None = None
LOGGER = logging.getLogger(__name__)
CATALOGUE_REFRESH_LOCK = threading.Lock()
CATALOGUE_REFRESH_THREAD: threading.Thread | None = None
GOOGLE_REQUEST = google_requests.Request()
RATE_LIMIT_LOCK = threading.Lock()
RATE_LIMIT_BUCKETS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
SESSION_COOKIE = "w_tracker_session"
SESSION_LIFETIME_SECONDS = 7 * 24 * 60 * 60
HEALTH_COACH_CONTEXT_SEPARATOR = (
    "\n\nGive advice only. Do not create, change or apply a plan, diagnose, or invent readings. "
    "Use my own history for comparisons.\nMy Google Health summary (null means unavailable):\n"
)
AIOutputLength = Literal["brief", "normal", "comprehensive"]
WeightGoal = Literal["lose", "maintain", "gain"]


def _session_value(identity: dict[str, str]) -> str:
    token = secrets.token_urlsafe(32)
    with SessionLocal() as db:
        db.execute(delete(BrowserSession).where(BrowserSession.expires <= int(time.time())))
        db.add(BrowserSession(token_hash=hashlib.sha256(token.encode()).hexdigest(),
            identity=json.dumps(identity), expires=int(time.time()) + SESSION_LIFETIME_SECONDS))
        db.commit()
    return token


def _session_identity(value: str) -> dict[str, str] | None:
    if not value or len(value) > 128:
        return None
    try:
        with SessionLocal() as db:
            item = db.get(BrowserSession, hashlib.sha256(value.encode()).hexdigest())
            if item is None or item.revoked or item.expires <= time.time():
                return None
            payload = json.loads(item.identity)
        allowed = {email.strip().lower() for email in os.getenv("ALLOWED_EMAILS", "").split(",") if email.strip()}
        if payload["email"] not in allowed:
            return None
        return {key: str(payload.get(key, "")) for key in ("email", "name", "given_name", "picture")}
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


class Base(DeclarativeBase):
    pass


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity: Mapped[str] = mapped_column(Text)
    expires: Mapped[int] = mapped_column(Integer, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class OwnedRecord:
    """Marker for rows that belong to exactly one authenticated account."""

    owner_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)


class Exercise(Base):
    __tablename__ = "exercises"
    id: Mapped[int] = mapped_column(primary_key=True)
    wger_id: Mapped[Optional[str]] = mapped_column(String(80), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(180))
    equipment: Mapped[str] = mapped_column(String(100), default="Bodyweight")
    primary_muscle: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    muscle_group: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    secondary_muscles: Mapped[str] = mapped_column(String(300), default="")
    muscle_data_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    search_aliases: Mapped[str] = mapped_column(String(1000), default="")
    # NULL for the shared catalogue. A custom exercise belongs to one account,
    # and only that account can see, change or delete it.
    owner_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True, index=True)


class RoutineFolder(OwnedRecord, Base):
    __tablename__ = "routine_folders"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    routines: Mapped[list["Routine"]] = relationship(back_populates="folder", cascade="all, delete-orphan")


class Routine(OwnedRecord, Base):
    __tablename__ = "routines"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    folder_id: Mapped[Optional[int]] = mapped_column(ForeignKey("routine_folders.id"), nullable=True)
    folder: Mapped[Optional[RoutineFolder]] = relationship(back_populates="routines")
    exercises: Mapped[list["RoutineExercise"]] = relationship(cascade="all, delete-orphan", order_by="RoutineExercise.position")
    version: Mapped[int] = mapped_column(Integer, default=1)


class RoutineExercise(Base):
    __tablename__ = "routine_exercises"
    id: Mapped[int] = mapped_column(primary_key=True)
    routine_id: Mapped[int] = mapped_column(ForeignKey("routines.id"))
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id"))
    position: Mapped[int] = mapped_column(Integer)
    planned_sets: Mapped[int] = mapped_column(Integer, default=3)
    target_reps: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_reps_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_reps_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_weight: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rest_seconds: Mapped[int] = mapped_column(Integer, default=90)
    # One set type per planned set, such as ["normal", "normal", "amrap"]. NULL when every set is normal.
    set_types: Mapped[Optional[list]] = mapped_column(JSON(none_as_null=True), nullable=True)
    exercise: Mapped[Exercise] = relationship()


class Workout(OwnedRecord, Base):
    __tablename__ = "workouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    routine_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    performed_on: Mapped[date] = mapped_column(Date, default=date.today)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    tracks_set_completion: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # The device that made the latest save. A device whose save reached the
    # server but whose response was lost may retry from its older revision.
    last_writer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    exercises: Mapped[list["WorkoutExercise"]] = relationship(cascade="all, delete-orphan", order_by="WorkoutExercise.position")


class WorkoutExercise(Base):
    __tablename__ = "workout_exercises"
    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey("workouts.id"))
    cached_exercise_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(180))
    primary_muscle: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    muscle_group: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    secondary_muscles: Mapped[str] = mapped_column(String(300), default="")
    position: Mapped[int] = mapped_column(Integer)
    note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    rest_seconds: Mapped[int] = mapped_column(Integer, default=90)
    superset_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    substituted_from: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True))
    # The routine's rep range when the workout started, used to suggest weight increases.
    target_reps_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_reps_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sets: Mapped[list["WorkoutSet"]] = relationship(cascade="all, delete-orphan", order_by="WorkoutSet.position")


class WorkoutSet(Base):
    __tablename__ = "workout_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    workout_exercise_id: Mapped[int] = mapped_column(ForeignKey("workout_exercises.id"))
    position: Mapped[int] = mapped_column(Integer)
    weight: Mapped[float] = mapped_column(Float, default=0)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    exertion: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_warmup: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    set_type: Mapped[str] = mapped_column(String(8), default="normal", server_default="normal")


class BodyweightEntry(OwnedRecord, Base):
    __tablename__ = "bodyweight_entries"
    __table_args__ = (UniqueConstraint("owner_email", "recorded_on", name="uq_bodyweight_owner_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recorded_on: Mapped[date] = mapped_column(Date)
    weight: Mapped[float] = mapped_column(Float)


class WeeklyPlan(OwnedRecord, Base):
    __tablename__ = "weekly_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="My training week")
    starts_on: Mapped[date] = mapped_column(Date)
    days: Mapped[list["WeeklyPlanDay"]] = relationship(cascade="all, delete-orphan", order_by="WeeklyPlanDay.weekday")


class WeeklyPlanDay(Base):
    __tablename__ = "weekly_plan_days"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("weekly_plans.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    routine_id: Mapped[int] = mapped_column(ForeignKey("routines.id"))
    routine: Mapped[Routine] = relationship()


class CalendarAssignment(OwnedRecord, Base):
    workout_override: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    __tablename__ = "calendar_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    routine_id: Mapped[int] = mapped_column(ForeignKey("routines.id"))
    routine: Mapped[Routine] = relationship()
    __table_args__ = (UniqueConstraint("owner_email", "day", name="uq_calendar_owner_day"),)


class CalendarLabel(OwnedRecord, Base):
    __tablename__ = "calendar_labels"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(20))
    dates: Mapped[list["CalendarDayLabel"]] = relationship(back_populates="label", cascade="all, delete-orphan")


class CalendarDayLabel(OwnedRecord, Base):
    __tablename__ = "calendar_day_labels"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    label_id: Mapped[int] = mapped_column(ForeignKey("calendar_labels.id"))
    label: Mapped[CalendarLabel] = relationship(back_populates="dates")
    __table_args__ = (UniqueConstraint("owner_email", "day", name="uq_calendar_day_label_owner_day"),)


class AIConversation(OwnedRecord, Base):
    __tablename__ = "ai_conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160), default="New conversation")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="idle")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    messages: Mapped[list["AIMessage"]] = relationship(cascade="all, delete-orphan", order_by="AIMessage.id")
    proposals: Mapped[list["AIChangeProposal"]] = relationship(cascade="all, delete-orphan", order_by="AIChangeProposal.id")


class AIMessage(Base):
    __tablename__ = "ai_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("ai_conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="completed")
    provider_metadata: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    @property
    def model_content(self) -> str:
        if self.role == "user":
            context = json.loads(self.provider_metadata or "{}").get("health_context")
            if context is not None:
                return self.content + HEALTH_COACH_CONTEXT_SEPARATOR + json.dumps(context, separators=(",", ":"))
        return self.content


class AIChangeProposal(Base):
    __tablename__ = "ai_change_proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("ai_conversations.id"), index=True)
    message_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ai_messages.id"), nullable=True)
    operation: Mapped[str] = mapped_column(String(50))
    payload: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target_routine_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class HealthConnection(OwnedRecord, Base):
    __tablename__ = "health_connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    __table_args__ = (UniqueConstraint("owner_email", name="uq_health_owner"),)
    account_email: Mapped[str] = mapped_column(String(320))
    tokens: Mapped[str] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[str] = mapped_column(Text, default="{}")
    fetched_at: Mapped[int] = mapped_column(Integer, default=0)
    step_goal: Mapped[int] = mapped_column(Integer, default=8000)


class HealthOAuthAttempt(OwnedRecord, Base):
    __tablename__ = "health_oauth_attempts"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    browser_hash: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(String(128))
    expires: Mapped[int] = mapped_column(Integer)


class AccountSettings(OwnedRecord, Base):
    __tablename__ = "account_settings"
    __table_args__ = (
        CheckConstraint("ai_output_length IN ('brief', 'normal', 'comprehensive')", name="ck_account_settings_ai_output_length"),
    )
    owner_email: Mapped[str] = mapped_column(String(320), primary_key=True)
    ai_output_length: Mapped[AIOutputLength] = mapped_column(String(13))
    weight_goal: Mapped[Optional[WeightGoal]] = mapped_column(String(8), nullable=True)
    target_weight: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


TENANT_MODELS = (RoutineFolder, Routine, Workout, BodyweightEntry, WeeklyPlan, CalendarAssignment, CalendarLabel, CalendarDayLabel, AIConversation, HealthConnection, HealthOAuthAttempt, AccountSettings)


@event.listens_for(Session, "do_orm_execute")
def _scope_tenant_queries(execute_state):
    """Apply the authenticated owner to every ORM SELECT, including relationships."""
    owner_email = execute_state.session.info.get("owner_email")
    if not owner_email or not execute_state.is_select or execute_state.execution_options.get("skip_tenant_scope"):
        return
    statement = execute_state.statement
    for model in TENANT_MODELS:
        statement = statement.options(
            with_loader_criteria(model, lambda cls: cls.owner_email == owner_email, include_aliases=True)
        )
    # Exercises: the shared catalogue plus this account's custom exercises.
    statement = statement.options(with_loader_criteria(
        Exercise, lambda cls: or_(cls.owner_email.is_(None), cls.owner_email == owner_email), include_aliases=True))
    execute_state.statement = statement


@event.listens_for(Session, "before_flush")
def _stamp_tenant_rows(session, _flush_context, _instances):
    """Stamp new personal rows and prevent a session from changing ownership."""
    owner_email = session.info.get("owner_email")
    if not owner_email:
        return
    for item in session.new:
        if isinstance(item, TENANT_MODELS):
            if item.owner_email and item.owner_email != owner_email:
                raise PermissionError("Cross-account write rejected")
            item.owner_email = owner_email
        elif isinstance(item, Exercise):
            # Exercises created during a signed-in request are custom exercises.
            # Only the background catalogue refresh, which has no account, adds
            # shared catalogue rows.
            if item.wger_id is not None or (item.owner_email and item.owner_email != owner_email):
                raise PermissionError("Cross-account write rejected")
            item.owner_email = owner_email
    for item in session.dirty:
        if isinstance(item, TENANT_MODELS) and item.owner_email != owner_email:
            raise PermissionError("Cross-account write rejected")
        if isinstance(item, Exercise) and item.owner_email != owner_email:
            raise PermissionError("Shared catalogue exercises cannot be changed")
    for item in session.deleted:
        if isinstance(item, Exercise) and item.owner_email != owner_email:
            raise PermissionError("Shared catalogue exercises cannot be deleted")


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ExerciseOut(Model):
    id: int; name: str; equipment: str; primary_muscle: Optional[str] = None; secondary_muscles: list[str] = []; muscle_group: Optional[str] = None; saved: Optional[bool] = None


def saved_response(payload: dict) -> dict:
    """Add the explicit persistence acknowledgement expected by write clients."""
    return {**payload, "saved": True}


SetType = Literal["normal", "drop", "amrap", "failure"]


def normalized_set_types(set_types: list[str], planned_sets: int) -> Optional[list[str]]:
    """Keep one type per planned set, without trailing normal sets. None when every set is normal."""
    types = list(set_types[:planned_sets])
    if types and types[0] == "drop":
        raise ValueError("The first set cannot be a drop set")
    while types and types[-1] == "normal":
        types.pop()
    return types or None


class ExerciseChoice(BaseModel):
    exercise_id: int; planned_sets: int = Field(ge=1, le=20); target_reps: Optional[int] = Field(None, ge=1, le=100); target_reps_min: Optional[int] = Field(None, ge=1, le=100); target_reps_max: Optional[int] = Field(None, ge=1, le=100); target_weight: Optional[float] = Field(None, ge=0); rest_seconds: int = Field(default=90, ge=0, le=1800)
    set_types: list[SetType] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_set_types(self):
        self.set_types = normalized_set_types(self.set_types, self.planned_sets) or []
        return self


class CustomExerciseIn(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    equipment: str = Field(default="Other", max_length=100)
    primary_muscle: Optional[str] = Field(default=None, max_length=80)


class RoutineIn(BaseModel):
    name: str = Field(min_length=1, max_length=120); folder_id: Optional[int] = None; exercises: list[ExerciseChoice] = Field(default_factory=list, max_length=50)


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class SharedExerciseIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=180)
    equipment: str = Field(min_length=1, max_length=100)
    primary_muscle: Optional[str] = Field(default=None, max_length=80)
    planned_sets: int = Field(ge=1, le=20)
    target_reps_min: int = Field(ge=1, le=100)
    target_reps_max: int = Field(ge=1, le=100)
    rest_seconds: int = Field(ge=0, le=1800)
    target_weight: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    set_types: list[SetType] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_rep_range(self):
        if self.target_reps_min > self.target_reps_max:
            raise ValueError("Minimum reps cannot be greater than maximum reps")
        self.set_types = normalized_set_types(self.set_types, self.planned_sets) or []
        return self


class SharedWorkoutContentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    version: Literal[1]
    name: str = Field(min_length=1, max_length=120)
    exercises: list[SharedExerciseIn] = Field(max_length=50)


class SharedFolderImportIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    version: Literal[1]
    kind: Literal["folder"]
    name: str = Field(min_length=1, max_length=100)
    folder_name: str = Field(min_length=1, max_length=100)
    routines: list[SharedWorkoutContentIn] = Field(max_length=30)


class SharedWorkoutImportIn(SharedWorkoutContentIn):
    folder_id: Optional[int] = Field(default=None, gt=0)
    folder_name: Optional[str] = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_destination(self):
        if (self.folder_id is None) == (self.folder_name is None):
            raise ValueError("Choose an existing folder or a new folder name")
        return self


class LoggedSetIn(BaseModel):
    weight: float = Field(ge=0); reps: int = Field(ge=0); exertion: Optional[float] = Field(None, ge=0, le=10)
    completed: bool = False
    is_warmup: bool = False
    set_type: SetType = "normal"


class WorkoutExerciseDetailsIn(BaseModel):
    exercise_id: Optional[int] = None; name: Optional[str] = Field(None, max_length=180); primary_muscle: Optional[str] = Field(None, max_length=80); secondary_muscles: list[str] = Field(default_factory=list, max_length=20); muscle_group: Optional[str] = Field(None, max_length=20); note: Optional[str] = Field(None, max_length=1000); rest_seconds: int = Field(default=90, ge=0, le=1800); superset_id: Optional[str] = Field(None, max_length=40); sets: list[LoggedSetIn] = Field(default_factory=list, max_length=100)
    target_reps_min: Optional[int] = Field(None, ge=1, le=100); target_reps_max: Optional[int] = Field(None, ge=1, le=100)

    @model_validator(mode="before")
    @classmethod
    def preserve_saved_exercise_id(cls, value):
        # Loaded workouts use cached_exercise_id; new selections use exercise_id.
        if isinstance(value, dict) and value.get("exercise_id") is None and value.get("cached_exercise_id") is not None:
            return {**value, "exercise_id": value["cached_exercise_id"]}
        return value


class WorkoutExerciseIn(WorkoutExerciseDetailsIn):
    substituted_from: WorkoutExerciseDetailsIn | None = None


class WorkoutIn(BaseModel):
    revision: Optional[int] = Field(default=None, ge=1)
    writer_id: Optional[str] = Field(default=None, min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    intent: Literal["draft", "edit"] = "draft"
    tracks_set_completion: Optional[bool] = None
    name: str = Field(min_length=1, max_length=120); performed_on: date; note: Optional[str] = Field(None, max_length=1000); exercises: list[WorkoutExerciseIn] = Field(max_length=100)


class WorkoutDraftIn(BaseModel):
    name: str = Field(default="Workout", min_length=1, max_length=120)
    performed_on: date = Field(default_factory=date.today)
    note: Optional[str] = Field(None, max_length=1000)
    exercises: list[WorkoutExerciseIn] = Field(default_factory=list, max_length=100)


class WeightIn(BaseModel):
    recorded_on: date; weight: float = Field(gt=0, le=500)


class WeeklyPlanDayIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    routine_id: int


class WeeklyPlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    days: list[WeeklyPlanDayIn] = Field(default_factory=list, max_length=7)


class ProgramDayIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    routine_index: int = Field(ge=0)


class ProgramDateIn(BaseModel):
    date: date
    routine_index: int = Field(ge=0)


class ProgramPlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    days: list[ProgramDayIn] = []


class TrainingProgramIn(BaseModel):
    folder_name: str = Field(min_length=1, max_length=100)
    routines: list[RoutineIn] = Field(min_length=1, max_length=14)
    weekly_plan: Optional[ProgramPlanIn] = None
    dates: list[ProgramDateIn] = Field(default_factory=list, max_length=90)


class ActorContext(BaseModel):
    owner_email: str


class AccountSettingsPayload(BaseModel):
    ai_output_length: AIOutputLength = "normal"
    weight_goal: Optional[WeightGoal] = None
    target_weight: Optional[float] = Field(default=None, ge=20, le=400)


class AccountSettingsUpdate(BaseModel):
    """Partial update: only the fields present in the request change."""
    ai_output_length: Optional[AIOutputLength] = None
    weight_goal: Optional[WeightGoal] = None
    target_weight: Optional[float] = Field(default=None, ge=20, le=400)

    @field_validator("ai_output_length")
    @classmethod
    def _output_length_required(cls, value):
        if value is None:
            raise ValueError("ai_output_length cannot be null")
        return value


def get_actor_context(request: Request) -> ActorContext:
    email = getattr(request.state, "user_email", None)
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication context is missing.")
    return ActorContext(owner_email=email)


class AIConversationIn(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=160)


class AIHealthReadingIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    date: date
    steps: float | None = None
    active_minutes: float | None = None
    sleep_minutes: float | None = None
    hrv: float | None = None
    resting_hr: float | None = None


class AIHealthContextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[AIHealthReadingIn] = Field(min_length=1, max_length=7)
    daily_step_goal: int | None = None


class AIMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    health_context: AIHealthContextIn | None = None


class AIRetryIn(BaseModel):
    user_message_id: int


MUSCLE_MAP = {
    "quadriceps": "Legs", "hamstrings": "Legs", "calves": "Legs", "glutes": "Legs", "abductors": "Legs", "adductors": "Legs",
    "quads": "Legs", "quadriceps femoris": "Legs", "biceps femoris": "Legs", "gluteus maximus": "Legs", "soleus": "Legs", "gastrocnemius": "Legs",
    "lats": "Back", "latissimus dorsi": "Back", "lower back": "Back", "traps": "Back", "trapezius": "Back",
    "abdominals": "Core", "abs": "Core", "rectus abdominis": "Core", "obliquus externus abdominis": "Core", "serratus anterior": "Core",
    "chest": "Chest", "pectoralis major": "Chest", "pectoralis minor": "Chest",
    "shoulders": "Shoulders", "anterior deltoid": "Shoulders", "lateral deltoid": "Shoulders", "posterior deltoid": "Shoulders", "deltoid": "Shoulders", "deltoids": "Shoulders",
    "biceps": "Arms", "biceps brachii": "Arms", "triceps": "Arms", "triceps brachii": "Arms", "brachialis": "Arms", "forearms": "Arms", "forearm": "Arms", "forearm curls": "Arms",
}
GROUPS = ["Legs", "Back", "Core", "Chest", "Shoulders", "Arms"]
INDIVIDUAL_MUSCLES = [
    "Pectoralis major", "Lats", "Traps", "Rhomboids", "Spinal erectors",
    "Front delts", "Side delts", "Rear delts", "Biceps", "Triceps",
    "Forearms", "Quads", "Hamstrings", "Glutes", "Calves", "Adductors",
    "Abs", "Obliques",
]
WGER_GROUP_REGIONS = {
    "Legs": ("Quads", "Hamstrings", "Calves", "Soleus", "Glutes"),
    "Back": ("Lats", "Trapezius"),
    "Core": ("Abs", "Rectus abdominis", "Obliquus externus abdominis", "Serratus anterior"),
    "Chest": ("Chest",),
    "Shoulders": ("Shoulders",),
    "Arms": ("Biceps", "Triceps", "Brachialis"),
}
TERTIARY_MUSCLES = {
    "Chest": ("Shoulders", "Triceps"),
    "Shoulders": ("Triceps", "Trapezius"),
    "Lats": ("Biceps", "Trapezius"),
    "Trapezius": ("Shoulders",),
    "Quads": ("Glutes", "Hamstrings", "Calves"),
    "Hamstrings": ("Glutes", "Calves"),
    "Glutes": ("Hamstrings", "Quads"),
    "Abs": ("Obliquus externus abdominis", "Serratus anterior"),
    "Biceps": ("Brachialis",),
    "Triceps": ("Shoulders",),
}
MUSCLE_ALIASES = {
    "anterior deltoid": "Shoulders", "deltoids": "Shoulders",
    "pectoralis major": "Chest", "pectoralis minor": "Chest",
    "quadriceps": "Quads", "quadriceps femoris": "Quads",
    "biceps brachii": "Biceps", "triceps brachii": "Triceps",
    "latissimus dorsi": "Lats", "gastrocnemius": "Calves",
    "rectus abdominis": "Abs", "abdominals": "Abs",
    "lower back": "Lats", "traps": "Trapezius",
}
EXERCISE_OVERRIDES = {
    # Wger entries whose listed primary muscle is misleading for six-group volume analytics.
    "deadlifts": ("Hamstrings", "Legs"),
    "front squats": ("Quadriceps", "Legs"),
    "bench press narrow grip": ("Chest", "Chest"),
    "dumbbell underhand dead row": ("Lats", "Back"),
    "incline dumbbell row": ("Lats", "Back"),
    "deficit deadlift": ("Hamstrings", "Legs"),
    "low row": ("Lats", "Back"),
}
def get_db(request: Request):
    owner_email = getattr(request.state, "user_email", None)
    db = SessionLocal(info={"owner_email": owner_email} if owner_email else {})
    try: yield db
    finally: db.close()


def is_local_development_request(request: Request) -> bool:
    if APP_ENV != "development":
        return False
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if request.url.hostname not in local_hosts or not request.client:
        return False
    try:
        peer = ipaddress.ip_address(request.client.host)
        if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped:
            peer = peer.ipv4_mapped
        if not peer.is_loopback:
            return False
    except ValueError:
        return False
    # Reject cross-origin writes from public pages targeting a local server.
    origin = request.headers.get("origin")
    if origin:
        try:
            if urlsplit(origin).hostname not in local_hosts:
                return False
        except ValueError:
            return False
    return True


def authenticate_request(request: Request) -> dict[str, str]:
    """Authenticate local requests, established sessions, and Google sign-ins."""
    if is_local_development_request(request):
        return {"email": "local@workout.local", "name": "Local User", "given_name": "Local"}
    google_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    allowed_emails = {email.strip().lower() for email in os.getenv("ALLOWED_EMAILS", "").split(",") if email.strip()}
    if not google_client_id or not allowed_emails:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Google sign-in is not configured on the server.")
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        identity = _session_identity(request.cookies.get(SESSION_COOKIE, ""))
        if identity:
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                origin = request.headers.get("origin", "")
                public_origin = os.getenv("PUBLIC_ORIGIN", "").rstrip("/")
                trusted_origins = {value for value in (public_origin, *configured_origins) if value}
                if APP_ENV == "development":
                    trusted_origins.update({"http://localhost:5173", "http://testserver"})
                is_development_origin = bool(development_origin_regex and re.fullmatch(development_origin_regex, origin))
                if origin not in trusted_origins and not is_development_origin:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid request origin.")
            return identity
    # Established sessions use the per-account limits in the middleware.
    client_ip = request.client.host if request.client else "unknown"
    retry_after = _rate_limit(client_ip, "authentication", 60)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Authentication rate limit exceeded.",
            headers={"Retry-After": str(retry_after)},
        )
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in with Google to use Jern.")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google sign-in is missing.")
    try:
        token_info = id_token.verify_oauth2_token(token, GOOGLE_REQUEST, google_client_id)
    except (ValueError, GoogleAuthError) as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google sign-in is invalid or has expired. Sign in again.") from error
    email = str(token_info.get("email", "")).strip().lower()
    if token_info.get("email_verified") is not True or email not in allowed_emails:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This Google account does not have access to Jern.")
    full_name = str(token_info.get("name", "")).strip()[:160]
    given_name = str(token_info.get("given_name", "")).strip()[:80]
    if not given_name and full_name:
        given_name = full_name.split()[0]
    return {"email": email, "name": full_name, "given_name": given_name, "picture": str(token_info.get("picture", ""))}


def group_for(muscle: Optional[str]) -> Optional[str]:
    return MUSCLE_MAP.get((muscle or "").strip().lower())


def canonical_muscle(muscle: Optional[str]) -> str:
    """Turn Wger and legacy stored labels into one predictable muscle key."""
    value = (muscle or "").strip()
    # Old workout rows sometimes contain the display label returned to the UI.
    while value.casefold().startswith("primary:"):
        value = value.split(":", 1)[1].strip()
    value = value.split(" · ", 1)[0].strip()
    return MUSCLE_ALIASES.get(value.casefold(), value)


def stored_secondary_muscles(value: Optional[str]) -> list[str]:
    normalized = re.sub(r"\s*·\s*Secondary:\s*", "|", value or "", flags=re.IGNORECASE)
    names = re.split(r"[|,]", normalized)
    result = []
    for name in names:
        cleaned = re.sub(r"^\s*Secondary:\s*", "", name, flags=re.IGNORECASE)
        muscle = canonical_muscle(cleaned)
        if muscle and muscle not in result:
            result.append(muscle)
    return result


def dashboard_muscle(muscle: Optional[str], exercise_name: str = "") -> Optional[str]:
    """Map stored/Wger labels to the individual-muscle dashboard taxonomy."""
    value = canonical_muscle(muscle)
    key = value.casefold()
    name = exercise_name.casefold()
    exact = {
        "chest": "Pectoralis major", "pectoralis major": "Pectoralis major", "pectoralis minor": "Pectoralis major",
        "lats": "Lats", "latissimus dorsi": "Lats", "trapezius": "Traps", "traps": "Traps",
        "rhomboids": "Rhomboids", "lower back": "Spinal erectors", "spinal erectors": "Spinal erectors",
        "front delts": "Front delts", "anterior deltoid": "Front delts", "side delts": "Side delts", "lateral deltoid": "Side delts",
        "rear delts": "Rear delts", "posterior deltoid": "Rear delts", "biceps": "Biceps", "biceps brachii": "Biceps",
        "triceps": "Triceps", "triceps brachii": "Triceps", "brachialis": "Biceps", "forearms": "Forearms", "forearm": "Forearms",
        "quads": "Quads", "quadriceps": "Quads", "quadriceps femoris": "Quads", "hamstrings": "Hamstrings", "biceps femoris": "Hamstrings",
        "glutes": "Glutes", "gluteus maximus": "Glutes", "calves": "Calves", "gastrocnemius": "Calves", "soleus": "Calves",
        "adductors": "Adductors", "abs": "Abs", "abdominals": "Abs", "rectus abdominis": "Abs",
        "obliques": "Obliques", "obliquus externus abdominis": "Obliques",
    }
    if key in exact:
        return exact[key]
    if key == "shoulders":
        return "Rear delts" if "rear" in name else "Side delts" if "lateral" in name else "Front delts"
    if key == "back":
        return "Spinal erectors" if "deadlift" in name or "back extension" in name else "Lats"
    if key == "arms":
        return "Triceps" if "tricep" in name or "pressdown" in name or "pushdown" in name else "Forearms" if "forearm" in name or "wrist" in name else "Biceps"
    if key == "legs":
        return "Hamstrings" if "deadlift" in name or "leg curl" in name else "Glutes" if "hip thrust" in name or "glute" in name else "Calves" if "calf" in name else "Adductors" if "adductor" in name else "Quads"
    if key == "core":
        return "Obliques" if "oblique" in name or "side bend" in name else "Abs"
    return None


def dashboard_muscles(exercise: WorkoutExercise) -> list[str]:
    muscles = [dashboard_muscle(exercise.primary_muscle, exercise.name)]
    muscles.extend(dashboard_muscle(item, exercise.name) for item in stored_secondary_muscles(exercise.secondary_muscles))
    return list(dict.fromkeys(muscle for muscle in muscles if muscle))


PUSHDOWN_NAME = "Tricep pushdown"
_PUSHDOWN_SHORT_NAMES = {"tricep pushdown", "triceps pushdown", "tricep pushdowns", "triceps pushdowns"}
PUSHDOWN_NAMES = _PUSHDOWN_SHORT_NAMES | {f"{name} on cable" for name in _PUSHDOWN_SHORT_NAMES}


def exercise_display_name(name: str) -> str:
    return PUSHDOWN_NAME if " ".join(name.lower().split()) in PUSHDOWN_NAMES else name


def pushdown_exercises(db: Session) -> list[Exercise]:
    # Keep both catalogue IDs valid for saved routines and workouts, and prefer
    # the shared, short-name entry when offering a new selection.
    matches = db.scalars(select(Exercise).where(func.lower(func.trim(Exercise.name)).in_(PUSHDOWN_NAMES)))
    return sorted(matches, key=lambda item: (
        item.owner_email is not None, item.name.strip().lower() not in _PUSHDOWN_SHORT_NAMES, item.id,
    ))


def exercise_out(exercise: Exercise) -> dict:
    primary = canonical_muscle(exercise.primary_muscle) or "Unmapped"
    secondary = [name for name in stored_secondary_muscles(exercise.secondary_muscles) if name != primary]
    display = f"Primary: {primary}" + (f" · Secondary: {', '.join(secondary)}" if secondary else "")
    return {"id": exercise.id, "name": exercise_display_name(exercise.name), "equipment": exercise.equipment, "primary_muscle": display, "secondary_muscles": secondary, "muscle_group": exercise.muscle_group}


def routine_out(routine: Routine) -> dict:
    return {"id": routine.id, "name": routine.name, "folder_id": routine.folder_id, "version": routine.version, "exercises": [{"id": item.id, "position": item.position, "planned_sets": item.planned_sets, "target_reps": item.target_reps, "target_reps_min": item.target_reps_min or item.target_reps, "target_reps_max": item.target_reps_max or item.target_reps, "target_weight": item.target_weight, "rest_seconds": item.rest_seconds, "set_types": item.set_types or [], "exercise": exercise_out(item.exercise)} for item in routine.exercises if item.exercise is not None]}


def store_exercise(db: Session, name: str, equipment: str = "Bodyweight", muscle: Optional[str] = None, secondary_muscles: list[str] = [], wger_id: Optional[str] = None, aliases: str = "") -> Exercise:
    normalized_muscle = canonical_muscle(muscle)
    normalized_secondary = [canonical_muscle(item) for item in secondary_muscles if canonical_muscle(item)]
    corrected_muscle, corrected_group = EXERCISE_OVERRIDES.get(name.strip().lower(), (normalized_muscle, group_for(normalized_muscle)))
    existing = db.scalar(select(Exercise).where(Exercise.wger_id == wger_id)) if wger_id else db.scalar(select(Exercise).where(Exercise.name.ilike(name)))
    if existing:
        if aliases: existing.search_aliases = aliases
        existing.primary_muscle, existing.muscle_group = corrected_muscle, corrected_group
        existing.secondary_muscles, existing.muscle_data_synced = "|".join(normalized_secondary), True
        return existing
    exercise = Exercise(wger_id=wger_id, name=name, equipment=equipment or "Bodyweight", primary_muscle=corrected_muscle, muscle_group=corrected_group, secondary_muscles="|".join(normalized_secondary), muscle_data_synced=True, search_aliases=aliases)
    db.add(exercise); db.flush(); return exercise


# Fail closed: an unset APP_ENV means production. Development relaxes cookie,
# origin and docs settings, so it must be requested explicitly.
APP_ENV = os.getenv("APP_ENV", "").strip().lower() or "production"
if APP_ENV not in {"development", "production"}:
    raise RuntimeError(f"APP_ENV must be 'development' or 'production', not {APP_ENV!r}")
DOCS_ENABLED = os.getenv("ENABLE_API_DOCS", "true" if APP_ENV == "development" else "false").strip().lower() == "true"
app = FastAPI(
    title="Jern API",
    version="1.0.0",
    docs_url="/docs" if DOCS_ENABLED else None,
    redoc_url="/redoc" if DOCS_ENABLED else None,
    openapi_url="/openapi.json" if DOCS_ENABLED else None,
)


def _rate_limit(email: str, bucket: str, limit: int, window_seconds: int = 60) -> int | None:
    now = time.monotonic()
    key = (email, bucket)
    with RATE_LIMIT_LOCK:
        entries = RATE_LIMIT_BUCKETS[key]
        while entries and entries[0] <= now - window_seconds:
            entries.popleft()
        if len(entries) >= limit:
            return max(1, int(window_seconds - (now - entries[0])))
        entries.append(now)
    return None


@app.middleware("http")
async def require_google_auth(request: Request, call_next):
    if request.url.path == "/api/v1/demo" or request.url.path.startswith("/api/v1/demo/"):
        from .demo import demo_enabled
        if not demo_enabled():
            return JSONResponse(status_code=404, content={"detail": "Demo unavailable."}, headers={"Cache-Control": "no-store"})
        retry_after = _rate_limit(request.client.host if request.client else "unknown", "demo-read", 120)
        if retry_after is not None:
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded."}, headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"})
        try:
            response = await call_next(request)
        except (SQLAlchemyError, ValueError, KeyError, TypeError, PermissionError):
            LOGGER.exception("Demo read failed")
            response = JSONResponse(status_code=503, content={"detail": "Demo unavailable."})
        response.headers["Cache-Control"] = "no-store"
        return response
    is_api = request.url.path.startswith("/api/v1/")
    is_public = request.url.path in {"/api/v1/health", "/api/v1/session/logout", "/api/v1/health/google/callback"} or request.method == "OPTIONS"
    content_length = request.headers.get("content-length")
    if is_api and content_length and content_length.isdigit() and int(content_length) > 1_048_576:
        return JSONResponse(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, content={"detail": "Request body is too large."})
    if is_api and not is_public and not getattr(request.app.state, "disable_auth", False):
        try:
            identity = authenticate_request(request)
            request.state.user_email = identity["email"]
            request.state.user_name = identity["name"]
            request.state.user_given_name = identity["given_name"]
            request.state.user_picture = identity.get("picture", "")
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail}, headers=error.headers)
    elif is_api and not is_public:
        request.state.user_email = getattr(request.app.state, "test_user_email", "test@example.com")
        request.state.user_name = getattr(request.app.state, "test_user_name", "Test User")
        request.state.user_given_name = getattr(request.app.state, "test_user_given_name", "Test")
    if is_api and not is_public:
        email = request.state.user_email
        if request.url.path.startswith("/api/v1/ai/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            bucket, limit = "ai-write", 10
        elif request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            bucket, limit = "write", 120
        else:
            bucket, limit = "read", 300
        retry_after = _rate_limit(email, bucket, limit)
        if retry_after is not None:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded."},
                headers={"Retry-After": str(retry_after)},
            )
    response = await call_next(request)
    if is_api and request.url.path == "/api/v1/session" and request.headers.get("Authorization", "").startswith("Bearer ") and not getattr(request.app.state, "disable_auth", False):
        response.set_cookie(
            SESSION_COOKIE,
            _session_value(identity),
            max_age=SESSION_LIFETIME_SECONDS,
            httponly=True,
            secure=APP_ENV == "production",
            samesite="lax",
            path="/api/v1",
        )
    return response


configured_origins = [value.strip().rstrip("/") for value in os.getenv("ALLOWED_ORIGINS", "").split(",") if value.strip()]
development_origin_regex = (
    r"https?://(?:localhost|127\.0\.0\.1|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
    r"172\.(?:1[6-9]|2\d|3[0-1])(?:\.\d{1,3}){2}|[a-z0-9-]+\.trycloudflare\.com)(?::\d+)?$"
    if APP_ENV == "development" else None
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=configured_origins,
    allow_origin_regex=development_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Jern-Today"],
)


@app.on_event("startup")
def startup():
    if APP_ENV == "production":
        origin = urlsplit(os.getenv("PUBLIC_ORIGIN", ""))
        if origin.scheme != "https" or not origin.hostname or origin.username or origin.password or origin.path or origin.query or origin.fragment:
            raise RuntimeError("PUBLIC_ORIGIN must be an HTTPS origin without a path")
        for value in configured_origins:
            parsed = urlsplit(value)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
                raise RuntimeError("Production ALLOWED_ORIGINS must contain exact HTTPS origins")
        if not getattr(app.state, "disable_catalogue_refresh", False):
            start_catalogue_refresh_background()
        return
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workouts)")}
        if "revision" not in columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        if "last_writer_id" not in columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN last_writer_id VARCHAR(64)")
        settings_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(account_settings)")}
        if "weight_goal" not in settings_columns:
            connection.exec_driver_sql("ALTER TABLE account_settings ADD COLUMN weight_goal VARCHAR(8)")
        if "target_weight" not in settings_columns:
            connection.exec_driver_sql("ALTER TABLE account_settings ADD COLUMN target_weight FLOAT")
    from .database_security import install_folder_guards
    with engine.begin() as connection:
        install_folder_guards(connection)
    # Lightweight backwards-compatible migration for existing local SQLite files.
    with engine.begin() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(routine_exercises)")}
        if "target_reps_min" not in columns:
            connection.exec_driver_sql("ALTER TABLE routine_exercises ADD COLUMN target_reps_min INTEGER")
        if "target_reps_max" not in columns:
            connection.exec_driver_sql("ALTER TABLE routine_exercises ADD COLUMN target_reps_max INTEGER")
        if "rest_seconds" not in columns:
            connection.exec_driver_sql("ALTER TABLE routine_exercises ADD COLUMN rest_seconds INTEGER DEFAULT 90")
        if "set_types" not in columns:
            connection.exec_driver_sql("ALTER TABLE routine_exercises ADD COLUMN set_types JSON")
        assignment_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(calendar_assignments)")}
        if "workout_override" not in assignment_columns:
            connection.exec_driver_sql("ALTER TABLE calendar_assignments ADD COLUMN workout_override TEXT")
        routine_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(routines)")}
        if "version" not in routine_columns:
            connection.exec_driver_sql("ALTER TABLE routines ADD COLUMN version INTEGER DEFAULT 1")
        exercise_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(exercises)")}
        if "search_aliases" not in exercise_columns:
            connection.exec_driver_sql("ALTER TABLE exercises ADD COLUMN search_aliases VARCHAR(1000) DEFAULT ''")
        if "secondary_muscles" not in exercise_columns:
            connection.exec_driver_sql("ALTER TABLE exercises ADD COLUMN secondary_muscles VARCHAR(300) DEFAULT ''")
        if "muscle_data_synced" not in exercise_columns:
            connection.exec_driver_sql("ALTER TABLE exercises ADD COLUMN muscle_data_synced BOOLEAN DEFAULT 0")
        # Give existing custom exercises an owner once, after the columns the
        # assignment reads have been added below.
        assign_exercise_owners = "owner_email" not in exercise_columns
        if assign_exercise_owners:
            connection.exec_driver_sql("ALTER TABLE exercises ADD COLUMN owner_email VARCHAR(320)")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_exercises_owner_email ON exercises (owner_email)")
        workout_exercise_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workout_exercises)")}
        if "note" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN note VARCHAR(1000)")
        if "rest_seconds" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN rest_seconds INTEGER DEFAULT 90")
        if "superset_id" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN superset_id VARCHAR(40)")
        if "substituted_from" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN substituted_from JSON")
        for column in ("target_reps_min", "target_reps_max"):
            if column not in workout_exercise_columns:
                connection.exec_driver_sql(f"ALTER TABLE workout_exercises ADD COLUMN {column} INTEGER")
        workout_set_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workout_sets)")}
        if "exertion" not in workout_set_columns:
            connection.exec_driver_sql("ALTER TABLE workout_sets ADD COLUMN exertion FLOAT")
        if "completed" not in workout_set_columns:
            connection.exec_driver_sql("ALTER TABLE workout_sets ADD COLUMN completed BOOLEAN NOT NULL DEFAULT 0")
        if "is_warmup" not in workout_set_columns:
            connection.exec_driver_sql("ALTER TABLE workout_sets ADD COLUMN is_warmup BOOLEAN NOT NULL DEFAULT 0")
        if "set_type" not in workout_set_columns:
            connection.exec_driver_sql("ALTER TABLE workout_sets ADD COLUMN set_type VARCHAR(8) NOT NULL DEFAULT 'normal'")
        workout_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workouts)")}
        if "note" not in workout_columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN note VARCHAR(1000)")
        if "started_at" not in workout_columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN started_at DATETIME")
        if "completed_at" not in workout_columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN completed_at DATETIME")
        if "tracks_set_completion" not in workout_columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN tracks_set_completion BOOLEAN NOT NULL DEFAULT 0")
        workout_exercise_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workout_exercises)")}
        if "secondary_muscles" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN secondary_muscles VARCHAR(300) DEFAULT ''")
        proposal_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(ai_change_proposals)")}
        if "reasoning" not in proposal_columns:
            connection.exec_driver_sql("ALTER TABLE ai_change_proposals ADD COLUMN reasoning TEXT")
        if assign_exercise_owners:
            from .exercise_ownership import assign_custom_exercise_owners
            assign_custom_exercise_owners(connection)
    with SessionLocal() as db:
        for exercise in db.scalars(select(Exercise)).all():
            correction = EXERCISE_OVERRIDES.get(exercise.name.strip().lower())
            if correction:
                exercise.primary_muscle, exercise.muscle_group = correction
            else:
                exercise.primary_muscle = canonical_muscle(exercise.primary_muscle)
                exercise.muscle_group = group_for(exercise.primary_muscle) or exercise.muscle_group
            exercise.secondary_muscles = "|".join(stored_secondary_muscles(exercise.secondary_muscles))
        for exercise in db.scalars(select(WorkoutExercise)).all():
            correction = EXERCISE_OVERRIDES.get(exercise.name.strip().lower())
            if correction:
                exercise.primary_muscle, exercise.muscle_group = correction
            else:
                exercise.primary_muscle = canonical_muscle(exercise.primary_muscle)
                exercise.muscle_group = group_for(exercise.primary_muscle) or exercise.muscle_group
            exercise.secondary_muscles = "|".join(stored_secondary_muscles(exercise.secondary_muscles))
        db.commit()
    if not getattr(app.state, "disable_catalogue_refresh", False):
        start_catalogue_refresh_background()


def sync_wger_catalogue(db: Session):
    cached_count = len(list(db.scalars(select(Exercise.id).where(Exercise.wger_id.is_not(None)))))
    needs_muscle_refresh = db.scalar(select(Exercise.id).where(Exercise.wger_id.is_not(None), Exercise.muscle_data_synced == False).limit(1)) is not None
    if cached_count >= 800 and not needs_muscle_refresh:
        return
    with httpx.Client(timeout=12) as client:
        offset = 0
        while True:
            response = client.get("https://wger.de/api/v2/exerciseinfo/", params={"limit": 100, "offset": offset})
            response.raise_for_status(); payload = response.json()
            for item in payload.get("results", []):
                translations = item.get("translations") or []
                english = next((x for x in translations if x.get("language") == 2 and x.get("name")), None)
                chosen = english or next((x for x in translations if x.get("name")), None)
                if not chosen: continue
                aliases = " ".join([x.get("alias", "") for x in chosen.get("aliases", [])] + [x.get("name", "") for x in translations])
                muscles = item.get("muscles") or []
                primary = (muscles[0].get("name_en") or muscles[0].get("name")) if muscles else None
                secondary = [(x.get("name_en") or x.get("name")) for x in item.get("muscles_secondary") or []]
                equipment = (item.get("equipment") or [{}])[0]
                store_exercise(db, chosen["name"], equipment.get("name", "Other") if isinstance(equipment, dict) else str(equipment), primary, secondary, str(item.get("uuid") or item["id"]), aliases)
            db.commit()
            if not payload.get("next"): break
            offset += 100


def refresh_wger_catalogue_background():
    """Refresh the shared catalogue without delaying API requests or startup."""
    if not CATALOGUE_REFRESH_LOCK.acquire(blocking=False):
        return
    try:
        with SessionLocal() as db:
            try:
                sync_wger_catalogue(db)
            except (httpx.HTTPError, ValueError, KeyError, SQLAlchemyError):
                db.rollback()
                LOGGER.exception("The background Wger catalogue refresh failed; cached exercises remain available")
    finally:
        CATALOGUE_REFRESH_LOCK.release()


def start_catalogue_refresh_background() -> threading.Thread:
    """Start at most one daemon refresh thread per backend process."""
    global CATALOGUE_REFRESH_THREAD
    if CATALOGUE_REFRESH_THREAD and CATALOGUE_REFRESH_THREAD.is_alive():
        return CATALOGUE_REFRESH_THREAD
    CATALOGUE_REFRESH_THREAD = threading.Thread(
        target=refresh_wger_catalogue_background,
        name="wger-catalogue-refresh",
        daemon=True,
    )
    CATALOGUE_REFRESH_THREAD.start()
    return CATALOGUE_REFRESH_THREAD


@app.get("/api/v1/health")
def health(): return {"status": "ok"}


@app.get("/api/v1/session")
def session(request: Request):
    return {
        "email": getattr(request.state, "user_email", None),
        "name": getattr(request.state, "user_name", ""),
        "given_name": getattr(request.state, "user_given_name", ""),
        "picture": getattr(request.state, "user_picture", ""),
    }


def _account_output_length(db: Session, owner_email: str) -> AIOutputLength:
    settings = db.get(AccountSettings, owner_email)
    return settings.ai_output_length if settings else "normal"


def _account_settings(db: Session, owner_email: str) -> AccountSettingsPayload:
    settings = db.get(AccountSettings, owner_email)
    if not settings:
        return AccountSettingsPayload()
    return AccountSettingsPayload(ai_output_length=settings.ai_output_length, weight_goal=settings.weight_goal, target_weight=settings.target_weight)


@app.get("/api/v1/settings", response_model=AccountSettingsPayload)
def get_account_settings(actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    return _account_settings(db, actor.owner_email)


@app.put("/api/v1/settings", response_model=AccountSettingsPayload)
def save_account_settings(payload: AccountSettingsUpdate, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    changes = payload.model_dump(exclude_unset=True)
    saved = _account_settings(db, actor.owner_email).model_copy(update=changes)
    values = saved.model_dump()
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(AccountSettings).values(owner_email=actor.owner_email, **values)
    db.execute(statement.on_conflict_do_update(
        index_elements=[AccountSettings.owner_email],
        set_={name: getattr(statement.excluded, name) for name in changes} or {"ai_output_length": statement.excluded.ai_output_length},
    ))
    db.commit()
    return _account_settings(db, actor.owner_email)


@app.post("/api/v1/session/logout")
def logout(request: Request):
    origin = request.headers.get("origin", "")
    trusted = {value for value in (os.getenv("PUBLIC_ORIGIN", "").rstrip("/"), *configured_origins) if value}
    if APP_ENV == "development":
        trusted.update({"http://localhost:5173", "http://testserver"})
    if origin not in trusted and not (development_origin_regex and re.fullmatch(development_origin_regex, origin)):
        raise HTTPException(403, "Invalid request origin.")
    token = request.cookies.get(SESSION_COOKIE, "")
    with SessionLocal() as db:
        db.execute(update(BrowserSession).where(BrowserSession.token_hash == hashlib.sha256(token.encode()).hexdigest()).values(revoked=True))
        db.commit()
    response = JSONResponse({"saved": True})
    response.delete_cookie(SESSION_COOKIE, path="/api/v1")
    return response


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


@app.post("/api/v1/ai/conversations")
def create_ai_conversation(payload: AIConversationIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = AIConversation(owner_email=actor.owner_email, title=payload.title.strip())
    db.add(item); db.commit(); db.refresh(item)
    return saved_response(ai_conversation_out(item))


@app.get("/api/v1/ai/conversations")
def list_ai_conversations(actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    items = db.scalars(select(AIConversation).order_by(AIConversation.updated_at.desc())).all()
    return [ai_conversation_out(item, include_messages=False) for item in items]


@app.get("/api/v1/ai/conversations/{conversation_id}")
def get_ai_conversation(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = db.get(AIConversation, conversation_id)
    if not item: raise HTTPException(404, "Conversation not found")
    return ai_conversation_out(item)


@app.delete("/api/v1/ai/conversations/{conversation_id}")
def delete_ai_conversation(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = db.get(AIConversation, conversation_id)
    if not item: raise HTTPException(404, "Conversation not found")
    if item.status == "generating": raise HTTPException(409, "Conversation is generating a response")
    db.delete(item); db.commit()
    return {"deleted": True, "saved": True}


def _sse(payload: dict) -> str:
    return f"event: {payload['type']}\ndata: {json.dumps(payload, default=str)}\n\n"


@app.post("/api/v1/ai/conversations/{conversation_id}/messages")
def create_ai_message(conversation_id: int, payload: AIMessageIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(503, "AI coach is not configured")
    conversation = db.get(AIConversation, conversation_id)
    if not conversation: raise HTTPException(404, "Conversation not found")
    if conversation.status == "generating":
        if conversation.updated_at and datetime.utcnow() - conversation.updated_at < timedelta(minutes=5): raise HTTPException(409, "Conversation is already generating a response")
    output_length = _account_output_length(db, actor.owner_email)
    question = payload.content.strip()
    metadata = {}
    if payload.health_context is not None:
        metadata["health_context"] = payload.health_context.model_dump(mode="json", exclude_unset=True)
    message = AIMessage(conversation_id=conversation.id, role="user", content=question, status="completed",
                        provider_metadata=json.dumps(metadata))
    db.add(message); conversation.status = "generating"; conversation.updated_at = datetime.utcnow()
    if conversation.title == "New conversation": conversation.title = question[:80]
    db.commit(); db.refresh(message)
    persisted_conversation_id, persisted_message_id = conversation.id, message.id
    db.close()
    from .chatBot import begin_cancel_scope, end_cancel_scope, stream_coach_turn
    cancel_event = begin_cancel_scope(persisted_conversation_id)
    def events():
        try:
            for event in stream_coach_turn(persisted_conversation_id, persisted_message_id, actor.owner_email, cancel_event.is_set, output_length=output_length):
                yield _sse(event)
        finally:
            end_cancel_scope(persisted_conversation_id, cancel_event)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/v1/ai/conversations/{conversation_id}/retry")
def retry_ai_message(conversation_id: int, payload: AIRetryIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(503, "AI coach is not configured")
    conversation = db.get(AIConversation, conversation_id)
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    if conversation.status == "generating" and conversation.updated_at and datetime.utcnow() - conversation.updated_at < timedelta(minutes=5):
        raise HTTPException(409, "Conversation is already generating a response")
    latest_user = db.scalar(select(AIMessage).where(AIMessage.conversation_id == conversation_id, AIMessage.role == "user").order_by(AIMessage.id.desc()))
    latest_assistant = db.scalar(select(AIMessage).where(AIMessage.conversation_id == conversation_id, AIMessage.role == "assistant").order_by(AIMessage.id.desc()))
    if not latest_user or latest_user.id != payload.user_message_id or not latest_assistant or latest_assistant.id < latest_user.id or latest_assistant.status not in ("failed", "interrupted"):
        raise HTTPException(409, "Only the latest failed response can be retried")
    output_length = _account_output_length(db, actor.owner_email)
    conversation.status = "generating"; conversation.updated_at = datetime.utcnow()
    db.commit(); db.close()
    from .chatBot import begin_cancel_scope, end_cancel_scope, stream_coach_turn
    cancel_event = begin_cancel_scope(conversation_id)
    def events():
        try:
            for event in stream_coach_turn(conversation_id, payload.user_message_id, actor.owner_email, cancel_event.is_set, output_length=output_length):
                yield _sse(event)
        finally:
            end_cancel_scope(conversation_id, cancel_event)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/v1/ai/conversations/{conversation_id}/cancel")
def cancel_ai_message(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    conversation = db.get(AIConversation, conversation_id)
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    if conversation.status != "generating":
        return {"cancel_requested": False}
    from .chatBot import request_cancel
    return {"cancel_requested": request_cancel(conversation_id)}


def _apply_weekly_plan(payload: WeeklyPlanIn, db: Session) -> WeeklyPlan:
    if len({item.weekday for item in payload.days}) != len(payload.days): raise HTTPException(422, "Each weekday can only have one workout")
    for item in payload.days:
        if not db.get(Routine, item.routine_id): raise HTTPException(404, "Routine not found")
    plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
    if not plan: plan = WeeklyPlan(); db.add(plan)
    plan.name, plan.starts_on = payload.name, payload.starts_on; plan.days.clear()
    for item in payload.days: plan.days.append(WeeklyPlanDay(weekday=item.weekday, routine_id=item.routine_id))
    return plan


@app.post("/api/v1/ai/proposals/{proposal_id}/confirm")
def confirm_ai_proposal(proposal_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    proposal = db.get(AIChangeProposal, proposal_id)
    conversation = db.get(AIConversation, proposal.conversation_id) if proposal else None
    if not proposal or not conversation: raise HTTPException(404, "Proposal not found")
    if proposal.status == "applied": return saved_response(ai_proposal_out(proposal))
    if proposal.status != "pending": raise HTTPException(409, f"Proposal is {proposal.status}")
    claimed = db.execute(update(AIChangeProposal).where(AIChangeProposal.id == proposal_id,
        AIChangeProposal.status == "pending").values(status="applying"),
        execution_options={"synchronize_session": False}).rowcount
    if not claimed:
        db.rollback()
        db.refresh(proposal)
        if proposal.status == "applied":
            return saved_response(ai_proposal_out(proposal))
        raise HTTPException(409, f"Proposal is {proposal.status}")
    try:
        raw = json.loads(proposal.payload)
        if proposal.operation == "create_routine":
            payload = RoutineIn.model_validate(raw)
            if payload.folder_id and not db.get(RoutineFolder, payload.folder_id): raise HTTPException(404, "Folder not found")
            routine = Routine(); populate_routine(routine, payload, db); db.add(routine)
        elif proposal.operation == "update_routine":
            routine = db.get(Routine, proposal.target_routine_id)
            if not routine: raise HTTPException(404, "Routine not found")
            if routine.version != proposal.target_version: raise HTTPException(409, "Routine changed since this proposal was created")
            # Older proposals wrote a null folder when the coach omitted it.
            # Keep the current folder unless removal was explicitly requested.
            if raw.get("folder_id") is None and not raw.get("_folder_id_explicit"):
                raw["folder_id"] = routine.folder_id
            payload = RoutineIn.model_validate(raw)
            populate_routine(routine, payload, db); routine.version += 1
        elif proposal.operation == "delete_routine":
            routine = db.get(Routine, proposal.target_routine_id)
            if not routine: raise HTTPException(404, "Routine not found")
            if routine.version != proposal.target_version: raise HTTPException(409, "Routine changed since this proposal was created")
            clear_routine_schedule(db, [routine.id])
            db.delete(routine)
        elif proposal.operation == "update_weekly_plan":
            _apply_weekly_plan(WeeklyPlanIn.model_validate(raw), db)
        elif proposal.operation == "create_training_program":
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
                plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
                if not plan: plan = WeeklyPlan(); db.add(plan)
                plan.name, plan.starts_on = payload.weekly_plan.name, payload.weekly_plan.starts_on
                plan.days.clear()
                for day in payload.weekly_plan.days:
                    if day.routine_index >= len(created): raise HTTPException(422, "Invalid routine index")
                    plan.days.append(WeeklyPlanDay(weekday=day.weekday, routine_id=created[day.routine_index].id))
            for entry in payload.dates:
                if entry.routine_index >= len(created): raise HTTPException(422, "Invalid routine index")
                assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == entry.date))
                if not assignment: assignment = CalendarAssignment(day=entry.date); db.add(assignment)
                assignment.routine_id = created[entry.routine_index].id
        else: raise HTTPException(422, "Unsupported proposal operation")
        proposal.status = "applied"; proposal.resolved_at = datetime.utcnow(); db.commit(); db.refresh(proposal)
        return saved_response(ai_proposal_out(proposal))
    except HTTPException:
        db.rollback(); raise
    except (ValueError, TypeError) as exc:
        db.rollback(); raise HTTPException(422, f"Invalid proposal: {exc}") from exc


@app.post("/api/v1/ai/proposals/{proposal_id}/reject")
def reject_ai_proposal(proposal_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    proposal = db.get(AIChangeProposal, proposal_id)
    conversation = db.get(AIConversation, proposal.conversation_id) if proposal else None
    if not proposal or not conversation: raise HTTPException(404, "Proposal not found")
    if proposal.status == "rejected": return saved_response(ai_proposal_out(proposal))
    if proposal.status != "pending": raise HTTPException(409, f"Proposal is {proposal.status}")
    claimed = db.execute(update(AIChangeProposal).where(AIChangeProposal.id == proposal_id,
        AIChangeProposal.status == "pending").values(status="rejected", resolved_at=datetime.utcnow()),
        execution_options={"synchronize_session": False}).rowcount
    if not claimed:
        db.rollback()
        db.refresh(proposal)
        if proposal.status == "rejected":
            return saved_response(ai_proposal_out(proposal))
        raise HTTPException(409, f"Proposal is {proposal.status}")
    db.commit(); db.refresh(proposal)
    return saved_response(ai_proposal_out(proposal))


@app.get("/api/v1/exercises", response_model=list[ExerciseOut])
async def search_exercises(q: str = Query(""), related_to: Optional[int] = Query(None), db: Session = Depends(get_db)):
    # A select, unlike db.get, always applies the account's exercise scope.
    source = db.scalar(select(Exercise).where(Exercise.id == related_to)) if related_to is not None else None
    return search_exercise_catalogue(db, q, limit=12, related_to=source)


def search_exercise_catalogue(db: Session, query: str, limit: int, related_to: Optional[Exercise] = None) -> list[dict]:
    """Search by name. With related_to, exercises for the same muscle rank first and the exercise itself is left out."""
    words = query.lower().split()
    statement = select(Exercise)
    if words:
        word_matches = and_(*(or_(Exercise.name.ilike(f"%{word}%"), Exercise.search_aliases.ilike(f"%{word}%")) for word in words))
        if any(all(word in name for word in words) for name in PUSHDOWN_NAMES):
            word_matches = or_(word_matches, func.lower(func.trim(Exercise.name)).in_(PUSHDOWN_NAMES))
        statement = statement.where(word_matches)
    normalized = " ".join(words)
    def relevance(exercise: Exercise):
        name = exercise_display_name(exercise.name).lower()
        if name == PUSHDOWN_NAME.lower() and normalized in PUSHDOWN_NAMES: return (0, len(name))
        aliases = exercise.search_aliases.lower()
        if name == normalized: return (0, len(name))
        if name.startswith(normalized): return (1, len(name))
        if normalized in name: return (2, len(name))
        if any(alias.strip().lower() == normalized for alias in aliases.split(" ")): return (3, len(name))
        return (4, len(name))
    source_muscle = canonical_muscle(related_to.primary_muscle) if related_to else ""
    source_group = (related_to.muscle_group or group_for(source_muscle)) if related_to else None
    def relation(exercise: Exercise) -> int:
        muscle = canonical_muscle(exercise.primary_muscle)
        if source_muscle and muscle == source_muscle: return 0
        if source_group and (exercise.muscle_group or group_for(muscle)) == source_group: return 1
        return 2
    def rank(exercise: Exercise):
        # An exact name match stays first. Otherwise related exercises come before closer name matches.
        text = relevance(exercise)
        return (text[0] != 0, relation(exercise), *text)
    matches = list(db.scalars(statement))
    matched_pushdowns = [item for item in matches if exercise_display_name(item.name) == PUSHDOWN_NAME]
    if matched_pushdowns:
        representative = next(iter(pushdown_exercises(db)), matched_pushdowns[0])
        matches = [item for item in matches if item not in matched_pushdowns] + [representative]
    if related_to:
        replaced_name = exercise_display_name(related_to.name).lower()
        matches = [item for item in matches if item.id != related_to.id and exercise_display_name(item.name).lower() != replaced_name]
    return [exercise_out(item) for item in sorted(matches, key=rank)[:limit]]


@app.post("/api/v1/exercises/custom", response_model=ExerciseOut)
def create_custom_exercise(payload: CustomExerciseIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    name = exercise_display_name(payload.name.strip())
    if name == PUSHDOWN_NAME:
        matches = pushdown_exercises(db)[:1]
    else:
        # Exact, case-insensitive match. LIKE would treat % and _ in a name as wildcards.
        matches = db.scalars(select(Exercise).where(func.lower(Exercise.name) == name.lower()).order_by(Exercise.id)).all()
    exercise = next((item for item in matches if item.owner_email == actor.owner_email), None)
    if exercise is None and matches:
        # An exercise everyone shares already has this name. Use it unchanged.
        return saved_response(exercise_out(matches[0]))
    if exercise is None:
        muscle = canonical_muscle(payload.primary_muscle)
        primary, group = EXERCISE_OVERRIDES.get(name.lower(), (muscle, group_for(muscle)))
        exercise = Exercise(name=name, equipment=payload.equipment or "Other", primary_muscle=primary,
                            muscle_group=group, secondary_muscles="", muscle_data_synced=True)
        db.add(exercise)
    if payload.primary_muscle in GROUPS:
        exercise.primary_muscle = payload.primary_muscle
        exercise.muscle_group = payload.primary_muscle
    db.commit(); db.refresh(exercise)
    return saved_response(exercise_out(exercise))


@app.delete("/api/v1/exercises/custom/{exercise_id}")
def delete_custom_exercise(exercise_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise or exercise.wger_id is not None or exercise.owner_email != actor.owner_email:
        raise HTTPException(404, "Custom exercise not found")
    in_routine = db.scalar(select(RoutineExercise.id).where(RoutineExercise.exercise_id == exercise_id).limit(1))
    if in_routine is not None:
        raise HTTPException(409, "Remove this exercise from your workout days before deleting it.")
    overrides = db.scalars(select(CalendarAssignment.workout_override).where(CalendarAssignment.workout_override.is_not(None)))
    if any(item["exercise_id"] == exercise_id for override in overrides for item in json.loads(override).get("exercises", [])):
        raise HTTPException(409, "Remove this exercise from your planned workouts before deleting it.")
    db.delete(exercise); db.commit()
    return {"deleted": True, "saved": True}


@app.post("/api/v1/folders")
def create_folder(payload: FolderIn, db: Session = Depends(get_db)):
    folder = RoutineFolder(name=payload.name); db.add(folder); db.commit(); db.refresh(folder); return {"id": folder.id, "name": folder.name, "routines": [], "saved": True}


@app.put("/api/v1/folders/{folder_id}")
def rename_folder(folder_id: int, payload: FolderIn, db: Session = Depends(get_db)):
    folder = db.get(RoutineFolder, folder_id)
    if not folder: raise HTTPException(404, "Folder not found")
    folder.name = payload.name; db.commit(); return {"id": folder.id, "name": folder.name, "saved": True}


@app.delete("/api/v1/folders/{folder_id}")
def delete_folder(folder_id: int, db: Session = Depends(get_db)):
    folder = db.get(RoutineFolder, folder_id)
    if not folder: raise HTTPException(404, "Folder not found")
    clear_routine_schedule(db, [routine.id for routine in folder.routines])
    db.delete(folder); db.commit(); return {"deleted": True, "saved": True}


@app.get("/api/v1/folders")
def list_folders(db: Session = Depends(get_db)):
    folders = db.scalars(select(RoutineFolder)).all()
    return [{"id": f.id, "name": f.name, "routines": [routine_out(r) for r in f.routines]} for f in folders]


def populate_routine(routine: Routine, payload: RoutineIn, db: Session):
    if payload.folder_id is not None and db.get(RoutineFolder, payload.folder_id) is None:
        raise HTTPException(404, "Folder not found")
    routine.name, routine.folder_id = payload.name, payload.folder_id
    routine.exercises.clear()
    for pos, choice in enumerate(payload.exercises):
        if not db.get(Exercise, choice.exercise_id): raise HTTPException(404, "Exercise not found")
        if choice.target_reps_min and choice.target_reps_max and choice.target_reps_min > choice.target_reps_max:
            raise HTTPException(422, "Minimum reps cannot be greater than maximum reps")
        routine.exercises.append(RoutineExercise(exercise_id=choice.exercise_id, position=pos, planned_sets=choice.planned_sets, target_reps=choice.target_reps_min or choice.target_reps, target_reps_min=choice.target_reps_min or choice.target_reps, target_reps_max=choice.target_reps_max or choice.target_reps, target_weight=choice.target_weight, rest_seconds=choice.rest_seconds, set_types=choice.set_types or None))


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


@app.post("/api/v1/routines/import")
def import_routine(payload: SharedWorkoutImportIn, db: Session = Depends(get_db)):
    routine = import_routine_copy(payload, db)
    # The folder, custom exercises, and workout are saved together or rolled back.
    db.commit()
    db.refresh(routine)
    return saved_response(routine_out(routine))


@app.post("/api/v1/folders/import")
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


@app.post("/api/v1/routines")
def create_routine(payload: RoutineIn, db: Session = Depends(get_db)):
    if payload.folder_id and not db.get(RoutineFolder, payload.folder_id): raise HTTPException(404, "Folder not found")
    routine = Routine(); populate_routine(routine, payload, db); db.add(routine); db.commit(); db.refresh(routine); return saved_response(routine_out(routine))


@app.put("/api/v1/routines/{routine_id}")
def update_routine(routine_id: int, payload: RoutineIn, db: Session = Depends(get_db)):
    routine = db.get(Routine, routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    populate_routine(routine, payload, db); routine.version += 1; db.commit(); db.refresh(routine); return saved_response(routine_out(routine))


@app.delete("/api/v1/routines/{routine_id}")
def delete_routine(routine_id: int, db: Session = Depends(get_db)):
    routine = db.get(Routine, routine_id)
    if not routine: raise HTTPException(404, "Routine not found")
    clear_routine_schedule(db, [routine.id])
    db.delete(routine); db.commit(); return {"deleted": True, "saved": True}


def clear_routine_schedule(db: Session, routine_ids: list[int]) -> None:
    if routine_ids:
        db.execute(delete(CalendarAssignment).where(CalendarAssignment.routine_id.in_(routine_ids)))
        db.execute(delete(WeeklyPlanDay).where(WeeklyPlanDay.routine_id.in_(routine_ids)))


def request_today(local_date: Optional[date] = Header(None, alias="X-Jern-Today")) -> date:
    return local_date or date.today()


@app.post("/api/v1/routines/{routine_id}/start")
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
    for pos, item in enumerate(routine.exercises):
        workout_exercise = WorkoutExercise(cached_exercise_id=item.exercise.id, name=item.exercise.name, primary_muscle=item.exercise.primary_muscle, secondary_muscles=item.exercise.secondary_muscles, muscle_group=item.exercise.muscle_group, position=pos, rest_seconds=item.rest_seconds,
            target_reps_min=item.target_reps_min or item.target_reps, target_reps_max=item.target_reps_max or item.target_reps)
        set_types = item.set_types or []
        workout_exercise.sets = [WorkoutSet(position=i, weight=item.target_weight or 0, reps=item.target_reps_min or item.target_reps or 0, set_type=set_types[i] if i < len(set_types) else "normal") for i in range(item.planned_sets)]
        workout.exercises.append(workout_exercise)
    db.add(workout); db.commit(); return saved_response(workout_out(workout))


def tracks_completion(workout: Workout) -> bool:
    # Older logs predate set checkboxes. Any checked set identifies a log that used them.
    return workout.tracks_set_completion or any(entry.completed for exercise in workout.exercises for entry in exercise.sets)


def training_sets(exercise: WorkoutExercise, checked_only: bool) -> list[WorkoutSet]:
    return [entry for entry in exercise.sets if not entry.is_warmup and (entry.completed or not checked_only)]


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
        primary = canonical_muscle(e.primary_muscle) or "Unmapped"
        secondary = [name for name in stored_secondary_muscles(e.secondary_muscles) if name != primary]
        display = f"Primary: {primary}" + (f" · Secondary: {', '.join(secondary)}" if secondary else "")
        payload = {"id": e.id, "cached_exercise_id": e.cached_exercise_id, "name": exercise_display_name(e.name), "primary_muscle": display, "secondary_muscles": secondary, "muscle_group": e.muscle_group, "position": e.position, "note": e.note, "rest_seconds": e.rest_seconds, "superset_id": e.superset_id, "target_reps_min": e.target_reps_min, "target_reps_max": e.target_reps_max, "sets": [{"id": s.id, "weight": s.weight, "reps": s.reps, "exertion": s.exertion, "completed": s.completed, "is_warmup": s.is_warmup, "set_type": s.set_type or "normal", "position": s.position} for s in e.sets]}
        if e.substituted_from is not None:
            payload["substituted_from"] = e.substituted_from
        return payload
    return {"id": workout.id, "revision": workout.revision, "routine_id": workout.routine_id, "name": workout.name, "performed_on": workout.performed_on, "note": workout.note, "completed": workout.completed, "tracks_set_completion": tracks_completion(workout), "started_at": timestamp_out(workout.started_at), "completed_at": timestamp_out(workout.completed_at), "duration_seconds": duration_seconds, "exercises": [exercise_payload(e) for e in workout.exercises]}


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


@app.post("/api/v1/workouts")
def create_workout(payload: WorkoutIn, db: Session = Depends(get_db)):
    now = datetime.utcnow()
    checked = any("completed" in entry.model_fields_set for exercise in payload.exercises for entry in exercise.sets)
    workout = Workout(completed=True, tracks_set_completion=checked, started_at=now, completed_at=now); populate_workout(workout, payload, db); db.add(workout); db.commit(); return saved_response(workout_out(workout))


@app.post("/api/v1/workouts/draft")
def create_workout_draft(payload: WorkoutDraftIn, db: Session = Depends(get_db)):
    workout = Workout(name=payload.name, performed_on=payload.performed_on, completed=False, started_at=datetime.utcnow())
    populate_workout(workout, payload, db)
    db.add(workout); db.commit(); db.refresh(workout)
    return saved_response(workout_out(workout))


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


@app.put("/api/v1/workouts/{workout_id}")
def finish_workout(workout_id: int, payload: WorkoutIn, db: Session = Depends(get_db)):
    workout = claim_workout(workout_id, payload, db)
    if not workout.completed:
        workout.completed_at = datetime.utcnow()
        if payload.tracks_set_completion:
            workout.tracks_set_completion = True
    workout.completed = True
    populate_workout(workout, payload, db)
    db.commit(); return saved_response(workout_out(workout))


@app.patch("/api/v1/workouts/{workout_id}")
def update_workout(workout_id: int, payload: WorkoutIn, db: Session = Depends(get_db)):
    workout = claim_workout(workout_id, payload, db)
    populate_workout(workout, payload, db)
    db.commit(); db.refresh(workout)
    return saved_response(workout_out(workout))


@app.delete("/api/v1/workouts/{workout_id}")
def delete_workout(workout_id: int, db: Session = Depends(get_db)):
    workout = db.get(Workout, workout_id)
    # Retrying a cancellation after a lost response is already successful.
    if workout:
        db.delete(workout); db.commit()
    return {"deleted": True, "saved": True}


@app.get("/api/v1/workouts")
def list_workouts(db: Session = Depends(get_db)):
    return [workout_out(w) for w in db.scalars(select(Workout).order_by(Workout.completed.asc(), Workout.performed_on.desc(), Workout.created_at.desc())).all()]


@app.get("/api/v1/workouts/active")
def list_active_workouts(db: Session = Depends(get_db)):
    return [workout_out(w) for w in db.scalars(select(Workout).where(Workout.completed == False).order_by(Workout.created_at.desc())).all()]


@app.get("/api/v1/workouts/{workout_id}")
def get_workout(workout_id: int, db: Session = Depends(get_db)):
    workout = db.get(Workout, workout_id)
    if workout is None:
        raise HTTPException(404, "Workout not found")
    return workout_out(workout)


def weekly_plan_out(plan: WeeklyPlan) -> dict:
    return {"id": plan.id, "name": plan.name, "starts_on": plan.starts_on, "days": [{"weekday": item.weekday, "routine_id": item.routine_id, "routine_name": item.routine.name} for item in plan.days if item.routine is not None]}


@app.get("/api/v1/calendar/plan")
def get_weekly_plan(db: Session = Depends(get_db)):
    plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
    return weekly_plan_out(plan) if plan else None


@app.post("/api/v1/calendar/plan")
def save_weekly_plan(payload: WeeklyPlanIn, db: Session = Depends(get_db)):
    if len({item.weekday for item in payload.days}) != len(payload.days):
        raise HTTPException(422, "Each weekday can only have one workout")
    for item in payload.days:
        if not db.get(Routine, item.routine_id): raise HTTPException(404, "Routine not found")
    plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
    if not plan:
        plan = WeeklyPlan(name=payload.name, starts_on=payload.starts_on); db.add(plan)
    plan.name, plan.starts_on = payload.name, payload.starts_on
    plan.days.clear()
    for item in payload.days:
        plan.days.append(WeeklyPlanDay(weekday=item.weekday, routine_id=item.routine_id))
    db.commit(); db.refresh(plan)
    return saved_response(weekly_plan_out(plan))


class CalendarMoveIn(BaseModel):
    source: date
    target: date
    workout_id: Optional[int] = Field(None, ge=1)


class CalendarWorkoutIn(BaseModel):
    routine_id: int = Field(ge=1)


class CalendarLabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    color: Literal["rose", "amber", "sky", "violet", "mint", "slate"]


class CalendarDayLabelIn(BaseModel):
    label_id: int


def calendar_label_out(label: CalendarLabel) -> dict:
    return {"id": label.id, "name": label.name, "color": label.color}


@app.get("/api/v1/calendar/labels")
def list_calendar_labels(db: Session = Depends(get_db)):
    return [calendar_label_out(label) for label in db.scalars(select(CalendarLabel).order_by(CalendarLabel.name, CalendarLabel.id))]


@app.post("/api/v1/calendar/labels")
def create_calendar_label(payload: CalendarLabelIn, db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Enter a label name")
    label = CalendarLabel(name=name, color=payload.color)
    db.add(label)
    db.commit()
    db.refresh(label)
    return saved_response(calendar_label_out(label))


@app.patch("/api/v1/calendar/labels/{label_id}")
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


@app.delete("/api/v1/calendar/labels/{label_id}")
def delete_calendar_label(label_id: int, db: Session = Depends(get_db)):
    label = db.get(CalendarLabel, label_id)
    if not label:
        raise HTTPException(404, "Label not found")
    db.delete(label)
    db.commit()
    return {"saved": True, "deleted": True}


@app.put("/api/v1/calendar/{day}/label")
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


@app.delete("/api/v1/calendar/{day}/label")
def clear_calendar_label(day: date, db: Session = Depends(get_db)):
    assignment = db.scalar(select(CalendarDayLabel).where(CalendarDayLabel.day == day))
    if assignment:
        db.delete(assignment)
        db.commit()
    return {"saved": True, "deleted": True}


_CANCELLED_CALENDAR_WORKOUT = json.dumps({"cancelled": True})


def calendar_schedule(db, day):
    assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day))
    if assignment and assignment.routine is not None:
        return None if assignment.workout_override and json.loads(assignment.workout_override).get("cancelled") else assignment
    plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
    return next((item for item in plan.days if item.weekday == day.weekday() and item.routine is not None), None) if plan and day >= plan.starts_on else None


@app.put("/api/v1/calendar/{day}/workout")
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

    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(CalendarAssignment).values(owner_email=routine.owner_email, day=day, routine_id=routine.id)
    owned_routine_ids = select(Routine.id).where(Routine.owner_email == routine.owner_email)
    # The calendar treats cancelled assignments and references to deleted routines as empty dates.
    result = db.execute(statement.on_conflict_do_update(
        index_elements=[CalendarAssignment.owner_email, CalendarAssignment.day],
        set_={"routine_id": routine.id, "workout_override": None},
        where=or_(
            CalendarAssignment.workout_override == _CANCELLED_CALENDAR_WORKOUT,
            CalendarAssignment.routine_id.not_in(owned_routine_ids),
            and_(CalendarAssignment.routine_id == routine.id, CalendarAssignment.workout_override.is_(None)),
        ),
    ))
    if result.rowcount == 0:
        raise HTTPException(409, occupied)
    db.commit()
    return {"saved": True}


@app.post("/api/v1/calendar/move")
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
        target = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == payload.target))
        if not target:
            target = CalendarAssignment(day=payload.target, routine_id=scheduled.routine_id)
            db.add(target)
        target.routine_id = scheduled.routine_id
        target.workout_override = scheduled.workout_override if isinstance(scheduled, CalendarAssignment) else None
    if scheduled and len(completed) <= 1:
        source = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == payload.source))
        if not source:
            source = CalendarAssignment(day=payload.source, routine_id=scheduled.routine_id)
            db.add(source)
        source.workout_override = _CANCELLED_CALENDAR_WORKOUT
    db.commit()
    return {"saved": True}


@app.delete("/api/v1/calendar/{day}")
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
        assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day))
        if not assignment:
            assignment = CalendarAssignment(day=day, routine_id=scheduled.routine_id)
            db.add(assignment)
        assignment.workout_override = _CANCELLED_CALENDAR_WORKOUT
    if workout:
        db.delete(workout)
    db.commit()
    return {"deleted": True, "saved": True}


@app.put("/api/v1/calendar/{day}/routine/{routine_id}")
def save_planned_workout(day: date, routine_id: int, payload: RoutineIn, db: Session = Depends(get_db)):
    if not db.get(Routine, routine_id):
        raise HTTPException(404, "Routine not found")
    populate_routine(Routine(), payload, db)
    assignment = db.scalar(select(CalendarAssignment).where(CalendarAssignment.day == day))
    if not assignment:
        assignment = CalendarAssignment(day=day, routine_id=routine_id)
        db.add(assignment)
    assignment.routine_id = routine_id
    assignment.workout_override = payload.model_dump_json()
    db.commit()
    return {"saved": True}


def planned_override(assignment, db):
    if not isinstance(assignment, CalendarAssignment) or not assignment.workout_override:
        return None
    payload = json.loads(assignment.workout_override)
    return {**payload, "id": assignment.routine_id, "exercises": [
        {**item, "exercise": exercise_out(exercise)}
        for item in payload["exercises"] if (exercise := db.get(Exercise, item["exercise_id"])) is not None
    ]}


@app.get("/api/v1/calendar")
def calendar_month(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), db: Session = Depends(get_db), today: Annotated[date | None, Depends(request_today)] = None):
    from calendar import monthrange
    today = today or date.today()
    plan = db.scalar(select(WeeklyPlan).order_by(WeeklyPlan.id.desc()))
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


def completed_calendar_workouts(db: Session, first: date, last: date) -> dict[date, list[Workout]]:
    query = select(Workout).where(Workout.completed == True, Workout.performed_on.between(first, last))
    workouts = defaultdict(list)
    for workout in db.scalars(query.order_by(Workout.completed_at.desc().nulls_last(), Workout.id.desc())):
        workouts[workout.performed_on].append(workout)
    return workouts


def legacy_exercise_ids(db: Session, names: set[str]) -> dict[str, int]:
    """Resolve unlinked historical names only when the catalogue match is unique."""
    if not names:
        return {}
    candidates: dict[str, list[int]] = defaultdict(list)
    for exercise in db.scalars(select(Exercise).where(func.lower(func.trim(Exercise.name)).in_(names))):
        candidates[exercise.name.strip().lower()].append(exercise.id)
    return {name: ids[0] for name, ids in candidates.items() if len(ids) == 1}


def progress_identity(item: WorkoutExercise, legacy_ids: dict[str, int], pushdown_ids: set[int]) -> int | str | None:
    if item.cached_exercise_id is not None:
        return PUSHDOWN_NAME if item.cached_exercise_id in pushdown_ids else item.cached_exercise_id
    if pushdown_ids and exercise_display_name(item.name) == PUSHDOWN_NAME:
        return PUSHDOWN_NAME
    return legacy_ids.get(item.name.strip().lower())


def exercise_progress_sessions(workouts, identities: set[int | str], legacy_ids: dict[str, int], pushdown_ids: set[int]) -> dict:
    sessions = {identity: [] for identity in identities}
    for workout in workouts:
        checked_only = tracks_completion(workout)
        rows = []
        pushdown_sets = []
        for item in workout.exercises:
            identity = progress_identity(item, legacy_ids, pushdown_ids)
            if identity not in sessions:
                continue
            sets = [{"weight": s.weight, "reps": s.reps, "exertion": s.exertion, "set_type": s.set_type or "normal"} for s in training_sets(item, checked_only)]
            if not sets:
                continue
            if identity == PUSHDOWN_NAME:
                pushdown_sets.extend(sets)
            else:
                rows.append((identity, sets))
        if pushdown_sets:
            rows.append((PUSHDOWN_NAME, pushdown_sets))
        for identity, sets in rows:
            sessions[identity].append({
                "workout_id": workout.id, "performed_on": workout.performed_on, "workout_name": workout.name,
                "sets": sets, "volume": sum(s["weight"] * s["reps"] for s in sets),
                "best_weight": max((s["weight"] for s in sets), default=0),
                "estimated_1rm": max((s["weight"] * (1 + s["reps"] / 30) for s in sets if s["reps"] > 0), default=0),
            })
    return sessions


def exercise_progress_out(exercise: Exercise, sessions: list[dict]) -> dict:
    return {
        "exercise": exercise_out(exercise), "sessions": sessions,
        "personal_best_weight": max((row["best_weight"] for row in sessions), default=0),
        "personal_best_1rm": max((row["estimated_1rm"] for row in sessions), default=0),
    }


def sessions_for_exercise(db: Session, exercise: Exercise, workouts) -> list[dict]:
    legacy_ids = legacy_exercise_ids(db, {exercise.name.strip().lower()})
    is_pushdown = exercise_display_name(exercise.name) == PUSHDOWN_NAME
    pushdown_ids = {exercise.id, *(item.id for item in pushdown_exercises(db))} if is_pushdown else set()
    identity = PUSHDOWN_NAME if is_pushdown else exercise.id
    return exercise_progress_sessions(workouts, {identity}, legacy_ids, pushdown_ids)[identity]


def progress_workouts(db: Session, exclude_workout_id: Optional[int] = None, limit: Optional[int] = None):
    query = select(Workout).where(Workout.completed == True)
    if exclude_workout_id is not None:
        query = query.where(Workout.id != exclude_workout_id)
    return db.scalars(query.order_by(Workout.performed_on.desc(), Workout.completed_at.desc(), Workout.created_at.desc(), Workout.id.desc()).limit(db.info.get("history_limit", limit)).options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets))).all()


@app.get("/api/v1/exercises/{exercise_id}/progress")
def exercise_progress(exercise_id: int, exclude_workout_id: Optional[int] = None, db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise: raise HTTPException(404, "Exercise not found")
    return exercise_progress_out(exercise, sessions_for_exercise(db, exercise, progress_workouts(db, exclude_workout_id)))


@app.get("/api/v1/workouts/{workout_id}/exercise-progress")
def workout_exercise_progress(workout_id: int, db: Session = Depends(get_db)):
    """Return progress for every exercise in a workout with one history query."""
    current = db.get(Workout, workout_id)
    if not current: raise HTTPException(404, "Workout not found")
    legacy_ids = legacy_exercise_ids(db, {
        item.name.strip().lower() for item in current.exercises if exercise_display_name(item.name) != PUSHDOWN_NAME
    })
    exercise_ids = {item.cached_exercise_id if item.cached_exercise_id is not None else legacy_ids.get(item.name.strip().lower()) for item in current.exercises} - {None}
    exercises = {exercise.id: exercise for exercise in db.scalars(select(Exercise).where(Exercise.id.in_(exercise_ids))).all()}
    pushdowns = pushdown_exercises(db) if any(
        exercise_display_name(item.name) == PUSHDOWN_NAME for item in (*current.exercises, *exercises.values())
    ) else []
    pushdown_ids = {item.id for item in pushdowns}
    unlinked_pushdown = any(item.cached_exercise_id is None and exercise_display_name(item.name) == PUSHDOWN_NAME for item in current.exercises)
    if pushdowns and unlinked_pushdown and pushdown_ids.isdisjoint(exercises):
        exercises[pushdowns[0].id] = pushdowns[0]
    identities = {exercise_id: PUSHDOWN_NAME if exercise_id in pushdown_ids else exercise_id for exercise_id in exercises}
    sessions = exercise_progress_sessions(progress_workouts(db, workout_id), set(identities.values()), legacy_ids, pushdown_ids)
    return {
        str(exercise_id): exercise_progress_out(exercise, sessions[identities[exercise_id]])
        for exercise_id, exercise in exercises.items()
    }


def workout_volume(workout: Workout) -> float:
    checked_only = tracks_completion(workout)
    return sum(entry.weight * entry.reps for item in workout.exercises for entry in training_sets(item, checked_only))


@app.get("/api/v1/workouts/{workout_id}/volume-record")
def workout_volume_record(workout_id: int, name: Optional[str] = Query(None, max_length=120), db: Session = Depends(get_db)):
    """Return the highest total volume among other completed sessions of the same workout day.

    A routine workout is compared with that routine's sessions. An empty workout is
    compared with empty workouts of the same name; `name` passes a name not yet saved.
    """
    current = db.get(Workout, workout_id)
    if not current: raise HTTPException(404, "Workout not found")
    query = select(Workout).where(Workout.completed == True, Workout.id != workout_id)
    query = query.where(Workout.routine_id == current.routine_id if current.routine_id is not None else Workout.routine_id.is_(None))
    workouts = db.scalars(query.options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets))).all()
    if current.routine_id is None:
        # Python compares names, since SQLite lowercases ASCII letters only.
        key = (current.name if name is None else name).strip().lower()
        workouts = [workout for workout in workouts if workout.name.strip().lower() == key]
    best = max(((workout_volume(workout), workout) for workout in workouts), key=lambda row: row[0], default=None)
    return {"best_volume": best[0] if best else 0, "performed_on": best[1].performed_on if best else None, "sessions": len(workouts)}


@app.post("/api/v1/bodyweight")
def save_weight(payload: WeightIn, db: Session = Depends(get_db)):
    entry = db.scalar(select(BodyweightEntry).where(BodyweightEntry.recorded_on == payload.recorded_on))
    if entry: entry.weight = payload.weight
    else: entry = BodyweightEntry(recorded_on=payload.recorded_on, weight=payload.weight); db.add(entry)
    db.commit(); return {"recorded_on": entry.recorded_on, "weight": entry.weight, "saved": True}


@app.get("/api/v1/bodyweight")
def list_weights(db: Session = Depends(get_db)):
    return [{"recorded_on": x.recorded_on, "weight": x.weight} for x in db.scalars(select(BodyweightEntry).order_by(BodyweightEntry.recorded_on)).all()]


@app.get("/api/v1/dashboard")
def dashboard(selected_week: Optional[date] = None, comparison: Literal['previous', 'average', 'custom'] = 'previous', compare_week: Optional[date] = None, through_today: bool = False, db: Session = Depends(get_db), today: date = Depends(request_today)):
    return training_dashboard(db, include_bodyweight=True, selected_week=selected_week, comparison=comparison, compare_week=compare_week, through_today=through_today, local_today=today)


def training_dashboard(db: Session, *, include_bodyweight: bool, selected_week: Optional[date] = None, comparison: str = 'previous', compare_week: Optional[date] = None, through_today: bool = False, local_today: Optional[date] = None):
    today = local_today or date.today()
    anchor = selected_week or today
    week_start = anchor - timedelta(days=anchor.weekday())
    current_week = today - timedelta(days=today.weekday())
    days = today.weekday() + 1 if through_today and week_start == current_week else 7
    week_end = week_start + timedelta(days=days)
    last_seven_days_start = today - timedelta(days=6) if week_start == current_week else None
    if comparison == 'custom' and compare_week is None:
        raise HTTPException(422, 'Choose a comparison week')
    baseline = compare_week if comparison == 'custom' else week_start - timedelta(days=7)
    previous_start = baseline - timedelta(days=baseline.weekday())
    comparison_starts = [week_start - timedelta(weeks=n) for n in range(1, 5)] if comparison == 'average' else [previous_start]
    divisor = len(comparison_starts)
    current_sessions = previous_sessions = 0
    recent_sessions = 0
    recent_volume = dict.fromkeys(GROUPS, 0.0)
    recent_muscle_sets = dict.fromkeys(INDIVIDUAL_MUSCLES, 0)
    current = {x: 0.0 for x in GROUPS}; previous = {x: 0.0 for x in GROUPS}
    current_sets = {x: 0 for x in GROUPS}; previous_sets = {x: 0 for x in GROUPS}
    current_muscle_sets = {x: 0 for x in INDIVIDUAL_MUSCLES}; previous_muscle_sets = {x: 0 for x in INDIVIDUAL_MUSCLES}
    has_demo = db.scalar(select(Workout.id).where(Workout.name.like("Demo · %")).limit(1)) is not None
    first_day = min(last_seven_days_start or week_start, week_start, *comparison_starts)
    last_day = max(week_end, *(start + timedelta(days=days) for start in comparison_starts))
    workouts = db.scalars(select(Workout).options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets)).where(
        Workout.completed == True, Workout.performed_on >= first_day, Workout.performed_on < last_day
    )).all()
    for workout in workouts:
        in_current = week_start <= workout.performed_on < week_end
        in_previous = any(start <= workout.performed_on < start + timedelta(days=days) for start in comparison_starts)
        in_recent = last_seven_days_start is not None and last_seven_days_start <= workout.performed_on <= today
        if not (in_current or in_previous or in_recent):
            continue
        current_sessions += int(in_current)
        previous_sessions += int(in_previous)
        recent_sessions += int(in_recent)
        buckets = [
            (in_current, current, current_sets, current_muscle_sets, 1),
            (in_previous, previous, previous_sets, previous_muscle_sets, divisor),
        ]
        checked_only = tracks_completion(workout)
        for exercise in workout.exercises:
            working_sets = training_sets(exercise, checked_only)
            volume = sum(s.weight * s.reps for s in working_sets) if exercise.muscle_group in current else None
            muscles = dashboard_muscles(exercise)
            if in_recent:
                if volume is not None:
                    recent_volume[exercise.muscle_group] += volume
                for muscle in muscles:
                    recent_muscle_sets[muscle] += len(working_sets)
            for included, bucket, set_bucket, muscle_set_bucket, scale in buckets:
                if not included:
                    continue
                if volume is not None:
                    bucket[exercise.muscle_group] += volume / scale
                    set_bucket[exercise.muscle_group] += len(working_sets) / scale
                for muscle in muscles:
                    muscle_set_bucket[muscle] += len(working_sets) / scale
    weights = list_weights(db) if include_bodyweight else []
    # Demo mode deliberately uses a fixed 14-point window so older real or
    # earlier demo entries cannot distort the sample trend line.
    if has_demo:
        demo_start = today - timedelta(days=13)
        weights = [entry for entry in weights if entry["recorded_on"] >= demo_start]
    last_seven_days = None
    if last_seven_days_start is not None:
        last_seven_days = {
            "sessions": recent_sessions,
            "volume": sum(recent_volume.values()),
            "volume_by_muscle_group": [{"name": name, "volume": volume} for name, volume in recent_volume.items()],
            "sets_by_muscle": [{"name": name, "sets": sets} for name, sets in recent_muscle_sets.items() if sets > 0],
        }
    return {"current_sessions": current_sessions, "previous_sessions": previous_sessions / divisor, "current_week_start": week_start, "previous_week_start": previous_start, "latest_weight": weights[-1] if weights else None, "weight_series": weights, "total_current_volume": sum(current.values()), "total_previous_volume": sum(previous.values()), "last_seven_days": last_seven_days, "volume_by_muscle_group": [{"name": group, "current_week_volume": current[group], "last_week_volume": previous[group], "current_week_sets": current_sets[group], "last_week_sets": previous_sets[group]} for group in GROUPS], "sets_by_muscle": [{"name": muscle, "current_week_sets": current_muscle_sets[muscle], "last_week_sets": previous_muscle_sets[muscle]} for muscle in INDIVIDUAL_MUSCLES]}


@app.get("/api/v1/dashboard/body-map")
def dashboard_body_map(selected_week: Optional[date] = None, through_today: bool = False, period: Literal['auto', 'week', 'last_seven_days'] = 'auto', db: Session = Depends(get_db), today: date = Depends(request_today)):
    return training_body_map(db, allow_remote=True, selected_week=selected_week, through_today=through_today, period=period, local_today=today)


def training_body_map(db: Session, *, allow_remote: bool, selected_week: Optional[date] = None, through_today: bool = False, muscle_catalogue: Optional[list[dict]] = None, period: str = 'auto', local_today: Optional[date] = None):
    """Build overlays for the selected week or the last seven days.

    `period` applies to the current week only: 'auto' shows the last seven days when the week has no
    completed workouts, 'week' always shows the week, and 'last_seven_days' always shows the last seven days.
    """
    global WGER_MUSCLES
    today = local_today or date.today()
    anchor = selected_week or today
    week_start = anchor - timedelta(days=anchor.weekday())
    current_week = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=today.weekday() + 1 if through_today and week_start == current_week else 7)
    involvement: dict[str, defaultdict[str, float]] = {
        "primary": defaultdict(float),
        "secondary": defaultdict(float),
        "tertiary": defaultdict(float),
    }
    # Some older/demo rows only know a broad group (for example "Legs"). Keep
    # that data useful by spreading it across the Wger regions for that group.
    broad_group_volume: defaultdict[str, float] = defaultdict(float)
    completed_workouts = select(Workout).options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets)).where(Workout.completed == True)
    workouts = db.scalars(completed_workouts.where(Workout.performed_on >= week_start, Workout.performed_on < week_end)).all()
    showing_last_seven_days = week_start == current_week and (period == 'last_seven_days' or (period == 'auto' and not workouts))
    if showing_last_seven_days:
        workouts = db.scalars(completed_workouts.where(Workout.performed_on >= today - timedelta(days=6), Workout.performed_on <= today)).all()
    for workout in workouts:
        checked_only = tracks_completion(workout)
        for exercise in workout.exercises:
            sets = training_sets(exercise, checked_only)
            if not sets:
                continue
            volume = sum(entry.weight * entry.reps for entry in sets)
            # A completed bodyweight/zero-load set still trains a muscle. Its
            # reps become the visual score when there is no load volume.
            activation = volume or max(1, sum(entry.reps for entry in sets))
            cached = db.get(Exercise, exercise.cached_exercise_id) if exercise.cached_exercise_id else None
            # Historical workouts retain the muscles recorded at logging time.
            # Catalogue edits or incomplete catalogue rows must not erase them.
            saved_primary = canonical_muscle(exercise.primary_muscle)
            source_primary = saved_primary if saved_primary and saved_primary.casefold() != "unmapped" else cached.primary_muscle if cached else None
            source_secondary = exercise.secondary_muscles or (cached.secondary_muscles if cached else "")
            source_group = exercise.muscle_group or (cached.muscle_group if cached else None)
            primary = canonical_muscle(source_primary)
            secondary = stored_secondary_muscles(source_secondary)
            group = (source_group or group_for(primary) or "").strip().title()

            if primary and primary.casefold() != group.casefold():
                involvement["primary"][primary.casefold()] += activation
            elif group in WGER_GROUP_REGIONS:
                broad_group_volume[group] += activation

            # Wger supplies primary and secondary muscles. Tertiary involvement
            # is a conservative, transparent inference used only to light the map.
            for muscle in secondary:
                involvement["secondary"][muscle.casefold()] += activation * 0.45
            tertiary_sources = [primary, *secondary]
            for source in tertiary_sources:
                targets = TERTIARY_MUSCLES.get(source, ())
                for muscle in targets:
                    if muscle != primary and muscle not in secondary:
                        involvement["tertiary"][muscle.casefold()] += activation * 0.20 / len(targets)
    if muscle_catalogue is None and not WGER_MUSCLES and allow_remote:
        try:
            with httpx.Client(timeout=10) as client:
                response = client.get("https://wger.de/api/v2/muscle/", params={"limit": 100})
                response.raise_for_status()
                payload = response.json()
                catalogue = payload.get("results", payload) if isinstance(payload, dict) else payload
                if not isinstance(catalogue, list) or not catalogue:
                    raise ValueError("Empty muscle artwork catalogue")
                WGER_MUSCLES = catalogue
        except (httpx.HTTPError, ValueError):
            # Do not turn a transient upstream failure into a permanently empty
            # heatmap. Keep the cache retryable and let the UI offer Retry.
            raise HTTPException(503, "Muscle heatmap artwork is temporarily unavailable. Please retry.")
    muscles = []
    for muscle in (muscle_catalogue if muscle_catalogue is not None else WGER_MUSCLES) or []:
        name = muscle.get("name_en") or muscle.get("name")
        canonical_name = canonical_muscle(name)
        key = canonical_name.casefold()
        primary = involvement["primary"].get(key, 0)
        secondary = involvement["secondary"].get(key, 0)
        tertiary = involvement["tertiary"].get(key, 0)
        group = group_for(canonical_name)
        regions = WGER_GROUP_REGIONS.get(group or "", ())
        broad_primary = broad_group_volume[group] / len(regions) if group and canonical_name in regions and regions else 0
        primary += broad_primary
        volume = primary + secondary + tertiary
        role = "primary" if primary else "secondary" if secondary else "tertiary"
        # Wger provides distinct primary and secondary layer artwork. Inferred
        # tertiary areas deliberately use the subtler secondary artwork.
        image = muscle.get("image_url_main") if role == "primary" else muscle.get("image_url_secondary")
        if image and image.startswith("/"):
            image = f"https://wger.de{image}"
        if volume and image:
            muscles.append({"id": muscle.get("id"), "name": name, "volume": volume, "is_front": muscle.get("is_front", True), "image_url": image, "role": role, "is_primary": role == "primary"})
    peak = max((muscle["volume"] for muscle in muscles), default=0)
    test_mode = db.scalar(select(Workout.id).where(Workout.name.like("Map test · Full body%")).limit(1)) is not None
    return {
        "muscles": [{**muscle, "intensity": round(muscle["volume"] / peak, 3) if peak else 0} for muscle in muscles],
        "test_mode": test_mode,
        "showing_last_seven_days": showing_last_seven_days,
    }


@app.post("/api/v1/dashboard/body-map/test-data")
def create_body_map_test_data(db: Session = Depends(get_db)):
    """Create one clearly labelled, completed session that lights every Wger region."""
    for workout in db.scalars(select(Workout).where(Workout.name.like("Map test · Full body%"))).all():
        db.delete(workout)
    # These are the exact Wger layer names supported by the front/back assets.
    muscles = [
        ("Chest", "Chest"), ("Shoulders", "Shoulders"),
        ("Biceps", "Arms"), ("Triceps", "Arms"), ("Brachialis", "Arms"),
        ("Lats", "Back"), ("Trapezius", "Back"),
        ("Abs", "Core"), ("Rectus abdominis", "Core"),
        ("Obliquus externus abdominis", "Core"), ("Serratus anterior", "Core"),
        ("Quads", "Legs"), ("Hamstrings", "Legs"), ("Glutes", "Legs"),
        ("Calves", "Legs"), ("Soleus", "Legs"),
    ]
    # Ten full-body sessions across 30 days make the analysis graph useful too.
    for session_index, days_ago in enumerate(range(27, -1, -3)):
        workout = Workout(
            name=f"Map test · Full body · {session_index + 1}",
            performed_on=date.today() - timedelta(days=days_ago),
            completed=True,
            started_at=datetime.now(),
            completed_at=datetime.now(),
        )
        for position, (muscle, group) in enumerate(muscles):
            item = WorkoutExercise(name=f"Map test · {muscle}", primary_muscle=muscle, muscle_group=group, position=position)
            item.sets = [WorkoutSet(position=0, weight=20 + session_index * 2, reps=8 + (position % 4), exertion=7)]
            workout.exercises.append(item)
        db.add(workout)
    db.commit()
    return {"created": len(muscles) * 10, "saved": True}


@app.delete("/api/v1/dashboard/body-map/test-data")
def delete_body_map_test_data(db: Session = Depends(get_db)):
    for workout in db.scalars(select(Workout).where(Workout.name.like("Map test · Full body%"))).all():
        db.delete(workout)
    db.commit()
    return {"deleted": True, "saved": True}


@app.post("/api/v1/demo-data")
def create_demo_data(db: Session = Depends(get_db)):
    """Add repeatable sample history without touching a user's real entries."""
    for workout in db.scalars(select(Workout).where(Workout.name.like("Demo · %"))).all():
        db.delete(workout)

    today = date.today()
    current_week_start = today - timedelta(days=today.weekday())
    # A conservative gain phase for an 80 kg lifter: ~0.28 kg over 14 days,
    # with small daily water-weight fluctuations instead of a perfectly straight line.
    demo_weights = [80.00, 80.05, 80.03, 80.08, 80.07, 80.11, 80.10, 80.15, 80.13, 80.18, 80.17, 80.22, 80.20, 80.28]
    # One entry for every calendar day in the two-week demo window.
    for index, days_ago in enumerate(range(13, -1, -1)):
        logged_on = today - timedelta(days=days_ago)
        entry = db.scalar(select(BodyweightEntry).where(BodyweightEntry.recorded_on == logged_on))
        if entry: entry.weight = demo_weights[index]
        else: db.add(BodyweightEntry(recorded_on=logged_on, weight=demo_weights[index]))

    sessions = [
        (13, "Demo · Upper", [("Bench press", "Chest", 70, 9, 4), ("Seated Cable Row", "Back", 55, 10, 4), ("Lateral raise", "Shoulders", 10, 14, 3), ("Cable curl", "Arms", 18, 12, 3)]),
        (11, "Demo · Lower", [("Back squat", "Legs", 85, 8, 4), ("Romanian deadlift", "Legs", 75, 9, 3), ("Cable crunch", "Core", 30, 14, 3)]),
        (8, "Demo · Upper", [("Incline dumbbell press", "Chest", 26, 10, 4), ("Lat pulldown", "Back", 55, 10, 4), ("Shoulder press", "Shoulders", 32, 9, 3), ("Tricep pressdown", "Arms", 25, 12, 3)]),
        (6, "Demo · Lower", [("Leg press", "Legs", 150, 11, 4), ("Leg curl", "Legs", 45, 12, 3), ("Plank", "Core", 0, 1, 3)]),
        (3, "Demo · Pull", [("Seated Cable Row", "Back", 60, 10, 4), ("Lat pulldown", "Back", 60, 9, 3), ("Rear delt fly", "Shoulders", 18, 14, 3), ("Hammer curl", "Arms", 16, 11, 3)]),
        (2, "Demo · Lower", [("Back squat", "Legs", 90, 7, 4), ("Romanian deadlift", "Legs", 80, 8, 3), ("Cable crunch", "Core", 32, 14, 3)]),
        (1, "Demo · Push", [("Bench press", "Chest", 72.5, 8, 4), ("Shoulder press", "Shoulders", 35, 8, 3), ("Cable fly", "Chest", 20, 13, 3), ("Tricep pressdown", "Arms", 27.5, 11, 3)]),
        (0, "Demo · Full body", [("Back squat", "Legs", 92.5, 8, 4), ("Romanian deadlift", "Legs", 82.5, 10, 3), ("Seated Cable Row", "Back", 62.5, 10, 4), ("Lat pulldown", "Back", 57.5, 10, 3), ("Dumbbell bench press", "Chest", 30, 10, 3), ("Lateral raise", "Shoulders", 12, 15, 3), ("Cable curl", "Arms", 22.5, 12, 3), ("Cable crunch", "Core", 35, 14, 3)]),
    ]
    for days_ago, name, exercises in sessions:
        performed = today - timedelta(days=days_ago)
        started = datetime.combine(performed, datetime.min.time()).replace(hour=17, minute=30)
        # Keep the same program structure while making the current week a
        # modest, believable progression over the preceding week.
        load_multiplier = .72 if performed < current_week_start else 1
        workout = Workout(name=name, performed_on=performed, completed=True, started_at=started, completed_at=started + timedelta(minutes=58))
        for position, (exercise_name, group, weight, reps, set_count) in enumerate(exercises):
            exercise = WorkoutExercise(name=exercise_name, primary_muscle=group, muscle_group=group, position=position)
            exercise.sets = [WorkoutSet(position=set_index, weight=round(weight * load_multiplier, 1), reps=reps + (1 if set_index == 0 else 0), exertion=7.5 + (set_index * .5)) for set_index in range(set_count)]
            workout.exercises.append(exercise)
        db.add(workout)
    db.commit()
    return {"created": len(sessions), "message": "Two weeks of demo training added", "saved": True}

# Register public training projections after model and calculation definitions.
from .demo import router as demo_router
app.include_router(demo_router)

from .health import router as health_router
app.include_router(health_router)
