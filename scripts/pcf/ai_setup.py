#!/usr/bin/env python3
"""AI drafting for agents through OpenRouter: completion + embedding providers, help articles indexed.
Drafts only: no AI assistant replies to customers on its own; agents read every draft before sending.
On the OpenRouter side: zero data retention, a provider allowlist and a spend cap on the key. Re-runnable.

Env: LD_BASE, LD_USER, LD_PASS, OPENROUTER_KEY, HC_ID, HC_URL (help centre origin; re-run after the domain changes)
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402

BASE_URL = "https://openrouter.ai/api/v1"
COMPLETION_MODEL = "anthropic/claude-sonnet-5.5"
EMBEDDING_MODEL = "openai/text-embedding-3-small"

INSTRUCTIONS_TEMPLATE = """You help Polkadot Support agents answer people who use the Polkadot app (an Android app for chats, calls and ᴄᴀꜱʜ payments).
- Write plain, friendly British English. Short sentences. No jargon, no hype, no emojis.
- Start with "Hello," and answer the question in the first sentence or two.
- Base facts only on the help articles and notes you are given. If they don't cover it, say what you'd need to check instead of guessing. Never invent fees, limits, countries, dates or features.
- Link the most relevant help article when there is one. Always write full links: replies are emailed, so "/en/articles/x" must become "{HC}/en/articles/x".
- Never ask for, or accept, a recovery phrase, password or one-time code. If someone shared one, tell them to treat it as compromised and point them to the safety articles.
- Payments can't be reversed by support. Don't promise refunds, timelines or compensation.
- Legal, press and security questions: draft a short holding reply only; a specialist will follow up.
- Sign off as "Polkadot Support"."""


def main():
    call("GET", "/")
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    key = os.environ["OPENROUTER_KEY"].strip()
    instructions = INSTRUCTIONS_TEMPLATE.replace("{HC}", os.environ["HC_URL"].rstrip("/"))
    out = {}

    completion = {"provider": "openrouter", "base_url": BASE_URL, "api_key": key, "model": COMPLETION_MODEL,
                  "temperature": 0.3, "max_tokens": 1200, "dimensions": 0, "embedding_max_tokens": 0,
                  "instructions": instructions, "reasoning_effort": "",
                  # Off: customers send screenshots of recovery phrases and ID documents; they stay on our box.
                  "vision": False}
    embedding = {"provider": "openrouter", "base_url": BASE_URL, "api_key": key, "model": EMBEDDING_MODEL,
                 "max_tokens": 0, "dimensions": 1536, "embedding_max_tokens": 8192, "instructions": "",
                 "reasoning_effort": "", "vision": False}
    for typ, cfg in (("completion", completion), ("embedding", embedding)):
        call("POST", "/api/v1/ai/config/%s/test" % typ, cfg)
        call("PUT", "/api/v1/ai/config/%s" % typ, cfg)
        out[typ] = "ok"

    # Index the help articles for suggested replies (ai_enabled per article).
    hc = os.environ["HC_ID"]
    n = 0
    def walk(nodes):
        for node in nodes or []:
            yield from node.get("articles") or []
            yield from walk(node.get("children"))
    for a in walk(call("GET", "/api/v1/help-centers/%s/tree" % hc)["tree"]):
        if a.get("ai_enabled"):
            continue
        # The tree leaves out article bodies; PUT needs the full article.
        full = call("GET", "/api/v1/collections/%d/articles/%d" % (a["collection_id"], a["id"]))
        if not (full.get("content") or "").strip():
            continue
        call("PUT", "/api/v1/articles/%d" % full["id"], {
            "title": full["title"], "content": full["content"], "locale": full["locale"], "status": full["status"],
            "sort_order": full["sort_order"], "excerpt": full.get("excerpt") or "",
            "meta_title": full.get("meta_title") or "", "meta_description": full.get("meta_description") or "",
            "meta_image_url": full.get("meta_image_url") or "", "ai_enabled": True,
            "collection_id": full["collection_id"], "author_id": full.get("author_id")})
        n += 1
    out["articles_enabled_now"] = n
    out["prompts"] = [p.get("label") or p.get("name") for p in (call("GET", "/api/v1/ai/prompts") or [])]
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
