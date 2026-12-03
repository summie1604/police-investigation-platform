"""Remove the experimental vehicle break-in ("car theft") detector (docs/22).

Deletes its admin setting and cancels any of its jobs or runs still waiting, so nothing tries to run it again.
Past runs, detections and reviews are KEPT: detections and reviews are append-only evidence-handling records
(docs/20) and are never deleted; the application no longer reads them. The detector CHECK constraints keep
'vehicle_interaction' so those historical rows stay valid. Normal vehicle detection and tracking are not affected.

Revision ID: 0008
Revises: 0007
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM system_settings WHERE key = 'experimental_vehicle'")
    op.execute("UPDATE jobs SET status = 'cancelled', message = 'vehicle break-in detector removed', "
               "finished_at = now() WHERE job_type = 'vehicle_interaction_analyse' AND status IN ('queued', 'running')")
    op.execute("UPDATE detector_runs SET status = 'cancelled', message = 'vehicle break-in detector removed', "
               "finished_at = now() WHERE detector = 'vehicle_interaction' AND status IN ('queued', 'running')")


def downgrade() -> None:
    pass   # the setting defaults to off when absent; cancelled work is not resumed
