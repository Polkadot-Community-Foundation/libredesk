#!/usr/bin/env python3
"""Keep the team's queue calm: assignment cap, bulk-mail auto-close, spam macro, shared views, contact fields.
Re-runnable. Run after desk_setup.py and triage_setup.py.

Env: LD_BASE, LD_USER, LD_PASS, INBOX_ID
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402
from triage_setup import items, by_name, upsert_rule, BULK_MARKERS  # noqa: E402

INBOX = os.environ["INBOX_ID"]
MAX_AUTO_ASSIGNED = 15


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    out = {}
    st = {s["name"]: str(s["id"]) for s in items(call("GET", "/api/v1/statuses"))}
    pr = {p["name"]: str(p["id"]) for p in items(call("GET", "/api/v1/priorities"))}

    # Nobody gets more than MAX_AUTO_ASSIGNED open conversations from round robin; the rest wait in the team queue.
    for t in items(call("GET", "/api/v1/teams")):
        full = call("GET", "/api/v1/teams/%d" % t["id"])
        body = {k: full.get(k) for k in ("name", "emoji", "conversation_assignment_type", "timezone", "business_hours_id",
                                         "sla_policy_id", "skip_offline_agents")}
        body["max_auto_assigned_conversations"] = MAX_AUTO_ASSIGNED
        call("PUT", "/api/v1/teams/%d" % t["id"], body)
    out["teams_capped"] = MAX_AUTO_ASSIGNED

    # Newsletters and bulk mail: tag only, no auto-reply. Not closed: forwarded phishing and "how do I unsubscribe"
    # mail look the same, so a person decides.
    existing = {t["name"] for t in items(call("GET", "/api/v1/tags"))}
    for t in ("auto-mail", "spam"):
        if t not in existing:
            call("POST", "/api/v1/tags", {"name": t})
    old = by_name(call("GET", "/api/v1/automations/rules?type=new_conversation"), "Close newsletters and bulk mail")
    if old:
        call("DELETE", "/api/v1/automations/rules/%d" % old["id"])
    upsert_rule("Tag newsletters and bulk mail", "new_conversation",
                [{"logical_op": "OR", "rules": [{"field": "content", "field_type": "conversation", "operator": "contains",
                                                 "value": v, "case_sensitive_match": False} for v in BULK_MARKERS]},
                 {"logical_op": "AND", "rules": [{"field": "inbox", "field_type": "conversation", "operator": "equals",
                                                  "value": INBOX, "case_sensitive_match": False}]}],
                [{"type": "add_tags", "value": ["auto-mail"]}])

    # Spam: one click tags and closes. Blocking the sender stays a manual step on the contact.
    macros = call("GET", "/api/v1/macros")
    body = {"name": "Spam", "message_content": "", "visibility": "all", "visible_when": ["replying", "adding_private_note"],
            "actions": [{"type": "add_tags", "value": ["spam"]}, {"type": "set_status", "value": [st["Closed"]]}],
            "team_id": None, "user_id": None}
    m = by_name(macros, "Spam")
    call("PUT", "/api/v1/macros/%d" % m["id"], body) if m else call("POST", "/api/v1/macros", body)

    # Shared views for everyone, so nobody has to scan "All".
    f = lambda field, op, val: {"model": "conversations", "field": field, "operator": op, "value": val}
    views = [
        # Priority only: a route rule may have moved it to "Escalated to engineering".
        ("Urgent", [f("priority_id", "equals", pr["High"]), f("status_id", "not equals", st["Resolved"]),
                    f("status_id", "not equals", st["Closed"])]),
        ("Waiting on customer", [f("status_id", "equals", st["Waiting on customer"])]),
        ("Escalated to engineering", [f("status_id", "equals", st["Escalated to engineering"])]),
        ("Unassigned", [f("status_id", "equals", st["Open"]), {"model": "conversations", "field": "assigned_user_id", "operator": "not set", "value": ""}]),
    ]
    have = items(call("GET", "/api/v1/shared-views"))
    for name, filters in views:
        body = {"name": name, "filters": filters, "visibility": "all"}
        v = by_name(have, name)
        try:
            call("PUT", "/api/v1/shared-views/%d" % v["id"], body) if v else call("POST", "/api/v1/shared-views", body)
        except SystemExit as e:
            out.setdefault("view_errors", []).append("%s: %s" % (name, e))
    out["views"] = [v["name"] for v in items(call("GET", "/api/v1/shared-views"))]

    # Contact fields agents fill in once instead of asking again.
    attrs = items(call("GET", "/api/v1/custom-attributes?applies_to=contact"))
    for key, name, desc in (("app_version", "App version", "Shown at the bottom of Settings in the app"),
                            ("phone_model", "Phone model", "e.g. Pixel 8, Galaxy S23"),
                            ("android_version", "Android version", "e.g. 14, or GrapheneOS")):
        if not by_name(attrs, key, key="key"):
            call("POST", "/api/v1/custom-attributes", {"name": name, "description": desc, "applies_to": "contact", "key": key,
                                                        "values": [], "data_type": "text", "regex": ""})
    out["contact_fields"] = [a["key"] for a in items(call("GET", "/api/v1/custom-attributes?applies_to=contact"))]
    print(json.dumps(out))


if __name__ == "__main__":
    main()
