from fastapi.testclient import TestClient
import json
import threading
import tempfile
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from time import time
import pytest

from sqlalchemy import create_engine, select
from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

import app.main as main_module
from app import auth, chatBot, config, database, models, topic_policy
from app.domain import catalogue
from app.domain.muscles import group_for
from app.main import app
from app.models import Base


_test_database = tempfile.TemporaryDirectory(prefix="jern-api-tests-")
engine = create_engine(f"sqlite:///{Path(_test_database.name) / 'workout_tracker.db'}", connect_args={"check_same_thread": False})
database.engine = engine
database.SessionLocal = sessionmaker(bind=engine, autoflush=False, info={"owner_email": "test@example.com"})


@pytest.fixture(scope="session", autouse=True)
def _close_test_database():
    yield
    engine.dispose()
    _test_database.cleanup()

app.state.disable_catalogue_refresh = True
app.state.disable_auth = True
client = TestClient(app)


def test_warmup_and_superset_round_trip_without_training_credit():
    reset_db()
    payload = {"name": "Paired", "performed_on": date.today().isoformat(), "exercises": [
        {"name": "Squat", "muscle_group": "Legs", "superset_id": "pair-one", "sets": [
            {"weight": 100, "reps": 5, "completed": True, "is_warmup": True},
            {"weight": 60, "reps": 8, "completed": True}]},
        {"name": "Lunge", "superset_id": "pair-one", "sets": []},
    ]}
    created = client.post('/api/v1/workouts', json=payload)
    assert created.status_code == 200
    workout = created.json()
    assert [item['superset_id'] for item in workout['exercises']] == ['pair-one', 'pair-one']
    assert workout['exercises'][0]['sets'][0]['is_warmup'] is True
    saved = next(item for item in client.get('/api/v1/workouts').json() if item['id'] == workout['id'])
    assert saved['exercises'][0]['sets'][0]['is_warmup'] is True
    dashboard = client.get('/api/v1/dashboard').json()
    assert dashboard['total_current_volume'] == 60 * 8


def test_all_wger_muscles_map_to_dashboard_groups():
    expected = {
        "Anterior deltoid": "Shoulders", "Pectoralis major": "Chest",
        "Biceps femoris": "Legs", "Gluteus maximus": "Legs",
        "Quadriceps femoris": "Legs", "Gastrocnemius": "Legs",
        "Latissimus dorsi": "Back", "Trapezius": "Back",
        "Rectus abdominis": "Core", "Obliquus externus abdominis": "Core",
        "Biceps brachii": "Arms", "Triceps brachii": "Arms", "Brachialis": "Arms",
    }
    assert {muscle: group_for(muscle) for muscle in expected} == expected


def reset_db():
    auth.RATE_LIMIT_BUCKETS.clear()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    main_module.startup()
    with database.SessionLocal() as db:
        catalogue.store_exercise(db, "Bench press", "Barbell", "Pectoralis major")
        catalogue.store_exercise(db, "Seated row", "Cable", "Latissimus dorsi")
        db.commit()


def test_calisthenics_use_dated_weight_and_preserve_adjustments_and_holds():
    reset_db()
    catalogue.ensure_calisthenics()
    catalogue.ensure_calisthenics()
    def search(query):
        return client.get("/api/v1/exercises", params={"q": query}).json()[0]

    assert len(client.get("/api/v1/exercises?q=calisthenics").json()) == 17
    pull = search("pullup")
    assert pull["tracking"] == "full" and search("pull ups")["id"] == pull["id"]
    assert search("ring pushup")["id"] != search("pushup")["id"]
    assert search("pushup")["tracking"] == "partial"
    plank = search("plank")
    assert plank["tracking"] == "hold"
    for day, weight in [("2026-12-10", 78), ("2026-12-12", 80)]:
        client.post("/api/v1/bodyweight", json={"recorded_on": day, "weight": weight})
    routine = client.post("/api/v1/routines", json={"name": "Bars", "exercises": [
        {"exercise_id": pull["id"], "planned_sets": 4, "target_reps": 8},
        {"exercise_id": plank["id"], "planned_sets": 1, "target_seconds": 120},
    ]}).json()
    path = f"/api/v1/routines/{routine['id']}/start"
    draft = client.post(path + "?day=2026-12-11").json()
    assert draft["body_weight"] == 78
    pulls, holds = draft["exercises"]
    assert pulls["sets"][0]["weight"] == 78
    assert holds["sets"][0]["calisthenics"]["seconds"] == 120
    assert holds["sets"][0]["reps"] == 0
    pulls["sets"][1]["calisthenics"] = {"mode": "added", "kg": 10}
    pulls["sets"][2]["calisthenics"] = {"mode": "assisted", "kg": 15}
    pulls["sets"][3]["calisthenics"] = {"mode": "band", "band": "Green"}
    for entry in pulls["sets"] + holds["sets"]:
        entry["completed"] = True
    client.post("/api/v1/bodyweight", json={"recorded_on": "2026-12-11", "weight": 90})
    saved = client.put(f"/api/v1/workouts/{draft['id']}", json=draft).json()
    assert [entry["weight"] for entry in saved["exercises"][0]["sets"]] == [78, 88, 63, 0]
    progress = client.get(f"/api/v1/exercises/{pull['id']}/progress").json()["sessions"][0]
    assert progress["volume"] == (78 + 88 + 63) * 8
    assert progress["estimated_1rm"] == 0
    assert progress["sets"][3]["calisthenics"]["band"] == "Green"
    earlier = client.post(path + "?day=2026-12-09").json()
    assert earlier["body_weight"] is None
    assert earlier["exercises"][0]["sets"][0]["weight"] == 0


def test_long_muscle_display_labels_round_trip_through_workout_saves():
    reset_db()
    secondary = ["Obliquus externus abdominis", "Serratus anterior", "Spinal erectors"]
    with database.SessionLocal() as db:
        bench = db.scalar(select(models.Exercise).where(models.Exercise.name == "Bench press"))
        bench.secondary_muscles = "|".join(secondary)
        bench_id = bench.id
        db.commit()

    draft = client.post("/api/v1/workouts/draft", json={"exercises": [
        {"exercise_id": bench_id, "sets": [{"weight": 65, "reps": 8}]},
        {"name": "Accessory", "primary_muscle": "Lats", "secondary_muscles": secondary},
    ]}).json()
    path = f"/api/v1/workouts/{draft['id']}"
    labels = [exercise["primary_muscle"] for exercise in draft["exercises"]]
    assert all(len(label) > 80 for label in labels)

    draft["exercises"][0]["sets"][0]["completed"] = True
    autosave = client.patch(path, json=draft)
    assert autosave.status_code == 200, autosave.text

    finished = client.put(path, json=autosave.json())
    assert finished.status_code == 200, finished.text
    saved = finished.json()
    assert saved["completed"] is True
    assert saved["exercises"][0]["sets"][0]["completed"] is True
    assert [exercise["primary_muscle"] for exercise in saved["exercises"]] == labels
    assert [exercise["secondary_muscles"] for exercise in saved["exercises"]] == [secondary, secondary]

    invalid = {"exercises": [{"name": "Accessory", "primary_muscle": "x" * 81}]}
    assert client.post("/api/v1/workouts/draft", json=invalid).status_code == 422


def test_workout_substitution_snapshot_survives_resume_and_is_removed_on_finish():
    reset_db()
    bench_id = client.get("/api/v1/exercises", params={"q": "Bench press"}).json()[0]["id"]
    row_id = client.get("/api/v1/exercises", params={"q": "Seated row"}).json()[0]["id"]
    payload = {"name": "Upper", "performed_on": date.today().isoformat()}
    draft = client.post("/api/v1/workouts/draft", json=payload).json()
    path = f"/api/v1/workouts/{draft['id']}"
    bench = {
        "cached_exercise_id": bench_id,
        "name": "Bench press",
        "note": "Narrow grip",
        "rest_seconds": 120,
        "sets": [{"weight": 65, "reps": 8, "completed": True, "exertion": 8}],
    }
    row = {"exercise_id": row_id, "sets": [{"weight": 30, "reps": 8}], "substituted_from": bench}
    saved = client.patch(path, json={**payload, "revision": draft["revision"], "exercises": [row]})
    assert saved.status_code == 200
    resumed = client.get("/api/v1/workouts/active").json()[0]
    replacement = resumed["exercises"][0]
    snapshot = replacement["substituted_from"]
    assert replacement["name"] == "Seated row"
    assert snapshot["exercise_id"] == bench_id
    assert snapshot["note"] == "Narrow grip"
    assert snapshot["rest_seconds"] == 120
    assert snapshot["sets"][0]["completed"] is True

    reverted = client.patch(path, json={**payload, "revision": resumed["revision"], "exercises": [snapshot]}).json()
    assert reverted["exercises"][0]["cached_exercise_id"] == bench_id
    assert reverted["exercises"][0]["sets"][0]["weight"] == 65
    again = client.patch(path, json={**payload, "revision": reverted["revision"], "exercises": [row]}).json()
    finished = client.put(path, json={**payload, "revision": again["revision"], "exercises": again["exercises"]}).json()
    assert finished["completed"] is True
    assert finished["exercises"][0]["name"] == "Seated row"
    assert "substituted_from" not in finished["exercises"][0]


def test_calendar_day_labels_are_reusable_and_do_not_change_workouts():
    reset_db()
    day = "2026-09-30"
    with database.SessionLocal() as db:
        db.add(models.Workout(name="Upper", performed_on=date.fromisoformat(day), completed=True))
        db.commit()
    first = client.post("/api/v1/calendar/labels", json={"name": " Sick ", "color": "rose"}).json()
    second = client.post("/api/v1/calendar/labels", json={"name": "Travel", "color": "sky"}).json()
    assert first["name"] == "Sick"
    assert client.put(f"/api/v1/calendar/{day}/label", json={"label_id": first["id"]}).status_code == 200
    assert client.put("/api/v1/calendar/2026-10-01/label", json={"label_id": first["id"]}).status_code == 200
    assert client.put(f"/api/v1/calendar/{day}/label", json={"label_id": second["id"]}).status_code == 200
    days = client.get("/api/v1/calendar?year=2026&month=9").json()["days"]
    assert days[-1]["label"]["name"] == "Travel"
    assert days[-1]["status"] == "completed"
    assert days[-1]["workout_name"] == "Upper"
    updated = client.patch(f"/api/v1/calendar/labels/{second['id']}", json={"name": "Away", "color": "amber"}).json()
    assert updated["color"] == "amber"
    assert client.get("/api/v1/calendar?year=2026&month=9").json()["days"][-1]["label"]["name"] == "Away"
    assert client.delete(f"/api/v1/calendar/labels/{second['id']}").status_code == 200
    unlabelled = client.get("/api/v1/calendar?year=2026&month=9").json()["days"][-1]
    assert unlabelled["label"] is None
    assert unlabelled["workout_name"] == "Upper"
    assert client.delete("/api/v1/calendar/2026-10-01/label").status_code == 200
    assert client.get("/api/v1/calendar?year=2026&month=10").json()["days"][0]["label"] is None
    assert client.post("/api/v1/calendar/labels", json={"name": " ", "color": "rose"}).status_code == 422
    assert client.post("/api/v1/calendar/labels", json={"name": "Bad", "color": "black"}).status_code == 422


def test_calendar_labels_are_private_to_each_account():
    reset_db()
    with Session(engine) as db:
        other = models.CalendarLabel(owner_email="other@example.com", name="Private", color="violet")
        db.add(other)
        db.commit()
        other_id = other.id
    assert client.get("/api/v1/calendar/labels").json() == []
    assert client.put("/api/v1/calendar/2026-09-30/label", json={"label_id": other_id}).status_code == 404
    assert client.patch(f"/api/v1/calendar/labels/{other_id}", json={"name": "Changed", "color": "rose"}).status_code == 404
    assert client.delete(f"/api/v1/calendar/labels/{other_id}").status_code == 404


def test_routine_to_workout_updates_volume_and_all_groups_present():
    reset_db()
    exercises = client.get("/api/v1/exercises").json()
    chest = next(item for item in exercises if item["muscle_group"] == "Chest")
    folder = client.post("/api/v1/folders", json={"name": "Upper"}).json()
    assert folder["saved"] is True
    routine = client.post("/api/v1/routines", json={
        "name": "Push", "folder_id": folder["id"],
        "exercises": [{"exercise_id": chest["id"], "planned_sets": 3, "target_reps": 8, "target_weight": 60}],
    }).json()
    draft = client.post(f"/api/v1/routines/{routine['id']}/start").json()
    response = client.put(f"/api/v1/workouts/{draft['id']}", json={
        "revision": draft["revision"],
        "name": draft["name"], "performed_on": draft["performed_on"],
        "exercises": [{"exercise_id": chest["id"], "sets": [{"weight": 60, "reps": 8}] * 3}],
    })
    assert response.status_code == 200
    assert response.json()["saved"] is True
    dashboard = client.get("/api/v1/dashboard").json()
    groups = {item["name"]: item["current_week_volume"] for item in dashboard["volume_by_muscle_group"]}
    assert set(groups) == {"Legs", "Back", "Core", "Chest", "Shoulders", "Arms"}
    assert groups["Chest"] == 1440


@pytest.mark.parametrize("delete_folder", [False, True])
def test_deleting_scheduled_routines_keeps_calendar_and_history_readable(delete_folder):
    reset_db()
    folder = client.post("/api/v1/folders", json={"name": "Training"}).json()
    routine = client.post("/api/v1/routines", json={"name": "Push", "folder_id": folder["id"], "exercises": []}).json()
    routine_id = routine["id"]
    date_key = "2026-11-25"
    plan = {"name": "Week", "starts_on": "2026-11-01", "days": [{"weekday": 2, "routine_id": routine_id}]}
    assert client.post("/api/v1/calendar/plan", json=plan).status_code == 200
    assert client.put(f"/api/v1/calendar/{date_key}/routine/{routine_id}", json={"name": "Push override", "exercises": []}).status_code == 200
    draft = client.post(f"/api/v1/routines/{routine_id}/start?day={date_key}").json()
    assert client.put(f"/api/v1/workouts/{draft['id']}", json=draft).status_code == 200

    path = f"/api/v1/folders/{folder['id']}" if delete_folder else f"/api/v1/routines/{routine_id}"
    assert client.delete(path).status_code == 200
    assert client.get("/api/v1/calendar/plan").json()["days"] == []
    day = client.get("/api/v1/calendar?year=2026&month=11").json()["days"][24]
    assert day["routine_id"] is None
    assert day["workout_id"] == draft["id"]
    assert day["workout_name"] == "Push override"


def test_custom_exercise_cannot_be_deleted_from_a_routine_or_calendar_override():
    reset_db()
    exercise = client.post("/api/v1/exercises/custom", json={"name": "Custom press", "primary_muscle": "Chest"}).json()
    exercise_id = exercise["id"]
    folder = client.post("/api/v1/folders", json={"name": "Training"}).json()
    payload = {"name": "Push", "folder_id": folder["id"], "exercises": [{"exercise_id": exercise_id, "planned_sets": 3}]}
    routine = client.post("/api/v1/routines", json=payload).json()
    routine_id = routine["id"]
    delete_path = f"/api/v1/exercises/custom/{exercise_id}"
    assert client.delete(delete_path).status_code == 409
    assert client.post(f"/api/v1/routines/{routine_id}/start").status_code == 200

    assert client.put(f"/api/v1/calendar/2026-11-25/routine/{routine_id}", json=payload).status_code == 200
    assert client.put(f"/api/v1/routines/{routine_id}", json={**payload, "exercises": []}).status_code == 200
    assert client.delete(delete_path).status_code == 409
    assert client.get("/api/v1/folders").status_code == 200


def test_checked_sets_and_legacy_sets_count_without_counting_unchecked_work():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    date_key = "2026-11-25"
    base = {"name": "Training", "performed_on": date_key}
    exercise_id = exercise["id"]
    legacy = {**base, "exercises": [{"exercise_id": exercise_id, "sets": [{"weight": 40, "reps": 5}]}]}
    assert client.post("/api/v1/workouts", json=legacy).status_code == 200
    for weight, checked in [(60, True), (100, False)]:
        draft = client.post("/api/v1/workouts/draft", json=base).json()
        body = {**draft, "tracks_set_completion": True, "exercises": [{"exercise_id": exercise_id, "sets": [
            {"weight": weight, "reps": 8, "completed": checked},
            {"weight": 180, "reps": 5, "completed": False},
        ]}]}
        assert client.put(f"/api/v1/workouts/{draft['id']}", json=body).status_code == 200

    dashboard = client.get("/api/v1/dashboard", headers={"X-Jern-Today": date_key}).json()
    assert dashboard["total_current_volume"] == 680
    progress = client.get(f"/api/v1/exercises/{exercise_id}/progress").json()
    assert [session["best_weight"] for session in progress["sessions"]] == [60, 40]
    calendar = client.get("/api/v1/calendar?year=2026&month=11").json()
    assert len(calendar["days"][24]["workouts"]) == 3


def shared_workout_payload():
    return {"version": 1, "name": "Shared push 💪", "folder_name": "Imported workouts", "exercises": [
        {"name": "Bench press", "equipment": "Barbell", "primary_muscle": "Chest", "planned_sets": 4,
         "target_reps_min": 6, "target_reps_max": 10, "rest_seconds": 120, "target_weight": 60},
        {"name": "Custom café press", "equipment": "Dumbbell", "primary_muscle": "Shoulders", "planned_sets": 2,
         "target_reps_min": 8, "target_reps_max": 12, "rest_seconds": 0},
    ]}


def test_shared_workout_import_preserves_targets_and_resolves_local_exercises():
    reset_db()
    with database.SessionLocal() as db:
        original = db.scalar(select(models.Exercise).where(models.Exercise.name == "Bench press"))
        original_id, original_muscle = original.id, original.primary_muscle
    response = client.post("/api/v1/routines/import", json=shared_workout_payload())
    assert response.status_code == 200
    imported = response.json()
    assert imported["saved"] is True
    assert imported["name"] == "Shared push 💪"
    assert imported["exercises"][0]["exercise"]["id"] == original_id
    assert imported["exercises"][0]["target_weight"] == 60
    assert imported["exercises"][0]["target_reps_max"] == 10
    assert imported["exercises"][1]["rest_seconds"] == 0
    with database.SessionLocal() as db:
        assert db.get(models.Exercise, original_id).primary_muscle == original_muscle
    folders = client.get("/api/v1/folders").json()
    assert folders[0]["name"] == "Imported workouts"
    assert folders[0]["routines"][0]["id"] == imported["id"]
    draft = client.post(f"/api/v1/routines/{imported['id']}/start").json()
    assert len(draft["exercises"]) == 2


def test_shared_workout_import_rejects_invalid_payloads_without_partial_folders():
    reset_db()
    payload = shared_workout_payload()
    payload["exercises"][1]["target_reps_max"] = 2
    assert client.post("/api/v1/routines/import", json=payload).status_code == 422
    assert client.get("/api/v1/folders").json() == []
    payload = shared_workout_payload()
    payload["version"] = 2
    assert client.post("/api/v1/routines/import", json=payload).status_code == 422
    payload = shared_workout_payload()
    payload["folder_id"] = 999999
    del payload["folder_name"]
    assert client.post("/api/v1/routines/import", json=payload).status_code == 404
    assert client.get("/api/v1/folders").json() == []


def test_shared_workout_import_respects_folder_ownership_and_creates_independent_copies():
    reset_db()
    app.state.test_user_email = "alice@example.com"
    try:
        folder = client.post("/api/v1/folders", json={"name": "Alice"}).json()
        payload = shared_workout_payload()
        del payload["folder_name"]
        payload["folder_id"] = folder["id"]
        alice = client.post("/api/v1/routines/import", json=payload).json()
        app.state.test_user_email = "bob@example.com"
        assert client.post("/api/v1/routines/import", json=payload).status_code == 404
        bob = client.post("/api/v1/routines/import", json=shared_workout_payload()).json()
        assert bob["id"] != alice["id"]
        assert bob["folder_id"] != alice["folder_id"]
        assert [r["id"] for f in client.get("/api/v1/folders").json() for r in f["routines"]] == [bob["id"]]
    finally:
        app.state.test_user_email = "test@example.com"


def test_completed_workout_note_can_be_saved_and_read():
    reset_db()
    created = client.post("/api/v1/workouts", json={
        "name": "Full body", "performed_on": "2026-09-25", "exercises": [],
    }).json()
    updated = client.patch(f"/api/v1/workouts/{created['id']}", json={
        "revision": created["revision"], "intent": "edit",
        "name": "Full body", "performed_on": "2026-09-25",
        "note": "Felt strong today", "exercises": [],
    })
    assert updated.status_code == 200
    assert updated.json()["note"] == "Felt strong today"
    workouts = client.get("/api/v1/workouts").json()
    assert next(item for item in workouts if item["id"] == created["id"])["note"] == "Felt strong today"


def test_dashboard_counts_sets_for_each_individual_muscle_worked():
    reset_db()
    with database.SessionLocal() as db:
        exercise = db.scalar(select(models.Exercise).where(models.Exercise.name == "Bench press"))
        exercise.secondary_muscles = "Anterior deltoid|Triceps brachii"
        db.commit()
        exercise_id = exercise.id
    draft = client.post("/api/v1/workouts/draft", json={"name": "Push", "performed_on": str(date.today())}).json()
    client.put(f"/api/v1/workouts/{draft['id']}", json={
        "revision": draft["revision"],
        "name": "Push", "performed_on": str(date.today()),
        "exercises": [{"exercise_id": exercise_id, "sets": [{"weight": 60, "reps": 8}] * 3}],
    })
    sets = {item["name"]: item["current_week_sets"] for item in client.get("/api/v1/dashboard").json()["sets_by_muscle"]}
    assert sets["Pectoralis major"] == 3
    assert sets["Front delts"] == 3
    assert sets["Triceps"] == 3


def test_bodyweight_entry_is_upserted_by_day():
    reset_db()
    payload = {"recorded_on": "2026-09-01", "weight": 82.5}
    assert client.post("/api/v1/bodyweight", json=payload).json()["saved"] is True
    assert client.post("/api/v1/bodyweight", json={**payload, "weight": 82.2}).json()["saved"] is True
    entries = client.get("/api/v1/bodyweight").json()
    assert entries == [{"recorded_on": "2026-09-01", "weight": 82.2}]


def test_drafts_can_be_resumed_and_progress_is_available():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    draft = client.post("/api/v1/workouts/draft", json={"name": "Quick session", "performed_on": "2026-09-02"}).json()
    assert client.get("/api/v1/workouts/active").json()[0]["id"] == draft["id"]
    finished = client.put(f"/api/v1/workouts/{draft['id']}", json={
        "revision": draft["revision"],
        "name": "Quick session", "performed_on": "2026-09-02",
        "exercises": [{"exercise_id": exercise["id"], "sets": [{"weight": 50, "reps": 10}]}],
    })
    assert finished.status_code == 200
    progress = client.get(f"/api/v1/exercises/{exercise['id']}/progress").json()
    assert progress["sessions"][0]["best_weight"] == 50
    assert client.delete(f"/api/v1/workouts/{draft['id']}").json() == {"deleted": True, "saved": True}


def test_workout_progress_is_fetched_in_one_batch():
    reset_db()
    exercises = client.get("/api/v1/exercises").json()[:2]
    completed = client.post("/api/v1/workouts/draft", json={"name": "Previous", "performed_on": "2026-09-01"}).json()
    client.put(f"/api/v1/workouts/{completed['id']}", json={
        "revision": completed["revision"],
        "name": "Previous", "performed_on": "2026-09-01",
        "exercises": [{"exercise_id": exercise["id"], "sets": [{"weight": 40 + index * 10, "reps": 8}]} for index, exercise in enumerate(exercises)],
    })
    active = client.post("/api/v1/workouts/draft", json={"name": "Current", "performed_on": "2026-09-02"}).json()
    client.patch(f"/api/v1/workouts/{active['id']}", json={
        "revision": active["revision"],
        "name": "Current", "performed_on": "2026-09-02",
        "exercises": [{"exercise_id": exercise["id"], "sets": [{"weight": 0, "reps": 8}]} for exercise in exercises],
    })
    progress = client.get(f"/api/v1/workouts/{active['id']}/exercise-progress")
    assert progress.status_code == 200
    payload = progress.json()
    assert set(payload) == {str(exercise["id"]) for exercise in exercises}
    assert [payload[str(exercise["id"])]["sessions"][0]["best_weight"] for exercise in exercises] == [40, 50]


def test_volume_record_compares_the_same_workout_day_with_checked_sets():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    folder = client.post("/api/v1/folders", json={"name": "Split"}).json()
    push, legs = (client.post("/api/v1/routines", json={"name": name, "folder_id": folder["id"], "exercises": []}).json() for name in ("Push", "Legs"))

    def finish(workout, sets, tracks=True):
        body = {"revision": workout["revision"], "name": workout["name"], "performed_on": workout["performed_on"], "tracks_set_completion": tracks,
                "exercises": [{"exercise_id": exercise["id"], "sets": sets}]}
        assert client.put(f"/api/v1/workouts/{workout['id']}", json=body).status_code == 200

    finish(client.post(f"/api/v1/routines/{push['id']}/start").json(), [
        {"weight": 50, "reps": 10, "completed": True},
        {"weight": 20, "reps": 10, "completed": True, "is_warmup": True},
        {"weight": 200, "reps": 10, "completed": False},
    ])
    finish(client.post(f"/api/v1/routines/{legs['id']}/start").json(), [{"weight": 150, "reps": 10, "completed": True}])
    current = client.post(f"/api/v1/routines/{push['id']}/start").json()
    record = client.get(f"/api/v1/workouts/{current['id']}/volume-record").json()
    assert record == {"best_volume": 500, "performed_on": current["performed_on"], "sessions": 1}

    finish(client.post("/api/v1/workouts/draft", json={"name": "Ørken run"}).json(), [{"weight": 30, "reps": 10}], tracks=False)
    adhoc = client.post("/api/v1/workouts/draft", json={"name": "Quick"}).json()
    assert client.get(f"/api/v1/workouts/{adhoc['id']}/volume-record").json()["sessions"] == 0
    renamed = client.get(f"/api/v1/workouts/{adhoc['id']}/volume-record", params={"name": " øRKEN RUN "}).json()
    assert renamed["best_volume"] == 300
    assert client.get("/api/v1/workouts/999999/volume-record").status_code == 404


@pytest.mark.parametrize("method", ["patch", "put"])
def test_saving_loaded_workout_preserves_history_across_routines(method):
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    folder = client.post("/api/v1/folders", json={"name": "Training"}).json()
    routines = [client.post("/api/v1/routines", json={
        "name": name, "folder_id": folder["id"],
        "exercises": [{"exercise_id": exercise["id"], "planned_sets": 1, "target_reps": 8, "target_weight": 60}],
    }).json() for name in ["Upper", "Fullbody"]]
    previous = client.post(f"/api/v1/routines/{routines[0]['id']}/start").json()
    # Submit the API's own workout representation, as resumed sessions and edits do.
    completed = client.put(f"/api/v1/workouts/{previous['id']}", json=previous)
    assert completed.status_code == 200
    loaded = completed.json()
    loaded["intent"] = "edit"
    loaded["exercises"][0]["sets"][0]["weight"] = 65
    saved = getattr(client, method)(f"/api/v1/workouts/{previous['id']}", json=loaded)
    assert saved.status_code == 200
    assert saved.json()["exercises"][0]["cached_exercise_id"] == exercise["id"]
    current = client.post(f"/api/v1/routines/{routines[1]['id']}/start").json()
    # Active-session auto-save must preserve the current workout's link too.
    assert client.patch(f"/api/v1/workouts/{current['id']}", json=current).status_code == 200
    progress = client.get(f"/api/v1/workouts/{current['id']}/exercise-progress").json()
    last_time = progress[str(exercise["id"])]["sessions"][0]
    assert last_time["workout_id"] == previous["id"]
    assert last_time["sets"][0]["weight"] == 65
    individual = client.get(f"/api/v1/exercises/{exercise['id']}/progress").json()
    assert individual["sessions"][0]["sets"][0]["weight"] == 65


def test_set_completion_survives_autosave_resume_and_finish():
    reset_db()
    exercise = client.get('/api/v1/exercises').json()[0]
    draft = client.post('/api/v1/workouts/draft', json={'name': 'Training', 'performed_on': '2026-10-18'}).json()
    payload = {**draft, 'exercises': [{'exercise_id': exercise['id'], 'sets': [
        {'weight': 22.5, 'reps': 8, 'completed': True}, {'weight': 22.5, 'reps': 8},
    ]}]}
    assert client.patch(f"/api/v1/workouts/{draft['id']}", json=payload).status_code == 200
    resumed = client.get('/api/v1/workouts/active').json()[0]
    assert [item['completed'] for item in resumed['exercises'][0]['sets']] == [True, False]
    resumed['exercises'][0]['sets'][0]['completed'] = False
    assert client.patch(f"/api/v1/workouts/{draft['id']}", json=resumed).status_code == 200
    resumed = client.get('/api/v1/workouts/active').json()[0]
    assert resumed['exercises'][0]['sets'][0]['completed'] is False
    resumed['exercises'][0]['sets'][1]['completed'] = True
    finished = client.put(f"/api/v1/workouts/{draft['id']}", json=resumed).json()
    assert finished['completed'] is True
    assert [item['completed'] for item in finished['exercises'][0]['sets']] == [False, True]
    assert finished['exercises'][0]['sets'][0]['weight'] == 22.5


def test_app_lifespan_runs_startup_once(monkeypatch):
    calls = []
    monkeypatch.setattr(main_module, "startup", lambda: calls.append("startup"))
    with TestClient(app):
        assert calls == ["startup"]
    assert calls == ["startup"]


def test_legacy_sqlite_sets_gain_completion_without_losing_values():
    reset_db()
    created = client.post('/api/v1/workouts', json={'name': 'Legacy', 'performed_on': '2026-10-18', 'exercises': [
        {'name': 'Bench', 'sets': [{'weight': 22.5, 'reps': 8}]},
    ]}).json()
    with engine.begin() as connection:
        connection.exec_driver_sql('ALTER TABLE workout_sets DROP COLUMN completed')
    main_module.startup()
    restored = next(workout for workout in client.get('/api/v1/workouts').json() if workout['id'] == created['id'])
    assert restored['exercises'][0]['sets'][0]['completed'] is False
    assert restored['exercises'][0]['sets'][0]['weight'] == 22.5


def test_folders_never_refreshes_wger(monkeypatch):
    reset_db()
    monkeypatch.setattr(catalogue, "sync_wger_catalogue", lambda _db: (_ for _ in ()).throw(AssertionError("unexpected refresh")))
    response = client.get("/api/v1/folders")
    assert response.status_code == 200


def test_background_catalogue_refresh_uses_its_own_session_and_starts_once(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    class FakeSession:
        def __enter__(self):
            calls.append(self)
            return self

        def __exit__(self, *_args):
            return False

        def rollback(self):
            calls.append("rollback")

    fake_session = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda **_kwargs: fake_session)
    def refresh(db):
        calls.append(db)
        started.set()
        release.wait(timeout=2)

    monkeypatch.setattr(catalogue, "sync_wger_catalogue", refresh)
    catalogue.CATALOGUE_REFRESH_THREAD = None

    first = catalogue.start_catalogue_refresh_background()
    assert started.wait(timeout=2)
    second = catalogue.start_catalogue_refresh_background()
    release.set()
    first.join(timeout=2)

    assert first is second
    assert calls == [fake_session, fake_session]


def test_background_catalogue_failure_is_contained(monkeypatch):
    class FailingSession:
        rolled_back = False

        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def rollback(self): self.rolled_back = True

    session = FailingSession()
    monkeypatch.setattr(database, "SessionLocal", lambda **_kwargs: session)
    monkeypatch.setattr(catalogue, "sync_wger_catalogue", lambda _db: (_ for _ in ()).throw(ValueError("bad catalogue")))

    catalogue.refresh_wger_catalogue_background()

    assert session.rolled_back is True


def test_muscle_labels_are_normalized_and_not_rewrapped():
    reset_db()
    with database.SessionLocal() as db:
        exercise = db.scalar(select(models.Exercise).where(models.Exercise.name == "Bench press"))
        exercise.primary_muscle = "Primary: Primary: Chest · Secondary: Shoulders, Triceps"
        exercise.secondary_muscles = "Secondary: Shoulders|Triceps|Shoulders"
        db.commit()

    first = next(item for item in client.get("/api/v1/exercises").json() if item["name"] == "Bench press")
    second = next(item for item in client.get("/api/v1/exercises").json() if item["name"] == "Bench press")

    assert first["primary_muscle"] == "Primary: Chest · Secondary: Shoulders, Triceps"
    assert second["primary_muscle"] == first["primary_muscle"]
    assert second["secondary_muscles"] == ["Shoulders", "Triceps"]


class _FakeInteraction:
    steps = []
    output_text = "Your recent training is progressing steadily."


class _FakeInteractions:
    def create(self, **_kwargs):
        return _FakeInteraction()


class _FakeGeminiClient:
    interactions = _FakeInteractions()


def test_ai_conversation_stream_is_persisted_and_uses_sse(monkeypatch):
    monkeypatch.setattr(chatBot, "classify", lambda *_: topic_policy.Assessment("allow"))
    reset_db()
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    app.state.gemini_client_factory = _FakeGeminiClient
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Coach"}).json()
    response = client.post(f"/api/v1/ai/conversations/{conversation['id']}/messages", json={"content": "How is my training going?"})
    assert response.status_code == 200
    assert "event: message.started" in response.text
    assert "event: text.delta" in response.text
    assert "event: message.completed" in response.text
    stored = client.get(f"/api/v1/ai/conversations/{conversation['id']}").json()
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant"]
    assert stored["messages"][-1]["status"] == "completed"
    del app.state.gemini_client_factory


def test_ai_retry_reuses_latest_user_message(monkeypatch):
    monkeypatch.setattr(chatBot, "classify", lambda *_: topic_policy.Assessment("allow"))
    reset_db()
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Coach"}).json()
    with database.SessionLocal() as db:
        db.add(models.AIMessage(conversation_id=conversation["id"], role="user", content="Help my jump", status="completed"))
        db.flush()
        user_id = db.scalar(select(models.AIMessage.id).where(models.AIMessage.conversation_id == conversation["id"], models.AIMessage.role == "user"))
        db.add(models.AIMessage(conversation_id=conversation["id"], role="assistant", content="", status="failed"))
        db.commit()
    app.state.gemini_client_factory = _FakeGeminiClient
    response = client.post(f"/api/v1/ai/conversations/{conversation['id']}/retry", json={"user_message_id": user_id})
    assert response.status_code == 200
    assert "event: message.completed" in response.text
    stored = client.get(f"/api/v1/ai/conversations/{conversation['id']}").json()
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant", "assistant"]
    assert client.post(f"/api/v1/ai/conversations/{conversation['id']}/retry", json={"user_message_id": user_id}).status_code == 409
    del app.state.gemini_client_factory


def test_account_settings_validate_and_keep_preferences_private(monkeypatch):
    reset_db()
    path = "/api/v1/settings"
    defaults = {"ai_output_length": "normal", "weight_goal": None, "target_weight": None}
    assert client.get(path).json() == defaults
    assert client.put(path, json={"ai_output_length": "long"}).status_code == 422
    assert client.put(path, json={"ai_output_length": None}).status_code == 422
    for length in ("brief", "normal", "comprehensive"):
        preference = {**defaults, "ai_output_length": length}
        assert client.put(path, json={"ai_output_length": length}).json() == preference
        assert client.get(path).json() == preference
    monkeypatch.setattr(app.state, "test_user_email", "other-settings@example.com", raising=False)
    assert client.get(path).json() == defaults
    assert client.put(path, json={"ai_output_length": "brief", "weight_goal": "gain"}).status_code == 200
    monkeypatch.setattr(app.state, "test_user_email", "test@example.com")
    assert client.get(path).json() == {**defaults, "ai_output_length": "comprehensive"}


def test_weight_goal_updates_only_the_fields_sent():
    reset_db()
    path = "/api/v1/settings"
    assert client.put(path, json={"weight_goal": "shred"}).status_code == 422
    assert client.put(path, json={"target_weight": 5}).status_code == 422
    assert client.put(path, json={"target_weight": 500}).status_code == 422
    saved = client.put(path, json={"weight_goal": "lose", "target_weight": 78.5}).json()
    assert saved == {"ai_output_length": "normal", "weight_goal": "lose", "target_weight": 78.5}
    assert client.put(path, json={"ai_output_length": "brief"}).json() == {**saved, "ai_output_length": "brief"}
    cleared = client.put(path, json={"weight_goal": None, "target_weight": None}).json()
    assert cleared == {"ai_output_length": "brief", "weight_goal": None, "target_weight": None}
    assert client.get(path).json() == cleared


def test_health_coach_shows_question_and_reuses_readings_on_retry(monkeypatch):
    reset_db()
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(chatBot, "classify", lambda *_: topic_policy.Assessment("allow"))
    model_inputs = []
    system_instructions = []

    class Interactions:
        def create(self, **kwargs):
            model_inputs.append(kwargs["input"][0]["content"][0]["text"])
            system_instructions.append(kwargs["system_instruction"])
            if len(model_inputs) == 1:
                raise RuntimeError("Simulated provider failure")
            return _FakeInteraction()

    client_for_coach = _FakeGeminiClient()
    client_for_coach.interactions = Interactions()
    monkeypatch.setattr(app.state, "gemini_client_factory", lambda: client_for_coach, raising=False)
    conversation = client.post("/api/v1/ai/conversations", json={}).json()
    path = f"/api/v1/ai/conversations/{conversation['id']}"
    question = "What does HRV mean?\nHow is mine?"
    health_context = {"days": [{"date": "2026-11-18", "hrv": 38.9, "resting_hr": None}]}
    assert client.put("/api/v1/settings", json={"ai_output_length": "brief"}).status_code == 200
    sent = client.post(f"{path}/messages", json={"content": question, "health_context": health_context})
    assert sent.status_code == 200
    assert "event: error" in sent.text
    assert "38.9" not in sent.text

    detail = client.get(path).json()
    user_message = detail["messages"][0]
    assert user_message["content"] == detail["title"] == question
    assert "38.9" not in json.dumps(detail)

    assert client.put("/api/v1/settings", json={"ai_output_length": "comprehensive"}).status_code == 200
    retry = client.post(f"{path}/retry", json={"user_message_id": user_message["id"]})
    assert retry.status_code == 200
    assert "event: message.completed" in retry.text
    assert len(model_inputs) == 2
    assert "give only the most useful next steps" in system_instructions[0]
    assert "relevant evidence, tradeoffs, and practical next steps in more detail" in system_instructions[1]
    for model_input in model_inputs:
        transcript = json.loads(model_input.split('<recent_messages untrusted_data="true">\n')[1].split('\n</recent_messages>')[0])
        visible, readings = transcript[0]["content"].split(models.HEALTH_COACH_CONTEXT_SEPARATOR)
        assert visible == question
        assert json.loads(readings) == health_context


def test_legacy_health_coach_message_shows_only_question():
    reset_db()
    conversation = client.post("/api/v1/ai/conversations", json={}).json()
    question = "Review my sleep."
    raw = question + models.HEALTH_COACH_CONTEXT_SEPARATOR + '{"days":[{"date":"2026-11-18","sleep_minutes":530}]}'
    with database.SessionLocal() as db:
        message = models.AIMessage(conversation_id=conversation["id"], role="user", content=raw)
        db.add(message)
        db.commit()
        assert message.model_content == raw

    messages = client.get(f"/api/v1/ai/conversations/{conversation['id']}").json()["messages"]
    assert messages[0]["content"] == question


def test_authentication_fails_closed(monkeypatch):
    reset_db()
    app.state.disable_auth = False
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client.apps.googleusercontent.com")
    monkeypatch.setenv("ALLOWED_EMAILS", "allowed@example.com")
    try:
        assert client.get("/api/v1/session").status_code == 401

        monkeypatch.setattr(auth.id_token, "verify_oauth2_token", lambda *_args: (_ for _ in ()).throw(ValueError("bad audience")))
        assert client.get("/api/v1/session", headers={"Authorization": "Bearer invalid"}).status_code == 401

        monkeypatch.setattr(auth.id_token, "verify_oauth2_token", lambda *_args: {"email": "allowed@example.com", "email_verified": False})
        assert client.get("/api/v1/session", headers={"Authorization": "Bearer token"}).status_code == 403

        monkeypatch.setattr(auth.id_token, "verify_oauth2_token", lambda *_args: {"email": "other@example.com", "email_verified": True})
        assert client.get("/api/v1/session", headers={"Authorization": "Bearer token"}).status_code == 403

        monkeypatch.setattr(auth.id_token, "verify_oauth2_token", lambda *_args: {"email": "allowed@example.com", "email_verified": True, "name": "Allowed Person", "given_name": "Allowed", "picture": "https://lh3.googleusercontent.com/avatar"})
        response = client.get("/api/v1/session", headers={"Authorization": "Bearer token"})
        assert response.status_code == 200
        assert response.json() == {"email": "allowed@example.com", "name": "Allowed Person", "given_name": "Allowed", "picture": "https://lh3.googleusercontent.com/avatar"}

        monkeypatch.delenv("GOOGLE_CLIENT_ID")
        assert client.get("/api/v1/session", headers={"Authorization": "Bearer token"}).status_code == 503
    finally:
        app.state.disable_auth = True


def test_browser_session_survives_google_token_expiry_and_logout(monkeypatch):
    reset_db()
    app.state.disable_auth = False
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client.apps.googleusercontent.com")
    monkeypatch.setenv("ALLOWED_EMAILS", "allowed@example.com")
    verify = lambda *_args: {"email": "allowed@example.com", "email_verified": True, "name": "Allowed Person"}
    monkeypatch.setattr(auth.id_token, "verify_oauth2_token", verify)
    try:
        with TestClient(app) as browser:
            before = int(time())
            response = browser.get("/api/v1/session", headers={"Authorization": "Bearer google-token"})
            after = int(time())
            assert response.status_code == 200
            cookie = SimpleCookie(response.headers["set-cookie"])[auth.SESSION_COOKIE]
            seven_days = 7 * 24 * 60 * 60
            assert cookie["httponly"] and cookie["samesite"] == "lax"
            assert int(cookie["max-age"]) == seven_days

            monkeypatch.setattr(auth.id_token, "verify_oauth2_token", lambda *_args: (_ for _ in ()).throw(ValueError("expired")))
            restored = browser.get("/api/v1/session")
            assert restored.status_code == 200
            assert "set-cookie" not in restored.headers
            with database.SessionLocal() as db:
                expires = db.scalars(select(models.BrowserSession.expires)).one()
                assert before + seven_days <= expires <= after + seven_days
            assert browser.get("/api/v1/dashboard").status_code == 200
            entry = {"recorded_on": "2026-09-28", "weight": 80}
            assert browser.post("/api/v1/bodyweight", json=entry, headers={"Origin": "https://attacker.example"}).status_code == 403
            assert browser.post("/api/v1/bodyweight", json=entry, headers={"Origin": "http://testserver"}).status_code == 200
            assert browser.post("/api/v1/session/logout", headers={"Origin": "http://testserver"}).status_code == 200
            assert browser.get("/api/v1/session").status_code == 401
    finally:
        app.state.disable_auth = True


def test_personal_data_is_isolated_between_allowlisted_users():
    reset_db()
    app.state.test_user_email = "alice@example.com"
    folder = client.post("/api/v1/folders", json={"name": "Alice"}).json()
    assert client.post("/api/v1/routines", json={"name": "Private standalone workout"}).status_code == 200
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Private"}).json()
    client.post("/api/v1/bodyweight", json={"recorded_on": str(date.today()), "weight": 70})

    app.state.test_user_email = "bob@example.com"
    try:
        assert client.get("/api/v1/folders").json() == []
        assert client.get("/api/v1/folders?include_unfiled=true").json() == []
        assert client.get("/api/v1/bodyweight").json() == []
        assert client.get("/api/v1/ai/conversations").json() == []
        assert client.delete(f"/api/v1/folders/{folder['id']}").status_code == 404
        assert client.get(f"/api/v1/ai/conversations/{conversation['id']}").status_code == 404
    finally:
        app.state.test_user_email = "test@example.com"


def test_request_size_and_rate_limit_responses_include_expected_metadata(monkeypatch):
    reset_db()
    too_large = client.post("/api/v1/folders", content=b"{}", headers={"Content-Length": "1048577"})
    assert too_large.status_code == 413

    monkeypatch.setattr(auth, "_rate_limit", lambda *_args, **_kwargs: 17)
    limited = client.get("/api/v1/folders")
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "17"


@pytest.mark.parametrize("operation", ["create", "update"])
def test_confirmed_ai_routine_without_folder_can_be_found_and_started(operation):
    reset_db()
    from app.tools import execute_tool
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Plan changes"}).json()
    exercise = client.get("/api/v1/exercises").json()[0]
    folder = client.post("/api/v1/folders", json={"name": "Training"}).json()
    args = {"routine": {"name": "AI Push", "exercises": [
        {"exercise_id": exercise["id"], "planned_sets": 3, "target_reps_min": 8, "target_reps_max": 12, "rest_seconds": 90},
    ]}, "summary": "Save a push routine"}
    if operation == "update":
        original = client.post("/api/v1/routines", json={"name": "Original", "exercises": args["routine"]["exercises"]}).json()
        args["routine_id"] = original["id"]
    result = execute_tool(f"propose_{operation}_routine", args, conversation["id"], None, "test@example.com")
    assert result["status"] == "pending"
    detail = client.get(f"/api/v1/ai/conversations/{conversation['id']}").json()
    assert detail["proposals"][0]["exercise_names_by_id"][str(exercise["id"])] == exercise["name"]
    folders_url = "/api/v1/folders?include_unfiled=true"
    assert all(routine["name"] != "AI Push" for group in client.get(folders_url).json() for routine in group["routines"])
    applied = client.post(f"/api/v1/ai/proposals/{result['proposal_id']}/confirm")
    assert applied.status_code == 200
    assert applied.json()["status"] == "applied"
    assert client.post(f"/api/v1/ai/proposals/{result['proposal_id']}/confirm").status_code == 200
    standalone, training = client.get(folders_url).json()
    assert training["id"] == folder["id"]
    assert standalone["id"] is None
    routine, = standalone["routines"]
    assert routine["name"] == "AI Push"
    assert routine["folder_id"] is None
    if operation == "update":
        assert routine["id"] == original["id"]
    assert client.get("/api/v1/folders").json() == [training]
    workout = client.post(f"/api/v1/routines/{routine['id']}/start")
    assert workout.status_code == 200
    assert workout.json()["routine_id"] == routine["id"]
    assert workout.json()["exercises"][0]["name"] == exercise["name"]
    assert len(workout.json()["exercises"][0]["sets"]) == 3


def test_ai_reject_and_stale_routine_proposal():
    reset_db()
    from app.tools import execute_tool
    exercise = client.get("/api/v1/exercises").json()[0]
    routine = client.post("/api/v1/routines", json={"name": "Original", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 3}]}).json()
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Changes"}).json()
    args = {"routine_id": routine["id"], "routine": {"name": "Revised", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 4}]}, "summary": "Increase volume"}
    rejected = execute_tool("propose_update_routine", args, conversation["id"], None, "test@example.com")
    assert client.post(f"/api/v1/ai/proposals/{rejected['proposal_id']}/reject").json()["status"] == "rejected"
    stale = execute_tool("propose_update_routine", args, conversation["id"], None, "test@example.com")
    client.put(f"/api/v1/routines/{routine['id']}", json={"name": "Manual edit", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 2}]})
    response = client.post(f"/api/v1/ai/proposals/{stale['proposal_id']}/confirm")
    assert response.status_code == 409
    assert "changed" in response.json()["detail"]


def test_ai_message_rejects_missing_configuration_and_concurrent_turn(monkeypatch):
    reset_db()
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Coach"}).json()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False); monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert client.post(f"/api/v1/ai/conversations/{conversation['id']}/messages", json={"content": "Review my plan"}).status_code == 503
    monkeypatch.setenv("GEMINI_API_KEY", "test"); monkeypatch.setenv("GEMINI_MODEL", "test-model")
    with database.SessionLocal() as db:
        item = db.get(models.AIConversation, conversation["id"]); item.status = "generating"; item.updated_at = datetime.utcnow(); db.commit()
    assert client.post(f"/api/v1/ai/conversations/{conversation['id']}/messages", json={"content": "Review my plan"}).status_code == 409


def test_planned_workout_override_is_date_specific_and_does_not_start_session():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    original = {"name": "Original", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 3, "target_reps": 8}]}
    routine = client.post("/api/v1/routines", json=original).json()
    changed = {"name": "Lighter day", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 2, "target_reps_min": 5, "target_reps_max": 7, "rest_seconds": 120, "target_weight": 20}]}
    url = f"/api/v1/calendar/2026-09-30/routine/{routine['id']}"
    assert client.put(url, json=changed).status_code == 200
    assert client.get("/api/v1/workouts/active").json() == []
    days = client.get("/api/v1/calendar?year=2026&month=9").json()["days"]
    selected = next(day for day in days if day["date"] == "2026-09-30")
    assert selected["routine_name"] == "Lighter day"
    assert selected["routine_override"]["exercises"][0]["rest_seconds"] == 120
    assert all(day["routine_override"] is None for day in days if day["date"] != "2026-09-30")
    started = client.post(f"/api/v1/routines/{routine['id']}/start?day=2026-09-30").json()
    assert started["name"] == "Lighter day"
    assert started["performed_on"] == "2026-09-30"
    assert len(started["exercises"][0]["sets"]) == 2
    assert started["exercises"][0]["sets"][0]["weight"] == 20
    normal = client.post(f"/api/v1/routines/{routine['id']}/start?day=2026-10-07").json()
    assert normal["name"] == "Original"
    assert len(normal["exercises"][0]["sets"]) == 3
    changed["exercises"] = []
    assert client.put(url, json=changed).status_code == 200
    assert client.post(f"/api/v1/routines/{routine['id']}/start?day=2026-09-30").json()["exercises"] == []


def test_import_shared_folder_preserves_all_days_and_rejects_partial_invalid_input():
    reset_db()
    day = {"version": 1, "name": "Push", "exercises": [{
        "name": "Bench press", "equipment": "Barbell", "planned_sets": 4,
        "target_reps_min": 6, "target_reps_max": 10, "rest_seconds": 120,
        "target_weight": 50,
    }]}
    payload = {"version": 1, "kind": "folder", "name": "Shared plan",
               "folder_name": "My plan", "routines": [day, {**day, "name": "Pull"}]}
    response = client.post("/api/v1/folders/import", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["saved"] is True
    folders = client.get("/api/v1/folders").json()
    folder = next(item for item in folders if item["id"] == body["folder_id"])
    assert folder["name"] == "My plan"
    assert [item["name"] for item in folder["routines"]] == ["Push", "Pull"]
    assert folder["routines"][0]["exercises"][0]["target_weight"] == 50
    invalid = {**day, "exercises": [{**day["exercises"][0], "planned_sets": -1}]}
    response = client.post("/api/v1/folders/import", json={**payload, "routines": [day, invalid]})
    assert response.status_code == 422
    assert len(client.get("/api/v1/folders").json()) == len(folders)


@pytest.mark.parametrize("environment,host,peer,origin,expected", [
    ("development", "localhost", "127.0.0.1", None, True),
    ("development", "127.0.0.1", "127.0.0.1", "http://localhost:5173", True),
    ("production", "localhost", "127.0.0.1", None, False),
    ("development", "workout.felixjohannessen.no", "127.0.0.1", None, False),
    ("development", "localhost", "192.168.1.20", None, False),
    ("development", "localhost", "127.0.0.1", "https://external.example", False),
])
def test_local_auth_bypass_is_limited_to_loopback_development(monkeypatch, environment, host, peer, origin, expected):
    monkeypatch.setattr(config, "APP_ENV", environment)
    headers = [(b"host", host.encode())]
    if origin:
        headers.append((b"origin", origin.encode()))
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/session",
                                   "scheme": "http", "server": (host, 8000),
                                   "client": (peer, 12345), "headers": headers, "query_string": b""})
    assert auth.is_local_development_request(request) is expected
    if expected:
        assert auth.authenticate_request(request)["email"] == "local@workout.local"


@pytest.mark.parametrize("current_linked", [True, False])
def test_last_weight_recovers_unlinked_history_across_routines(current_linked):
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    older = client.post("/api/v1/workouts", json={
        "name": "Other routine", "performed_on": "2026-10-18",
        "exercises": [{"name": f"  {exercise['name'].upper()}  ", "sets": [{"weight": 42.5, "reps": 8}]}],
    }).json()
    assert older["exercises"][0]["cached_exercise_id"] is None
    current = client.post("/api/v1/workouts/draft", json={"name": "Today's routine", "performed_on": "2026-10-19"}).json()
    item = {"name": exercise["name"], "sets": [{"weight": 90, "reps": 8}]}
    if current_linked:
        item["exercise_id"] = exercise["id"]
    client.patch(f"/api/v1/workouts/{current['id']}", json={**current, "exercises": [item]})
    batched = client.get(f"/api/v1/workouts/{current['id']}/exercise-progress").json()
    individual = client.get(f"/api/v1/exercises/{exercise['id']}/progress?exclude_workout_id={current['id']}").json()
    for result in [batched[str(exercise["id"])], individual]:
        assert [row["workout_id"] for row in result["sessions"]] == [older["id"]]
        assert result["sessions"][0]["sets"][0]["weight"] == 42.5


def test_last_weight_orders_same_day_sessions_and_excludes_other_exercise_ids():
    reset_db()
    exercise, other = client.get("/api/v1/exercises").json()[:2]
    ids = []
    for weight in [40, 47.5]:
        response = client.post("/api/v1/workouts", json={
            "name": f"Routine {weight}", "performed_on": "2026-10-18",
            "exercises": [{"exercise_id": exercise["id"], "sets": [{"weight": weight, "reps": 8}]}],
        }).json()
        ids.append(response["id"])
    # A different explicitly linked exercise must never match by display name.
    with database.SessionLocal() as db:
        foreign = models.Workout(name="Different exercise", performed_on=date(2026, 10, 19), completed=True)
        foreign.exercises = [models.WorkoutExercise(cached_exercise_id=other["id"], name=exercise["name"], position=0, sets=[models.WorkoutSet(weight=100, reps=8, position=0)])]
        db.add(foreign)
        db.commit()
    single = client.get(f"/api/v1/exercises/{exercise['id']}/progress").json()
    assert [row["workout_id"] for row in single["sessions"]] == ids[::-1]
    assert single["sessions"][0]["sets"][0]["weight"] == 47.5
    current = client.post("/api/v1/workouts/draft", json={"name": "New routine"}).json()
    client.patch(f"/api/v1/workouts/{current['id']}", json={**current, "exercises": [{"exercise_id": exercise["id"], "sets": []}]})
    batch = client.get(f"/api/v1/workouts/{current['id']}/exercise-progress").json()
    assert batch[str(exercise["id"])]["sessions"] == single["sessions"]


def test_ambiguous_unlinked_exercise_names_are_not_matched():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    with database.SessionLocal() as db:
        db.add(models.Exercise(name=exercise["name"], equipment="Different equipment"))
        db.commit()
    client.post("/api/v1/workouts", json={"name": "Legacy", "performed_on": "2026-10-18", "exercises": [{"name": exercise["name"], "sets": [{"weight": 80, "reps": 8}]}]})
    result = client.get(f"/api/v1/exercises/{exercise['id']}/progress").json()
    assert result["sessions"] == []


def test_substitute_search_ranks_exercises_for_the_same_muscle_first():
    reset_db()
    with Session(engine) as db:
        names = {"Lat pull-down": "Latissimus dorsi", "Shrug pull": "Trapezius", "Face pull": "Shoulders",
                 "Rear fly": "Shoulders", "Cable chest fly": "Pectoralis major"}
        for name, muscle in names.items():
            catalogue.store_exercise(db, name, "Cable", muscle)
        # Bench press (chest) and Seated row (lats) come from reset_db.
        bench_id, row_id = (db.scalar(select(models.Exercise.id).where(models.Exercise.name == name)) for name in ("Bench press", "Seated row"))
        db.commit()

    def search(query, related_to=None):
        params = {"q": query} | ({"related_to": related_to} if related_to else {})
        return [item["name"] for item in client.get("/api/v1/exercises", params=params).json() if item["name"] in names or item["name"] == "Seated row"]

    assert search("fly") == ["Rear fly", "Cable chest fly"]
    assert search("fly", bench_id) == ["Cable chest fly", "Rear fly"]
    # Same muscle, then the same muscle group, then the rest.
    assert search("pull") == ["Face pull", "Shrug pull", "Lat pull-down"]
    assert search("pull", row_id) == ["Lat pull-down", "Shrug pull", "Face pull"]
    # An exact name still comes first, and the replaced exercise is not offered.
    assert search("face pull", row_id)[0] == "Face pull"
    assert search("seated row") == ["Seated row"]
    assert search("seated row", row_id) == []
    assert search("pull", 999_999) == ["Face pull", "Shrug pull", "Lat pull-down"]


def test_cable_pushdown_aliases_share_search_and_progress_without_breaking_old_ids():
    reset_db()
    with Session(engine) as db:
        cable = catalogue.store_exercise(db, "Tricep Pushdown on Cable", "Cable machine", "Triceps", wger_id="cable-pushdown")
        short = catalogue.store_exercise(db, "Triceps Pushdown", "Cable machine", "Triceps", wger_id="short-pushdown")
        single_arm = catalogue.store_exercise(db, "Single-arm cable pushdown", "Cable machine", "Triceps", wger_id="single-arm-pushdown")
        cable_id, short_id, single_arm_id = cable.id, short.id, single_arm.id
        db.commit()

    for query in ["tricep push", "pushdown", "Tricep Pushdown on Cable", "Triceps Pushdown"]:
        exercises = client.get("/api/v1/exercises", params={"q": query}).json()
        assert [(item["id"], item["name"]) for item in exercises if item["id"] != single_arm_id] == [(short_id, "Tricep pushdown")]
    assert client.get("/api/v1/exercises", params={"q": "single-arm pushdown"}).json()[0]["id"] == single_arm_id
    custom = client.post("/api/v1/exercises/custom", json={"name": "Tricep pushdown on cable", "equipment": "Cable machine"})
    assert custom.json()["id"] == short_id

    sets = [{"weight": 20, "reps": 10}]
    logged = client.post("/api/v1/workouts", json={
        "name": "Arms", "performed_on": "2026-11-22", "exercises": [
            {"exercise_id": cable_id, "sets": sets},
            {"exercise_id": short_id, "sets": sets},
            {"name": "Tricep pushdown on cable", "sets": sets},
            {"exercise_id": single_arm_id, "sets": sets},
        ],
    }).json()
    assert [(item["cached_exercise_id"], item["name"]) for item in logged["exercises"]] == [
        (cable_id, "Tricep pushdown"), (short_id, "Tricep pushdown"), (None, "Tricep pushdown"),
        (single_arm_id, "Single-arm cable pushdown"),
    ]
    for exercise_id in [cable_id, short_id]:
        progress = client.get(f"/api/v1/exercises/{exercise_id}/progress").json()
        assert [(row["workout_id"], row["volume"]) for row in progress["sessions"]] == [(logged["id"], 600)]

    draft = client.post("/api/v1/workouts/draft", json={"name": "More arms", "performed_on": "2026-11-23"}).json()
    saved = client.patch(f"/api/v1/workouts/{draft['id']}", json={**draft, "exercises": [{"exercise_id": cable_id}]})
    assert saved.status_code == 200
    batch = client.get(f"/api/v1/workouts/{draft['id']}/exercise-progress").json()
    assert [row["volume"] for row in batch[str(cable_id)]["sessions"]] == [600]


def test_cancelling_a_workout_is_idempotent():
    reset_db()
    draft = client.post('/api/v1/workouts/draft', json={'name': 'Cancel retry'}).json()
    for _ in range(2):
        response = client.delete(f"/api/v1/workouts/{draft['id']}")
        assert response.status_code == 200
        assert response.json() == {"deleted": True, "saved": True}
    assert all(workout['id'] != draft['id'] for workout in client.get('/api/v1/workouts/active').json())


def test_calendar_move_preserves_override_and_only_moves_one_occurrence():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    content = {"name": "Upper", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 3}]}
    routine = client.post("/api/v1/routines", json=content).json()
    client.post("/api/v1/calendar/plan", json={"name": "Week", "starts_on": "2026-09-01", "days": [{"weekday": 2, "routine_id": routine["id"]}]})
    content["name"] = "Lighter day"
    assert client.put(f"/api/v1/calendar/2026-09-30/routine/{routine['id']}", json=content).status_code == 200
    assert client.post("/api/v1/calendar/move", json={"source": "2026-09-30", "target": "2026-10-01"}).status_code == 200
    september = client.get("/api/v1/calendar?year=2026&month=9").json()["days"]
    assert september[-1]["status"] == "empty"
    october = client.get("/api/v1/calendar?year=2026&month=10").json()["days"]
    assert october[0]["routine_override"]["name"] == "Lighter day"
    assert october[6]["routine_name"] == "Upper"
    assert client.post("/api/v1/calendar/move", json={"source": "2026-10-01", "target": "2026-10-07"}).status_code == 409
    assert client.post("/api/v1/calendar/move", json={"source": "2026-10-01", "target": "2026-09-30"}).status_code == 200
    assert client.get("/api/v1/calendar?year=2026&month=9").json()["days"][-1]["routine_name"] == "Lighter day"


def test_assign_calendar_workout_schedules_one_date_and_fills_cancelled_dates():
    reset_db()
    upper = client.post("/api/v1/routines", json={"name": "Upper"}).json()
    lower = client.post("/api/v1/routines", json={"name": "Lower"}).json()
    plan = client.post("/api/v1/calendar/plan", json={"name": "Week", "starts_on": "2026-09-01", "days": [
        {"weekday": 2, "routine_id": upper["id"]},
    ]}).json()
    selected = "/api/v1/calendar/2026-10-01/workout"
    lower_choice = {"routine_id": lower["id"]}
    assert client.put(selected, json=lower_choice).json() == {"saved": True}
    assert client.put(selected, json=lower_choice).json() == {"saved": True}
    assert client.put(selected, json={"routine_id": upper["id"]}).status_code == 409

    recurring = "/api/v1/calendar/2026-10-07"
    assert client.put(f"{recurring}/workout", json=lower_choice).status_code == 409
    assert client.delete(recurring).status_code == 200
    assert client.put(f"{recurring}/workout", json=lower_choice).status_code == 200

    month = client.get("/api/v1/calendar?year=2026&month=10", headers={"X-Jern-Today": "2026-10-01"}).json()
    days = {day["date"]: day for day in month["days"]}
    assert days["2026-10-01"]["status"] == "upcoming"
    assert days["2026-10-01"]["routine_id"] == lower["id"]
    assert days["2026-10-01"]["routine_override"] is None
    assert days["2026-10-07"]["routine_id"] == lower["id"]
    assert days["2026-10-08"]["status"] == "empty"
    assert days["2026-10-14"]["routine_id"] == upper["id"]
    assert month["plan"]["days"] == plan["days"]
    assert client.get("/api/v1/workouts/active").json() == []


def test_assign_calendar_workout_leaves_customized_and_logged_workouts_in_place():
    reset_db()
    routine = client.post("/api/v1/routines", json={"name": "Upper"}).json()
    day = "2026-10-01"
    assert client.put(f"/api/v1/calendar/{day}/routine/{routine['id']}", json={"name": "Lighter day"}).status_code == 200
    assert client.put(f"/api/v1/calendar/{day}/workout", json={"routine_id": routine["id"]}).status_code == 409
    logged = client.post("/api/v1/workouts", json={"name": "Logged", "performed_on": "2026-10-02", "exercises": []}).json()
    assert client.put("/api/v1/calendar/2026-10-02/workout", json={"routine_id": routine["id"]}).status_code == 409

    days = client.get("/api/v1/calendar?year=2026&month=10").json()["days"]
    assert days[0]["routine_name"] == "Lighter day"
    assert days[1]["workout_id"] == logged["id"]
    assert days[1]["routine_id"] is None


def test_assign_calendar_workout_on_date_left_by_deleted_routine():
    reset_db()
    routine = client.post("/api/v1/routines", json={"name": "Upper"}).json()
    day = date(2026, 10, 1)
    with database.SessionLocal() as db:
        db.add(models.CalendarAssignment(day=day, routine_id=routine["id"] + 1))
        db.commit()
    month = "/api/v1/calendar?year=2026&month=10"
    assert client.get(month).json()["days"][0]["status"] == "empty"
    assert client.put(f"/api/v1/calendar/{day}/workout", json={"routine_id": routine["id"]}).status_code == 200
    assert client.get(month).json()["days"][0]["routine_id"] == routine["id"]


def test_calendar_move_completed_workout_preserves_log():
    reset_db()
    started_at = datetime(2026, 10, 1, 12)
    completed_at = started_at + timedelta(seconds=123)
    with database.SessionLocal() as db:
        workout = models.Workout(name="Logged upper", performed_on=date(2026, 10, 1), completed=True,
                                      note="Keep this note", started_at=started_at, completed_at=completed_at)
        db.add(workout)
        db.commit()
        workout_id = workout.id
    assert client.post("/api/v1/calendar/move", json={"source": "2026-10-01", "target": "2026-10-02"}).status_code == 200
    with database.SessionLocal() as db:
        workout = db.get(models.Workout, workout_id)
        assert str(workout.performed_on) == "2026-10-02"
        assert workout.revision == 2
        assert workout.note == "Keep this note"
        assert workout.started_at == started_at
        assert workout.completed_at == completed_at
        assert workout.completed


def test_remove_calendar_occurrences_keeps_weekly_plan_and_routine():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    routine = client.post("/api/v1/routines", json={"name": "Upper", "exercises": [{"exercise_id": exercise["id"], "planned_sets": 3}]}).json()
    assert client.post("/api/v1/calendar/plan", json={"name": "Week", "starts_on": "2026-09-01", "days": [{"weekday": 2, "routine_id": routine["id"]}]}).status_code == 200
    for day in ["2026-09-30", "2026-10-07"]:
        assert client.delete(f"/api/v1/calendar/{day}").status_code == 200
        assert client.delete(f"/api/v1/calendar/{day}").status_code == 200
    assert client.get("/api/v1/calendar?year=2026&month=9").json()["days"][-1]["status"] == "empty"
    days = client.get("/api/v1/calendar?year=2026&month=10").json()["days"]
    assert days[6]["status"] == "empty"
    assert days[13]["routine_name"] == "Upper"
    assert client.get("/api/v1/calendar/plan").json()["days"][0]["routine_id"] == routine["id"]


def test_remove_completed_calendar_workout_suppresses_underlying_plan():
    reset_db()
    routine = client.post("/api/v1/routines", json={"name": "Upper", "exercises": []}).json()
    client.post("/api/v1/calendar/plan", json={"name": "Week", "starts_on": "2026-09-01", "days": [{"weekday": 2, "routine_id": routine["id"]}]})
    with database.SessionLocal() as db:
        workout = models.Workout(name="Done", performed_on=date(2026, 9, 30), completed=True)
        active = models.Workout(name="Active", performed_on=date(2026, 9, 30), completed=False)
        db.add_all([workout, active])
        db.commit()
        workout_id, active_id = workout.id, active.id
    assert client.delete(f"/api/v1/calendar/2026-09-29?workout_id={workout_id}").status_code == 409
    assert client.delete(f"/api/v1/calendar/2026-09-30?workout_id={workout_id}").status_code == 200
    assert client.get("/api/v1/calendar?year=2026&month=9").json()["days"][-1]["status"] == "empty"
    with database.SessionLocal() as db:
        assert db.get(models.Workout, workout_id) is None
        assert db.get(models.Workout, active_id) is not None


def test_set_types_flow_from_routine_to_workout_progress_and_coach_summary():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    folder = client.post("/api/v1/folders", json={"name": "Types"}).json()
    routine = client.post("/api/v1/routines", json={"name": "Arms", "folder_id": folder["id"], "exercises": [{
        "exercise_id": exercise["id"], "planned_sets": 4, "target_reps_min": 8, "target_reps_max": 12,
        "set_types": ["normal", "normal", "amrap", "drop", "failure", "normal"],
    }]}).json()
    # Types beyond the planned sets are dropped.
    assert routine["exercises"][0]["set_types"] == ["normal", "normal", "amrap", "drop"]
    draft = client.post(f"/api/v1/routines/{routine['id']}/start").json()
    started = draft["exercises"][0]
    assert [entry["set_type"] for entry in started["sets"]] == ["normal", "normal", "amrap", "drop"]
    assert (started["target_reps_min"], started["target_reps_max"]) == (8, 12)
    sets = [{"weight": 50, "reps": 12, "completed": True, "set_type": kind} for kind in ("normal", "normal", "amrap")]
    sets.append({"weight": 35, "reps": 10, "completed": True, "set_type": "drop"})
    sets.insert(0, {"weight": 20, "reps": 10, "completed": True, "is_warmup": True, "set_type": "failure"})
    saved = client.put(f"/api/v1/workouts/{draft['id']}", json={
        "revision": draft["revision"], "name": draft["name"], "performed_on": draft["performed_on"],
        "exercises": [{"exercise_id": exercise["id"], "target_reps_min": 8, "target_reps_max": 12, "sets": sets}],
    })
    assert saved.status_code == 200
    stored = saved.json()["exercises"][0]
    # A warm-up is never a drop, AMRAP or failure set.
    assert [entry["set_type"] for entry in stored["sets"]] == ["normal", "normal", "normal", "amrap", "drop"]
    assert stored["target_reps_max"] == 12
    progress = client.get(f"/api/v1/exercises/{exercise['id']}/progress").json()
    assert [entry["set_type"] for entry in progress["sessions"][0]["sets"]] == ["normal", "normal", "amrap", "drop"]
    conversation = client.post("/api/v1/ai/conversations", json={"title": "Coach"}).json()
    summary = chatBot.execute_tool("get_training_summary", {"days": 7}, conversation["id"], None, "test@example.com")
    assert summary["intensity_technique_sets"] == {"amrap": 1, "drop": 1}


def test_routine_rejects_a_first_drop_set_and_unknown_set_types():
    reset_db()
    exercise = client.get("/api/v1/exercises").json()[0]
    folder = client.post("/api/v1/folders", json={"name": "Types"}).json()
    def create(set_types):
        return client.post("/api/v1/routines", json={"name": "Arms", "folder_id": folder["id"], "exercises": [{
            "exercise_id": exercise["id"], "planned_sets": 3, "set_types": set_types}]})
    assert create(["drop", "normal"]).status_code == 422
    assert create(["rest-pause"]).status_code == 422
    plain = create(["normal", "normal"]).json()
    assert plain["exercises"][0]["set_types"] == []
