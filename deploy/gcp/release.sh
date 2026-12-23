#!/usr/bin/env bash
# Puts one release of CloudForge live on the VM. Run as root by .github/workflows/gcp-deploy.yml:
#   sudo bash release.sh <project> <registry> <tag> <domain>
# Reads the settings from Secret Manager, pulls the images built for <tag>, starts them, checks
# the web app can reach the API, and goes back to the previous tag if it cannot.
set -euo pipefail

PROJECT=${1:?project}; REGISTRY=${2:?registry}; TAG=${3:?tag}; DOMAIN=${4:?domain}
[[ $PROJECT =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || { echo "bad project id" >&2; exit 2; }
[[ $REGISTRY =~ ^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9-]+$ ]] || { echo "bad registry" >&2; exit 2; }
[[ $TAG =~ ^[0-9a-f]{7,40}$ ]] || { echo "bad tag" >&2; exit 2; }
[[ $DOMAIN =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]] || { echo "bad domain" >&2; exit 2; }

HERE=$(cd "$(dirname "$0")" && pwd)
LIVE=/srv/cloudforge/release
for _ in $(seq 60); do [[ -f /var/lib/cloudforge/ready ]] && break; sleep 5; done
[[ -f /var/lib/cloudforge/ready ]] || { echo "the start-up script has not finished" >&2; exit 1; }

# Settings and keys: one secret holding the API's environment file. The research worker gets the
# model lines only, never the database keys.
umask 077
gcloud secrets versions access latest --secret=cloudforge-app-env --project="$PROJECT" \
  > /etc/cloudforge/app.env.new
mv /etc/cloudforge/app.env.new /etc/cloudforge/app.env
grep -E '^(ANTHROPIC_API_KEY|NVIDIA_API_KEY|NVIDIA_BASE_URL|CLOUDFORGE_LLM_PROVIDER)=' \
  /etc/cloudforge/app.env > /etc/cloudforge/research.env || true

# The database address, password and certificate authority (terraform/database.tf). Before Cloud
# SQL exists the secret does not, and the API uses SQLite. Once the VM has used the database, not
# being able to read the secret stops the release: starting on the old SQLite file would split
# people's data in two.
install -d -m 0755 /etc/cloudforge/database-ca
if gcloud secrets versions access latest --secret=cloudforge-database --project="$PROJECT" \
  > /etc/cloudforge/database.new 2>/etc/cloudforge/database.err; then
  head -n 1 /etc/cloudforge/database.new > /etc/cloudforge/db.env
  tail -n +2 /etc/cloudforge/database.new > /etc/cloudforge/database-ca/ca.pem
  chmod 0644 /etc/cloudforge/database-ca/ca.pem # public, and read by the API's own user
elif [[ -s /etc/cloudforge/db.env ]]; then
  cat /etc/cloudforge/database.err >&2
  echo "cannot read the database secret; the running release is untouched" >&2
  exit 1
else
  echo "no database secret yet; accounts and designs stay in SQLite on the VM"
  : > /etc/cloudforge/db.env
fi
rm -f /etc/cloudforge/database.new /etc/cloudforge/database.err
umask 022

# Accounts and designs; only the API (uid 10001) may read them.
install -d -m 0700 -o 10001 -g 10001 /srv/cloudforge/db
install -m 0644 "$HERE/compose.yaml" "$HERE/Caddyfile" "$LIVE/"
gcloud auth configure-docker "${REGISTRY%%/*}" --quiet >/dev/null

export REGISTRY DOMAIN
DOCKER_GID=$(getent group docker | cut -d: -f3)
export DOCKER_GID
previous=$(cat "$LIVE/current-tag" 2>/dev/null || true)

# Downloads every image of a release while the running one keeps serving, so the site is only
# interrupted for the restart itself, not for several GB of downloads.
fetch() {
  export TAG=$1
  docker pull --quiet "$REGISTRY/sandbox:$TAG" >/dev/null || return 1
  docker compose -f "$LIVE/compose.yaml" pull --quiet
}

start() {
  export TAG=$1
  # Called inside an if, where set -e does not apply, so each step checks itself.
  fetch "$TAG" || return 1  # already there after the first call; needed when going back
  docker tag "$REGISTRY/sandbox:$TAG" cloudforge-sandbox:dev || return 1  # the name the API runs
  docker compose -f "$LIVE/compose.yaml" up -d --remove-orphans
}

# Each release adds several GB of images, and the disk once filled after 14 releases in two days.
# Removes this registry's images other than the given tags, then any image nothing points at. The
# export sandbox has no container, so pruning every unused image would delete it; it is kept here
# through its release tag.
keep_only() {
  local keep=() tag
  for tag in "$@"; do [[ -n $tag ]] && keep+=(-e ":$tag\$"); done
  docker images --format '{{.Repository}}:{{.Tag}}' | grep "^$REGISTRY/" \
    | { if ((${#keep[@]})); then grep -v "${keep[@]}"; else cat; fi; } \
    | xargs -r docker rmi >/dev/null || true
  docker image prune -f >/dev/null || true
}

# Creates the tables. The first time, it also copies the SQLite file into the empty database, with
# the API stopped so that nothing is saved to the file after the copy. The file is kept. Once the
# copy is done the API writes only to the database, so later releases keep it running here.
COPIED=/var/lib/cloudforge/sqlite-copied
prepare_database() {
  [[ -s /etc/cloudforge/db.env ]] || return 0
  export TAG=$1
  if [[ ! -f $COPIED ]]; then
    docker compose -f "$LIVE/compose.yaml" stop api || return 1
  fi
  docker compose -f "$LIVE/compose.yaml" run --rm --no-deps -T api \
    python -m cloudforge.postgres /db/cloudforge.db || return 1
  touch "$COPIED"
}

healthy() {
  for _ in $(seq 30); do
    curl -fsS --max-time 5 http://127.0.0.1:3000/api/health >/dev/null 2>&1 && return 0
    sleep 4
  done
  return 1
}

# Room for the download: everything but the live release goes. After a healthy release the one
# before it stays too, so going back needs no download.
keep_only "$previous"
df -h / | tail -n 1

if fetch "$TAG" && prepare_database "$TAG" && start "$TAG" && healthy; then
  echo "$TAG" > "$LIVE/current-tag"
  echo "release $TAG is live on https://$DOMAIN"
  keep_only "$TAG" "$previous"
  exit 0
fi

# Container states only: this log is public, and the containers' own logs (with people's
# requests in them) are in Cloud Logging.
docker compose -f "$LIVE/compose.yaml" ps --all --format '{{.Service}} {{.State}} {{.Status}}' >&2 || true
if [[ -n $previous ]]; then # even when it is the same tag: the API may have been stopped above
  echo "release $TAG failed; going back to $previous" >&2
  { start "$previous" && healthy; } || echo "the previous release $previous is not healthy either" >&2
fi
exit 1
