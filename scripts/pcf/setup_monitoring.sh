#!/usr/bin/env bash
# Uptime alerts for Libredesk: Route 53 health checks on the public help centre and the app (via the public
# CSAT page, which reaches Libredesk itself), CloudWatch alarms in us-east-1 (where Route 53 metrics live),
# and an SNS email topic. About $1.50/month. Run once; the email subscription needs confirming from the inbox.
# Usage: AWS_PROFILE=pcf-prod scripts/pcf/setup_monitoring.sh alerts@example.org
set -euo pipefail
EMAIL="${1:?usage: setup_monitoring.sh <alert email>}"
export AWS_PAGER=""
# Route 53 only searches the first 5120 bytes of the body, so match text near the top of each page.

mk() {
  local id
  id="$(aws route53 create-health-check --caller-reference "libredesk-$1-$(date +%s)" \
    --health-check-config "{\"Type\":\"HTTPS_STR_MATCH\",\"FullyQualifiedDomainName\":\"$2\",\"Port\":443,\"ResourcePath\":\"$3\",\"SearchString\":\"$4\",\"RequestInterval\":30,\"FailureThreshold\":3,\"EnableSNI\":true}" \
    --query HealthCheck.Id --output text)"
  aws route53 change-tags-for-resource --resource-type healthcheck --resource-id "$id" \
    --add-tags Key=Name,Value="libredesk-$1" Key=App,Value=pcf-tools
  echo "$id"
}

HC_HELP="$(mk help-centre help.tools.pcf.network /en "Polkadot Help Centre")"
HC_APP="$(mk app support.tools.pcf.network /csat/00000000-0000-0000-0000-000000000000 "Polkadot Community Foundation")"
TOPIC="$(aws sns create-topic --region us-east-1 --name libredesk-alerts --tags Key=App,Value=pcf-tools --query TopicArn --output text)"
aws sns subscribe --region us-east-1 --topic-arn "$TOPIC" --protocol email --notification-endpoint "$EMAIL" >/dev/null

for pair in "$HC_HELP:help-centre" "$HC_APP:app"; do
  id="${pair%%:*}"; name="${pair#*:}"
  aws cloudwatch put-metric-alarm --region us-east-1 --alarm-name "libredesk-$name-down" \
    --alarm-description "Libredesk $name failed the Route 53 health check" \
    --namespace AWS/Route53 --metric-name HealthCheckStatus --dimensions Name=HealthCheckId,Value="$id" \
    --statistic Minimum --period 60 --evaluation-periods 2 --threshold 1 --comparison-operator LessThanThreshold \
    --treat-missing-data breaching --alarm-actions "$TOPIC" --ok-actions "$TOPIC"
done

echo "health checks: help-centre=$HC_HELP app=$HC_APP"
echo "topic: $TOPIC"
echo "Confirm the subscription email sent to $EMAIL, or no alerts arrive."
