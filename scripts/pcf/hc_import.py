#!/usr/bin/env python3
"""Import hc.json into Libredesk over its API. Re-runnable: ids are kept in a state file.
Articles that left hc.json go back to draft. Libredesk makes a new article's slug from its title and the API
can't change it, so the import ends by printing the SQL that gives new articles their file slug (as the live
site has), and exits 1 until that's run.

Env: LD_BASE (e.g. http://127.0.0.1:18440), LD_USER, LD_PASS, HC_DOMAIN (e.g. https://help.polkadot.com)
Usage: hc_import.py hc.json state.json
"""
import json, os, re, sys, urllib.request, urllib.error

BASE = os.environ["LD_BASE"].rstrip("/")
cookies = {}


def call(method, path, body=None, missing_ok=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if cookies:
        req.add_header("Cookie", "; ".join("%s=%s" % kv for kv in cookies.items()))
    if "csrf_token" in cookies:
        req.add_header("X-CSRFTOKEN", cookies["csrf_token"])
    try:
        resp = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        if missing_ok and e.code == 404:
            return None
        raise SystemExit("%s %s -> %s %s" % (method, path, e.code, e.read()[:400].decode(errors="replace")))
    for h in resp.headers.get_all("Set-Cookie") or []:
        k, v = h.split(";", 1)[0].split("=", 1)
        cookies[k.strip()] = v.strip()
    raw = resp.read()
    if resp.headers.get_content_type() == "application/json" and raw:
        return json.loads(raw).get("data")
    return None


def main(src, state_path):
    d = json.load(open(src))
    state = json.load(open(state_path)) if os.path.exists(state_path) else {"collections": {}, "articles": {}}
    save = lambda: json.dump(state, open(state_path, "w"), indent=1)

    call("GET", "/")  # sets csrf_token
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    print("logged in")

    hcs = call("GET", "/api/v1/help-centers") or []
    hc = next((h for h in hcs if h["slug"] == "polkadot"), None)
    if not hc:
        hc = call("POST", "/api/v1/help-centers", {
            "name": "Polkadot Help", "slug": "polkadot", "page_title": "Polkadot Help Centre",
            "meta_description": "Help with the Polkadot app: getting started, chats and calls, ᴄᴀꜱʜ and payments, backup and recovery.",
            "default_locale": "en", "allowed_locales": ["en"], "custom_domain": os.environ["HC_DOMAIN"], "theme": {},
        })
        print("created help centre", hc["id"])
    state["help_center_id"] = hc["id"]
    save()
    # The old test help centres stay, switched off.
    for h in hcs:
        if h["slug"] in ("test", "test-2", "test-3") and h.get("is_active"):
            call("PUT", "/api/v1/help-centers/%d/toggle" % h["id"])
            print("deactivated", h["slug"])

    for c in d["collections"]:
        cid = state["collections"].get(c["slug"])
        body = {"name": c["name"], "description": c["description"], "icon": c["icon"], "sort_order": c["sort_order"],
                "locale": "en", "is_published": True, "parent_id": None}
        if cid:
            call("PUT", "/api/v1/help-centers/%d/collections/%d" % (hc["id"], cid), body)
        else:
            col = call("POST", "/api/v1/help-centers/%d/collections" % hc["id"], body)
            state["collections"][c["slug"]] = cid = col["id"]
            save()
        for a in c["articles"]:
            if a["file_slug"] not in state["articles"]:
                art = call("POST", "/api/v1/collections/%d/articles" % cid, {
                    "title": a["title"], "content": "<p></p>", "locale": "en", "status": "draft",
                    "sort_order": a["sort_order"], "excerpt": a["excerpt"], "meta_description": a["meta_description"]})
                state["articles"][a["file_slug"]] = {"id": art["id"], "slug": art["slug"], "collection_id": cid}
                save()
        print("collection", c["slug"], "ok")

    # Links and updates start from the live article: its slug, and the fields hc.json doesn't carry
    # (ai_enabled, meta title and image, author), which a PUT would otherwise reset.
    live = {}
    for c in d["collections"]:
        for a in c["articles"]:
            s = state["articles"][a["file_slug"]]
            live[a["file_slug"]] = full = call("GET", "/api/v1/collections/%d/articles/%d" % (s["collection_id"], s["id"]))
            s["slug"] = full["slug"]
    slug_of = {k: v["slug"] for k, v in state["articles"].items()}
    for c in d["collections"]:
        for a in c["articles"]:
            s = state["articles"][a["file_slug"]]
            full = live[a["file_slug"]]
            s["collection_id"] = state["collections"][c["slug"]]  # follows a file moved to another folder
            content = re.sub(r'href="md:([^"]+)"', lambda m: 'href="/en/articles/%s"' % slug_of[m.group(1)], a["content"])
            call("PUT", "/api/v1/articles/%d" % s["id"], {
                "title": a["title"], "content": content, "locale": "en", "status": "published",
                "sort_order": a["sort_order"], "excerpt": a["excerpt"], "meta_description": a["meta_description"],
                "collection_id": s["collection_id"], "ai_enabled": full.get("ai_enabled", False),
                "meta_title": full.get("meta_title") or "", "meta_image_url": full.get("meta_image_url") or "",
                "author_id": full.get("author_id")})
    save()
    print("articles published:", len(live))

    gone = sorted(set(state["articles"]) - set(live))
    for k in gone:
        if call("PUT", "/api/v1/articles/%d/status" % state["articles"][k]["id"], {"status": "draft"}, missing_ok=True) is None:
            del state["articles"][k]  # deleted in Admin
    save()
    if gone:
        print("back to draft (no longer in hc.json):", ", ".join(gone))

    wrong = sorted((k, v["id"]) for k, v in state["articles"].items() if k in live and v["slug"] != k)
    if wrong:
        print("\nThese articles still have the slug Libredesk made from the title. Run this in the libredesk database,"
              " then run hc_import.py again so links between articles follow:")
        for k, i in wrong:
            print("UPDATE help_articles SET slug = '%s' WHERE id = %d;" % (k, i))
        sys.exit(1)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
