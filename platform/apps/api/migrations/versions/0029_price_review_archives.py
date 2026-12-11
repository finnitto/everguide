"""Add an independent archive for price-review items."""
from alembic import op
import sqlalchemy as sa

revision = '0029_price_review_archives'
down_revision = '0028_candidate_review_archives'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('price_review_archives',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('pricing_evidence_id', sa.Integer(), sa.ForeignKey('pricing_evidence.id', ondelete='CASCADE'), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('actor', sa.String(120), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_price_review_archives_pricing_evidence_id', 'price_review_archives', ['pricing_evidence_id'], unique=True)


def downgrade():
    op.drop_index('ix_price_review_archives_pricing_evidence_id', table_name='price_review_archives')
    op.drop_table('price_review_archives')
