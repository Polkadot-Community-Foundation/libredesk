#!/usr/bin/env bash
# Install or update Libredesk on the PCF Tools box. Runs as root over SSM (scripts/pcf/ssm_deploy.sh),
# from an unpacked copy of deploy/pcf and scripts/pcf. Safe to re-run.
#   remote_deploy.sh install   packages, user, release, secrets, database, service; localhost only
#   remote_deploy.sh live      portal registration, port registry, Caddy site behind the portal login
set -euo pipefail

STAGE="${1:?usage: remote_deploy.sh install|live}"
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
export HOME="${HOME:-/root}"   # SSM runs commands without HOME
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-eu-central-1}"

SLUG=libredesk
VERSION=2.10.0-rc.3
SHA256=7cda3aa69b3b1396b467d874de1923673099c70f341b6103f1901198b52e966b   # libredesk_${VERSION}_linux_amd64.tar.gz
PORT=8440
HOST=support.tools.pcf.network

APP_DIR=/opt/pcf-$SLUG
APP_USER=pcf-$SLUG
SERVICE=pcf-$SLUG
SHARED=$APP_DIR/shared
STATIC=$APP_DIR/static
BACKUPS=/var/backups/pcf-$SLUG
LIB=/usr/local/lib/pcf-$SLUG
REL=$APP_DIR/releases/$VERSION
UNIT=/etc/systemd/system/$SERVICE.service
SITE=/etc/caddy/sites/$SLUG.caddy
PORTS=/etc/pcf-tools/ports
RENDER_SECRETS=/usr/local/lib/pcf-tools/render_secrets.py
PORTAL_REGISTER=/opt/pcf-portal/current/.venv/bin/pcf-portal-register
PORTAL_CONFIG=/opt/pcf-portal/shared/config.toml

log() { echo "[deploy $SLUG] $*"; }
die() { echo "[deploy $SLUG] ERROR: $*" >&2; exit 1; }
envval() { sed -n "s/^$1=//p" "$SHARED/.env"; }
as_pg() { (cd / && runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qAt "$@"); }
# Runs the binary as the app user with shared/.env loaded, the way the service does.
run_app() {
  (cd "$SHARED" && runuser -u "$APP_USER" -- sh -c 'set -a; . ./.env; set +a; exec "$@"' sh "$REL/libredesk" "$@" --config "$SHARED/config.toml")
}
healthy() {
  for _ in $(seq 1 30); do
    curl -fsS -o /dev/null "http://127.0.0.1:$PORT/health" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}
check_port() {
  local owner
  owner="$(cat "$PORTS/$PORT" 2>/dev/null || true)"
  [ -z "$owner" ] || [ "$owner" = "$SLUG" ] || die "port $PORT belongs to '$owner'"
}
# The tools already on this box (portal, feedback) and Caddy. A deploy must leave them as it found them.
neighbours_ok() {
  local url bad=0
  for url in http://127.0.0.1:8400/healthz http://127.0.0.1:8420/api/health; do
    curl -fsS -m 5 -o /dev/null "$url" 2>/dev/null || { echo "[deploy $SLUG] not healthy: $url" >&2; bad=1; }
  done
  systemctl is-active --quiet caddy || { echo "[deploy $SLUG] not active: caddy" >&2; bad=1; }
  return "$bad"
}
finish() {
  local rc=$?
  if ! neighbours_ok; then
    echo "[deploy $SLUG] ERROR: a tool that was healthy before this deploy is not healthy now" >&2
    [ "$rc" != 0 ] || rc=1
  fi
  exit "$rc"
}
listening() { ss -tlnH "sport = :$1" | grep -q .; }

install_stage() {
  check_port

  # First install only: enough room, and nothing else on the ports we're about to use.
  if [ ! -e "$UNIT" ]; then
    avail_mb="$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)"
    disk_mb="$(df -Pm / | awk 'NR==2 {print $4}')"
    log "available: ${avail_mb} MB memory, ${disk_mb} MB disk"
    [ "$avail_mb" -ge 700 ] || die "only ${avail_mb} MB memory available; want 700"
    [ "$disk_mb" -ge 5000 ] || die "only ${disk_mb} MB disk free; want 5000"
    ! listening "$PORT" || die "something already listens on $PORT"
    command -v psql >/dev/null || ! listening 5432 || die "something that isn't our Postgres listens on 5432"
    # Redis gets our password and memory cap, so it must not be one another tool already relies on.
    ! command -v redis-server >/dev/null || [ -e /etc/redis/pcf.conf ] || die "redis-server is already installed and not ours"
    ! listening 6379 || die "something that isn't our Redis listens on 6379"
  fi

  # The slice goes in before the packages, so Redis starts inside it. Postgres stays out: other tools on the
  # box keep their databases in it, and the slice's OOM kills must not reach them.
  changed=0
  if ! cmp -s "$HERE/deploy/pcf/libredesk.slice" /etc/systemd/system/libredesk.slice; then
    install -m 644 "$HERE/deploy/pcf/libredesk.slice" /etc/systemd/system/libredesk.slice
    changed=1
  fi
  dropin=/etc/systemd/system/redis-server.service.d/libredesk-slice.conf
  if [ ! -e "$dropin" ]; then
    install -d "$(dirname "$dropin")"
    printf '# Installed by the Libredesk repo (scripts/pcf/remote_deploy.sh).\n[Service]\nSlice=libredesk.slice\n' > "$dropin"
    changed=1
  fi
  # Earlier installs put Postgres in the slice too. It leaves at its next restart, which we don't force.
  if [ -e /etc/systemd/system/postgresql@.service.d/libredesk-slice.conf ]; then
    rm -f /etc/systemd/system/postgresql@.service.d/libredesk-slice.conf
    rmdir /etc/systemd/system/postgresql@.service.d 2>/dev/null || true
    changed=1
  fi
  [ "$changed" = 0 ] || systemctl daemon-reload

  export DEBIAN_FRONTEND=noninteractive
  if ! command -v psql >/dev/null || ! command -v redis-server >/dev/null; then
    log "installing postgresql and redis-server"
    apt-get update -qq
    # Only add packages: refuse if apt would upgrade or remove anything the other tools run on.
    sim="$(apt-get install -s postgresql redis-server)"
    if echo "$sim" | grep -E '^(Remv |Inst [^ ]+ \[)' >&2; then
      die "apt would upgrade or remove the packages above; not installing"
    fi
    # NEEDRESTART_SUSPEND: don't let the apt hook restart services that belong to other tools.
    NEEDRESTART_SUSPEND=1 apt-get install -y -qq postgresql redis-server >/var/log/pcf-libredesk-apt.log 2>&1 \
      || { tail -n 30 /var/log/pcf-libredesk-apt.log >&2; die "apt-get install failed"; }
  fi

  id "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
  # Only shared/ belongs to the app user. Everything root touches lives outside it, so the app user
  # can't plant a symlink that root then writes through.
  install -d -o root -g root -m 755 "$APP_DIR"
  chown root:root "$APP_DIR"; chmod 755 "$APP_DIR"
  install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$SHARED" "$SHARED/uploads"
  install -d -m 755 "$APP_DIR/releases"

  # The release stays root-owned: the service can run the binary but not replace it.
  if [ ! -x "$REL/libredesk" ]; then
    log "downloading v$VERSION"
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/rel.tar.gz" \
      "https://github.com/abhinavxd/libredesk/releases/download/v$VERSION/libredesk_${VERSION}_linux_amd64.tar.gz"
    echo "$SHA256  $tmp/rel.tar.gz" | sha256sum -c - >/dev/null || { rm -rf "$tmp"; die "release checksum mismatch"; }
    install -d -m 755 "$REL"
    tar -xzf "$tmp/rel.tar.gz" -C "$REL" --no-same-owner libredesk
    chmod 755 "$REL/libredesk"
    rm -rf "$tmp"
  fi

  install -m 640 -o root -g "$APP_USER" "$HERE/deploy/pcf/config.toml" "$SHARED/config.toml"

  # PCF branding: copies of the release's own templates with the "Powered by libredesk" lines replaced,
  # loaded over the embedded ones with --static-dir. Re-copy them from the new release on every upgrade.
  [ "$(cat "$HERE/deploy/pcf/static.version")" = "$VERSION" ] \
    || die "deploy/pcf/static was copied from v$(cat "$HERE/deploy/pcf/static.version"); refresh it from v$VERSION first"
  # Staged and swapped inside the root-owned $APP_DIR.
  rm -rf "$STATIC.new" "$STATIC.old"
  cp -r "$HERE/deploy/pcf/static" "$STATIC.new"
  chown -R root:root "$STATIC.new"
  chmod -R u=rwX,go=rX "$STATIC.new"
  [ ! -e "$STATIC" ] || mv -T "$STATIC" "$STATIC.old"
  mv -T "$STATIC.new" "$STATIC"
  rm -rf "$STATIC.old"
  # Earlier installs kept it in the app-owned shared/; the service no longer reads it there.
  rm -rf --one-file-system "$SHARED/static" "$SHARED/static.new"

  log "rendering secrets from /pcf-tools/$SLUG/"
  uv run --quiet --no-project --with boto3 python "$RENDER_SECRETS" --slug "$SLUG" --shared "$SHARED" --user "$APP_USER"
  for v in LIBREDESK_APP__ENCRYPTION_KEY LIBREDESK_DB__PASSWORD LIBREDESK_REDIS__PASSWORD LIBREDESK_SYSTEM_USER_PASSWORD; do
    [ -n "$(envval "$v")" ] || die "missing parameter /pcf-tools/$SLUG/env/$v"
  done

  # Redis: localhost, password (other tools' users share this box), capped memory.
  redis_conf="$(mktemp)"
  printf 'bind 127.0.0.1 -::1\nrequirepass %s\nmaxmemory 128mb\n' "$(envval LIBREDESK_REDIS__PASSWORD)" > "$redis_conf"
  if ! cmp -s "$redis_conf" /etc/redis/pcf.conf || ! grep -qxF 'include /etc/redis/pcf.conf' /etc/redis/redis.conf; then
    install -m 640 -o redis -g redis "$redis_conf" /etc/redis/pcf.conf
    if ! grep -qxF 'include /etc/redis/pcf.conf' /etc/redis/redis.conf; then
      cp -a /etc/redis/redis.conf "/etc/redis/redis.conf.bak.$(date +%Y%m%d%H%M%S)"
      printf '\n# PCF Tools (Libredesk repo, scripts/pcf/remote_deploy.sh)\ninclude /etc/redis/pcf.conf\n' >> /etc/redis/redis.conf
    fi
    systemctl restart redis-server
  fi
  rm -f "$redis_conf"
  systemctl enable --now redis-server >/dev/null 2>&1
  [ "$(REDISCLI_AUTH="$(envval LIBREDESK_REDIS__PASSWORD)" redis-cli -h 127.0.0.1 ping)" = PONG ] || die "redis didn't answer with the password"

  # Postgres: role, database and extension. The password goes in on stdin, never on a command line.
  systemctl enable --now postgresql >/dev/null 2>&1
  as_pg <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'libredesk') THEN CREATE ROLE libredesk LOGIN; END IF;
END \$\$;
ALTER ROLE libredesk PASSWORD '$(envval LIBREDESK_DB__PASSWORD | sed "s/'/''/g")';
SQL
  [ "$(as_pg -c "SELECT 1 FROM pg_database WHERE datname = 'libredesk'")" = 1 ] \
    || (cd / && runuser -u postgres -- createdb -O libredesk libredesk)
  as_pg -d libredesk -c "CREATE EXTENSION IF NOT EXISTS pg_trgm"

  # The release running now, if any. A new version that fails its health check rolls back to it.
  prev="$(readlink "$APP_DIR/current" 2>/dev/null || true)"
  install -d -o root -g root -m 700 "$BACKUPS"
  if [ -n "$prev" ] && [ "$prev" != "$REL" ]; then
    # Named like the nightly dumps, so libredesk-backup.sh rotates it out after 7 days.
    log "dumping the database before upgrading from $(basename "$prev")"
    (umask 077; cd / && runuser -u postgres -- pg_dump -Fc -d libredesk > "$BACKUPS/.preupgrade.$$" \
      && mv -f "$BACKUPS/.preupgrade.$$" "$BACKUPS/libredesk-preupgrade-$VERSION.dump")
  fi

  log "installing or upgrading the schema"
  run_app --install --idempotent-install --yes
  run_app --upgrade --yes
  # Only while it still holds the default, so a later change in Admin > General sticks.
  as_pg -d libredesk -c "UPDATE settings SET value = '\"https://$HOST\"'::jsonb WHERE key = 'app.root_url' AND value IN ('\"http://localhost:9000\"'::jsonb, '\"https://libredesk.tools.pcf.network\"'::jsonb)"

  if ! cmp -s "$HERE/deploy/pcf/$SERVICE.service" "$UNIT"; then
    log "updating $SERVICE.service"
    install -m 644 "$HERE/deploy/pcf/$SERVICE.service" "$UNIT"
    systemctl daemon-reload
  fi
  systemctl enable "$SERVICE" >/dev/null 2>&1

  # Nightly dump + uploads (before the box's 03:00 UTC EBS snapshot), the automatic-reply circuit breaker,
  # and failure alerts to the libredesk-alerts SNS topic.
  install -d -o root -g root -m 755 "$LIB"
  install -m 755 "$HERE/deploy/pcf/libredesk-backup.sh" "$LIB/backup.sh"
  install -m 755 "$HERE/deploy/pcf/libredesk-mailwatch.sh" "$LIB/mailwatch.sh"
  install -m 755 "$HERE/deploy/pcf/libredesk-alert.sh" "$LIB/alert.sh"
  install -d -o root -g root -m 700 "$BACKUPS"
  # Earlier installs kept backups under $APP_DIR/backups.
  if [ -d "$APP_DIR/backups" ]; then
    find "$APP_DIR/backups" -type f \( -name '*.dump' -o -name '*.tar.gz' -o -name '*.sql' \) -exec mv -n -t "$BACKUPS" {} +
    rm -rf --one-file-system "$APP_DIR/backups"
  fi
  units_changed=0
  for u in "$SERVICE-backup.service" "$SERVICE-backup.timer" "$SERVICE-mailwatch.service" "$SERVICE-mailwatch.timer" "$SERVICE-alert@.service"; do
    if ! cmp -s "$HERE/deploy/pcf/$u" "/etc/systemd/system/$u"; then
      install -m 644 "$HERE/deploy/pcf/$u" "/etc/systemd/system/$u"
      units_changed=1
    fi
  done
  [ "$units_changed" = 0 ] || systemctl daemon-reload
  systemctl enable --now "$SERVICE-backup.timer" "$SERVICE-mailwatch.timer" >/dev/null 2>&1

  ln -sfn "$REL" "$APP_DIR/current.tmp"
  mv -Tf "$APP_DIR/current.tmp" "$APP_DIR/current"
  systemctl restart "$SERVICE"
  if ! healthy; then
    journalctl -u "$SERVICE" -n 40 --no-pager >&2 || true
    if [ -n "$prev" ] && [ "$prev" != "$REL" ] && [ -x "$prev/libredesk" ]; then
      ln -sfn "$prev" "$APP_DIR/current.tmp"
      mv -Tf "$APP_DIR/current.tmp" "$APP_DIR/current"
      systemctl restart "$SERVICE"
      healthy || die "v$VERSION failed its health check, and so did $(basename "$prev") after rolling back"
      die "v$VERSION failed its health check; rolled back to $(basename "$prev"). The schema is already upgraded: the dump from before is $BACKUPS/libredesk-preupgrade-$VERSION.dump"
    fi
    die "health check failed: http://127.0.0.1:$PORT/health"
  fi
  log "healthy: http://127.0.0.1:$PORT/health"

  if runuser -u "$APP_USER" -- curl -s -m 3 -o /dev/null http://169.254.169.254/; then
    die "metadata guard FAILED: $APP_USER reached the metadata service"
  fi
  log "installed v$VERSION (not public yet; run the live stage)"
}

live_stage() {
  healthy || die "the service isn't healthy; run the install stage first"
  check_port

  # Until the slug is registered in the portal, /auth/verify answers 403 for everyone.
  if [ -x "$PORTAL_REGISTER" ]; then
    sudo -u pcf-portal -H "$PORTAL_REGISTER" --config "$PORTAL_CONFIG" --slug "$SLUG" \
      --name "Libredesk" --url "https://$HOST" --description "Support desk for email and live chat (internal test)."
  else
    log "the portal on this box has no pcf-portal-register yet: register slug '$SLUG' on https://tools.pcf.network/admin"
  fi

  install -d "$PORTS"
  echo "$SLUG" > "$PORTS/$PORT"

  new_site="$HERE/deploy/pcf/$SLUG.caddy"
  if ! cmp -s "$new_site" "$SITE"; then
    backup=""
    if [ -e "$SITE" ]; then backup="$SITE.bak.$(date +%Y%m%d%H%M%S)"; cp -a "$SITE" "$backup"; fi
    install -D -m 644 "$new_site" "$SITE"
    if ! caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
      if [ -n "$backup" ]; then mv -f "$backup" "$SITE"; else rm -f "$SITE"; fi
      die "the Caddy file didn't validate; restored the previous state (the service itself is running)"
    fi
    systemctl reload caddy
  fi
  log "live: https://$HOST behind the portal login"
}

[ "$(id -u)" = 0 ] || die "run as root"
neighbours_ok || die "the portal, feedback or Caddy isn't healthy before this deploy; not touching the box"
trap finish EXIT
case "$STAGE" in
  install) install_stage ;;
  live) live_stage ;;
  *) die "unknown stage '$STAGE' (install|live)" ;;
esac
