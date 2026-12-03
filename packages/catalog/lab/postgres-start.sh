#!/bin/sh
# Lab stand-in for a managed database with automatic failover. Not for production use.
# Ordinal 0 starts as primary. Any other pod, or a pod that finds another writable peer,
# copies that primary and follows it. A standby that cannot reach a writable peer three times
# in a row promotes itself, as a managed multi-zone database would fail over.
set -eu
PGDATA=/var/lib/postgresql/data/pgdata
export PGDATA PGPASSWORD="$POSTGRES_PASSWORD"
self=$(hostname)
ordinal=${self##*-}

writable_peer() {
  for peer in $PEERS; do
    case "$peer" in "$self".*) continue ;; esac
    if [ "$(psql -h "$peer" -U postgres -d postgres -tAc 'select not pg_is_in_recovery()' \
        2>/dev/null)" = t ]; then
      echo "$peer"
      return 0
    fi
  done
  return 1
}

running_peer() {
  for peer in $PEERS; do
    case "$peer" in "$self".*) continue ;; esac
    pg_isready -q -h "$peer" -t 2 && return 0
  done
  return 1
}

follow() {
  rm -rf "$PGDATA"
  pg_basebackup -h "$1" -U postgres -D "$PGDATA" -R -X stream -c fast
  chmod 700 "$PGDATA"
}

if [ -s "$PGDATA/PG_VERSION" ] && [ ! -f "$PGDATA/standby.signal" ]; then
  # A primary coming back after a failover must not become a second primary.
  if primary=$(writable_peer); then follow "$primary"; fi
fi
while [ ! -s "$PGDATA/PG_VERSION" ]; do
  if primary=$(writable_peer); then
    follow "$primary"
  elif running_peer; then
    sleep 2  # a standby is still up and will promote itself: wait and copy it, never start empty
  elif [ "$ordinal" = 0 ]; then
    printf '%s\n' "$POSTGRES_PASSWORD" > /tmp/pw
    initdb -D "$PGDATA" -U postgres --pwfile=/tmp/pw --auth=scram-sha-256 >/dev/null
    rm -f /tmp/pw
    printf 'host all all all scram-sha-256\nhost replication all all scram-sha-256\n' \
      >> "$PGDATA/pg_hba.conf"
    printf "listen_addresses = '*'\n" >> "$PGDATA/postgresql.conf"
  else
    sleep 2
  fi
done

postgres -D "$PGDATA" &
pid=$!
trap 'kill -TERM "$pid"; wait "$pid"; exit 0' TERM INT
misses=0
while kill -0 "$pid" 2>/dev/null; do
  sleep 2
  if [ -f "$PGDATA/standby.signal" ] && pg_isready -q -h 127.0.0.1; then
    if writable_peer >/dev/null; then
      misses=0
    else
      misses=$((misses + 1))
      if [ "$misses" -ge 3 ]; then
        echo "no writable peer for 6 seconds: promoting"
        psql -h 127.0.0.1 -U postgres -d postgres -tAc 'select pg_promote()' || true
        misses=0
      fi
    fi
  fi
done
wait "$pid"
