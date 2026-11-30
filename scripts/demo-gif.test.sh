#!/usr/bin/env bash
# Tests for demo-gif.sh. Needs ffmpeg and ffprobe. Run: bash scripts/demo-gif.test.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
script="$here/demo-gif.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
failures=0

fail() { echo "FAIL: $1"; failures=$((failures + 1)); }
pass() { echo "ok: $1"; }

ffmpeg -loglevel error -f lavfi -i testsrc=duration=2:size=1280x720:rate=25 -c:v libvpx -b:v 1M "$tmp/in.webm"

# Converts a video to a looping GIF of the requested width.
if bash "$script" "$tmp/in.webm" "$tmp/out.gif" 640 8 2>"$tmp/err"; then
  header="$(head -c 6 "$tmp/out.gif")"
  width="$(ffprobe -v error -select_streams v:0 -show_entries stream=width -of csv=p=0 "$tmp/out.gif")"
  [ "$header" = "GIF89a" ] && pass "writes a GIF" || fail "header is '$header', expected GIF89a"
  [ "$width" = "640" ] && pass "scales to the given width" || fail "width is '$width', expected 640"
else
  fail "conversion exited $?: $(cat "$tmp/err")"
fi

# Creates the output directory when it does not exist yet (a fresh clone has no docs/images).
if bash "$script" "$tmp/in.webm" "$tmp/new/dir/out.gif" 320 5 2>"$tmp/err" && [ -s "$tmp/new/dir/out.gif" ]; then
  pass "creates the output directory"
else
  fail "missing output directory: $(cat "$tmp/err")"
fi

# A missing input exits 2 and says so.
bash "$script" "$tmp/nope.webm" "$tmp/x.gif" 2>"$tmp/err"
code=$?
[ "$code" = "2" ] && grep -q "input not found" "$tmp/err" \
  && pass "missing input exits 2" || fail "missing input: exit $code, stderr '$(cat "$tmp/err")'"

# No ffmpeg on PATH exits 3 and says so.
mkdir "$tmp/bin"
for tool in bash dirname mktemp rm head cat; do ln -s "$(command -v "$tool")" "$tmp/bin/$tool"; done
PATH="$tmp/bin" "$tmp/bin/bash" "$script" "$tmp/in.webm" "$tmp/y.gif" 2>"$tmp/err"
code=$?
[ "$code" = "3" ] && grep -q "ffmpeg is required" "$tmp/err" \
  && pass "no ffmpeg exits 3" || fail "no ffmpeg: exit $code, stderr '$(cat "$tmp/err")'"

[ "$failures" = "0" ] && echo "all passed" || { echo "$failures failed"; exit 1; }
