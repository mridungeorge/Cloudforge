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
umask 022

# Accounts and designs; only the API (uid 10001) may read them.
install -d -m 0700 -o 10001 -g 10001 /srv/cloudforge/db
install -m 0644 "$HERE/compose.yaml" "$HERE/Caddyfile" "$LIVE/"
gcloud auth configure-docker "${REGISTRY%%/*}" --quiet >/dev/null

export REGISTRY DOMAIN
DOCKER_GID=$(getent group docker | cut -d: -f3)
export DOCKER_GID
previous=$(cat "$LIVE/current-tag" 2>/dev/null || true)

start() {
  export TAG=$1
  docker pull --quiet "$REGISTRY/sandbox:$TAG" >/dev/null
  docker tag "$REGISTRY/sandbox:$TAG" cloudforge-sandbox:dev  # the name the API runs
  docker compose -f "$LIVE/compose.yaml" pull --quiet
  docker compose -f "$LIVE/compose.yaml" up -d --remove-orphans
}

healthy() {
  for _ in $(seq 30); do
    curl -fsS --max-time 5 http://127.0.0.1:3000/api/health >/dev/null 2>&1 && return 0
    sleep 4
  done
  return 1
}

start "$TAG"
if healthy; then
  echo "$TAG" > "$LIVE/current-tag"
  docker image prune -af --filter "until=168h" >/dev/null  # keeps this week's images for rollback
  echo "release $TAG is live on https://$DOMAIN"
  exit 0
fi

docker compose -f "$LIVE/compose.yaml" logs --tail 80 api web >&2 || true
if [[ -n $previous && $previous != "$TAG" ]]; then
  echo "release $TAG failed its health check; going back to $previous" >&2
  start "$previous"
  healthy || echo "the previous release $previous is not healthy either" >&2
fi
exit 1
