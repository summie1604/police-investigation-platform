#!/bin/sh
# CPU-only benchmark (docs/25 §3.5). Every model on the CPU (YOLO detection/tracking, X3D-M, PAWS), torch/OMP/MKL
# limited to 8 threads, isolated database pip_cpubench, a fixed stratified subset of the locked test clips
# (benchmark/cpu_subset.txt). Run it ALONE (no other benchmark or GPU job running) so timings are not distorted.
# This measures CPU-only performance on THIS machine; it is not the Windows x86 target (see run_cpu_windows.ps1).
# Usage: PIP_DATABASE_URL=<.../pip_cpubench> PIP_SECRET_KEY=<...> benchmark/run_cpu.sh
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export PIP_YOLO_DEVICE=cpu PIP_X3D_DEVICE=cpu OMP_NUM_THREADS=8 MKL_NUM_THREADS=8 TORCH_NUM_THREADS=8 \
       PYTORCH_MPS_DISABLE=1 PIP_EVIDENCE_ROOT="$ROOT/.cpubenchdata/evidence" PIP_ENVIRONMENT=development \
       PIP_YOLO_MODEL="$ROOT/backend/models/yolov8s.pt" PIP_ANALYST_OLLAMA_URL=http://127.0.0.1:11435
BENCH=cpubench "$ROOT/benchmark/start_bench_workers.sh"
head -1 "$ROOT/benchmark/annotations.csv" > "$ROOT/benchmark/cpu_subset.csv"
grep -F -f "$ROOT/benchmark/cpu_subset.txt" "$ROOT/benchmark/annotations.csv" >> "$ROOT/benchmark/cpu_subset.csv"
"$ROOT/backend/.venv/bin/python" "$ROOT/benchmark/run_pipeline.py" --manifest "$ROOT/benchmark/cpu_subset.csv" \
  --out "$ROOT/benchmark/results_cpu/runs" --case BENCH-CPU/2026-12 --timeout 14400
