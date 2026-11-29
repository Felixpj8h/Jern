"""Add set types and keep each workout exercise's rep range."""
from alembic import op
import sqlalchemy as sa

revision = "0014_set_types"
down_revision = "0013_set_completion"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    if "set_type" not in _columns("workout_sets"):
        op.add_column("workout_sets", sa.Column("set_type", sa.String(length=8), nullable=False, server_default="normal"))
    workout_exercise_columns = _columns("workout_exercises")
    for column in ("target_reps_min", "target_reps_max"):
        if column not in workout_exercise_columns:
            op.add_column("workout_exercises", sa.Column(column, sa.Integer(), nullable=True))
    if "set_types" not in _columns("routine_exercises"):
        op.add_column("routine_exercises", sa.Column("set_types", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("routine_exercises", "set_types")
    op.drop_column("workout_exercises", "target_reps_max")
    op.drop_column("workout_exercises", "target_reps_min")
    op.drop_column("workout_sets", "set_type")
