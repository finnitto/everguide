"""Add reviewer-verified, single-use business account recovery."""
from alembic import op
import sqlalchemy as sa

revision = "0027_business_recovery"
down_revision = "0026_business_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("business_recoveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("business_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_business_recoveries_account_id", "business_recoveries", ["account_id"])
    op.create_index("ix_business_recoveries_status", "business_recoveries", ["status"])


def downgrade():
    op.drop_table("business_recoveries")
