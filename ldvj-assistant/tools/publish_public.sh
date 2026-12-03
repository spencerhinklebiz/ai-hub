#!/bin/bash
# Copy the app (this folder only, nothing else from ai-hub) to the public update repo:
#   stable  (claude/loving-wright-9msy09) -> main
#   sandbox (claude/ldvj-sandbox)         -> sandbox
# Run from anywhere inside the ai-hub checkout:  ldvj-assistant/tools/publish_public.sh [stable|sandbox|both]
set -euo pipefail
PUBLIC="${LDVJ_PUBLIC_REMOTE:-https://github.com/spencerhinklebiz/ldvj-assistant.git}"
cd "$(git rev-parse --show-toplevel)"
publish() {   # <source branch> <public branch>
  git fetch -q origin "$1"
  local split
  split=$(git subtree split -q --prefix=ldvj-assistant FETCH_HEAD)
  git push -q "$PUBLIC" "$split:refs/heads/$2"
  echo "published $1 -> $2 ($split)"
}
case "${1:-both}" in
  stable) publish claude/loving-wright-9msy09 main ;;
  sandbox) publish claude/ldvj-sandbox sandbox ;;
  both) publish claude/loving-wright-9msy09 main; publish claude/ldvj-sandbox sandbox ;;
esac
