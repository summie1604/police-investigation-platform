"""Freeze fight corroboration per X3D-M run (roadmap Phase 2: forensic reproducibility).

x3d_runs.corroboration = {"rule": <rule in force when the run was created>, "incidents": {key: {passed, measures,
observations}} | null, "frozen_at": iso | null, "backfilled": bool}. Before this, the rule was read from the
current setting on every read, so changing the setting changed what earlier runs showed.

Existing runs get the setting in force now, marked "backfilled": true (the rule at their creation was not recorded).
Their incident measurements are frozen by scripts/freeze_corroboration.py, which is safe to run repeatedly.

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("x3d_runs", sa.Column("corroboration", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
                                        nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            UPDATE x3d_runs SET corroboration = jsonb_build_object(
                'rule', COALESCE((SELECT value->>'corroboration' FROM system_settings WHERE key = 'experimental_x3d'), 'none'),
                'incidents', NULL, 'frozen_at', NULL, 'backfilled', true)
             WHERE corroboration IS NULL""")


def downgrade() -> None:
    op.drop_column("x3d_runs", "corroboration")
