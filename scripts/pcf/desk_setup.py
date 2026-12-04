#!/usr/bin/env python3
"""Libredesk desk basics for the Polkadot app launch. Re-runnable: finds things by name first.

Env: LD_BASE, LD_USER, LD_PASS (an admin login), HC_URL (help centre origin)
Optional: INBOX_ID -> also creates the new-conversation automation for that inbox.
          ADMIN_EMAIL, ADMIN_NAME -> make sure that agent exists with the Admin role (first install);
          ADMIN_PASS sets its password. Other agents and roles are team_setup.py's job.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402

HC = os.environ["HC_URL"].rstrip("/")
art = lambda slug, text: '<a href="%s/en/articles/%s">%s</a>' % (HC, slug, text)
SIGN = "<p>Polkadot Support</p>"
# Newsletters and bulk mail: no auto-reply, no routing (ux_setup.py closes them).
BULK_MARKERS = ["unsubscribe", "view this email in your browser", "view in browser", "manage your email preferences"]

TAGS = ["sign-in", "onboarding", "username", "device-verification", "chats", "calls", "cash", "payments",
        "get-cash", "send-to-yourself", "backup-recovery", "safety-scam", "settings", "account-deletion",
        "bug", "feature-request", "feedback", "needs-engineering"]

MACROS = [
    ("Ask for details", ["bug"], "<p>Hi,</p><p>Thanks for getting in touch. So we can look into this, could you reply with:</p><ul><li>your app version (at the bottom of <strong>Settings</strong>)</li><li>your phone model and Android version</li><li>the exact message you see, or a screenshot</li></ul>"),
    ("Device can't be verified", ["device-verification"], "<p>Hi,</p><p>Polkadot checks that your phone is genuine and unmodified when you choose a username. Rooted phones, unlocked bootloaders, custom ROMs and emulators can't pass this check. " + art("device-cant-be-verified", "This article") + " explains what you can do.</p>"),
    ("Recovery phrase: never share", ["safety-scam"], "<p>Hi,</p><p>Please don't send us your recovery phrase. Polkadot support will never ask for it, and anyone who has it can open your account. " + art("what-is-a-recovery-phrase", "Here's how to keep it safe") + ".</p>"),
    ("Possible scam", ["safety-scam"], "<p>Hi,</p><p>Thanks for reporting this. It looks like a scam: please don't send money or share codes with this person, and block them in the app. " + art("common-scams", "Common scams and how to spot them") + ".</p>"),
    ("Added ᴄᴀꜱʜ hasn't arrived", ["get-cash"], "<p>Hi,</p><p>Sorry for the wait. Open the payment in your list and check its status; " + art("added-cash-not-arrived", "this article") + " explains each one. If it still hasn't arrived, reply with the status you see and roughly when you paid.</p>"),
    ("Sent to yourself, not arrived", ["send-to-yourself"], "<p>Hi,</p><p>" + art("send-to-yourself-not-arrived", "This article") + " explains each status and how long it usually takes. If it's past that time, reply with the status you see and the date you sent it.</p>"),
    ("Wrong amount or token", ["get-cash"], "<p>Hi,</p><p>" + art("wrong-amount-or-token", "This article") + " explains what happens when a different amount or token arrives, and what to do next.</p>"),
    ("Restore on a new phone", ["backup-recovery"], "<p>Hi,</p><p>You can restore your account on a new phone with your backup. " + art("restore-your-account", "Here's how") + ".</p>"),
    ("Messages not arriving", ["chats"], "<p>Hi,</p><p>" + art("messages-not-arriving", "These checks") + " fix most delivery problems. If none of them help, reply with your app version and what you see in the chat.</p>"),
    ("Delete account", ["account-deletion"], "<p>Hi,</p><p>" + art("delete-account", "This article") + " explains how to delete your account from the app and what happens to your data.</p>"),
    ("Feature request: thanks", ["feature-request"], "<p>Hi,</p><p>Thanks for the suggestion. We've passed it to the team.</p>"),
    ("Close: resolved", [], "<p>Hi,</p><p>Glad that's sorted. If anything else comes up, just reply to this email.</p>"),
]

ACK = ("<p>Hello,</p>"
       "<p>Thanks for contacting Polkadot Support. We've received your message (reference #{{ .Conversation.ReferenceNumber }}) "
       "and will reply within one business day (Monday to Friday).</p>"
       "<p>In the meantime, the <a href=\"" + HC + "\">Polkadot Help Centre</a> has answers to the most common questions.</p>"
       "<p>Please don't share your recovery phrase with anyone, including us.</p>" + SIGN)

OUTGOING_TEMPLATE = """<!doctype html><html><body style="margin:0;padding:0;background:#ffffff;">
<div style="max-width:600px;margin:0 auto;padding:24px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:15px;line-height:1.5;color:#1c1c1c;">
{{ template "content" . }}
<hr style="border:none;border-top:1px solid #e5e5e5;margin:24px 0 12px;">
<p style="font-size:13px;color:#6b6b6b;margin:0;">Polkadot Support &middot; <a href="%s" style="color:#6b6b6b;">Help Centre</a><br>We will never ask for your recovery phrase.</p>
</div></body></html>""" % HC


def by_name(items, name, key="name"):
    if isinstance(items, dict):
        items = items.get("results") or items.get("data") or []
    return next((i for i in items or [] if i.get(key) == name), None)


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    out = {}

    bh = by_name(call("GET", "/api/v1/business-hours"), "Support hours")
    body = {"name": "Support hours", "description": "Mon-Fri 09:00-18:00 (app timezone)", "is_always_open": False,
            "hours": {d: {"open": "09:00", "close": "18:00"} for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]},
            "holidays": []}
    bh = call("PUT", "/api/v1/business-hours/%d" % bh["id"], body) if bh else call("POST", "/api/v1/business-hours", body)
    bh = by_name(call("GET", "/api/v1/business-hours"), "Support hours")
    out["business_hours_id"] = bh["id"]

    sla = by_name(call("GET", "/api/v1/sla"), "Standard")
    body = {"name": "Standard", "description": "First reply within 1 business day, resolved within 1 business week",
            "first_response_time": "8h", "next_response_time": "8h", "resolution_time": "40h",
            "notifications": [
                {"type": "warning", "time_delay_type": "before", "time_delay": "2h", "metric": "first_response", "recipients": ["assigned_user"]},
                {"type": "breach", "time_delay_type": "immediately", "time_delay": "", "metric": "all", "recipients": ["assigned_user"]}]}
    if sla:
        call("PUT", "/api/v1/sla/%d" % sla["id"], body)
    else:
        call("POST", "/api/v1/sla", body)
    out["sla_id"] = by_name(call("GET", "/api/v1/sla"), "Standard")["id"]

    gs = call("GET", "/api/v1/settings/general")
    for k in ("app.update", "app.version", "app.restart_required"):
        gs.pop(k, None)
    gs.update({"app.site_name": "Polkadot Support", "app.favicon_url": "https://polkadot.com/favicon.svg",
               "app.business_hours_id": str(out["business_hours_id"])})
    call("PUT", "/api/v1/settings/general", gs)

    team = by_name(call("GET", "/api/v1/teams"), "Support")
    body = {"name": "Support", "emoji": "🎧", "conversation_assignment_type": "Round robin", "timezone": gs["app.timezone"],
            "business_hours_id": out["business_hours_id"], "sla_policy_id": out["sla_id"],
            "max_auto_assigned_conversations": 0, "skip_offline_agents": False}
    if team:
        # Keep the per-agent cap ux_setup.py sets.
        body["max_auto_assigned_conversations"] = call("GET", "/api/v1/teams/%d" % team["id"]).get("max_auto_assigned_conversations", 0)
        call("PUT", "/api/v1/teams/%d" % team["id"], body)
    else:
        call("POST", "/api/v1/teams", body)
    out["team_id"] = by_name(call("GET", "/api/v1/teams"), "Support")["id"]

    admin_email = os.environ.get("ADMIN_EMAIL")
    if admin_email:
        body = {"first_name": os.environ.get("ADMIN_NAME") or admin_email.split("@")[0], "last_name": "",
                "email": admin_email, "roles": ["Admin"], "teams": ["Support"],
                "send_welcome_email": False, "enabled": True, "availability_status": "online"}
        admin = by_name(call("GET", "/api/v1/agents") or [], admin_email, key="email")
        if not admin:
            call("POST", "/api/v1/agents", body)
        admin = by_name(call("GET", "/api/v1/agents"), admin_email, key="email")
        full = call("GET", "/api/v1/agents/%d" % admin["id"])
        # Keep the agent's current name, teams and status; PUT replaces the whole record.
        body.update(first_name=full["first_name"], last_name=full.get("last_name") or "",
                    availability_status=full.get("availability_status") or "offline",
                    teams=sorted({t["name"] if isinstance(t, dict) else t for t in (full.get("teams") or [])} | {"Support"}))
        call("PUT", "/api/v1/agents/%d" % admin["id"],
             dict(body, new_password=os.environ["ADMIN_PASS"]) if os.environ.get("ADMIN_PASS") else body)
        out["admin_id"] = admin["id"]

    existing = {t["name"] for t in call("GET", "/api/v1/tags") or []}
    for t in TAGS:
        if t not in existing:
            call("POST", "/api/v1/tags", {"name": t})

    macros = call("GET", "/api/v1/macros") or []
    for name, tags, html in MACROS:
        body = {"name": name, "message_content": html + SIGN, "visibility": "all", "visible_when": ["replying"],
                "actions": [{"type": "add_tags", "value": tags}] if tags else [], "team_id": None, "user_id": None}
        m = by_name(macros, name)
        call("PUT", "/api/v1/macros/%d" % m["id"], body) if m else call("POST", "/api/v1/macros", body)

    tpls = call("GET", "/api/v1/templates?type=email_outgoing") or []
    body = {"type": "email_outgoing", "name": "Polkadot Support", "subject": "", "body": OUTGOING_TEMPLATE, "is_default": True}
    t = by_name(tpls, "Polkadot Support")
    call("PUT", "/api/v1/templates/%d" % t["id"], body) if t else call("POST", "/api/v1/templates", body)

    if os.environ.get("INBOX_ID"):
        rules = call("GET", "/api/v1/automations/rules?type=new_conversation") or []
        body = {"name": "New email: assign to Support and acknowledge", "description": "Polkadot launch", "type": "new_conversation", "events": [],
                "rules": [{"group_operator": "OR",
                           "groups": [{"logical_op": "AND", "rules": [
                               {"field": "inbox", "field_type": "conversation", "operator": "equals", "value": os.environ["INBOX_ID"], "case_sensitive_match": False},
                           ] + [{"field": "contact_email", "field_type": "conversation", "operator": "not contains", "value": v, "case_sensitive_match": False}
                                for v in ("no-reply", "noreply", "mailer-daemon", "postmaster")]
                             + [{"field": "content", "field_type": "conversation", "operator": "not contains", "value": v, "case_sensitive_match": False}
                                for v in BULK_MARKERS]},
                                      {"logical_op": "OR", "rules": []}],
                           "actions": [{"type": "assign_team", "value": [str(out["team_id"])]},
                                       {"type": "send_reply", "value": [ACK]}]}]}
        body["enabled"] = True
        r = by_name(rules, body["name"])
        call("PUT", "/api/v1/automations/rules/%d" % r["id"], body) if r else call("POST", "/api/v1/automations/rules", body)
        # PUT without the flag has disabled the rule before; toggle it back on if so.
        r = by_name(call("GET", "/api/v1/automations/rules?type=new_conversation"), body["name"])
        if not r.get("enabled"):
            call("PUT", "/api/v1/automations/rules/%d/toggle" % r["id"])
        out["automation_enabled"] = bool(by_name(call("GET", "/api/v1/automations/rules?type=new_conversation"), body["name"]).get("enabled"))
        out["automation"] = "ok"

    print(json.dumps(out))


if __name__ == "__main__":
    main()
