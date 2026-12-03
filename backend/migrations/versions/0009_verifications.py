"""Second-stage visual verification (docs/23): one row per verification attempt of one detection.

A verification never changes the detection it checks: the original model output is frozen into `detector_snapshot`.
A row may move queued -> running -> completed/failed/cancelled; once it reaches a final status a trigger makes it
read-only, and rows are never deleted. Re-verifying creates a new row, so the full history is kept. A partial unique
index stops two active verifications of the same detection with the same model and prompt version.

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "verifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.id"), nullable=False, index=True),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("target_kind", sa.String(20), nullable=False),
        sa.Column("target_key", sa.String(200), nullable=False, index=True),
        sa.Column("x3d_run_id", sa.Uuid(), sa.ForeignKey("x3d_runs.id")),
        sa.Column("detection_id", sa.Uuid(), sa.ForeignKey("detector_detections.id")),
        sa.Column("detector_name", sa.String(200), nullable=False),
        sa.Column("detector_score", sa.Float()),
        sa.Column("detector_snapshot", JSON, nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("config", JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(30)),
        sa.Column("explanation", sa.Text()),
        sa.Column("frames", JSON),
        sa.Column("supporting_frames", JSON),
        sa.Column("observations", JSON),
        sa.Column("limitations", JSON),
        sa.Column("raw_response", sa.Text()),
        sa.Column("message", sa.Text()),
        sa.Column("latency_s", sa.Float()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id")),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("category IN ('fight', 'firearm', 'item_handling')", name="ck_verifications_category"),
        sa.CheckConstraint("target_kind IN ('x3d_incident', 'detection')", name="ck_verifications_target_kind"),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
                           name="ck_verifications_status"),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('corroborated', 'uncertain', 'not_supported', "
                           "'insufficient_evidence', 'verification_failed')", name="ck_verifications_outcome"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE UNIQUE INDEX uq_verifications_active ON verifications (target_key, model, prompt_version) "
                   "WHERE status IN ('queued', 'running')")
        op.execute("""
            CREATE FUNCTION pip_verification_final() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'verifications are never deleted';
                END IF;
                IF OLD.status IN ('completed', 'failed', 'cancelled') THEN
                    RAISE EXCEPTION 'a finished verification is read-only';
                END IF;
                IF NEW.detector_snapshot IS DISTINCT FROM OLD.detector_snapshot
                   OR NEW.target_key IS DISTINCT FROM OLD.target_key THEN
                    RAISE EXCEPTION 'the original detection snapshot is read-only';
                END IF;
                RETURN NEW;
            END $$;""")
        op.execute("CREATE TRIGGER verifications_final BEFORE UPDATE OR DELETE ON verifications "
                   "FOR EACH ROW EXECUTE FUNCTION pip_verification_final();")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS verifications_final ON verifications;")
        op.execute("DROP FUNCTION IF EXISTS pip_verification_final();")
    op.drop_table("verifications")
