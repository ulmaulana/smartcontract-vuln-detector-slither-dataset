"""Track the live RAG stage so the UI can show real progress."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("explanations", sa.Column("stage", sa.String(length=32), nullable=True))
    op.add_column("explanations", sa.Column("stage_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("explanations", "stage_at")
    op.drop_column("explanations", "stage")
