"""Add independent enrichment and publication review archives."""
from alembic import op
import sqlalchemy as sa

revision = '0028_candidate_review_archives'
down_revision = '0027_business_recovery'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('candidate_review_archives',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('candidate_id', sa.Integer(), sa.ForeignKey('overture_candidates.id', ondelete='CASCADE'), nullable=False),
        sa.Column('queue', sa.String(24), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('actor', sa.String(120), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('candidate_id', 'queue', name='uq_candidate_review_archive_queue'))
    op.create_index('ix_candidate_review_archives_candidate_id', 'candidate_review_archives', ['candidate_id'])


def downgrade():
    op.drop_index('ix_candidate_review_archives_candidate_id', table_name='candidate_review_archives')
    op.drop_table('candidate_review_archives')
