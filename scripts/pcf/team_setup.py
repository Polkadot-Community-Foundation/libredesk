#!/usr/bin/env python3
"""Agents and their teams. New agents get the welcome email (set-password link). Re-runnable: existing agents
get exactly the teams listed here; agents not listed are left alone.

Env: LD_BASE, LD_USER, LD_PASS, AGENTS (JSON list of {"email", "first_name", "teams", "role"?})
People also need portal access to the libredesk app (tools.pcf.network/admin) to reach the agent app.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402


def items(x):
    return (x.get("results") or []) if isinstance(x, dict) else (x or [])


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    teams = {t["name"] for t in items(call("GET", "/api/v1/teams"))}
    out = []
    for a in json.loads(os.environ["AGENTS"]):
        missing = set(a["teams"]) - teams
        if missing:
            raise SystemExit("unknown teams for %s: %s" % (a["email"], missing))
        existing = next((x for x in items(call("GET", "/api/v1/agents")) if x["email"] == a["email"]), None)
        if not existing:
            call("POST", "/api/v1/agents", {"first_name": a["first_name"], "last_name": "", "email": a["email"],
                                             "roles": [a.get("role", "Agent")], "teams": a["teams"], "send_welcome_email": True})
            out.append("invited %s -> %s" % (a["email"], a["teams"] or "no team"))
            continue
        full = call("GET", "/api/v1/agents/%d" % existing["id"])
        roles = [r["name"] if isinstance(r, dict) else r for r in (full.get("roles") or [])]
        call("PUT", "/api/v1/agents/%d" % existing["id"], {
            "first_name": full["first_name"], "last_name": full.get("last_name") or "", "email": full["email"],
            "roles": roles, "teams": a["teams"], "enabled": True,
            "availability_status": full.get("availability_status") or "offline", "send_welcome_email": False})
        out.append("updated %s -> %s" % (a["email"], a["teams"] or "no team"))
    print("\n".join(out))


if __name__ == "__main__":
    main()
