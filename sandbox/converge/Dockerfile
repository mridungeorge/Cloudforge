# A stand-in virtual machine for the Ansible convergence check (Phase 6): Ubuntu 24.04 running
# systemd, so service and firewall tasks really run. Started only by `python tasks.py converge`,
# privileged, on the developer's machine or a CI runner. Versions match sandbox/Dockerfile.
FROM ubuntu:24.04

ARG ANSIBLE_CORE=2.21.7
ARG ANSIBLE_POSIX=2.2.2
ARG COMMUNITY_GENERAL=14.1.0

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       systemd systemd-sysv python3 python3-apt python3-venv sudo ca-certificates iproute2 \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv --system-site-packages /opt/ansible \
    && /opt/ansible/bin/pip install --no-cache-dir ansible-core==${ANSIBLE_CORE} \
    && /opt/ansible/bin/ansible-galaxy collection install -p /opt/ansible/collections \
       ansible.posix:${ANSIBLE_POSIX} community.general:${COMMUNITY_GENERAL}

ENV ANSIBLE_COLLECTIONS_PATH=/opt/ansible/collections
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
