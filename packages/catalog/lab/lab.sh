#!/usr/bin/env bash
# CloudForge local lab. Runs on your machine only; needs Docker, and kind and kubectl for the
# Kubernetes target. On Windows run it from Git Bash.
#
#   ./lab.sh up [kind|compose]       start (default: kind)
#   ./lab.sh probe                   call /probe on every component
#   ./lab.sh drill drain-zone ZONE   drain a zone's nodes, measure the request path
#   ./lab.sh drill kill-instance ID  delete one pod of a component
#   ./lab.sh drill stop-db ID        delete a database's current primary
#   ./lab.sh drill block-edge FROM TO  remove the network rule for one connection
#   ./lab.sh backup-drill ID         back up, lose and restore a database, timed
#   ./lab.sh load                    k6 at the design's peak request rate for a minute
#   ./lab.sh dashboard               Grafana on http://127.0.0.1:3000 (full profile)
#   ./lab.sh down [kind|compose]     delete everything
#   ./lab.sh results                 print the results to paste into CloudForge
#
# LAB_PROFILE=small leaves out Prometheus and Grafana.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash: pass container paths such as /app through unchanged
cd "$(dirname "$0")"
# shellcheck source=/dev/null
. ./design.env
PROFILE=${LAB_PROFILE:-full}
ENTRY="http://127.0.0.1:${LAB_ENTRY_PORTS%% *}"
K=(kubectl --context "kind-$LAB_NAME" -n "$LAB_NS")

say() { printf '%s\n' "$*" >&2; }
# One line per check in lab-results.txt, to paste into CloudForge as blueprint evidence.
record() { printf 'cloudforge-lab 1 %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> lab-results.txt; }
CHECK=""  # drill=NAME target=ID for the drill being measured
need() { command -v "$1" >/dev/null || { say "needs $1 on the PATH"; exit 2; }; }
password() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24; }

credentials() {
  # Random per lab, kept only on this machine, never reused for anything else.
  if [ ! -f .env ]; then
    say "creating lab-only credentials in .env"
    for key in $LAB_CREDENTIALS; do printf '%s=%s\n' "$key" "$(password)"; done > .env
  fi
}

images() {
  docker build -q -t "$LAB_STUB_IMAGE" stub >/dev/null
  for image in $LAB_IMAGES; do docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image" >/dev/null; done
}

up_kind() {
  need kind; need kubectl
  if ! kind get clusters 2>/dev/null | grep -qx "$LAB_NAME"; then
    kind create cluster --name "$LAB_NAME" --config kind.yaml --wait 120s
  fi
  say "loading the stub image into the cluster"
  # The nodes pull the pinned public images themselves: kind cannot load multi-platform images
  # from Docker's containerd image store.
  kind load docker-image --name "$LAB_NAME" "$LAB_STUB_IMAGE" >/dev/null
  kubectl --context "kind-$LAB_NAME" apply -f k8s/namespace.yaml >/dev/null
  local args=()
  for key in $LAB_CREDENTIALS; do args+=("--from-literal=$key=$(grep "^$key=" .env | cut -d= -f2-)"); done
  "${K[@]}" create secret generic lab-credentials "${args[@]}" --dry-run=client -o yaml \
    | "${K[@]}" apply -f - >/dev/null
  "${K[@]}" apply -f k8s/lab.yaml >/dev/null
  if [ "$PROFILE" = full ]; then "${K[@]}" apply -f k8s/observability.yaml >/dev/null; fi
  say "waiting for every component to be ready"
  "${K[@]}" wait --for=condition=Available deployment --all --timeout=300s >/dev/null
  for db in $LAB_DATABASES; do
    "${K[@]}" rollout status "statefulset/$db" --timeout=300s >/dev/null
  done
}

up_compose() {
  local profiles=()
  if [ "$PROFILE" = full ]; then profiles=(--profile observability); fi
  docker compose --env-file .env "${profiles[@]}" up -d --wait
}

probe_entry() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$ENTRY/probe" 2>/dev/null || true
}

probe_all() {
  local failed=0 body
  say "== request path from $ENTRY"
  body=$(curl -s --max-time 30 "$ENTRY/probe" || true)
  printf '%s\n' "${body:-no answer}"
  [ "$(probe_entry)" = 200 ] || failed=1
  if [ "${1:-kind}" = kind ]; then
    for stub in $LAB_STUBS; do
      say "== $stub"
      "${K[@]}" exec "deploy/$stub" -- python /app/stub.py probe >/dev/null || { say "$stub: FAILED"; failed=1; }
    done
  fi
  if [ "$failed" = 0 ]; then say "probe: PASSED"; else say "probe: FAILED"; fi
  return "$failed"
}

# Watch the request path while an action runs: did it survive, and how long until it recovered?
measure() {
  local limit=$LAB_RTO_SECONDS start now code failures=0 first="" last="" streak=0
  start=$(date +%s)
  "$@" &
  local action=$!
  while :; do
    now=$(date +%s)
    code=$(probe_entry)
    if [ "$code" = 200 ]; then
      streak=$((streak + 1))
    else
      streak=0; failures=$((failures + 1)); last=$now
      [ -n "$first" ] || first=$now
    fi
    if ! kill -0 "$action" 2>/dev/null && [ "$streak" -ge 5 ] && [ $((now - start)) -ge 15 ]; then break; fi
    if [ $((now - start)) -gt "$limit" ]; then break; fi
    sleep 1
  done
  wait "$action" || say "the drill action reported an error"
  if [ "$failures" = 0 ]; then
    say "request path survived: no failed probes"
    say "drill: PASSED"
    record "$CHECK result=PASSED outage_s=0 limit_s=$limit"
  elif [ "$streak" -ge 5 ]; then
    say "request path failed for $((last - first + 1))s ($failures failed probes), then recovered"
    say "drill: PASSED (recovered within ${limit}s)"
    record "$CHECK result=PASSED outage_s=$((last - first + 1)) limit_s=$limit"
  else
    say "request path did not recover within ${limit}s"
    say "drill: FAILED"
    record "$CHECK result=FAILED outage_s=$((now - first + 1)) limit_s=$limit"
    return 1
  fi
}

drain_zone() {
  local nodes
  nodes=$(kubectl --context "kind-$LAB_NAME" get nodes -l "topology.kubernetes.io/zone=$1" -o name)
  [ -n "$nodes" ] || { say "no nodes in zone $1"; return 1; }
  # shellcheck disable=SC2086
  kubectl --context "kind-$LAB_NAME" drain $nodes --ignore-daemonsets --delete-emptydir-data \
    --force --grace-period=5 --timeout=180s >/dev/null
}

primary_of() {
  local pod
  for pod in $("${K[@]}" get pods -l "cloudforge.dev/node=$1" -o name); do
    if [ "$("${K[@]}" exec "$pod" -- sh -c 'PGPASSWORD=$POSTGRES_PASSWORD psql -h 127.0.0.1 -U postgres -tAc "select not pg_is_in_recovery()"' 2>/dev/null)" = t ]; then
      echo "$pod"; return 0
    fi
  done
  return 1
}

drill() {
  case "${1:-}" in
    drain-zone)
      [ -n "${2:-}" ] || { say "which zone? one of: $LAB_ZONES"; exit 2; }
      say "draining zone $2"
      CHECK="drill=drain-zone target=$2"
      local result=0 nodes
      measure drain_zone "$2" || result=1
      nodes=$(kubectl --context "kind-$LAB_NAME" get nodes -l "topology.kubernetes.io/zone=$2" -o name)
      # shellcheck disable=SC2086
      kubectl --context "kind-$LAB_NAME" uncordon $nodes >/dev/null
      return "$result" ;;
    kill-instance)
      local pod
      pod=$("${K[@]}" get pods -l "cloudforge.dev/node=$2" -o name | head -n 1)
      say "deleting $pod"
      CHECK="drill=kill-instance target=$2"
      measure "${K[@]}" delete "$pod" --grace-period=0 --force --wait=false ;;
    stop-db)
      local pod
      pod=$(primary_of "$2") || { say "no primary found for $2"; return 1; }
      say "deleting the primary $pod"
      CHECK="drill=stop-db target=$2"
      measure "${K[@]}" delete "$pod" --grace-period=0 --force --wait=false ;;
    block-edge)
      say "removing the network rule for $2 -> $3; the path is expected to fail"
      "${K[@]}" delete networkpolicy "edge-$2-$3" >/dev/null
      sleep 3
      if probe_all kind; then
        say "block-edge: FAILED (the path still answered)"
        record "drill=block-edge target=$2.$3 result=FAILED"
      else
        say "block-edge: PASSED (the rule is what allows the path)"
        record "drill=block-edge target=$2.$3 result=PASSED"
      fi
      say "restoring the rule"
      "${K[@]}" apply -f k8s/lab.yaml >/dev/null ;;
    *) say "drills: drain-zone ZONE | kill-instance ID | stop-db ID | block-edge FROM TO"; exit 2 ;;
  esac
}

backup_drill() {
  local pod backup failed restored lost result
  pod=$(primary_of "$1") || { say "no primary found for $1"; return 1; }
  sql() { "${K[@]}" exec "$pod" -- sh -c "PGPASSWORD=\$POSTGRES_PASSWORD psql -h 127.0.0.1 -U postgres -v ON_ERROR_STOP=1 -qtAc \"$1\""; }
  sql "create table if not exists drill (n serial, at timestamptz default now())"
  sql "insert into drill default values"
  "${K[@]}" exec "$pod" -- sh -c 'PGPASSWORD=$POSTGRES_PASSWORD pg_dump -h 127.0.0.1 -U postgres -Fc -t drill postgres > /tmp/drill.dump'
  backup=$(date +%s)
  for _ in 1 2 3; do sql "insert into drill default values"; sleep 1; done
  sql "drop table drill"
  failed=$(date +%s)
  "${K[@]}" exec "$pod" -- sh -c 'PGPASSWORD=$POSTGRES_PASSWORD pg_restore -h 127.0.0.1 -U postgres -d postgres /tmp/drill.dump'
  restored=$(date +%s)
  lost=$((4 - $(sql "select count(*) from drill")))
  say "restore took $((restored - failed))s against an RTO of ${LAB_RTO_SECONDS}s"
  say "the backup was $((failed - backup))s old at the failure ($lost rows lost) against an RPO of ${LAB_RPO_SECONDS}s"
  if [ $((restored - failed)) -le "$LAB_RTO_SECONDS" ] && [ $((failed - backup)) -le "$LAB_RPO_SECONDS" ]; then
    say "backup drill: PASSED"
    result=PASSED
  else
    say "backup drill: FAILED"
    result=FAILED
  fi
  record "drill=backup target=$1 result=$result restore_s=$((restored - failed))" \
    "backup_age_s=$((failed - backup)) rto_s=$LAB_RTO_SECONDS rpo_s=$LAB_RPO_SECONDS"
  [ "$result" = PASSED ]
}

load() {
  say "k6 at ${LAB_PEAK_RPS} requests a second for one minute"
  local out summary
  out=$(docker run --rm -i --network kind -e TARGET="http://$LAB_NAME-control-plane:${LAB_NODE_PORT}" \
    "$LAB_K6_IMAGE" run - < load.js) || true
  printf '%s\n' "$out"
  summary=$(printf '%s\n' "$out" | sed -n 's/^cloudforge-load //p')
  [ -n "$summary" ] || { say "k6 gave no summary"; return 1; }
  record "drill=load target=all $summary"
  case "$summary" in *result=PASSED*) ;; *) return 1 ;; esac
}

case "${1:-}" in
  up)
    need docker; credentials; images
    if [ "${2:-kind}" = compose ]; then up_compose; else up_kind; fi
    # Network rules for new pods take a few seconds to apply after the pods report ready.
    for _ in $(seq 30); do [ "$(probe_entry)" = 200 ] && break; sleep 3; done
    probe_all "${2:-kind}" ;;
  probe)
    if probe_all "${2:-kind}"; then record "drill=probe target=all result=PASSED"
    else record "drill=probe target=all result=FAILED"; exit 1; fi ;;
  results)
    [ -f lab-results.txt ] || { say "no results yet: run a probe or a drill"; exit 1; }
    cat lab-results.txt ;;
  drill) shift; drill "$@" ;;
  backup-drill) backup_drill "${2:?which database}" ;;
  load) load ;;
  dashboard) "${K[@]}" port-forward --address 127.0.0.1 svc/grafana 3000:3000 ;;
  down)
    if [ "${2:-kind}" = compose ]; then docker compose --env-file .env --profile observability down -v
    else kind delete cluster --name "$LAB_NAME"; fi ;;
  *) sed -n '2,18p' "$0"; exit 2 ;;
esac
