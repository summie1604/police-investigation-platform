# Deployment, Operations, Backup & Restore

Target: one department server (or workstation) on a secured LAN. Nothing requires internet access at
runtime. Docker Compose is the supported path; a bare-metal path is described at the end.

## 1. Hardware

See `05-hardware-and-limitations.md`. Minimum for a small unit: 8 CPU cores, 32 GB RAM, 1 TB+ encrypted
evidence storage. Recommended: NVIDIA GPU with ≥ 8 GB VRAM (or Apple Silicon for workstation installs).

## 2. One-time preparation (on a machine with internet, then copy across)

1. Install Docker Engine + Compose plugin (and `nvidia-container-toolkit` for NVIDIA GPUs).
2. Build images: `cd deploy && GIT_SHA=$(git rev-parse --short=12 HEAD) docker compose build` (for NVIDIA add `--build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu121`).
   Pull `postgres:16-alpine`, `bluenviron/mediamtx:1.9.3`, `caddy:2.8.4-alpine`, optionally `ollama/ollama:0.23.2` (0.20 or later is needed for the Gemma 4 vision model).
   `docker compose build` builds two targets from `deploy/backend.Dockerfile`: the API and `worker-x3d` use `x3d`
   (adds the isolated X3D-M environment), every other worker uses the default target.
   For an air-gapped server: `docker save … | gzip > pip-images.tgz`, copy, `docker load`.
3. Prepare the models directory (`MODELS_DIR`, default `../models`):
   ```
   models/yolov8s.pt                                   # the benchmarked detector (PIP_YOLO_WEIGHTS; yolov8m is not benchmarked)
   models/x3d_m/x3d_m_best.pt                          # fight detection (pinned SHA-256; licence NOT cleared, docs/models.md)
   models/experimental/weapon/cctv_gun_detector.pt     # experimental firearm detector (pinned SHA-256)
   models/torch/hub/checkpoints/resnet50-11ad3fa6.pth  # torchvision ResNet50 IMAGENET1K_V2 weights
   ```
   The ResNet50 file is created by running once with internet:
   `python -c "import torchvision; torchvision.models.resnet50(weights='DEFAULT')"` and copying it from
   `~/.cache/torch/hub/checkpoints/`. Without it the appearance search falls back to the much weaker
   colour/edge histogram (the UI shows which backend produced each score).
4. Local LLM (optional): `docker compose --profile llm up -d ollama` then
   `docker compose exec ollama ollama pull qwen2.5:7b` (or copy an existing `~/.ollama/models`).

   Every model's licence status is in `docs/models.md`. In production a model whose licence is not cleared does not
   run until the approval is recorded in `PIP_APPROVED_MODELS` (`deploy/.env`). Without an approval for `yolo`, uploads
   are stored and hashed but not analysed, and the evidence shows why.
5. Check the deployment end to end with `deploy/smoke_test.sh` (section 4).

## 3. Configure

```bash
cd deploy
cp .env.example .env && chmod 600 .env
openssl rand -hex 32   # → POSTGRES_PASSWORD
openssl rand -hex 32   # → PIP_SECRET_KEY  (also encrypts stored camera credentials — back it up separately!)
```
Set `PIP_HOSTNAME` to the DNS name workstations will use, `PIP_DISPLAY_TIMEZONE` to the local IANA zone,
and `PIP_YOLO_WEIGHTS` to the model that fits your hardware.

**Evidence storage:** bind the `evidence` volume to an encrypted filesystem (LUKS on Linux, BitLocker on
Windows Server) or a NAS share mounted with encryption at rest. Example override in
`docker-compose.override.yml`:
```yaml
volumes:
  evidence: { driver: local, driver_opts: { type: none, o: bind, device: /srv/pip-evidence } }
```

## 4. Start / stop

```bash
docker compose up -d                       # start (migrations run automatically)
docker compose exec backend python -m scripts.create_admin admin "System Administrator"
docker compose ps                          # health
docker compose logs -f worker              # watch analysis jobs
docker compose stop                        # stop (jobs in progress are re-queued on restart via lease expiry)
docker compose down                        # stop and remove containers (volumes and evidence are kept)
```
Scale analysis: `docker compose up -d --scale worker=2` (one per GPU; on CPU-only hosts ≤ cores/8).

Camera work has its own workers (roadmap Phase 3):
- `worker-recorder` runs camera recordings only, up to `RECORDER_SLOTS` at once (default 4). A recording never waits
  behind evidence analysis. On `docker compose stop` it finalises and saves what each recording captured (custody stop
  reason `worker_shutdown`); `stop_grace_period` is 75 s for that.
- `worker-live` runs live camera analysis only.
- The standard `worker` no longer takes either.

Smoke test (run before first use and after every upgrade): `deploy/smoke_test.sh <short clip.mp4> [models_dir]`.
It builds the images, starts an isolated throwaway project (`pip-smoke`), uploads the clip through the normal upload
path and passes only if every job succeeds and fight detection completes. It then removes that project and its volumes.

TLS: Caddy issues a certificate from its internal CA. Distribute
`caddy_data:/data/caddy/pki/authorities/local/root.crt` to workstations via group policy, or replace
`tls internal` in `Caddyfile` with the department CA certificate and key.

Firewall: allow 443/tcp from investigator VLANs only; MediaMTX must reach cameras on 554/tcp; nothing else
inbound. The database, API and gateway are not published to the host network.

## 5. Cameras (RTSP)

Register cameras in **Live Cameras**. The backend stores the RTSP URL encrypted, creates an on-demand
MediaMTX path through the MediaMTX API, and browsers watch through `/live/<path>/whep` with a 10-minute
token. Recording writes a new evidence item (stream copy, SHA-256, custody entry with the authorisation
reference). Live analysis stores events only (server clock), never footage.

## 6. Backups

```bash
deploy/backup.sh /mnt/backup                     # Compose deployment
age -r <recipient-public-key> -o pip-backup-<ts>.tar.age <(tar -C /mnt/backup -cf - pip-backup-<ts>)
```
The backup contains `db.dump`, `evidence.tar`, `evidence_index.tsv`, and `MANIFEST.sha256`. Schedule
nightly (cron/systemd timer) and copy off-site encrypted. **Back up `.env` (especially `PIP_SECRET_KEY`)
separately** — without it stored camera passwords cannot be decrypted (evidence is unaffected).

Also schedule a weekly integrity sweep: `docker compose exec backend python -m scripts.verify_evidence`
(each check is written to the custody log; exit code 1 on any mismatch).

**Audit chain anchors.** The audit log is hash-chained inside the database, so editing or deleting a row is
detected; but someone with database write access could rewrite the whole chain consistently. The standard worker
therefore appends the chain head (entry id + hash) every 15 minutes to `AUDIT_ANCHOR_DIR/audit-anchors.jsonl`, which
must live **outside** the database volume (backup media, a NAS share, or append-only/WORM storage) and be writable
by uid 10001. *System Settings → Verify audit log* (`POST /api/audit/verify`) checks the chain and that every
anchored entry still exists with the anchored hash. Each report PDF also prints the chain head at generation.

## 7. Restore (tested)

```bash
docker compose up -d db && docker compose run --rm backend alembic upgrade head   # fresh deployment
deploy/restore.sh /mnt/backup/pip-backup-<ts>
```
`restore.sh` checks the manifest, **refuses to run if the target already holds evidence**, restores the
database and the evidence store, then re-hashes every original against the database. The audit log's
hash chain can be checked afterwards in System Settings → "Verify audit-log hash chain".

## 8. Retention

Evidence is never deleted by the application (`retention_hold` defaults to true). Disposal at the end of
a retention period is an administrative, out-of-band procedure: export the case report, record the
disposal decision as a case note, then remove files and rows under a documented authority. A disposal
workflow inside the application is listed as future work.

## 9. Upgrades

`git pull` (or copy new release) → `docker compose build` → `deploy/backup.sh` → `docker compose up -d`.
Migrations run on backend start (`alembic upgrade head`).

## 10. Bare-metal / development

```bash
cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements.lock.txt
export PIP_DATABASE_URL=postgresql+psycopg://pip:...@localhost:5432/pip PIP_EVIDENCE_ROOT=/srv/pip-evidence \
       PIP_SECRET_KEY=... PIP_YOLO_MODEL=/srv/models/yolov8m.pt PIP_COOKIE_SECURE=false   # false only for http dev
alembic upgrade head && python -m scripts.create_admin admin "System Administrator"
uvicorn app.main:app --port 8000 & python -m worker.runner &
cd ../frontend && npm ci && npm run dev        # http://localhost:5173 (proxies /api)
```
Tests: start a PostgreSQL 16 (e.g. `docker run -d --name pip-test-db -e POSTGRES_USER=pip
-e POSTGRES_PASSWORD=pip_test_only -e POSTGRES_DB=pip_test -p 127.0.0.1:55432:5432 postgres:16-alpine`),
then `cd backend && .venv/bin/python -m pytest -q`. RTSP tests run when an RTSP server (MediaMTX) listens on
`PIP_TEST_RTSP_BASE` (default `rtsp://127.0.0.1:58554`).
