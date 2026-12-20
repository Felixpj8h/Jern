"""Database tables (SQLAlchemy models) and the rules that keep each account's rows private.

Rows that belong to one account inherit OwnedRecord. The listeners at the end
of this file limit every query and write in a signed-in session to that account.
"""
from __future__ import annotations

from datetime import date, datetime
import json
from typing import Literal, Optional

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, false, or_
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, with_loader_criteria


HEALTH_COACH_CONTEXT_SEPARATOR = (
    "\n\nGive advice only. Do not create, change or apply a plan, diagnose, or invent readings. "
    "Use my own history for comparisons.\nMy Google Health summary (null means unavailable):\n"
)
AIOutputLength = Literal["brief", "normal", "comprehensive"]
WeightGoal = Literal["lose", "maintain", "gain"]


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
    target_seconds: Mapped[Optional[int]] = mapped_column(Integer)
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
    body_weight: Mapped[Optional[float]] = mapped_column(Float)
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
    tracking: Mapped[Optional[str]] = mapped_column(String(12))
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
    calisthenics: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True))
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


# Account isolation. A request's session carries the signed-in account in
# session.info["owner_email"], and these listeners apply it to every query and write.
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
