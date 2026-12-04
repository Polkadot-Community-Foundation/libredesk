#!/usr/bin/env python3
"""Triage for the Polkadot support inbox: statuses, specialist teams, keyword routing, urgent flagging,
auto-close for waiting conversations, escalation macros, help-centre contact link, CSAT wording.
Re-runnable. Run after desk_setup.py.

Env: LD_BASE, LD_USER, LD_PASS, INBOX_ID, HC_ID
     TEAM_MEMBERS (optional JSON, e.g. {"Legal": ["a@pcf.network"]}); agents not listed keep their teams.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402

INBOX = os.environ["INBOX_ID"]
SIGN = "<p>Polkadot Support</p>"
NOT_AUTOMATED = ["no-reply", "noreply", "mailer-daemon", "postmaster"]
BULK_MARKERS = ["unsubscribe", "view this email in your browser", "view in browser", "manage your email preferences"]

TEAMS = {"Legal": "⚖️", "Media": "📣", "Engineering": "🛠️"}

URGENT = ["scam", "stolen", "hacked", "phishing", "fraud", "lost my money", "lost money", "lost funds", "drained",
          "unauthorized", "unauthorised", "didn't authorise", "didn't authorize", "impersonat",
          "shared my recovery phrase", "gave my recovery phrase", "sent my recovery phrase", "shared my seed"]
ROUTES = [
    ("Legal", "legal", ["lawyer", "attorney", "lawsuit", "legal action", "legal notice", "subpoena", "court order",
                        "search warrant", "law enforcement", "data subject", "dsar", "right to be forgotten",
                        "data deletion request", "dmca", "cease and desist", "regulator"]),
    ("Media", "press", ["journalist", "reporter", "press inquiry", "press enquiry", "media inquiry", "media enquiry",
                        "interview", "podcast", "for an article", "for a story", "press kit", "request for comment"]),
    ("Engineering", "developer", ["api key", "sdk", "developer", "integrate", "integration", "github",
                                  "open source", "source code", "bug bounty", "vulnerability", "security issue",
                                  "exploit", "rpc endpoint"]),
]
# Words common in email footers and signatures: matched on the subject only.
SUBJECT_ONLY = {"Legal": ["gdpr", "copyright", "trademark"]}

CSAT_INTRO = """
<p style="margin: 0 0 4px; font-size: 15px; color: #374151; text-align: center; line-height: 1.5;">
  Your conversation <strong style="color: #111827;">#{{ .Conversation.ReferenceNumber }}</strong> with Polkadot Support has been resolved.
</p>
<p style="margin: 0 0 28px; font-size: 13px; color: #9ca3af; text-align: center;">
  How did we do? One tap is enough. If you still need help, just reply to this email.
</p>
"""


def items(x):
    return (x.get("results") or []) if isinstance(x, dict) else (x or [])


def by_name(x, name, key="name"):
    return next((i for i in items(x) if i.get(key) == name), None)


def kw_group(words, subject_only=()):
    # Libredesk trims each contains value, so padding like " api " doesn't work: avoid short substrings.
    rules = [{"field": f, "field_type": "conversation", "operator": "contains", "value": w, "case_sensitive_match": False}
             for w in words for f in ("subject", "content")]
    rules += [{"field": "subject", "field_type": "conversation", "operator": "contains", "value": w, "case_sensitive_match": False}
              for w in subject_only]
    return {"logical_op": "OR", "rules": rules}


def inbox_group(skip_bulk=True):
    rules = [{"field": "inbox", "field_type": "conversation", "operator": "equals", "value": INBOX, "case_sensitive_match": False}]
    rules += [{"field": "contact_email", "field_type": "conversation", "operator": "not contains", "value": v,
               "case_sensitive_match": False} for v in NOT_AUTOMATED]
    if skip_bulk:
        rules += [{"field": "content", "field_type": "conversation", "operator": "not contains", "value": v,
                   "case_sensitive_match": False} for v in BULK_MARKERS]
    return {"logical_op": "AND", "rules": rules}


def upsert_rule(name, rtype, groups, actions, events=None, group_operator="AND"):
    body = {"name": name, "description": "Polkadot launch triage", "type": rtype, "events": events or [], "enabled": True,
            "rules": [{"group_operator": group_operator, "groups": groups, "actions": actions}]}
    r = by_name(call("GET", "/api/v1/automations/rules?type=%s" % rtype), name)
    call("PUT", "/api/v1/automations/rules/%d" % r["id"], body) if r else call("POST", "/api/v1/automations/rules", body)
    r = by_name(call("GET", "/api/v1/automations/rules?type=%s" % rtype), name)
    if not r.get("enabled"):
        call("PUT", "/api/v1/automations/rules/%d/toggle" % r["id"])
    return r["id"]


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    out = {}

    # Statuses
    for name, cat in (("Waiting on customer", "waiting"), ("Escalated to engineering", "open")):
        if not by_name(call("GET", "/api/v1/statuses"), name):
            call("POST", "/api/v1/statuses", {"name": name, "category": cat})
    st = {s["name"]: str(s["id"]) for s in items(call("GET", "/api/v1/statuses"))}
    pr = {p["name"]: str(p["id"]) for p in items(call("GET", "/api/v1/priorities"))}

    # Specialist teams, same hours and SLA as Support
    support = by_name(call("GET", "/api/v1/teams"), "Support")
    for name, emoji in TEAMS.items():
        body = {"name": name, "emoji": emoji, "conversation_assignment_type": "Round robin", "timezone": support["timezone"],
                "business_hours_id": support.get("business_hours_id"), "sla_policy_id": support.get("sla_policy_id"),
                "max_auto_assigned_conversations": 0, "skip_offline_agents": False}
        t = by_name(call("GET", "/api/v1/teams"), name)
        if t:
            # Keep the per-agent cap ux_setup.py sets.
            body["max_auto_assigned_conversations"] = call("GET", "/api/v1/teams/%d" % t["id"]).get("max_auto_assigned_conversations", 0)
            call("PUT", "/api/v1/teams/%d" % t["id"], body)
        else:
            call("POST", "/api/v1/teams", body)
    teams = {t["name"]: t["id"] for t in items(call("GET", "/api/v1/teams"))}

    # Team members: agents named in TEAM_MEMBERS get those teams added (team_setup.py sets exact teams).
    members = json.loads(os.environ.get("TEAM_MEMBERS") or "{}")
    for a in items(call("GET", "/api/v1/agents")):
        if a.get("type") not in (None, "agent") or a["email"] == "System":
            continue
        want = {t for t, emails in members.items() if a["email"] in emails}
        if not want:
            continue
        full = call("GET", "/api/v1/agents/%d" % a["id"])
        have = {t["name"] if isinstance(t, dict) else t for t in (full.get("teams") or [])}
        if want <= have:
            continue
        roles = [r["name"] if isinstance(r, dict) else r for r in (full.get("roles") or [])]
        call("PUT", "/api/v1/agents/%d" % a["id"], {
            "first_name": full["first_name"], "last_name": full.get("last_name") or "", "email": full["email"],
            "roles": roles, "teams": sorted(have | want), "enabled": True,
            "availability_status": full.get("availability_status") or "offline", "send_welcome_email": False})

    existing = {t["name"] for t in items(call("GET", "/api/v1/tags"))}
    for t in ("urgent", "legal", "press", "developer", "security"):
        if t not in existing:
            call("POST", "/api/v1/tags", {"name": t})

    # New-email rules. Weights: the general rule (assign Support + auto-ack) runs first, routing rules after it.
    ids = {}
    ids["urgent"] = upsert_rule("Urgent: scams, theft, compromised accounts", "new_conversation",
                                # Forwarded scam emails usually carry newsletter footers, so bulk markers don't skip this one.
                                [kw_group(URGENT), inbox_group(skip_bulk=False)],
                                [{"type": "set_priority", "value": [pr["High"]]},
                                 {"type": "add_tags", "value": ["urgent", "safety-scam"]},
                                 {"type": "notify", "value": [], "subject": "Urgent support conversation",
                                  "message": "A new conversation mentions a scam, theft or a compromised account. Please pick it up first.",
                                  "recipients": ["team:%d" % teams["Support"]]}])
    for team, tag, words in ROUTES:
        acts = [{"type": "assign_team", "value": [str(teams[team])]},
                {"type": "add_tags", "value": [tag]},
                {"type": "notify", "value": [], "subject": "New %s conversation" % team.lower(),
                 "message": "A new support email looks like it needs %s. It has been assigned to the %s team." % (team.lower(), team),
                 "recipients": ["team:%d" % teams[team]]}]
        if team == "Engineering":
            acts.insert(2, {"type": "set_status", "value": [st["Escalated to engineering"]]})
        ids[team] = upsert_rule("Route to %s" % team, "new_conversation",
                                [kw_group(words, SUBJECT_ONLY.get(team, ())), inbox_group()], acts)
    general = by_name(call("GET", "/api/v1/automations/rules?type=new_conversation"), "New email: assign to Support and acknowledge")
    weights = {str(general["id"]): 1, str(ids["urgent"]): 2}
    for i, (team, _, _) in enumerate(ROUTES):
        weights[str(ids[team])] = 3 + i
    call("PUT", "/api/v1/automations/rules/weights", {k: v for k, v in weights.items()})
    call("PUT", "/api/v1/automations/rules/execution-mode", {"type": "new_conversation", "mode": "all"})

    # Waiting on customer: a customer reply reopens it; 5 days of silence resolves it with a note.
    upsert_rule("Customer replied: reopen waiting conversation", "conversation_update",
                [{"logical_op": "AND", "rules": [{"field": "status", "field_type": "conversation", "operator": "equals",
                                                  "value": st["Waiting on customer"], "case_sensitive_match": False}]},
                 {"logical_op": "OR", "rules": []}],
                [{"type": "set_status", "value": [st["Open"]]}], events=["conversation.message.incoming"])
    upsert_rule("Auto-resolve after 5 days waiting on customer", "time_trigger",
                [{"logical_op": "AND", "rules": [
                    {"field": "status", "field_type": "conversation", "operator": "equals", "value": st["Waiting on customer"], "case_sensitive_match": False},
                    {"field": "hours_since_last_reply", "field_type": "conversation", "operator": "greater than", "value": "120", "case_sensitive_match": False}]},
                 {"logical_op": "OR", "rules": []}],
                [{"type": "send_reply", "value": ["<p>Hello,</p><p>We haven't heard back from you, so we're closing this conversation for now. "
                                                  "If you still need help, just reply to this email and we'll pick it up again.</p>" + SIGN]},
                 {"type": "set_status", "value": [st["Resolved"]]}])

    # Escalation macros
    macros = call("GET", "/api/v1/macros")
    for name, acts in (
        ("Escalate to legal", [{"type": "assign_team", "value": [str(teams["Legal"])]}, {"type": "add_tags", "value": ["legal"]}]),
        ("Escalate to media", [{"type": "assign_team", "value": [str(teams["Media"])]}, {"type": "add_tags", "value": ["press"]}]),
        ("Escalate to engineering", [{"type": "assign_team", "value": [str(teams["Engineering"])]},
                                     {"type": "add_tags", "value": ["needs-engineering"]},
                                     {"type": "set_status", "value": [st["Escalated to engineering"]]}]),
        ("Waiting on customer", [{"type": "set_status", "value": [st["Waiting on customer"]]}]),
    ):
        body = {"name": name, "message_content": "", "visibility": "all", "visible_when": ["replying", "adding_private_note"],
                "actions": acts, "team_id": None, "user_id": None}
        m = by_name(macros, name)
        call("PUT", "/api/v1/macros/%d" % m["id"], body) if m else call("POST", "/api/v1/macros", body)
    # Asking for details means we're waiting on the customer.
    m = by_name(call("GET", "/api/v1/macros"), "Ask for details")
    if m:
        full = call("GET", "/api/v1/macros/%d" % m["id"])
        acts = [a for a in (full.get("actions") or []) if a.get("type") != "set_status"]
        acts.append({"type": "set_status", "value": [st["Waiting on customer"]]})
        call("PUT", "/api/v1/macros/%d" % m["id"], {"name": full["name"], "message_content": full["message_content"],
             "visibility": full.get("visibility") or "all", "visible_when": full.get("visible_when") or ["replying"],
             "actions": [{"type": a["type"], "value": a["value"]} for a in acts], "team_id": None, "user_id": None})

    # Help centre: "Contact support" article, linked from the header (header links must be web links, not mailto)
    col = by_name(call("GET", "/api/v1/help-centers/%s/collections" % os.environ["HC_ID"]), "Getting started")
    contact = {"title": "Contact support", "locale": "en", "status": "published", "sort_order": 1000,
               "excerpt": "Email help@polkadot.com. We reply within one business day, Monday to Friday.",
               "meta_description": "How to contact Polkadot Support.",
               "content": "<p>If the help centre doesn't answer your question, email us at "
                          "<a href=\"mailto:help@polkadot.com\">help@polkadot.com</a>. We reply within one business day, Monday to Friday.</p>"
                          "<p>In the app, you can also tap <strong>Settings</strong> &gt; <strong>Legal &amp; Support</strong> &gt; <strong>Contact us</strong>.</p>"
                          "<h2>Help us help you</h2><ul><li>your app version (at the bottom of <strong>Settings</strong>)</li>"
                          "<li>your phone model and Android version</li><li>the exact message you see, or a screenshot</li></ul>"
                          "<div class=\"hc-callout hc-callout-warning\"><p>Polkadot Support will never ask for your recovery phrase. "
                          "Don't share it with anyone.</p></div>"}
    tree = call("GET", "/api/v1/help-centers/%s/tree" % os.environ["HC_ID"])
    found = [None]
    def walk(n):
        if isinstance(n, dict):
            if n.get("title") == "Contact support" and n.get("id"):
                found[0] = n
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(tree)
    if found[0]:
        art = call("PUT", "/api/v1/articles/%d" % found[0]["id"], dict(contact, collection_id=col["id"]))
    else:
        art = call("POST", "/api/v1/collections/%d/articles" % col["id"], contact)
    out["contact_article"] = art["slug"]

    hc = call("GET", "/api/v1/help-centers/%s" % os.environ["HC_ID"])
    theme = hc.get("theme") or {}
    links = [l for l in (theme.get("nav_links") or []) if l.get("label") != "Contact support"]
    links.append({"label": "Contact support", "url": "/en/articles/%s" % art["slug"]})
    theme["nav_links"] = links
    body = {k: hc[k] for k in ("name", "slug", "page_title", "meta_description", "custom_css", "custom_js", "default_locale",
                               "allowed_locales", "custom_domain", "template", "livechat_inbox_id") if k in hc}
    body["theme"] = theme
    call("PUT", "/api/v1/help-centers/%s" % os.environ["HC_ID"], body)

    # CSAT email wording (keeps the rating buttons as they are)
    t = by_name(call("GET", "/api/v1/templates?type=email_notification"), "CSAT request")
    head, sep, rest = t["body"].partition('<p style="margin: 0 0 20px;')
    if sep and "Polkadot Support has been resolved" not in head:
        call("PUT", "/api/v1/templates/%d" % t["id"], {"type": t["type"], "name": t["name"], "subject": t["subject"],
                                                       "body": CSAT_INTRO + sep + rest, "is_default": False})

    out.update({"statuses": st, "teams": teams, "rules": ids, "general_rule": general["id"]})
    print(json.dumps(out))


if __name__ == "__main__":
    main()
