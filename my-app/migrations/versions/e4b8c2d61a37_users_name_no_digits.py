"""names cannot contain digits

Revision ID: e4b8c2d61a37
Revises: 7c3e1a9b5f20
Create Date: 2026-12-09 10:00:00.000000

Upgrade fails if an existing user's name contains a digit: fix those names first.

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'e4b8c2d61a37'
down_revision = '7c3e1a9b5f20'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_check_constraint('ck_users_name_no_digits', "name !~ '[0-9]'")


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_constraint('ck_users_name_no_digits', type_='check')
