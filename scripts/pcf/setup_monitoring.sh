#!/usr/bin/env bash
# Uptime alerts for Libredesk: Route 53 health checks, CloudWatch alarms in us-east-1 (where Route 53 metrics live),
# and an SNS email topic that the box's backup and automatic-reply alerts also publish to. About $2/month.
#   help-centre  the public help centre
#   app          Libredesk itself, through the public CSAT page (skips the portal)
#   portal       the agent-app address through the portal: a 302 to the login page is healthy, a 5xx isn't
# Safe to re-run: existing checks (found by their caller reference, libredesk-<name>-<time>) and subscriptions are reused.
# Usage: AWS_PROFILE=pcf-prod scripts/pcf/setup_monitoring.sh alerts@example.org
set -euo pipefail
shopt -s inherit_errexit   # failures inside $(...) stop the script too
EMAIL="${1:?usage: setup_monitoring.sh <alert email>}"
export AWS_PAGER=""
# Route 53 only searches the first 5120 bytes of the body, so match text near the top of each page.

# mk <name> <host> <path> [search string]: prints the health check id, creating or updating it.
mk() {
  local name="libredesk-$1" id cfg
  if [ -n "${4:-}" ]; then
    cfg="{\"Type\":\"HTTPS_STR_MATCH\",\"FullyQualifiedDomainName\":\"$2\",\"Port\":443,\"ResourcePath\":\"$3\",\"SearchString\":\"$4\",\"RequestInterval\":30,\"FailureThreshold\":3,\"EnableSNI\":true}"
  else
    cfg="{\"Type\":\"HTTPS\",\"FullyQualifiedDomainName\":\"$2\",\"Port\":443,\"ResourcePath\":\"$3\",\"RequestInterval\":30,\"FailureThreshold\":3,\"EnableSNI\":true}"
  fi
  id="$(existing "$name")" || { echo "health check lookup failed" >&2; exit 1; }
  if [ -n "$id" ]; then
    aws route53 update-health-check --health-check-id "$id" --fully-qualified-domain-name "$2" --resource-path "$3" \
      ${4:+--search-string "$4"} >/dev/null
  else
    id="$(aws route53 create-health-check --caller-reference "$name-$(date +%s)" --health-check-config "$cfg" \
      --query HealthCheck.Id --output text)"
    aws route53 change-tags-for-resource --resource-type healthcheck --resource-id "$id" \
      --add-tags Key=Name,Value="$name" Key=App,Value=pcf-tools
  fi
  echo "$id"
}

# existing <name>: the id of the health check mk created for <name>, if any. Fails if the lookup fails,
# so a broken lookup never creates duplicates.
existing() {
  local id
  id="$(aws route53 list-health-checks \
    --query "HealthChecks[?starts_with(CallerReference, '$1-')].Id | [0]" --output text)" || return 1
  [ "$id" = None ] || echo "$id"
}

HC_HELP="$(mk help-centre help.polkadot.com /en "Polkadot Help Centre")"
HC_APP="$(mk app support.tools.pcf.network /csat/00000000-0000-0000-0000-000000000000 "Polkadot Community Foundation")"
HC_PORTAL="$(mk portal support.tools.pcf.network /)"

TOPIC="$(aws sns create-topic --region us-east-1 --name libredesk-alerts --tags Key=App,Value=pcf-tools --query TopicArn --output text)"
if ! aws sns list-subscriptions-by-topic --region us-east-1 --topic-arn "$TOPIC" \
     --query "Subscriptions[?Endpoint=='$EMAIL']" --output text | grep -q .; then
  aws sns subscribe --region us-east-1 --topic-arn "$TOPIC" --protocol email --notification-endpoint "$EMAIL" >/dev/null
  echo "Confirm the subscription email sent to $EMAIL, or no alerts arrive."
fi

for pair in "$HC_HELP:help-centre" "$HC_APP:app" "$HC_PORTAL:portal"; do
  id="${pair%%:*}"; name="${pair#*:}"
  aws cloudwatch put-metric-alarm --region us-east-1 --alarm-name "libredesk-$name-down" \
    --alarm-description "Libredesk $name failed the Route 53 health check" \
    --namespace AWS/Route53 --metric-name HealthCheckStatus --dimensions Name=HealthCheckId,Value="$id" \
    --statistic Minimum --period 60 --evaluation-periods 2 --threshold 1 --comparison-operator LessThanThreshold \
    --treat-missing-data breaching --alarm-actions "$TOPIC" --ok-actions "$TOPIC"
done

# The box publishes backup failures and automatic-reply alerts to the same topic.
ROLE="$(aws ec2 describe-instances --region eu-central-1 --filters Name=tag:App,Values=pcf-tools Name=instance-state-name,Values=running \
  --query 'Reservations[0].Instances[0].IamInstanceProfile.Arn' --output text | xargs -I{} basename {} \
  | xargs -I{} aws iam get-instance-profile --instance-profile-name {} --query 'InstanceProfile.Roles[0].RoleName' --output text)"
aws iam put-role-policy --role-name "$ROLE" --policy-name publish-libredesk-alerts --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"sns:Publish\",\"Resource\":\"$TOPIC\"}]}"

echo "health checks: help-centre=$HC_HELP app=$HC_APP portal=$HC_PORTAL"
echo "topic: $TOPIC (box role $ROLE may publish)"
