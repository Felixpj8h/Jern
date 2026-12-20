"""Request bodies the API accepts, and the exercise response model, validated by Pydantic."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .domain.muscles import canonical_muscle
from .models import AIOutputLength, WeightGoal


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


Tracking = Literal["full", "partial", "hold"]


class ExerciseOut(Model):
    tracking: Tracking | None = None
    id: int; name: str; equipment: str; primary_muscle: Optional[str] = None; secondary_muscles: list[str] = []; muscle_group: Optional[str] = None; saved: Optional[bool] = None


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
    target_seconds: int | None = Field(None, ge=1, le=86400)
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
    target_seconds: int | None = Field(None, ge=1, le=86400)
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


class CalisthenicsIn(BaseModel):
    mode: Literal["bodyweight", "added", "assisted", "band"] = "bodyweight"
    kg: float = Field(0, ge=0, allow_inf_nan=False)
    band: str = Field("", max_length=60)
    seconds: int = Field(0, ge=0, le=86400)


class LoggedSetIn(BaseModel):
    calisthenics: CalisthenicsIn | None = None
    weight: float = Field(ge=0); reps: int = Field(ge=0); exertion: Optional[float] = Field(None, ge=0, le=10)
    completed: bool = False
    is_warmup: bool = False
    set_type: SetType = "normal"


class WorkoutExerciseDetailsIn(BaseModel):
    tracking: Tracking | None = None
    exercise_id: Optional[int] = None; name: Optional[str] = Field(None, max_length=180); primary_muscle: Optional[str] = Field(None, max_length=80); secondary_muscles: list[str] = Field(default_factory=list, max_length=20); muscle_group: Optional[str] = Field(None, max_length=20); note: Optional[str] = Field(None, max_length=1000); rest_seconds: int = Field(default=90, ge=0, le=1800); superset_id: Optional[str] = Field(None, max_length=40); sets: list[LoggedSetIn] = Field(default_factory=list, max_length=100)
    target_reps_min: Optional[int] = Field(None, ge=1, le=100); target_reps_max: Optional[int] = Field(None, ge=1, le=100)

    @field_validator("primary_muscle", mode="before")
    @classmethod
    def normalize_primary_muscle(cls, value):
        # Workout responses combine primary and secondary muscles in a display label.
        return canonical_muscle(value) if isinstance(value, str) else value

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
