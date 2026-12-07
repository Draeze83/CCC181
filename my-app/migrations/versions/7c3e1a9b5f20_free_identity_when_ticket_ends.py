"""free student ID and email when a ticket ends

Revision ID: 7c3e1a9b5f20
Revises: 469dac79e596
Create Date: 2026-12-07 10:00:00.000000

A student's ID and email are cleared when their ticket ends, so they can join
again. Downgrade fails if any student has been freed: the cleared emails
cannot be recovered, and the old schema needs them.

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7c3e1a9b5f20'
down_revision = '469dac79e596'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('email', existing_type=sa.String(length=120), nullable=True)
        batch_op.drop_constraint('ck_users_student_has_id', type_='check')
        batch_op.create_check_constraint(
            'ck_users_student_identity', "role = 'staff' OR (student_id IS NULL) = (email IS NULL)")
        batch_op.create_check_constraint(
            'ck_users_staff_has_email', "role = 'student' OR email IS NOT NULL")

    # Students whose tickets have all ended get their ID and email back
    op.execute("""
        UPDATE users SET student_id = NULL, email = NULL
        WHERE role = 'student'
          AND NOT EXISTS (SELECT 1 FROM tickets
                          WHERE tickets.user_id = users.id
                            AND tickets.status IN ('waiting', 'called'))
    """)


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_constraint('ck_users_staff_has_email', type_='check')
        batch_op.drop_constraint('ck_users_student_identity', type_='check')
        batch_op.create_check_constraint(
            'ck_users_student_has_id', "role = 'staff' OR student_id IS NOT NULL")
        batch_op.alter_column('email', existing_type=sa.String(length=120), nullable=False)
