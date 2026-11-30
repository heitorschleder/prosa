#!/usr/bin/env bash
# Turns a recorded demo video (Playwright .webm) into a looping GIF for the README.
#
# Usage: scripts/demo-gif.sh <input video> <output.gif> [width=960] [fps=10]
# Exit codes: 2 bad usage or missing input, 3 ffmpeg not installed.
set -euo pipefail

if [ $# -lt 2 ]; then
  echo "usage: $0 <input video> <output.gif> [width=960] [fps=10]" >&2
  exit 2
fi
input="$1" output="$2" width="${3:-960}" fps="${4:-10}"

if [ ! -f "$input" ]; then
  echo "input not found: $input" >&2
  exit 2
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg is required (macOS: brew install ffmpeg; Debian/Ubuntu: apt install ffmpeg)" >&2
  exit 3
fi

mkdir -p "$(dirname "$output")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Two passes: build a palette from the frames that change (stats_mode=diff keeps UI text crisp),
# then map the frames to it, redrawing only the changed rectangle of each frame to keep the file small.
filters="fps=${fps},scale=${width}:-1:flags=lanczos"
ffmpeg -loglevel error -y -i "$input" -vf "${filters},palettegen=stats_mode=diff" "$work/palette.png"
ffmpeg -loglevel error -y -i "$input" -i "$work/palette.png" \
  -lavfi "${filters} [x]; [x][1:v] paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
  -loop 0 "$output"
