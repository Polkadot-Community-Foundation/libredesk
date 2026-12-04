#!/usr/bin/env python3
"""Email inbox help@polkadot.com (Google mailbox help@pcf.network) + agent email notifications.

Env: LD_BASE, LD_USER, LD_PASS (System login), MAIL_PASS (Google app password for help@pcf.network)
Prints the inbox id. Notification settings need an app restart to take effect.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402

MAILBOX = "help@pcf.network"
FROM = "Polkadot Support <help@polkadot.com>"
PW = os.environ["MAIL_PASS"].replace(" ", "")


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})

    inboxes = call("GET", "/api/v1/inboxes") or []
    if isinstance(inboxes, dict):
        inboxes = inboxes.get("results") or []
    ib = next((i for i in inboxes if i.get("name") == "Polkadot Support"), None)
    body = {"name": "Polkadot Support", "channel": "email", "from": FROM, "aliases": [], "from_name_template": "",
            "enabled": True, "csat_enabled": True, "prompt_tags_on_reply": False, "reopen_window_hours": 0,
            "config": {"auth_type": "password", "reply_to": "", "enable_plus_addressing": True,
                       "imap": [{"host": "imap.gmail.com", "port": 993, "username": MAILBOX, "password": PW, "mailbox": "INBOX",
                                 "tls_type": "tls", "tls_skip_verify": False, "read_interval": "1m", "scan_inbox_since": "48h"}],
                       "smtp": [{"host": "smtp.gmail.com", "port": 587, "username": MAILBOX, "password": PW, "auth_protocol": "login",
                                 "tls_type": "starttls", "tls_skip_verify": False, "max_conns": 5, "max_msg_retries": 3,
                                 "idle_timeout": "25s", "pool_wait_timeout": "120s", "hello_hostname": ""}]}}
    ib = call("PUT", "/api/v1/inboxes/%d" % ib["id"], body) if ib else call("POST", "/api/v1/inboxes", body)

    ns = call("GET", "/api/v1/settings/notifications/email")
    ns.update({"notification.email.enabled": True, "notification.email.host": "smtp.gmail.com", "notification.email.port": 587,
               "notification.email.username": MAILBOX, "notification.email.password": PW,
               "notification.email.auth_protocol": "login", "notification.email.tls_type": "starttls",
               "notification.email.tls_skip_verify": False, "notification.email.email_address": FROM,
               "notification.email.max_conns": 2, "notification.email.idle_timeout": "25s",
               "notification.email.wait_timeout": "60s", "notification.email.max_msg_retries": 3})
    call("PUT", "/api/v1/settings/notifications/email", ns)
    print(json.dumps({"inbox_id": ib["id"]}))


if __name__ == "__main__":
    main()
