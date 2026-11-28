"""widen events.certainty (investigator_reported is 21 chars) and rename 'observed' → 'rule_based'

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as b:
        b.alter_column("certainty", type_=sa.String(24), existing_type=sa.String(16))
    op.execute("UPDATE events SET certainty = 'rule_based' WHERE certainty = 'observed'")


def downgrade() -> None:
    op.execute("UPDATE events SET certainty = 'observed' WHERE certainty = 'rule_based'")
    with op.batch_alter_table("events") as b:
        b.alter_column("certainty", type_=sa.String(16), existing_type=sa.String(24))
