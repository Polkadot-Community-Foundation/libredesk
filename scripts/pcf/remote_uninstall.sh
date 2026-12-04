#!/usr/bin/env bash
# Remove Libredesk from the PCF Tools box. Runs as root over SSM (scripts/pcf/ssm_deploy.sh uninstall).
# This DROPS the Libredesk database. Afterwards, remove the app on https://tools.pcf.network/admin.
#   remote_uninstall.sh           service, Caddy site, port entry, database and role, Redis password
#   remote_uninstall.sh --purge   also /opt/pcf-libredesk, the backups, the user, and the postgresql + redis-server packages
set -euo pipefail

PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1
export HOME="${HOME:-/root}"

SLUG=libredesk
PORT=8440
APP_DIR=/opt/pcf-$SLUG
APP_USER=pcf-$SLUG
SERVICE=pcf-$SLUG
SITE=/etc/caddy/sites/$SLUG.caddy
PORTS=/etc/pcf-tools/ports

log() { echo "[uninstall $SLUG] $*"; }
die() { echo "[uninstall $SLUG] ERROR: $*" >&2; exit 1; }
as_pg() { (cd / && runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qAt "$@"); }
[ "$(id -u)" = 0 ] || die "run as root"

if [ -e "$SITE" ]; then
  mv -f "$SITE" "$SITE.removed.$(date +%Y%m%d%H%M%S)"
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || die "Caddy config no longer validates"
  systemctl reload caddy
  log "Caddy site removed"
fi

systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/$SERVICE.service"
systemctl disable --now "$SERVICE-backup.timer" "$SERVICE-mailwatch.timer" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/$SERVICE-backup.service" "/etc/systemd/system/$SERVICE-backup.timer" \
  "/etc/systemd/system/$SERVICE-mailwatch.service" "/etc/systemd/system/$SERVICE-mailwatch.timer" "/etc/systemd/system/$SERVICE-alert@.service"
rm -rf "/usr/local/lib/pcf-$SLUG"
systemctl daemon-reload
[ "$(cat "$PORTS/$PORT" 2>/dev/null || true)" = "$SLUG" ] && rm -f "$PORTS/$PORT"
log "service removed"

if command -v psql >/dev/null && systemctl is-active --quiet postgresql; then
  as_pg -c "DROP DATABASE IF EXISTS libredesk WITH (FORCE)"
  as_pg -c "DROP ROLE IF EXISTS libredesk"
  log "database and role dropped"
fi

if [ -e /etc/redis/pcf.conf ]; then
  sed -i '/^# PCF Tools (Libredesk repo/d; /^include \/etc\/redis\/pcf\.conf$/d' /etc/redis/redis.conf
  rm -f /etc/redis/pcf.conf
  systemctl restart redis-server || true
  redis-cli -h 127.0.0.1 flushall >/dev/null 2>&1 || true
  log "redis reset"
fi

rm -f /etc/systemd/system/postgresql@.service.d/libredesk-slice.conf /etc/systemd/system/redis-server.service.d/libredesk-slice.conf
rmdir /etc/systemd/system/postgresql@.service.d /etc/systemd/system/redis-server.service.d 2>/dev/null || true
rm -f /etc/systemd/system/libredesk.slice
systemctl daemon-reload

if [ "$PURGE" = 1 ]; then
  # Refuse to take Postgres away from another tool.
  if command -v psql >/dev/null && systemctl is-active --quiet postgresql; then
    others="$(as_pg -c "SELECT count(*) FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'")"
    [ "$others" = 0 ] || die "postgres holds $others other database(s); not purging packages"
  fi
  export DEBIAN_FRONTEND=noninteractive
  apt-get purge -y -qq 'postgresql*' redis-server redis-tools >/dev/null
  apt-get autoremove -y -qq >/dev/null
  rm -rf /var/lib/postgresql /etc/postgresql /var/lib/redis /etc/redis
  rm -rf -- "${APP_DIR:?}" "/var/backups/pcf-$SLUG"
  id "$APP_USER" >/dev/null 2>&1 && userdel -r "$APP_USER" 2>/dev/null || true
  log "purged packages, $APP_DIR and $APP_USER"
fi
[ "$PURGE" = 1 ] || [ ! -d "/var/backups/pcf-$SLUG" ] || log "backups kept in /var/backups/pcf-$SLUG (removed with --purge)"
log "done; remove the app on https://tools.pcf.network/admin"
