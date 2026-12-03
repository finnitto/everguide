"""Add business accounts, sessions and branch-scoped access grants."""
from alembic import op
import sqlalchemy as sa

revision = "0026_business_accounts"
down_revision = "0025_provider_access_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("business_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_business_accounts_email", "business_accounts", ["email"], unique=True)
    op.create_table("business_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("business_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_business_sessions_account_id", "business_sessions", ["account_id"])
    op.create_index("ix_business_sessions_token_hash", "business_sessions", ["token_hash"], unique=True)
    op.create_table("business_listing_access",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("business_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("granted_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "branch_id", name="uq_business_listing_access"))
    op.create_index("ix_business_listing_access_account_id", "business_listing_access", ["account_id"])
    op.create_index("ix_business_listing_access_branch_id", "business_listing_access", ["branch_id"])
    op.add_column("provider_access_requests", sa.Column("account_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_access_request_business_account", "provider_access_requests", "business_accounts", ["account_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_provider_access_requests_account_id", "provider_access_requests", ["account_id"])


def downgrade():
    op.drop_index("ix_provider_access_requests_account_id", table_name="provider_access_requests")
    op.drop_constraint("fk_access_request_business_account", "provider_access_requests", type_="foreignkey")
    op.drop_column("provider_access_requests", "account_id")
    op.drop_table("business_listing_access")
    op.drop_table("business_sessions")
    op.drop_table("business_accounts")
