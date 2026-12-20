"""Keep workout weigh-ins, set adjustments and timed routine targets."""
from alembic import op
import sqlalchemy as sa

revision = "0015_calisthenics"
down_revision = "0014_set_types"
branch_labels = None
depends_on = None

COLUMNS = [
    ("workouts", "body_weight", sa.Float()),
    ("routine_exercises", "target_seconds", sa.Integer()),
    ("workout_exercises", "tracking", sa.String(12)),
    ("workout_sets", "calisthenics", sa.JSON()),
]


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, name, kind in COLUMNS:
        if name not in {column["name"] for column in inspector.get_columns(table)}:
            op.add_column(table, sa.Column(name, kind, nullable=True))


def downgrade():
    for table, name, _ in reversed(COLUMNS):
        op.drop_column(table, name)
