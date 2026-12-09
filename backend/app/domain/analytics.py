"""Dashboard numbers: weekly volume and sets per muscle, bodyweight, and the muscle heat map."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import BodyweightEntry, Exercise, Workout, WorkoutExercise
from .muscles import ARTWORK_OVERRIDES, COMPANION_MUSCLES, GROUPS, INDIVIDUAL_MUSCLES, TERTIARY_MUSCLES, WGER_GROUP_REGIONS, canonical_muscle, dashboard_muscles, exercise_muscle, group_for, stored_secondary_muscles
from .workouts import tracks_completion, training_sets


# Wger's muscle artwork for the heat map, fetched on first use and kept while the process runs.
WGER_MUSCLES: list[dict] | None = None


def muscle_artwork(allow_remote: bool, muscle_catalogue: Optional[list[dict]] = None) -> list[dict]:
    """Wger's muscle catalogue: the given one, or the cached live one, fetched on first use."""
    global WGER_MUSCLES
    if muscle_catalogue is not None:
        return muscle_catalogue
    if not WGER_MUSCLES and allow_remote:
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
    return WGER_MUSCLES or []


def artwork_name(muscle: dict) -> str:
    return muscle.get("name_en") or muscle.get("name") or ""


def artwork_image(muscle: dict, role: str) -> Optional[str]:
    """Wger draws primary muscles with the main layer and everything else with the subtler secondary layer.

    Jern's own artwork replaces a muscle wger draws incompletely; the page recolors either layer.
    """
    override = ARTWORK_OVERRIDES.get(canonical_muscle(artwork_name(muscle)))
    if override:
        return override
    image = muscle.get("image_url_main") if role == "primary" else muscle.get("image_url_secondary")
    return f"https://wger.de{image}" if image and image.startswith("/") else image


def bodyweight_series(db: Session) -> list[dict]:
    """Every bodyweight entry, oldest first."""
    return [{"recorded_on": x.recorded_on, "weight": x.weight} for x in db.scalars(select(BodyweightEntry).order_by(BodyweightEntry.recorded_on)).all()]


def _week_window(today: date, selected_week: Optional[date], through_today: bool) -> tuple[date, date, int]:
    """The selected week's Monday, the current week's Monday, and how many days of the selected week count."""
    anchor = selected_week or today
    week_start = anchor - timedelta(days=anchor.weekday())
    current_week = today - timedelta(days=today.weekday())
    days = today.weekday() + 1 if through_today and week_start == current_week else 7
    return week_start, current_week, days


def training_dashboard(db: Session, *, include_bodyweight: bool, selected_week: Optional[date] = None, comparison: str = 'previous', compare_week: Optional[date] = None, through_today: bool = False, local_today: Optional[date] = None):
    today = local_today or date.today()
    week_start, current_week, days = _week_window(today, selected_week, through_today)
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
    weights = bodyweight_series(db) if include_bodyweight else []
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


def training_body_map(db: Session, *, allow_remote: bool, selected_week: Optional[date] = None, through_today: bool = False, muscle_catalogue: Optional[list[dict]] = None, period: str = 'auto', local_today: Optional[date] = None):
    """Build overlays for the selected week or the last seven days.

    `period` applies to the current week only: 'auto' shows the last seven days when the week has no
    completed workouts, 'week' always shows the week, and 'last_seven_days' always shows the last seven days.
    """
    today = local_today or date.today()
    week_start, current_week, days = _week_window(today, selected_week, through_today)
    week_end = week_start + timedelta(days=days)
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
    muscles = []
    for muscle in muscle_artwork(allow_remote, muscle_catalogue):
        name = artwork_name(muscle)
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
        image = artwork_image(muscle, role)
        if volume and image:
            muscles.append({"id": muscle.get("id"), "name": name, "volume": volume, "is_front": muscle.get("is_front", True), "image_url": image, "role": role, "is_primary": role == "primary"})
    peak = max((muscle["volume"] for muscle in muscles), default=0)
    test_mode = db.scalar(select(Workout.id).where(Workout.name.like("Map test · Full body%")).limit(1)) is not None
    return {
        "muscles": [{**muscle, "intensity": round(muscle["volume"] / peak, 3) if peak else 0} for muscle in muscles],
        "test_mode": test_mode,
        "showing_last_seven_days": showing_last_seven_days,
    }


def exercise_body_map(*, name: str, primary: Optional[str], secondary: list[str], group: Optional[str], allow_remote: bool, muscle_catalogue: Optional[list[dict]] = None):
    """One exercise's primary and secondary muscles, named for a legend and matched to the heat map's artwork.

    A muscle listed as both primary and secondary counts as primary. When the primary muscle is
    missing, the exercise's muscle group stands in for it, as on the heat map.
    """
    catalogue = muscle_artwork(allow_remote, muscle_catalogue)
    artwork = {canonical_muscle(artwork_name(muscle)): muscle for muscle in catalogue}
    stored_primary = canonical_muscle(primary)
    sources = [("primary", primary if stored_primary and stored_primary.casefold() != "unmapped" else group)]
    sources += [("secondary", muscle) for muscle in stored_secondary_muscles("|".join(secondary))]
    entries: list[tuple[str, str, Optional[str]]] = []  # role, legend name, artwork name
    for role, label in sources:
        resolved = exercise_muscle(label, name, set(artwork))
        if resolved and all(resolved[0] != listed for _, listed, _ in entries):
            entries.append((role, *resolved))
    for index, (role, legend, _) in reversed(list(enumerate(entries))):
        companion = exercise_muscle(COMPANION_MUSCLES.get(legend), name, set(artwork))
        if companion and all(companion[0] != listed for _, listed, _ in entries):
            entries.insert(index, (role, *companion))
    # One layer per named muscle, so a legend entry can point at its own layer. Two names can share
    # artwork (front and side delts); a name without artwork (rear delts) is listed but not drawn.
    layers = []
    for role, legend, artwork_key in entries:
        muscle = artwork.get(artwork_key) if artwork_key else None
        image = artwork_image(muscle, role) if muscle else None
        if muscle and image:
            layers.append({"id": muscle.get("id"), "name": legend, "is_front": muscle.get("is_front", True), "image_url": image, "role": role})
    return {
        "primary": [legend for role, legend, _ in entries if role == "primary"],
        "secondary": [legend for role, legend, _ in entries if role == "secondary"],
        "muscles": layers,
    }
