#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
mkdir -p backups
name="backups/dpm-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$name.tmp"' EXIT HUP INT TERM
docker compose exec -T db pg_dump -U dpm -d dpm -Fc > "$name.tmp"
test -s "$name.tmp"
docker compose exec -T db pg_restore --list < "$name.tmp" >/dev/null
mv "$name.tmp" "$name"
printf '%s\n' "$name"
