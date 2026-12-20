"""Bring a local development SQLite database up to date when the app starts.

Production runs the Alembic migrations in alembic/versions instead. This adds
columns that older local databases lack and normalizes stored muscle names.
"""
from __future__ import annotations

from sqlalchemy import select

from . import database
from .domain.muscles import EXERCISE_OVERRIDES, canonical_muscle, group_for, stored_secondary_muscles
from .models import Base, Exercise, WorkoutExercise


def upgrade_local_database() -> None:
    Base.metadata.create_all(database.engine)
    with database.engine.begin() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workouts)")}
        if "body_weight" not in columns:
            connection.exec_driver_sql("ALTER TABLE workouts ADD COLUMN body_weight FLOAT")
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
    with database.engine.begin() as connection:
        install_folder_guards(connection)
    # Lightweight backwards-compatible migration for existing local SQLite files.
    with database.engine.begin() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(routine_exercises)")}
        if "target_seconds" not in columns:
            connection.exec_driver_sql("ALTER TABLE routine_exercises ADD COLUMN target_seconds INTEGER")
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
        if "tracking" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN tracking VARCHAR(12)")
        if "substituted_from" not in workout_exercise_columns:
            connection.exec_driver_sql("ALTER TABLE workout_exercises ADD COLUMN substituted_from JSON")
        for column in ("target_reps_min", "target_reps_max"):
            if column not in workout_exercise_columns:
                connection.exec_driver_sql(f"ALTER TABLE workout_exercises ADD COLUMN {column} INTEGER")
        workout_set_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(workout_sets)")}
        if "calisthenics" not in workout_set_columns:
            connection.exec_driver_sql("ALTER TABLE workout_sets ADD COLUMN calisthenics JSON")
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
    with database.SessionLocal() as db:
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
