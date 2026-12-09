"""Muscle names, muscle groups, and exercise display names.

Wger and older saved workouts label muscles in different ways. These helpers
map every label to one name, so search, progress, and the dashboard agree.
"""
from __future__ import annotations

import re
from typing import Optional

from ..models import WorkoutExercise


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


# Wger artwork for each dashboard muscle. Rear delts, rhomboids, spinal erectors, forearms and
# adductors have no artwork of their own, so an exercise's map names them in its legend only.
MUSCLE_ARTWORK = {
    "Pectoralis major": "Chest", "Lats": "Lats", "Traps": "Trapezius", "Front delts": "Shoulders", "Side delts": "Shoulders",
    "Biceps": "Biceps", "Triceps": "Triceps", "Quads": "Quads", "Hamstrings": "Hamstrings", "Glutes": "Glutes",
    "Calves": "Calves", "Abs": "Abs", "Obliques": "Obliquus externus abdominis",
}
MUSCLE_LABELS = {"Pectoralis major": "Chest", "Obliquus externus abdominis": "Obliques", "Trapezius": "Traps"}
# Jern's own artwork (served by the web app) where wger's is incomplete: wger draws the
# hamstrings as a thin strip of biceps femoris on each thigh.
ARTWORK_OVERRIDES = {"Hamstrings": "/muscles/hamstrings.svg"}
# A muscle the map draws together with a listed one. Wger lists some curls (preacher, concentration)
# under the brachialis alone, but it lies under the biceps, which always works with it, and its
# artwork is a thin strip at the elbow. The dashboard already counts the brachialis as biceps.
COMPANION_MUSCLES = {"Brachialis": "Biceps"}


def exercise_muscle(label: Optional[str], exercise_name: str, artwork_names: set[str]) -> Optional[tuple[str, Optional[str]]]:
    """A stored muscle label as (legend name, artwork name), or None when it names no muscle.

    Specific labels keep their own artwork. Broad groups and "Shoulders" are narrowed by the
    exercise name, as on the dashboard, so a bench press lists "Front delts" rather than "Shoulders".
    """
    muscle = canonical_muscle(label)
    if not muscle or muscle.casefold() == "unmapped":
        return None
    if muscle not in GROUPS and muscle in artwork_names:
        return MUSCLE_LABELS.get(muscle, muscle), muscle
    specific = dashboard_muscle(muscle, exercise_name)
    if specific is None:
        return MUSCLE_LABELS.get(muscle, muscle), None
    return MUSCLE_LABELS.get(specific, specific), MUSCLE_ARTWORK.get(specific)


def dashboard_muscles(exercise: WorkoutExercise) -> list[str]:
    muscles = [dashboard_muscle(exercise.primary_muscle, exercise.name)]
    muscles.extend(dashboard_muscle(item, exercise.name) for item in stored_secondary_muscles(exercise.secondary_muscles))
    return list(dict.fromkeys(muscle for muscle in muscles if muscle))


PUSHDOWN_NAME = "Tricep pushdown"
_PUSHDOWN_SHORT_NAMES = {"tricep pushdown", "triceps pushdown", "tricep pushdowns", "triceps pushdowns"}
PUSHDOWN_NAMES = _PUSHDOWN_SHORT_NAMES | {f"{name} on cable" for name in _PUSHDOWN_SHORT_NAMES}


def exercise_display_name(name: str) -> str:
    return PUSHDOWN_NAME if " ".join(name.lower().split()) in PUSHDOWN_NAMES else name
