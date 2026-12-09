"""Add isolated customer playground sessions without altering legacy data."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = 'a12b34c56d78'
down_revision = '271482240999'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('chat_sessions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('customer_id', sa.String(16), sa.ForeignKey('customers.id'), nullable=False),
        sa.Column('token_hash', sa.String(64), unique=True, nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('state', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False))
    op.create_index('ix_chat_sessions_expires_at', 'chat_sessions', ['expires_at'])


def downgrade():
    op.drop_table('chat_sessions')
