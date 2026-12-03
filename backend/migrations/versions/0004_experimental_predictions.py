"""experimental model runs and predictions (MoViNet), stored apart from events; predictions append-only

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "experimental_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.id"), nullable=False, index=True),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False, index=True),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id")),
        sa.Column("detector", sa.String(40), nullable=False),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("model_version", sa.String(200), nullable=False),
        sa.Column("weights_sha256", sa.String(64), nullable=False),
        sa.Column("runtime", sa.String(100)),
        sa.Column("config", JSON, nullable=False),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("windows_planned", sa.Integer()),
        sa.Column("windows_scored", sa.Integer(), nullable=False),
        sa.Column("windows_unscored", sa.Integer(), nullable=False),
        sa.Column("inference_seconds", sa.Float()),
        sa.Column("wall_seconds", sa.Float()),
        sa.Column("experimental", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "experimental_predictions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("experimental_runs.id"), nullable=False, index=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.id"), nullable=False, index=True),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False, index=True),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("model_version", sa.String(200), nullable=False),
        sa.Column("weights_sha256", sa.String(64), nullable=False),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("window_index", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.Float(), nullable=False),
        sa.Column("window_end", sa.Float(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("fight_score", sa.Float()),
        sa.Column("class_scores", JSON),
        sa.Column("predicted_class", sa.String(20)),
        sa.Column("flagged", sa.Boolean(), nullable=False),
        sa.Column("inference_ms", sa.Float()),
        sa.Column("frames_used", sa.Integer(), nullable=False),
        sa.Column("damaged_frames", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(300)),
        sa.Column("experimental", sa.Boolean(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_exp_pred_run_start", "experimental_predictions", ["run_id", "window_start"])
    if op.get_bind().dialect.name == "postgresql":  # predictions are results: never edited, never deleted
        op.execute("CREATE TRIGGER experimental_predictions_append_only BEFORE UPDATE OR DELETE ON "
                   "experimental_predictions FOR EACH ROW EXECUTE FUNCTION pip_forbid_modify();")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS experimental_predictions_append_only ON experimental_predictions;")
    op.drop_index("ix_exp_pred_run_start", "experimental_predictions")
    op.drop_table("experimental_predictions")
    op.drop_table("experimental_runs")
