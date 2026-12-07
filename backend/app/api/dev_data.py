"""Sample data for trying the app.

The body-map test routes add or delete completed workouts named "Map test · …".
The demo route replaces workouts named "Demo · …" and sets the bodyweight
entries for the last 14 days.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import BodyweightEntry, Workout, WorkoutExercise, WorkoutSet

router = APIRouter()


@router.post("/api/v1/dashboard/body-map/test-data")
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


@router.delete("/api/v1/dashboard/body-map/test-data")
def delete_body_map_test_data(db: Session = Depends(get_db)):
    for workout in db.scalars(select(Workout).where(Workout.name.like("Map test · Full body%"))).all():
        db.delete(workout)
    db.commit()
    return {"deleted": True, "saved": True}


@router.post("/api/v1/demo-data")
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
