#!/usr/bin/env bash
# Runs inside the sandbox. /work holds one rendered project (read-only), /policies the OPA rules.
# Each step prints "@@step name" and "@@exit code" so the caller can report them separately.
set -u

rm -rf /tmp/w && cp -r /work/infra /tmp/w && cd /tmp/w

step() {
  local name=$1
  shift
  echo "@@step $name"
  "$@" 2>&1
  echo "@@exit $?"
}

env_dir=$(ls -d envs/*/ | head -n 1)
env_dir=${env_dir%/}

tf_init() {
  local tool=$1 data=/tmp/data-$1
  rm -rf "/tmp/copy-$tool" && cp -r /tmp/w "/tmp/copy-$tool"
  TF_CLI_CONFIG_FILE=/opt/$tool.rc TF_DATA_DIR=$data \
    "$tool" -chdir="/tmp/copy-$tool/$env_dir" init -backend=false -input=false -no-color
}

tf_run() {
  local tool=$1
  shift
  TF_CLI_CONFIG_FILE=/opt/$tool.rc TF_DATA_DIR=/tmp/data-$tool \
    "$tool" -chdir="/tmp/copy-$tool/$env_dir" "$@" -no-color
}

step fmt terraform fmt -check -recursive -diff
step init-terraform tf_init terraform
step validate-terraform tf_run terraform validate
step init-tofu tf_init tofu
step validate-tofu tf_run tofu validate
step tflint tflint --config=/tmp/w/.tflint.hcl --recursive --no-color
step checkov checkov --directory /tmp/w --framework terraform --compact --quiet \
  --download-external-modules false --skip-download
step trivy trivy config --skip-check-update --severity HIGH,CRITICAL --exit-code 1 \
  --cache-dir /tmp/trivy /tmp/w
policy() {
  find . -name '*.tf' -not -path './.terraform/*' -print0 \
    | xargs -0 conftest test --parser hcl2 --policy /policies --no-color --combine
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
step test tf_run terraform test
step secrets gitleaks dir /work --no-banner --no-color --exit-code 1 --redact
