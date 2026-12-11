"""Store approved candidate corrections separately from the Overture payload."""
from alembic import op
import sqlalchemy as sa

revision = "0030_overture_corrections"
down_revision = "0029_price_review_archives"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("overture_candidates", sa.Column("approved_corrections", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("overture_candidates", "approved_corrections")
