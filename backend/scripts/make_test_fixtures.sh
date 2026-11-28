#!/usr/bin/env bash
# Regenerate the short test clips used by the test suite. They are NOT committed because they show
# identifiable people. Point the variables at your copies of the source videos.
#   SRC_CAM1/SRC_CAM2: two cameras covering the same scene at the same time (e.g. NewVis.AI-main/test/c1test.mp4, c2test.mp4)
#   SRC_STREET: any street CCTV clip with several people (used only by manual smoke tests)
set -euo pipefail
cd "$(dirname "$0")/.."
FF="${FFMPEG:-$(.venv/bin/python -c 'import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())')}"
OUT=tests/fixtures; mkdir -p "$OUT"
cut() { "$FF" -hide_banner -loglevel error -y -ss "$2" -i "$1" -t "$3" -vf scale=960:-2 -an -c:v libx264 -crf 26 "$4"; }
cut "${SRC_CAM1:?set SRC_CAM1}" 30 20 "$OUT/cam1_20s.mp4"
cut "${SRC_CAM2:?set SRC_CAM2}" 30 20 "$OUT/cam2_20s.mp4"
[ -n "${SRC_STREET:-}" ] && cut "$SRC_STREET" 60 25 "$OUT/street_25s.mp4"
shasum -a 256 "$OUT"/*.mp4
