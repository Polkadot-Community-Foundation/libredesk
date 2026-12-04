#!/bin/sh
# Send one alert to the libredesk-alerts SNS topic (email). Needs sns:Publish on the topic for the instance role.
# Usage: alert.sh "message"
set -eu
TOPIC=arn:aws:sns:us-east-1:756250138421:libredesk-alerts
export HOME="${HOME:-/root}"
cd /
exec uv run --quiet --no-project --with boto3 python -c '
import sys, boto3
boto3.client("sns", region_name="us-east-1").publish(TopicArn=sys.argv[1], Subject="Libredesk alert", Message=sys.argv[2])
' "$TOPIC" "$1"
