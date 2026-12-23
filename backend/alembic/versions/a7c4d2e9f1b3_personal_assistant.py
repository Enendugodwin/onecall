"""personal assistant: government guides, inbound sms, caller memory

Revision ID: a7c4d2e9f1b3
Revises: fdd7fc04f4db
Create Date: 2026-12-23 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7c4d2e9f1b3'
down_revision: Union[str, Sequence[str], None] = 'fdd7fc04f4db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('callers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('saved_location_text', sa.String(length=240), nullable=True))
        batch_op.add_column(sa.Column('saved_lat', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('saved_lon', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('saved_location_updated_at', sa.DateTime(), nullable=True))

    op.create_table(
        'government_services',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('slug', sa.String(length=80), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('agency', sa.String(length=160), nullable=False),
        sa.Column('category', sa.String(length=40), nullable=False),
        sa.Column('aliases', sa.JSON(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('documents', sa.JSON(), nullable=False),
        sa.Column('steps', sa.JSON(), nullable=False),
        sa.Column('fee_note', sa.Text(), nullable=False),
        sa.Column('processing_note', sa.Text(), nullable=False),
        sa.Column('official_url', sa.String(length=240), nullable=False),
        sa.Column('official_phone', sa.String(length=40), nullable=True),
        sa.Column('source_note', sa.Text(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('government_services', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_government_services_slug'), ['slug'], unique=True)

    op.create_table(
        'sms_messages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('from_number', sa.String(length=40), nullable=False),
        sa.Column('to_number', sa.String(length=40), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('provider_message_sid', sa.String(length=80), nullable=True),
        sa.Column('call_id', sa.String(length=36), nullable=True),
        sa.Column('conversation_id', sa.String(length=36), nullable=True),
        sa.Column('media_count', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('sms_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sms_messages_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_from_number'), ['from_number'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_provider_message_sid'), ['provider_message_sid'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_call_id'), ['call_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_conversation_id'), ['conversation_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('sms_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sms_messages_conversation_id'))
        batch_op.drop_index(batch_op.f('ix_sms_messages_call_id'))
        batch_op.drop_index(batch_op.f('ix_sms_messages_provider_message_sid'))
        batch_op.drop_index(batch_op.f('ix_sms_messages_from_number'))
        batch_op.drop_index(batch_op.f('ix_sms_messages_created_at'))
    op.drop_table('sms_messages')

    with op.batch_alter_table('government_services', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_government_services_slug'))
    op.drop_table('government_services')

    with op.batch_alter_table('callers', schema=None) as batch_op:
        batch_op.drop_column('saved_location_updated_at')
        batch_op.drop_column('saved_lon')
        batch_op.drop_column('saved_lat')
        batch_op.drop_column('saved_location_text')
