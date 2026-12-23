#!/usr/bin/env bash
# Start-up script for the CloudForge VM (Debian 12). Google runs it as root on every boot, so each
# step is safe to repeat. It installs Docker from Docker's own signed apt repository, turns on
# automatic security updates and creates the folders the containers share with the host.
# No settings or keys are written here: release.sh does that from Secret Manager.
set -euo pipefail

if ! command -v docker >/dev/null; then
  apt-get update
  apt-get install -y ca-certificates curl gnupg unattended-upgrades
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

# Security updates install themselves; Docker's repository is included so the daemon stays patched.
# A kernel update only takes effect after a restart, so the VM restarts by itself when one needs
# it, at 16:30 UTC (03:30 in Sydney in summer, 02:30 in winter), when the site is quietest. Every
# container comes back on its own (restart: unless-stopped).
cat > /etc/apt/apt.conf.d/52cloudforge-upgrades <<'CONF'
Unattended-Upgrade::Origins-Pattern { "origin=Debian,codename=${distro_codename}-security"; "origin=Docker"; };
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "16:30";
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

# Containers run as uid 10001 (see the Dockerfiles). jobs/ is the API's TMPDIR, shared at the same
# path so the sandbox's bind mounts resolve; research/ holds the research queue database.
install -d -m 0755 /srv/cloudforge
install -d -m 0750 -o 10001 -g 10001 /srv/cloudforge/jobs /srv/cloudforge/research
install -d -m 0700 /etc/cloudforge /srv/cloudforge/release

# Container logs go to Cloud Logging (docker logs still works through Docker's local cache).
install -d -m 0755 /etc/docker
cat > /etc/docker/daemon.json.new <<'JSON'
{"log-driver": "gcplogs", "log-opts": {"gcp-meta-name": "cloudforge", "labels": "com.docker.compose.service"}}
JSON
if ! cmp -s /etc/docker/daemon.json.new /etc/docker/daemon.json; then
  mv /etc/docker/daemon.json.new /etc/docker/daemon.json
  systemctl restart docker # restart: unless-stopped brings the containers back
else
  rm /etc/docker/daemon.json.new
fi

# Google's Ops Agent: memory, disk and process metrics in Cloud Monitoring.
if ! systemctl is-active --quiet google-cloud-ops-agent; then
  curl -fsSL https://dl.google.com/cloudagents/add-google-cloud-ops-agent-repo.sh -o /tmp/ops-agent.sh
  bash /tmp/ops-agent.sh --also-install
  rm -f /tmp/ops-agent.sh
fi

systemctl enable --now docker
install -d -m 0755 /var/lib/cloudforge
touch /var/lib/cloudforge/ready
