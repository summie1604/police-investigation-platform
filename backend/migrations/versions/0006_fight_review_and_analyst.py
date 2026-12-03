"""fight-detection investigator labels, AI Detection Analyst runs/findings/reviews, detection reports (docs/19).
MoViNet's tables from 0004 are intentionally kept (stored predictions preserved, no longer used).

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
APPEND_ONLY = ("fight_labels", "analyst_findings", "analyst_finding_reviews", "detection_reports")


def _ids():
    return [sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.id"), nullable=False, index=True)]


def upgrade() -> None:
    op.create_table(
        "fight_labels",
        sa.Column("id", sa.Uuid(), primary_key=True), *_ids(),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False, index=True),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("x3d_runs.id"), index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("decision", sa.String(30), nullable=False),
        sa.Column("media_start", sa.Float(), nullable=False),
        sa.Column("media_end", sa.Float(), nullable=False),
        sa.Column("model_snapshot", JSON, nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("supersedes_id", sa.Uuid(), sa.ForeignKey("fight_labels.id")),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "analyst_runs",
        sa.Column("id", sa.Uuid(), primary_key=True), *_ids(),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False, index=True),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("x3d_run_id", sa.Uuid(), sa.ForeignKey("x3d_runs.id"), nullable=False, index=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("vision_model", sa.String(100)),
        sa.Column("config", JSON, nullable=False),
        sa.Column("footage_profile", JSON),
        sa.Column("labels_seen", sa.Integer(), nullable=False),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "analyst_findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("analyst_runs.id"), nullable=False, index=True), *_ids(),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("subject", sa.String(30), nullable=False),
        sa.Column("subject_label_id", sa.Uuid(), sa.ForeignKey("fight_labels.id")),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("evidence_status", sa.String(20), nullable=False),
        sa.Column("media_start", sa.Float(), nullable=False),
        sa.Column("media_end", sa.Float(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("support", JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "analyst_finding_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("finding_id", sa.Uuid(), sa.ForeignKey("analyst_findings.id"), nullable=False, index=True), *_ids(),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "detection_reports",
        sa.Column("id", sa.Uuid(), primary_key=True), *_ids(),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("content", JSON, nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("pdf_key", sa.String(500)),
        sa.Column("pdf_sha256", sa.String(64)),
        sa.Column("generated_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        for t in APPEND_ONLY:
            op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
                       f"FOR EACH ROW EXECUTE FUNCTION pip_forbid_modify();")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for t in APPEND_ONLY:
            op.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t};")
    for t in ("detection_reports", "analyst_finding_reviews", "analyst_findings", "analyst_runs", "fight_labels"):
        op.drop_table(t)
