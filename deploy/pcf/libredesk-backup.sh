#!/bin/sh
# Nightly Libredesk backup on the PCF Tools box: database dump + uploads, kept 7 days.
# Runs before the 03:00 UTC EBS snapshot (DLM policy "Daily EBS snapshots of the PCF Tools instance"),
# so every snapshot carries a consistent dump. Installed by scripts/pcf/remote_deploy.sh.
set -eu
ROOT=/opt/pcf-libredesk/backups
DIR=$ROOT/daily
KEEP_DAYS=7
STAMP=$(date -u +%Y%m%d)

install -d -o postgres -g postgres -m 700 "$ROOT" "$DIR"
cd /
runuser -u postgres -- pg_dump -Fc -d libredesk -f "$DIR/libredesk-$STAMP.dump.tmp"
runuser -u postgres -- pg_restore -l "$DIR/libredesk-$STAMP.dump.tmp" >/dev/null
mv -f "$DIR/libredesk-$STAMP.dump.tmp" "$DIR/libredesk-$STAMP.dump"
tar -czf "$DIR/uploads-$STAMP.tar.gz.tmp" -C /opt/pcf-libredesk/shared uploads
mv -f "$DIR/uploads-$STAMP.tar.gz.tmp" "$DIR/uploads-$STAMP.tar.gz"
chmod 600 "$DIR/libredesk-$STAMP.dump" "$DIR/uploads-$STAMP.tar.gz"

find "$DIR" -maxdepth 1 \( -name 'libredesk-*.dump' -o -name 'uploads-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
find "$DIR" -maxdepth 1 -name '*.tmp' -mmin +120 -delete
echo "backup ok: $(du -ch "$DIR/libredesk-$STAMP.dump" "$DIR/uploads-$STAMP.tar.gz" | tail -1)"
