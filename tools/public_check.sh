#!/bin/bash
# Fails if personal words from ~/.config/steezy/private_words appear in a repo meant to be shared.
#   tools/public_check.sh          check every tracked file in the current repo
#   tools/public_check.sh --staged  check only the lines being added (used by the pre-commit hook)
#   tools/public_check.sh --install install it as this repo's pre-commit hook
WORDS="${STEEZY_PRIVATE_WORDS:-$HOME/.config/steezy/private_words}"
[ -f "$WORDS" ] || { echo "public_check: no word list at $WORDS (skipping)"; exit 0; }
PAT=$(grep -v '^\s*#' "$WORDS" | grep -v '^\s*$' | paste -sd'|' -)
[ -n "$PAT" ] || exit 0
case "$1" in
  --install)
    hook="$(git rev-parse --git-dir)/hooks/pre-commit"
    printf '#!/bin/bash\nexec "%s" --staged\n' "$(cd "$(dirname "$0")" && pwd)/public_check.sh" > "$hook"
    chmod +x "$hook"; echo "installed $hook"; exit 0 ;;
  --staged) hits=$(git diff --cached -U0 --no-color | grep -E '^\+[^+]' | grep -i -E "$PAT") ;;
  *) hits=$(git grep -n -I -i -E "$PAT") ;;
esac
if [ -n "$hits" ]; then
  echo "public_check: personal words found:"; echo "$hits" | cut -c1-160 | head -40
  echo "(total $(echo "$hits" | wc -l | tr -d ' ') lines)"; exit 1
fi
echo "public_check: clean"
