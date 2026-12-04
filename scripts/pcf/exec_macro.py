#!/usr/bin/env python3
"""Escalate-to-exec macro: assign to the exec (not in any team, so never auto-assigned) and tag `exec`.
Env: LD_BASE, LD_USER, LD_PASS, EXEC_EMAIL, EXEC_NAME"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402
from team_setup import items  # noqa: E402

call("GET", "/"); call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
ex = next(a for a in items(call("GET", "/api/v1/agents")) if a["email"] == os.environ["EXEC_EMAIL"])
if "exec" not in {t["name"] for t in items(call("GET", "/api/v1/tags"))}:
    call("POST", "/api/v1/tags", {"name": "exec"})
name = "Escalate to exec (%s)" % os.environ["EXEC_NAME"]
body = {"name": name, "message_content": "", "visibility": "all", "visible_when": ["replying", "adding_private_note"],
        "actions": [{"type": "assign_user", "value": [str(ex["id"])]}, {"type": "add_tags", "value": ["exec"]}],
        "team_id": None, "user_id": None}
m = next((x for x in items(call("GET", "/api/v1/macros")) if x["name"] == name), None)
call("PUT", "/api/v1/macros/%d" % m["id"], body) if m else call("POST", "/api/v1/macros", body)
print("macro ok:", name, "-> user", ex["id"])
