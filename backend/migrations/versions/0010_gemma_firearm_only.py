"""Use the local vision model (gemma4:26b) ONLY for second-stage firearm verification (docs/23).

* verification setting: categories become {"firearm": ...}; the fight and item_handling switches are removed.
* queued or running fight / item_handling verifications are cancelled (finished rows are read-only and are KEPT:
  verifications are never deleted; the application no longer shows or uses them).
* vision descriptions are switched off in the AI Detection Analyst and the firearm and item-handling detectors.
  Descriptions they stored earlier are kept in the database but are no longer shown.

Revision ID: 0010
Revises: 0009
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("""
            UPDATE system_settings
               SET value = jsonb_set(value, '{categories}',
                       jsonb_build_object('firearm', COALESCE(value #> '{categories,firearm}', 'true'::jsonb)))
             WHERE key = 'verification'""")
        for key in ("detection_analyst", "experimental_weapon", "experimental_theft"):
            op.execute(f"""UPDATE system_settings SET value = jsonb_set(value, '{{vision_enabled}}', 'false'::jsonb)
                           WHERE key = '{key}'""")
    op.execute("""UPDATE verifications SET status = 'cancelled', finished_at = now(),
                         message = 'fight and item-handling verification were removed: firearm only (docs/23)'
                   WHERE category <> 'firearm' AND status IN ('queued', 'running')""")
    op.execute("""UPDATE jobs SET status = 'cancelled', message = 'fight and item-handling verification were removed'
                   WHERE job_type = 'verify_detection' AND status = 'queued'
                     AND payload->>'verification_id' IN (SELECT id::text FROM verifications WHERE category <> 'firearm')""")


def downgrade() -> None:
    pass   # the removed categories are not restored
