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

# Provider mirror for both Terraform and OpenTofu.
COPY mirror.tf /tmp/mirror/versions.tf
RUN set -eu; cd /tmp/mirror; \
    terraform providers mirror -platform=linux_amd64 /opt/mirror/terraform; \
    tofu providers mirror -platform=linux_amd64 /opt/mirror/tofu; \
    printf 'provider_installation {\n  filesystem_mirror {\n    path = "/opt/mirror/terraform"\n  }\n}\n' > /opt/terraform.rc; \
    printf 'provider_installation {\n  filesystem_mirror {\n    path = "/opt/mirror/tofu"\n  }\n}\n' > /opt/tofu.rc; \
    rm -rf /tmp/mirror

RUN useradd --uid 10001 --no-create-home sandbox
ENV TFLINT_PLUGIN_DIR=/opt/tflint \
    HOME=/tmp \
    CHECKPOINT_DISABLE=1 \
    CHECKOV_RUN_IN_DOCKER=1 \
    BC_SKIP_MAPPING=TRUE
USER sandbox
WORKDIR /work
