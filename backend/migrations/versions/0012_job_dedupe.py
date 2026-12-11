"""At most one queued-or-running job per piece of work (roadmap Phase 3).

jobs.dedupe_key (e.g. "analyse_recording:<recording id>") with a PARTIAL unique index over queued and running jobs.
Before this, duplicates were prevented by reading all active jobs in Python first, so two requests arriving
together could both pass the check. Finished jobs keep their key but are outside the index, so work can be redone.

Existing queued or running jobs get their key here; if duplicates already exist, only the oldest is keyed.

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

KEYED = {  # job type -> payload field that identifies the work (detectors and X3D-M: per recording)
    "analyse_recording": "recording_id", "make_playback": "recording_id", "x3d_analyse": "recording_id",
    "weapon_analyse": "recording_id", "theft_analyse": "recording_id",
    "record_camera": "camera_id", "analyse_camera": "camera_id",
}


def upgrade() -> None:
    op.add_column("jobs", sa.Column("dedupe_key", sa.String(200), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        for jt, field in KEYED.items():
            op.execute(f"""
                UPDATE jobs SET dedupe_key = '{jt}:' || (payload->>'{field}')
                 WHERE id IN (SELECT id FROM (
                     SELECT id, row_number() OVER (PARTITION BY payload->>'{field}' ORDER BY created_at) AS n
                       FROM jobs WHERE job_type = '{jt}' AND status IN ('queued', 'running')
                        AND payload->>'{field}' IS NOT NULL) q WHERE q.n = 1)""")
        # detection_analysis jobs carry only the analyst run id; key them by that run's recording
        op.execute("""
            UPDATE jobs j SET dedupe_key = 'detection_analysis:' || q.recording_id
              FROM (SELECT j2.id, r.recording_id,
                           row_number() OVER (PARTITION BY r.recording_id ORDER BY j2.created_at) AS n
                      FROM jobs j2 JOIN analyst_runs r ON r.id::text = j2.payload->>'run_id'
                     WHERE j2.job_type = 'detection_analysis' AND j2.status IN ('queued', 'running')) q
             WHERE j.id = q.id AND q.n = 1""")
    op.create_index("ux_jobs_active_dedupe", "jobs", ["dedupe_key"], unique=True,
                    postgresql_where=sa.text("dedupe_key IS NOT NULL AND status IN ('queued', 'running')"))


def downgrade() -> None:
    op.drop_index("ux_jobs_active_dedupe", table_name="jobs")
    op.drop_column("jobs", "dedupe_key")
