#!/usr/bin/env bash
# Run scripts/pcf/remote_deploy.sh or remote_uninstall.sh on the PCF Tools box over SSM.
# deploy/pcf and the remote scripts travel inside the commands themselves, so nothing goes through S3.
# SSM caps one command at 97 KB, so the bundle goes in pieces appended to a staging file on the box.
# Usage: AWS_PROFILE=pcf-prod scripts/pcf/ssm_deploy.sh install|live|uninstall [--purge]
set -euo pipefail

ACTION="${1:?usage: ssm_deploy.sh install|live|uninstall [--purge]}"
APP_TAG="${APP_TAG:-pcf-tools}"
export AWS_PAGER=""
cd "$(dirname "$0")/../.."

case "$ACTION" in
  install|live) RUN="bash \"\$D/scripts/pcf/remote_deploy.sh\" $ACTION" ;;
  uninstall)
    [ "${2:-}" = "" ] || [ "${2:-}" = "--purge" ] || { echo "unknown option: $2" >&2; exit 1; }
    RUN="bash \"\$D/scripts/pcf/remote_uninstall.sh\" ${2:-}" ;;
  *) echo "unknown action: $ACTION" >&2; exit 1 ;;
esac

PACK="$(tar -czf - deploy/pcf scripts/pcf/remote_deploy.sh scripts/pcf/remote_uninstall.sh | base64 -w0)"
# Staged in a root-only directory: in /var/tmp another user on the box could create the file first.
STAGE_DIR=/var/lib/pcf-libredesk-deploy
STAGE="$STAGE_DIR/bundle-$(date +%s)-$$.b64"
CHUNK=80000
TIMEOUT=1800   # the remote command's executionTimeout; we wait as long
PARAMS="$(mktemp)"
trap 'rm -f "$PARAMS"' EXIT

# Runs a /bin/sh script on every tagged instance, waits, prints the output; fails if any instance failed.
# Parameters go through a file: they are too big to pass as a command-line argument.
run_remote() {
  printf '%s' "$1" | jq -Rs --arg t "$TIMEOUT" '{commands: split("\n"), executionTimeout: [$t]}' >"$PARAMS"
  local cmd_id statuses inst inv status failed=0
  cmd_id="$(aws ssm send-command \
    --document-name AWS-RunShellScript \
    --targets "Key=tag:App,Values=$APP_TAG" \
    --comment "$2" \
    --parameters "file://$PARAMS" \
    --query Command.CommandId --output text)"
  echo "SSM command $cmd_id: $2 on instances tagged App=$APP_TAG"

  local poll="${POLL_SLEEP:-5}"
  for i in $(seq 1 $(( TIMEOUT / poll + 12 ))); do
    sleep "$poll"
    statuses="$(aws ssm list-command-invocations --command-id "$cmd_id" --query 'CommandInvocations[].Status' --output text)"
    [ -n "$statuses" ] || { [ "$i" -lt 6 ] && continue; echo "no instance tagged App=$APP_TAG picked up the command" >&2; return 1; }
    echo "$statuses" | grep -qE 'Pending|InProgress|Delayed' || break
  done

  for inst in $(aws ssm list-command-invocations --command-id "$cmd_id" --query 'CommandInvocations[].InstanceId' --output text); do
    inv="$(aws ssm get-command-invocation --command-id "$cmd_id" --instance-id "$inst" --output json)"
    status="$(jq -r .Status <<<"$inv")"
    echo "== $inst: $status"
    case "$status" in Pending|InProgress|Delayed) echo "still running after ${TIMEOUT}s; check it with: aws ssm get-command-invocation --command-id $cmd_id --instance-id $inst" >&2 ;; esac
    jq -r .StandardOutputContent <<<"$inv"
    jq -r .StandardErrorContent <<<"$inv" >&2
    [ "$status" = Success ] || failed=1
  done
  return "$failed"
}

# AWS-RunShellScript runs under /bin/sh (dash on Ubuntu): no bash-only syntax in the remote scripts.
n=$(( (${#PACK} + CHUNK - 1) / CHUNK ))
for ((k = 0; k < n; k++)); do
  op='>>'; prep=''
  # First piece: make the directory root-only and drop bundles an interrupted deploy left behind.
  [ "$k" = 0 ] && op='>' && prep="install -d -o root -g root -m 700 '$STAGE_DIR'; chown root:root '$STAGE_DIR'; chmod 700 '$STAGE_DIR'; find '$STAGE_DIR' -name '*.b64' -mmin +120 -delete; "
  run_remote "set -e; umask 077; ${prep}printf '%s' '${PACK:k*CHUNK:CHUNK}' $op '$STAGE'" "libredesk $ACTION: bundle $((k + 1))/$n" \
    || { echo "libredesk $ACTION: upload failed" >&2; exit 1; }
done

read -r -d '' REMOTE <<SCRIPT || true
set -eu
D=\$(mktemp -d)
trap 'rm -rf "\$D" "$STAGE"' EXIT
base64 -d '$STAGE' | tar -xzf - -C "\$D"
$RUN
SCRIPT
run_remote "$REMOTE" "libredesk $ACTION" || { echo "libredesk $ACTION failed" >&2; exit 1; }
