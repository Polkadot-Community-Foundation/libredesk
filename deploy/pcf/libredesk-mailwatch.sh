#!/bin/sh
# Circuit breaker for automatic replies. Every inbound email can trigger the auto-ack, sent through the same Gmail
# login as agent replies; a flood (or spoofed senders) could burn the account's sending limit. If the System user
# sent more than LIMIT replies in the last hour, disable the auto-ack rule, reload Libredesk and email an alert.
# The auto-resolve rule's replies (triage_setup.py) don't count: a batch of them is expected, not a flood.
# Re-enable the rule in Admin > Automations once the cause is understood. Installed by scripts/pcf/remote_deploy.sh.
set -eu
LIMIT=60
RULE="New email: assign to Support and acknowledge"
# Must match the auto-resolve reply in triage_setup.py.
AUTO_RESOLVE="closing this conversation for now"
cd /
q() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qAt -d libredesk -c "$1"; }

sent=$(q "SELECT count(*) FROM conversation_messages m JOIN users u ON u.id = m.sender_id
          WHERE u.email = 'System' AND m.type = 'outgoing' AND m.created_at > now() - interval '1 hour'
            AND m.content NOT LIKE '%$AUTO_RESOLVE%'")
echo "automatic replies in the last hour: $sent (limit $LIMIT)"
[ "$sent" -gt "$LIMIT" ] || exit 0
[ "$(q "SELECT enabled FROM automation_rules WHERE name = '$RULE'")" = t ] || { echo "rule already disabled"; exit 0; }

q "UPDATE automation_rules SET enabled = false WHERE name = '$RULE'"
systemctl restart pcf-libredesk
/usr/local/lib/pcf-libredesk/alert.sh "Libredesk sent $sent automatic replies in the last hour (limit $LIMIT). The rule '$RULE' is now DISABLED: new emails are not acknowledged or assigned to Support. Check the inbox for a flood or spoofed senders, then re-enable it in Admin > Automations."
