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
# Page scripts must still parse: one stray quote in a wording change once killed a whole UI.
if [ "$1" = "--staged" ]; then
  tmp=$(mktemp -d); files=()
  while IFS= read -r f; do
    case "$f" in *.min.js|*vendor*) continue ;; esac
    mkdir -p "$tmp/$(dirname "$f")"; git show ":$f" > "$tmp/$f" && files+=("$tmp/$f")
  done < <(git diff --cached --name-only --diff-filter=AM | grep -E '\.(html|js)$')
  if [ ${#files[@]} -gt 0 ] && ! python3 "$(cd "$(dirname "$0")" && pwd)/js_check.py" "${files[@]}"; then
    rm -rf "$tmp"; echo "public_check: a page script no longer parses (see above)"; exit 1
  fi
  rm -rf "$tmp"
fi
echo "public_check: clean"
