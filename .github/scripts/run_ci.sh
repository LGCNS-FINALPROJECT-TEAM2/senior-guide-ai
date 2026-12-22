#!/usr/bin/env bash
set -euo pipefail
# The production image contains no tests. Keep all fixtures read-only.
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=32m \
  --mount "type=bind,src=$PWD/examples/korail-ai,dst=/app/examples/korail-ai,readonly" \
  --mount "type=bind,src=$PWD/eval/pick_cases.json,dst=/app/eval/pick_cases.json,readonly" \
  --mount "type=bind,src=$PWD/tests,dst=/app/tests,readonly" \
  --mount "type=bind,src=$PWD/.github/scripts,dst=/app/.github/scripts,readonly" \
  --entrypoint python dotori-ai:ci -B .github/scripts/check_ai.py "$1"
