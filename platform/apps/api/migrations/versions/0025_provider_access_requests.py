"""Add category-neutral requests for provider access.

Requests alone grant no access to a listing and cannot publish a provider.
"""
from alembic import op
import sqlalchemy as sa

revision = "0025_provider_access_requests"
down_revision = "0024_pricing_option_groups"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "provider_access_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL")),
        sa.Column("service_category", sa.String(60), nullable=False),
        sa.Column("business_name", sa.String(240), nullable=False),
        sa.Column("contact_name", sa.String(240), nullable=False),
        sa.Column("contact_email", sa.String(254), nullable=False),
        sa.Column("contact_telephone", sa.String(40)),
        sa.Column("business_website", sa.String(500)),
        sa.Column("business_postcode", sa.String(12)),
        sa.Column("information", sa.Text()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("reviewer_id", sa.String(120)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_provider_access_requests_branch_id", "provider_access_requests", ["branch_id"])
    op.create_index("ix_provider_access_requests_status", "provider_access_requests", ["status"])


def downgrade():
    op.drop_index("ix_provider_access_requests_status", table_name="provider_access_requests")
    op.drop_index("ix_provider_access_requests_branch_id", table_name="provider_access_requests")
    op.drop_table("provider_access_requests")
