#!/usr/bin/env bash
# Remove everything the agent generated for one feature, so you can run `generate` again
# from a clean state.
#
# Usage:
#   scripts/reset-feature.sh [feature] [--dry-run]
#   scripts/reset-feature.sh                  # resets add-todo
#   scripts/reset-feature.sh drag-n-drop --dry-run
#
# What it does, in the target repo (E2E_TARGET_REPO, default ../todo-list-playwright-lab):
#   - deletes e2e/<feature>.spec.ts
#   - deletes specs/<feature>/evidence/
#   - empties the "Verification Results" and "Evidences" sections of specs/<feature>/task.md
#     (everything above them is kept)
# and in this repo:
#   - deletes .e2e-gen/scratch/ (the explorer's app map)
set -euo pipefail

FEATURE="add-todo"
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) FEATURE="$arg" ;;
  esac
done

if [[ ! "$FEATURE" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
  echo "Invalid feature name: '$FEATURE' (use lowercase letters, digits and dashes)" >&2
  exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="$(cd "${E2E_TARGET_REPO:-$HERE/../todo-list-playwright-lab}" && pwd)"

SPEC="$TARGET/specs/$FEATURE/task.md"
TEST="$TARGET/e2e/$FEATURE.spec.ts"
EVIDENCE="$TARGET/specs/$FEATURE/evidence"
SCRATCH="$HERE/.e2e-gen/scratch"

if [[ ! -f "$SPEC" ]]; then
  echo "Spec not found: $SPEC" >&2
  exit 1
fi

run() {
  if [[ $DRY_RUN -eq 1 ]]; then echo "  [dry-run] $*"; else "$@"; fi
}

echo "Resetting feature '$FEATURE' in $TARGET"

for path in "$TEST" "$EVIDENCE" "$SCRATCH"; do
  if [[ -e "$path" ]]; then
    echo "- remove ${path#"$HERE/"}"
    run rm -rf "$path"
  else
    echo "- already gone: ${path#"$HERE/"}"
  fi
done

# Keep every line before the "**Verification Results:**" header, then write empty sections.
if ! grep -q '^\*\*Verification Results:\*\*' "$SPEC"; then
  echo "- no 'Verification Results' header in $SPEC; appending empty sections"
fi
echo "- empty the Verification Results and Evidences sections of specs/$FEATURE/task.md"
if [[ $DRY_RUN -eq 0 ]]; then
  tmp="$(mktemp)"
  awk '/^\*\*Verification Results:\*\*/ { exit } { print }' "$SPEC" > "$tmp"
  # drop trailing blank lines, then add the empty template
  sed -i '' -e :a -e '/^[[:space:]]*$/{$d;N;ba' -e '}' "$tmp"
  printf '\n**Verification Results:**\n\n- \n\n**Evidences:**\n\n- \n' >> "$tmp"
  mv "$tmp" "$SPEC"
fi

echo "Done. specs/$FEATURE/task.md is kept, but 'generate --text' won't reuse it (it would create $FEATURE-2)."
echo "To generate under the same name, delete specs/$FEATURE/ yourself first."
