#!/bin/sh
# Nightly Libredesk backup on the PCF Tools box: database dump + uploads, kept 7 days.
# Runs before the 03:00 UTC EBS snapshot (DLM policy "Daily EBS snapshots of the PCF Tools instance"),
# so every snapshot carries a consistent dump. Installed by scripts/pcf/remote_deploy.sh.
# Runs as root, so it only writes in a root-owned directory: nothing the app user can plant a symlink in.
set -eu
umask 077
DIR=/var/backups/pcf-libredesk
KEEP_DAYS=7
STAMP=$(date -u +%Y%m%d)

install -d -o root -g root -m 700 "$DIR"
cd /
dump=$(mktemp "$DIR/.libredesk-$STAMP.XXXXXX")
up=$(mktemp "$DIR/.uploads-$STAMP.XXXXXX")
trap 'rm -f "$dump" "$up"' EXIT
runuser -u postgres -- pg_dump -Fc -d libredesk > "$dump"
pg_restore -l "$dump" >/dev/null
# tar stores symlinks inside uploads/ as links; it doesn't follow them.
tar -czf "$up" -C /opt/pcf-libredesk/shared uploads
mv -f "$dump" "$DIR/libredesk-$STAMP.dump"
mv -f "$up" "$DIR/uploads-$STAMP.tar.gz"
trap - EXIT

find "$DIR" -maxdepth 1 -type f \( -name 'libredesk-*.dump' -o -name 'uploads-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
find "$DIR" -maxdepth 1 -type f -name '.*' -mmin +120 -delete
echo "backup ok: $(du -ch "$DIR/libredesk-$STAMP.dump" "$DIR/uploads-$STAMP.tar.gz" | tail -1)"
