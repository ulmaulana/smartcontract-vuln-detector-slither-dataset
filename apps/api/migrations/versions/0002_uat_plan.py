"""Freeze UAT participants and scenarios per application version."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "uat_plans",
        sa.Column("recorder_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("participants", postgresql.JSONB(), nullable=False),
        sa.Column("scenarios", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["recorder_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("recorder_id", "version"),
    )
    op.drop_constraint("uq_uat_review", "uat_reviews", type_="unique")
    op.create_unique_constraint(
        "uq_uat_scoped_review", "uat_reviews", ["recorder_id", "participant", "version", "scenario"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_uat_scoped_review", "uat_reviews", type_="unique")
    op.create_unique_constraint("uq_uat_review", "uat_reviews", ["participant", "version", "scenario"])
    op.drop_table("uat_plans")
