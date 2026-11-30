#!/usr/bin/env bash
# Refresh corpus/ from the Vintém and Balaio repositories.
#
# Usage: scripts/sync-corpus.sh [PORTFOLIO_DIR] [REF]
#   PORTFOLIO_DIR  directory holding the vintem/ and balaio/ checkouts (default: ..)
#   REF            git ref to read from (default: origin/main; run `git fetch` there first)
#
# Files are read from REF with `git show`, so the checkouts' working trees and current
# branches do not matter. Takes README.md and docs/adr/*.md (minus the ADR template) and
# records the commit each snapshot came from in corpus/manifest.json.
set -euo pipefail

portfolio_dir="${1:-..}"
ref="${2:-origin/main}"
root="$(cd "$(dirname "$0")/.." && pwd)"
corpus="$root/corpus"
manifest="{"
separator=""

for repo in vintem balaio; do
  src="$portfolio_dir/$repo"
  commit="$(git -C "$src" rev-parse "$ref")"
  rm -rf "${corpus:?}/$repo"
  mkdir -p "$corpus/$repo/adr"
  files=()
  while IFS= read -r path; do
    case "$path" in
      README.md) target="README.md" ;;
      docs/adr/0000-template.md) continue ;;
      docs/adr/*.md) target="adr/${path#docs/adr/}" ;;
      *) continue ;;
    esac
    git -C "$src" show "$commit:$path" > "$corpus/$repo/$target"
    files+=("\"$target\"")
  done < <(git -C "$src" ls-tree -r --name-only "$commit" -- README.md docs/adr)
  manifest+="$separator\"$repo\": {\"commit\": \"$commit\", \"files\": [$(IFS=,; echo "${files[*]}")]}"
  separator=", "
  echo "$repo: ${#files[@]} files from $commit"
done

echo "$manifest}" | python3 -m json.tool > "$corpus/manifest.json"
