#!/usr/bin/env bash
# Validates one generated AI starter project (AI brief section 9). Runs inside the sandbox, where
# /work holds the project read-only; tasks.py and the tests run the same script locally with
# WORK and PYTHON set. Each step prints "@@step name" and "@@exit code".
set -u

WORK=${WORK:-/work}
PYTHON=${PYTHON:-/opt/aitools/bin/python}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
cp -r "$WORK/app" "$T/app" && cd "$T/app" || exit 1

step() {
  local name=$1
  shift
  echo "@@step $name"
  "$@" 2>&1
  echo "@@exit $?"
}

config() {
  "$PYTHON" - <<'PY'
import json, pathlib, sys, yaml
bad = []
for path in sorted(pathlib.Path(".").rglob("*")):
    if "__pycache__" in path.parts or not path.is_file():
        continue
    try:
        if path.suffix == ".json":
            json.loads(path.read_text("utf-8"))
        elif path.suffix == ".jsonl":
            [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
        elif path.suffix in (".yaml", ".yml"):
            yaml.safe_load(path.read_text("utf-8"))
    except Exception as error:  # report every unreadable file, then fail
        bad.append(f"{path}: {error}")
for tool in sorted(pathlib.Path("tools").glob("*.json")):
    schema = json.loads(tool.read_text("utf-8"))["input_schema"]
    if schema.get("additionalProperties") is not False:
        bad.append(f"{tool}: the tool schema is not strict")
print("\n".join(bad) or "config files parse and tool schemas are strict")
sys.exit(1 if bad else 0)
PY
}

step ruff "$PYTHON" -m ruff check --no-cache .
step format "$PYTHON" -m ruff format --no-cache --check .
step mypy "$PYTHON" -m mypy --no-incremental
step pytest "$PYTHON" -m pytest -q -p no:cacheprovider
step evals "$PYTHON" evals/run.py --offline
step config config
# The secrets scan needs Gitleaks, which the sandbox image has. A local run without it says so
# by leaving the step out; the caller reports which steps ran.
if command -v gitleaks >/dev/null 2>&1; then
  step gitleaks gitleaks detect --no-git --source . --no-banner --redact
fi
# Blueprint diagram: validated and rendered with Archify, as in pipeline.sh. Archify is in the
# sandbox image; a local run without it leaves the step out, and the caller reports that.
if [ -d "$WORK/blueprint/diagrams" ] && [ -f /opt/archify/bin/archify.mjs ]; then
  diagrams() {
    local out=/tmp/blueprint failed=0 source mode page
    rm -rf "$out" && mkdir -p "$out"
    for source in "$WORK"/blueprint/diagrams/*.json; do
      mode=$(basename "$source" .json); mode=${mode%%-*}
      page="$out/$(basename "$source" .json).html"
      if ! node /opt/archify/bin/archify.mjs validate "$mode" "$source" --json > /tmp/archify.log 2>&1 \
        || ! node /opt/archify/bin/archify.mjs deliver "$mode" "$source" "$page" --json \
             --no-update-notice > /tmp/archify.log 2>&1; then
        echo "$(basename "$source"):"; tail -c 2000 /tmp/archify.log; failed=1
      fi
    done
    if [ "$failed" = 0 ] && [ -d /out ] && [ -w /out ]; then
      mkdir -p /out/blueprint/diagrams && cp "$out"/*.html /out/blueprint/diagrams/
    fi
    return $failed
  }
  step blueprint-diagrams diagrams
fi
