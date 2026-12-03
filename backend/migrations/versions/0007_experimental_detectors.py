"""Experimental theft / weapon / vehicle break-in detectors (docs/20): one shared set of tables, every row tagged
with its detector. Detections and reviews are append-only; a trigger rejects a review whose detector differs from its
detection's. No existing table is touched (X3D-M's x3d_runs / x3d_predictions / fight_labels stay as they are).

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
DETECTORS = ("vehicle_interaction", "weapon", "theft")
CHECK = "detector IN (" + ", ".join(f"'{d}'" for d in DETECTORS) + ")"
APPEND_ONLY = ("detector_detections", "detector_reviews")


def _common():
    return [sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("detector", sa.String(32), nullable=False, index=True),
            sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.id"), nullable=False, index=True)]


def upgrade() -> None:
    op.create_table(
        "detector_runs", *_common(),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False, index=True),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("model_version", sa.String(200), nullable=False),
        sa.Column("weights_sha256", sa.String(64)),
        sa.Column("config", JSON, nullable=False),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("vision_model", sa.String(100)),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("detections_count", sa.Integer(), nullable=False),
        sa.Column("stats", JSON),
        sa.Column("experimental", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(CHECK, name="ck_detector_runs_detector"),
    )
    op.create_table(
        "detector_detections", *_common(),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("detector_runs.id"), nullable=False, index=True),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("evidence_items.id"), nullable=False),
        sa.Column("recording_id", sa.Uuid(), sa.ForeignKey("recordings.id"), nullable=False, index=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("media_start", sa.Float(), nullable=False),
        sa.Column("media_end", sa.Float(), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("score", sa.Float()),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("track_ids", JSON, nullable=False),
        sa.Column("cues", JSON, nullable=False),
        sa.Column("frame_times", JSON, nullable=False),
        sa.Column("boxes", JSON),
        sa.Column("vision", JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(CHECK, name="ck_detector_detections_detector"),
    )
    op.create_table(
        "detector_reviews", *_common(),
        sa.Column("detection_id", sa.Uuid(), sa.ForeignKey("detector_detections.id"), nullable=False, index=True),
        sa.Column("decision", sa.String(30), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("snapshot", JSON, nullable=False),
        sa.Column("supersedes_id", sa.Uuid(), sa.ForeignKey("detector_reviews.id")),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(CHECK, name="ck_detector_reviews_detector"),
    )
    if op.get_bind().dialect.name == "postgresql":
        for t in APPEND_ONLY:
            op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
                       f"FOR EACH ROW EXECUTE FUNCTION pip_forbid_modify();")
        # a detection's run and a review's detection must belong to the same detector
        op.execute("""
            CREATE FUNCTION pip_detector_match() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE other text;
            BEGIN
              IF TG_TABLE_NAME = 'detector_detections' THEN
                SELECT detector INTO other FROM detector_runs WHERE id = NEW.run_id;
              ELSE
                SELECT detector INTO other FROM detector_detections WHERE id = NEW.detection_id;
              END IF;
              IF other IS DISTINCT FROM NEW.detector THEN
                RAISE EXCEPTION 'detector mismatch: % row for a % parent', NEW.detector, other;
              END IF;
              RETURN NEW;
            END $$;""")
        for t in APPEND_ONLY:
            op.execute(f"CREATE TRIGGER {t}_detector_match BEFORE INSERT ON {t} "
                       f"FOR EACH ROW EXECUTE FUNCTION pip_detector_match();")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for t in APPEND_ONLY:
            op.execute(f"DROP TRIGGER IF EXISTS {t}_detector_match ON {t};")
            op.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t};")
        op.execute("DROP FUNCTION IF EXISTS pip_detector_match();")
    op.drop_table("detector_reviews")
    op.drop_table("detector_detections")
    op.drop_table("detector_runs")
