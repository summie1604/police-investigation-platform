"""Application settings. All secrets come from the environment; nothing is hardcoded."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PIP_", env_file=".env", extra="ignore")

    # --- core ---
    environment: str = "development"  # development | production | test
    display_timezone: str = "UTC"  # IANA zone used to interpret/display wall-clock times, e.g. Asia/Kolkata
    database_url: str = "postgresql+psycopg://pip:pip@localhost:5432/pip"
    secret_key: str = Field(default="", description="32+ random bytes, used to encrypt camera credentials")

    # --- storage ---
    evidence_root: Path = Path("./data/evidence")
    max_upload_bytes: int = 20 * 1024**3  # 20 GiB per file
    allowed_video_ext: tuple[str, ...] = (".mp4", ".mov", ".avi", ".mkv", ".m4v", ".ts", ".dav", ".h264", ".wmv")
    allowed_image_ext: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")
    allowed_document_ext: tuple[str, ...] = (".pdf", ".txt", ".csv", ".docx", ".xlsx", ".json", ".zip")

    # --- sessions / auth ---
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    cookie_secure: bool = True
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    min_password_length: int = 12

    # --- AI engine ---
    yolo_model: str = "models/yolov8s.pt"  # the benchmarked configuration (docs/26)
    yolo_confidence: float = 0.40
    yolo_device: str = "auto"  # auto | cpu | cuda | mps
    sample_fps: float = 5.0
    appearance_backend: str = "resnet50"  # resnet50 | histogram
    ffmpeg_binary: str = ""  # empty → PATH or bundled imageio-ffmpeg
    # EXPERIMENTAL (docs/18): X3D-M runs in an ISOLATED interpreter (pinned original versions), driven as a subprocess
    # by a worker started with PIP_WORKER_JOB_TYPES=x3d_analyse, only after an administrator enables `experimental_x3d`.
    x3d_python: str = ".venv-x3d/bin/python"
    x3d_weights: str = "models/x3d_m/x3d_m_best.pt"
    # Model licence approvals for production (app/model_licences.py, docs/models.md): "key:reference,key:reference"
    approved_models: str = ""
    # Audit chain anchors (roadmap Phase 2): a file OUTSIDE the database, ideally on backup / NAS / WORM storage.
    # Empty = no anchors. The standard worker appends the chain head every audit_anchor_minutes.
    audit_anchor_path: str = ""
    audit_anchor_minutes: int = 15
    # Camera recorder (worker/recorder.py): recordings run at the same time, and how long to wait on shutdown for
    # running recordings to finalise and be saved.
    recorder_slots: int = 4
    recorder_shutdown_grace_s: float = 60.0
    x3d_device: str = "auto"  # auto | cpu | mps | cuda: passed to x3d_infer.py (cpu for CPU-only benchmarks, docs/25)
    # Local vision model (gemma4:26b), used ONLY for second-stage firearm verification (docs/23; the analyst's own
    # descriptions are switched off). Reached ONLY on a local Ollama (localhost / the compose service); images never
    # go to the external LLM provider. Empty url = use ollama_url. The verification admin setting may name another
    # locally installed vision model.
    analyst_ollama_url: str = ""
    analyst_vision_model: str = "gemma4:26b"
    # Experimental weapon detector (docs/20, phase 2): PAWS firearm weights, copied in by hand and pinned by SHA-256.
    weapon_weights: str = "models/experimental/weapon/cctv_gun_detector.pt"

    # --- assistant / LLM ---
    llm_provider: str = "auto"  # none | ollama | external | auto (ollama if reachable else none)
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    external_llm_url: str = ""  # OpenAI-compatible endpoint, e.g. https://api.groq.com/openai/v1
    external_llm_model: str = ""
    external_llm_api_key: str = ""
    text_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # --- live video ---
    mediamtx_internal_url: str = "rtsp://mediamtx:8554"
    mediamtx_public_base: str = "/live"  # path where the proxy exposes MediaMTX WebRTC/HLS
    live_token_minutes: int = 10

    # --- worker ---
    job_lease_seconds: int = 300
    worker_poll_seconds: float = 2.0

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and len(s.secret_key) < 32:
        raise RuntimeError("PIP_SECRET_KEY must be set to at least 32 characters in production")
    return s
