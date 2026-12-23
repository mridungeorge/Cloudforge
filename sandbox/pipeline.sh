#!/usr/bin/env bash
# Runs inside the sandbox. /work holds one rendered project (read-only), /policies the OPA rules.
# Each step prints "@@step name" and "@@exit code" so the caller can report them separately.
set -u

# What this script leaves in /out belongs to the sandbox user. On Linux that is not the caller's
# uid, and the caller could not delete the folder afterwards, so leave it writable on the way out.
trap 'chmod -R a+rwX /out 2>/dev/null || true' EXIT

rm -rf /tmp/w && cp -r /work/infra /tmp/w && cd /tmp/w

step() {
  local name=$1
  shift
  echo "@@step $name"
  "$@" 2>&1
  echo "@@exit $?"
}

# Every environment, and the landing zone, is initialised, validated and tested. With one, the step names stay plain.
envs=()
for folder in envs/*/; do envs+=("$(basename "$folder")"); done
if [ -d landing-zone ]; then envs+=(landing-zone); fi
root() { if [ "$1" = landing-zone ]; then echo "$1"; else echo "envs/$1"; fi; }
suffix() { if [ "${#envs[@]}" -gt 1 ]; then echo "-$1"; fi; }

tf_init() {
  local tool=$1 env=$2
  rm -rf "/tmp/copy-$tool-$env" && cp -r /tmp/w "/tmp/copy-$tool-$env" && mkdir -p "/tmp/cache-$tool"
  # Providers unpack to hundreds of megabytes: once per tool, then shared by every environment.
  # The lock file the second setting is about lives only in this throwaway copy.
  TF_PLUGIN_CACHE_DIR=/tmp/cache-$tool TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE=true \
    TF_CLI_CONFIG_FILE=/opt/$tool.rc TF_DATA_DIR=/tmp/data-$tool-$env \
    "$tool" -chdir="/tmp/copy-$tool-$env/$(root "$env")" init -backend=false -input=false -no-color
}

tf_run() {
  local tool=$1 env=$2
  shift 2
  TF_CLI_CONFIG_FILE=/opt/$tool.rc TF_DATA_DIR=/tmp/data-$tool-$env \
    "$tool" -chdir="/tmp/copy-$tool-$env/$(root "$env")" "$@" -no-color
}

step fmt terraform fmt -check -recursive -diff
for env in "${envs[@]}"; do
  step "init-terraform$(suffix "$env")" tf_init terraform "$env"
  step "validate-terraform$(suffix "$env")" tf_run terraform "$env" validate
  step "init-tofu$(suffix "$env")" tf_init tofu "$env"
  step "validate-tofu$(suffix "$env")" tf_run tofu "$env" validate
done
step tflint tflint --config=/tmp/w/.tflint.hcl --recursive --no-color
step checkov checkov --directory /tmp/w --framework terraform --compact --quiet \
  --download-external-modules false --skip-download
step trivy trivy config --skip-check-update --severity HIGH,CRITICAL --exit-code 1 \
  --cache-dir /tmp/trivy /tmp/w
policy() {
  find . -name '*.tf' -not -path './.terraform/*' -print0 \
    | xargs -0 conftest test --parser hcl2 --policy /policies --data /tmp/w/policy \
      --no-color --combine
}
step policy policy
# Only designs with virtual machines have an Ansible project.
if [ -d /work/config ]; then
  rm -rf /tmp/config && cp -r /work/config /tmp/config
  ansible_check() {
    (cd /tmp/config && ANSIBLE_HOME=/tmp/.ansible ANSIBLE_LOCAL_TEMP=/tmp/.ansible/tmp "$@")
  }
  step yamllint ansible_check yamllint --strict .
  step ansible-syntax ansible_check ansible-playbook -i localhost, --syntax-check playbooks/site.yml
  step ansible-lint ansible_check ansible-lint --offline --nocolor playbooks
fi
# The local lab, when the design has something to run.
if [ -d /work/lab ]; then
  rm -rf /tmp/lab && cp -r /work/lab /tmp/lab
  lab() { (cd /tmp/lab && "$@"); }
  # Compose refuses to render without the lab passwords; these placeholders never run anything.
  lab_compose() {
    # shellcheck source=/dev/null
    . ./design.env
    for key in $LAB_CREDENTIALS; do printf '%s=placeholder\n' "$key"; done > /tmp/lab-check.env
    docker-compose --env-file /tmp/lab-check.env --profile observability config --quiet
  }
  step lab-yamllint lab yamllint --strict -c .yamllint k8s kind.yaml compose.yaml observability
  step lab-compose lab lab_compose
  # kubectl apply --dry-run=client needs a cluster to look up resource types, and the sandbox has
  # none, so kubeconform with strict offline schemas stands in for it (see DECISIONS.md).
  step lab-kubeconform lab kubeconform -strict -summary \
    -schema-location '/opt/k8s-schemas/{{.NormalizedKubernetesVersion}}-standalone-strict/{{.ResourceKind}}{{.KindSuffix}}.json' \
    -kubernetes-version 1.35.0 k8s
  step lab-shell lab bash -n lab.sh
fi
# Blueprint diagrams: a diagram that fails Archify's checks fails the export. Rendered pages go to
# /out when the caller mounts one, and only leave if every step passes.
if [ -d /work/blueprint/diagrams ]; then
  # Archify publishes through a journal and locks, which need a local filesystem: it delivers to
  # tmpfs, and only the finished pages are copied out.
  diagrams() {
    local out=/tmp/blueprint failed=0 source mode page
    rm -rf "$out" && mkdir -p "$out"
    for source in /work/blueprint/diagrams/*.json; do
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
for env in "${envs[@]}"; do
  step "test$(suffix "$env")" tf_run terraform "$env" test
done
step secrets gitleaks dir /work --no-banner --no-color --exit-code 1 --redact
