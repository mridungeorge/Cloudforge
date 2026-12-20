# Toolchain sandbox (brief sections 3 and 12). Runs with no network and no cloud credentials;
# provider plugins come from the mirror baked in at build time.
FROM python:3.12-slim-bookworm AS base

ARG TERRAFORM=1.17.3
ARG TOFU=1.13.11
ARG TFLINT=0.66.0
ARG TFLINT_AWS=0.50.0
ARG TFLINT_AZURERM=0.33.0
ARG TFLINT_GOOGLE=0.41.0
ARG TRIVY=0.77.0
ARG CONFTEST=0.71.1
ARG GITLEAKS=8.30.1
ARG CHECKOV=3.4.14
ARG ANSIBLE_CORE=2.21.7
ARG ANSIBLE_LINT=26.11.1
ARG YAMLLINT=1.38.0
ARG ANSIBLE_POSIX=2.2.2
ARG COMMUNITY_GENERAL=14.1.0

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*

# Every download is checked against the checksum file published with the release.
RUN set -eu; mkdir -p /tmp/dl /opt/tflint; cd /tmp/dl; \
    get() { curl -fsSLO "$1"; }; \
    check() { grep -E "[ *]$1\$" "$2" | sha256sum -c -; }; \
    \
    f=terraform_${TERRAFORM}_linux_amd64.zip; u=https://releases.hashicorp.com/terraform/${TERRAFORM}; \
    get $u/$f; get $u/terraform_${TERRAFORM}_SHA256SUMS; check $f terraform_${TERRAFORM}_SHA256SUMS; \
    unzip -q $f terraform -d /usr/local/bin; \
    \
    f=tofu_${TOFU}_linux_amd64.zip; u=https://github.com/opentofu/opentofu/releases/download/v${TOFU}; \
    get $u/$f; get $u/tofu_${TOFU}_SHA256SUMS; check $f tofu_${TOFU}_SHA256SUMS; \
    unzip -q $f tofu -d /usr/local/bin; \
    \
    f=tflint_linux_amd64.zip; u=https://github.com/terraform-linters/tflint/releases/download/v${TFLINT}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; unzip -q $f -d /usr/local/bin; rm checksums.txt; \
    \
    f=tflint-ruleset-aws_linux_amd64.zip; \
    u=https://github.com/terraform-linters/tflint-ruleset-aws/releases/download/v${TFLINT_AWS}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; \
    d=/opt/tflint/github.com/terraform-linters/tflint-ruleset-aws/${TFLINT_AWS}; mkdir -p $d; \
    unzip -q $f -d $d; rm checksums.txt; \
    \
    f=tflint-ruleset-azurerm_linux_amd64.zip; \
    u=https://github.com/terraform-linters/tflint-ruleset-azurerm/releases/download/v${TFLINT_AZURERM}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; \
    d=/opt/tflint/github.com/terraform-linters/tflint-ruleset-azurerm/${TFLINT_AZURERM}; mkdir -p $d; \
    unzip -q -o $f -d $d; rm checksums.txt; \
    \
    f=tflint-ruleset-google_linux_amd64.zip; \
    u=https://github.com/terraform-linters/tflint-ruleset-google/releases/download/v${TFLINT_GOOGLE}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; \
    d=/opt/tflint/github.com/terraform-linters/tflint-ruleset-google/${TFLINT_GOOGLE}; mkdir -p $d; \
    unzip -q -o $f -d $d; rm checksums.txt; \
    \
    f=trivy_${TRIVY}_Linux-64bit.tar.gz; u=https://github.com/aquasecurity/trivy/releases/download/v${TRIVY}; \
    get $u/$f; get $u/trivy_${TRIVY}_checksums.txt; check $f trivy_${TRIVY}_checksums.txt; \
    tar -xzf $f -C /usr/local/bin trivy; \
    \
    f=conftest_${CONFTEST}_Linux_x86_64.tar.gz; \
    u=https://github.com/open-policy-agent/conftest/releases/download/v${CONFTEST}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; tar -xzf $f -C /usr/local/bin conftest; rm checksums.txt; \
    \
    f=gitleaks_${GITLEAKS}_linux_x64.tar.gz; \
    u=https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS}; \
    get $u/$f; get $u/gitleaks_${GITLEAKS}_checksums.txt; check $f gitleaks_${GITLEAKS}_checksums.txt; \
    tar -xzf $f -C /usr/local/bin gitleaks; \
    rm -rf /tmp/dl

RUN pip install --no-cache-dir checkov==${CHECKOV}

# Ansible has its own environment so its dependencies cannot clash with Checkov's.
RUN python -m venv /opt/ansible \
    && /opt/ansible/bin/pip install --no-cache-dir \
       ansible-core==${ANSIBLE_CORE} ansible-lint==${ANSIBLE_LINT} yamllint==${YAMLLINT} \
    && /opt/ansible/bin/ansible-galaxy collection install -p /opt/ansible/collections \
       ansible.posix:${ANSIBLE_POSIX} community.general:${COMMUNITY_GENERAL} \
    && for c in ansible ansible-config ansible-galaxy ansible-playbook ansible-lint yamllint; do \
         ln -s /opt/ansible/bin/$c /usr/local/bin/$c; done \
    && rm -rf /root/.ansible

# Provider mirror for both Terraform and OpenTofu.
COPY mirror.tf /tmp/mirror/versions.tf
RUN set -eu; cd /tmp/mirror; \
    terraform providers mirror -platform=linux_amd64 /opt/mirror/terraform; \
    tofu providers mirror -platform=linux_amd64 /opt/mirror/tofu; \
    printf 'provider_installation {\n  filesystem_mirror {\n    path = "/opt/mirror/terraform"\n  }\n}\n' > /opt/terraform.rc; \
    printf 'provider_installation {\n  filesystem_mirror {\n    path = "/opt/mirror/tofu"\n  }\n}\n' > /opt/tofu.rc; \
    rm -rf /tmp/mirror

# Local lab checks: docker compose config needs only the Compose binary, not a daemon; kubeconform
# reads the Kubernetes schemas baked in here, pinned to one commit, for the kinds the lab uses.
ARG COMPOSE=2.39.2
ARG KUBECONFORM=0.7.0
ARG K8S_SCHEMA_VERSION=v1.35.0
ARG K8S_SCHEMA_COMMIT=e62c03bd5a52fd34ff6ac28d083e2a300e0ae7c1
RUN set -eu; mkdir -p /tmp/dl /opt/k8s-schemas /usr/local/lib/docker/cli-plugins; cd /tmp/dl; \
    get() { curl -fsSLO "$1"; }; \
    check() { grep -E "[ *]$1\$" "$2" | sha256sum -c -; }; \
    \
    f=docker-compose-linux-x86_64; u=https://github.com/docker/compose/releases/download/v${COMPOSE}; \
    get $u/$f; get $u/checksums.txt; check $f checksums.txt; \
    install -m 0755 $f /usr/local/lib/docker/cli-plugins/docker-compose; \
    ln -s /usr/local/lib/docker/cli-plugins/docker-compose /usr/local/bin/docker-compose; \
    \
    f=kubeconform-linux-amd64.tar.gz; u=https://github.com/yannh/kubeconform/releases/download/v${KUBECONFORM}; \
    get $u/$f; get $u/CHECKSUMS; check $f CHECKSUMS; tar -xzf $f -C /usr/local/bin kubeconform; \
    \
    d=/opt/k8s-schemas/${K8S_SCHEMA_VERSION}-standalone-strict; mkdir -p $d; \
    u=https://raw.githubusercontent.com/yannh/kubernetes-json-schema/${K8S_SCHEMA_COMMIT}/${K8S_SCHEMA_VERSION}-standalone-strict; \
    for s in deployment-apps-v1 statefulset-apps-v1 service-v1 configmap-v1 namespace-v1 \
             serviceaccount-v1 role-rbac-v1 rolebinding-rbac-v1 networkpolicy-networking-v1; do \
      curl -fsSL -o $d/$s.json $u/$s.json; done; \
    rm -rf /tmp/dl

# Blueprint diagrams: Archify renders the JSON the converters write. It has no npm dependencies.
# The Node checksum comes from the release's SHASUMS256.txt; Archify publishes no checksum file,
# so its release archive is pinned by the SHA-256 recorded in VERSIONS.md.
ARG NODE=26.14.0
ARG NODE_SHA256=9d71dc178e15eb59247e7acfc863b1ad501d0c8feffbec81ff775d43cfb0e8f1
ARG ARCHIFY=3.3.4
ARG ARCHIFY_SHA256=9ac25e8c0ba117020df18227cdece47050c71cc63e1af3a11eaba4ec0f47ca87
RUN set -eu; apt-get update; apt-get install -y --no-install-recommends xz-utils libatomic1; \
    rm -rf /var/lib/apt/lists/*; mkdir -p /tmp/dl /opt/node; cd /tmp/dl; \
    f=node-v${NODE}-linux-x64.tar.xz; curl -fsSLO https://nodejs.org/dist/v${NODE}/$f; \
    echo "${NODE_SHA256}  $f" | sha256sum -c -; \
    tar -xJf $f -C /opt/node --strip-components=1; ln -s /opt/node/bin/node /usr/local/bin/node; \
    curl -fsSL -o archify.tar.gz https://github.com/tt-a1i/archify/archive/refs/tags/v${ARCHIFY}.tar.gz; \
    echo "${ARCHIFY_SHA256}  archify.tar.gz" | sha256sum -c -; \
    mkdir -p /opt/archify-src; tar -xzf archify.tar.gz -C /opt/archify-src --strip-components=1; \
    mv /opt/archify-src/archify /opt/archify; rm -rf /opt/archify-src /tmp/dl; \
    ARCHIFY_UPDATE_CHECK_DISABLED=1 node /opt/archify/bin/archify.mjs examples > /dev/null

# AI starter projects: lint, types, wiring tests and the offline eval run (sandbox/ai_pipeline.sh).
# Its own environment, so these pins cannot clash with Checkov's or Ansible's. The versions match
# the generated project's dev dependencies (apps/api/cloudforge/ai/generate.py).
ARG AI_RUFF=0.17.6
ARG AI_MYPY=2.4.1
ARG AI_PYTEST=9.2.0
ARG AI_PYYAML=6.0.4
ARG AI_TYPES_PYYAML=6.0.12.20261122
RUN python -m venv /opt/aitools \
    && /opt/aitools/bin/pip install --no-cache-dir ruff==${AI_RUFF} mypy==${AI_MYPY} \
       pytest==${AI_PYTEST} pyyaml==${AI_PYYAML} types-PyYAML==${AI_TYPES_PYYAML}

RUN useradd --uid 10001 --no-create-home sandbox
ENV TFLINT_PLUGIN_DIR=/opt/tflint \
    HOME=/tmp \
    CHECKPOINT_DISABLE=1 \
    CHECKOV_RUN_IN_DOCKER=1 \
    BC_SKIP_MAPPING=TRUE \
    ANSIBLE_COLLECTIONS_PATH=/opt/ansible/collections \
    ARCHIFY_UPDATE_CHECK_DISABLED=1
USER sandbox
WORKDIR /work
