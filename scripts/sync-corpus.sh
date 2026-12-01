#!/usr/bin/env bash
# Refresh corpus/ from the Vintém, Balaio and vintem-sdk repositories.
#
# Usage: scripts/sync-corpus.sh [PORTFOLIO_DIR] [REF]
#   PORTFOLIO_DIR  directory holding the vintem/, balaio/ and vintem-sdk/ checkouts (default: ..)
#   REF            git ref to read from (default: origin/main; run `git fetch` there first)
#
# Files are read from REF with `git show`, so the checkouts' working trees and current
# branches do not matter. Takes README.md, docs/adr/*.md (minus the ADR template), the
# Portuguese study guide docs/how-it-works.pt-BR.md and, from vintem, the OpenAPI document
# docs/openapi/payments.json. vintem-sdk lands under corpus/vintem/sdk/ (README and guide only),
# so the agent's product filter (vintem | balaio) covers it. corpus/manifest.json records, per
# repository, the commit read, the corpus directory written (target) and the files.
set -euo pipefail

portfolio_dir="${1:-..}"
ref="${2:-origin/main}"
root="$(cd "$(dirname "$0")/.." && pwd)"
corpus="$root/corpus"
manifest="{"
separator=""

rm -rf "${corpus:?}/vintem" "${corpus:?}/balaio"

for repo in vintem balaio vintem-sdk; do
  src="$portfolio_dir/$repo"
  commit="$(git -C "$src" rev-parse "$ref")"
  case "$repo" in
    vintem-sdk) target="vintem/sdk" ;;
    *) target="$repo" ;;
  esac
  files=()
  while IFS= read -r path; do
    case "$repo:$path" in
      *:README.md) out="README.md" ;;
      *:docs/how-it-works.pt-BR.md) out="how-it-works.pt-BR.md" ;;
      vintem:docs/openapi/payments.json) out="openapi/payments.json" ;;
      vintem-sdk:*) continue ;;
      *:docs/adr/0000-template.md) continue ;;
      *:docs/adr/*.md) out="adr/${path#docs/adr/}" ;;
      *) continue ;;
    esac
    mkdir -p "$(dirname "$corpus/$target/$out")"
    git -C "$src" show "$commit:$path" > "$corpus/$target/$out"
    files+=("\"$out\"")
  done < <(git -C "$src" ls-tree -r --name-only "$commit" -- README.md docs/adr docs/how-it-works.pt-BR.md docs/openapi/payments.json)
  manifest+="$separator\"$repo\": {\"commit\": \"$commit\", \"target\": \"$target\", \"files\": [$(IFS=,; echo "${files[*]}")]}"
  separator=", "
  echo "$repo: ${#files[@]} files from $commit into corpus/$target"
done

echo "$manifest}" | python3 -m json.tool > "$corpus/manifest.json"
