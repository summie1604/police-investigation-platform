# CPU-only benchmark on the Windows production target (docs/25 §3.5). Same scripts, same clip subset, same metrics
# as benchmark/run_cpu.sh on the Mac, so the two can be compared directly.
#
# Prerequisites on the Windows server (CPU only, ~8 cores):
#   - the platform installed as in docs/03 (backend\.venv, backend\.venv-x3d, models in backend\models)
#   - PostgreSQL reachable; an EMPTY database named pip_cpubench migrated with:  backend\.venv\Scripts\alembic upgrade head
#   - the 23 clips listed in benchmark\cpu_subset.txt copied to a folder (pass it as -Videos)
#   - settings copied from benchmark\results\frozen_settings.json into pip_cpubench.system_settings
#
# Usage (PowerShell, from the repository root):
#   $env:PIP_DATABASE_URL = "postgresql+psycopg://USER:PASS@HOST:5432/pip_cpubench"
#   $env:PIP_SECRET_KEY   = "<any long random string>"
#   .\benchmark\run_cpu_windows.ps1 -Videos D:\bench\ucf
param([Parameter(Mandatory = $true)][string]$Videos)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $env:PIP_DATABASE_URL.EndsWith("/pip_cpubench")) { throw "PIP_DATABASE_URL must point at pip_cpubench" }
$env:PIP_YOLO_DEVICE = "cpu"; $env:PIP_X3D_DEVICE = "cpu"
$env:OMP_NUM_THREADS = "8"; $env:MKL_NUM_THREADS = "8"; $env:TORCH_NUM_THREADS = "8"
$env:PIP_EVIDENCE_ROOT = "$Root\.cpubenchdata\evidence"; $env:PIP_ENVIRONMENT = "development"
$env:PIP_YOLO_MODEL = "$Root\backend\models\yolov8s.pt"
$env:PIP_X3D_PYTHON = "$Root\backend\.venv-x3d\Scripts\python.exe"
New-Item -ItemType Directory -Force "$env:PIP_EVIDENCE_ROOT", "$Root\benchmark\logs" | Out-Null
$py = "$Root\backend\.venv\Scripts\python.exe"
$pids = @()
Push-Location "$Root\backend"
foreach ($t in @("standard", "x3d_analyse", "detection_analysis", "weapon_analyse", "theft_analyse", "verify_detection")) {
  $env:PIP_WORKER_JOB_TYPES = $(if ($t -eq "standard") { "" } else { $t })
  $p = Start-Process -FilePath $py -ArgumentList "-m", "worker.runner" -PassThru -NoNewWindow `
       -RedirectStandardOutput "$Root\benchmark\logs\cpubench_worker_$t.log" -RedirectStandardError "$Root\benchmark\logs\cpubench_worker_$t.err"
  "$t $($p.Id)" | Out-File -Append -Encoding ascii "$Root\benchmark\logs\cpubench_worker_pids.txt"
  $pids += $p.Id
}
Pop-Location
$subset = Get-Content "$Root\benchmark\cpu_subset.txt"
$rows = Import-Csv "$Root\benchmark\annotations.csv" | Where-Object { $subset -contains $_.video_id }
$rows | Export-Csv -NoTypeInformation "$Root\benchmark\cpu_subset.csv"
& $py "$Root\benchmark\run_pipeline.py" --manifest "$Root\benchmark\cpu_subset.csv" --videos $Videos `
  --out "$Root\benchmark\results_cpu_windows\runs" --case BENCH-CPU-WIN/2026-12 --timeout 14400
$pids | ForEach-Object { Stop-Process -Id $_ -ErrorAction SilentlyContinue }
Write-Host "Done. Score with: python benchmark\score_perf.py --runs benchmark\results_cpu_windows\runs"
