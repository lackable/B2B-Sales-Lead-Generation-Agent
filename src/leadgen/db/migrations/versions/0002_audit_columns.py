"""add updated_at / updated_by to the auth tables

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30 19:45:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUDITED_TABLES = ('users', 'auth_sessions', 'auth_events')


def upgrade() -> None:
    # Existing rows get updated_at = created_at: add nullable, backfill, then tighten.
    for table in ('auth_sessions', 'auth_events'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('updated_at', sa.DateTime(), nullable=True))
        op.execute(f'UPDATE {table} SET updated_at = created_at')
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column('updated_at', existing_type=sa.DateTime(), nullable=False)

    for table in AUDITED_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('updated_by', sa.String(length=36), nullable=True))
            batch_op.create_foreign_key(
                batch_op.f(f'fk_{table}_updated_by_users'), 'users', ['updated_by'], ['id'], ondelete='SET NULL'
            )


def downgrade() -> None:
    for table in reversed(AUDITED_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(batch_op.f(f'fk_{table}_updated_by_users'), type_='foreignkey')
            batch_op.drop_column('updated_by')

    for table in ('auth_events', 'auth_sessions'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('updated_at')
