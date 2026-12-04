#!/usr/bin/env python3
"""Point the Polkadot help centre at the polkadot.com styling. Re-runnable.

Sets the theme keys below and the custom CSS import; every other setting is kept as fetched.
Env: LD_BASE, LD_USER, LD_PASS (as hc_import.py)
Usage: hc_theme.py [--dry-run]
"""
import hashlib, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hc_import import call  # noqa: E402

SLUG = "polkadot"
PCF = "/static/public/static/pcf"
VERSION_FILE = os.path.join(os.path.dirname(__file__), "../../deploy/pcf/static/public/static/pcf/upstream/VERSION")

COMMIT = open(VERSION_FILE).read().split()[0][:12]

THEME = {
    # polkadot.com is light only, so no toggle (Libredesk shows one for "system" alone).
    "color_scheme": "light",
    "logo_url": PCF + "/upstream/logo.svg?v=" + COMMIT,
    "logo_url_dark": "",
    "favicon": PCF + "/upstream/favicon.svg?v=" + COMMIT,
}
# The header's pill is kept lean: the help centre and contact. Other sites are footer links.
CONTACT = {"label": "Contact support", "url": "/en/articles/contact-support"}
UPDATE_KEYS = ("name", "slug", "page_title", "meta_description", "custom_css", "custom_js", "default_locale",
               "allowed_locales", "custom_domain", "template", "livechat_inbox_id")


def main(dry):
    # Versioned by content, so an edit to the stylesheet reaches browsers too.
    sheet = os.path.join(os.path.dirname(VERSION_FILE), "../polkadot-help.css")
    commit = hashlib.sha256(open(sheet, "rb").read()).hexdigest()[:12]
    css = '@import url("%s/polkadot-help.css?v=%s");' % (PCF, commit)

    call("GET", "/")  # sets csrf_token
    call("POST", "/api/v1/auth/login", {"email": os.environ["LD_USER"], "password": os.environ["LD_PASS"]})
    hc = next((h for h in call("GET", "/api/v1/help-centers") or [] if h["slug"] == SLUG), None)
    if not hc:
        raise SystemExit("no help centre with slug %r" % SLUG)
    hc = call("GET", "/api/v1/help-centers/%d" % hc["id"])

    theme = dict(hc.get("theme") or {})
    # triage_setup.py's "Contact support" link is reused as set; every other link leaves the pill.
    contact = next((l for l in theme.get("nav_links") or [] if l.get("label") == CONTACT["label"]), CONTACT)
    theme.update(THEME)
    theme["nav_links"] = [{"label": "Help", "url": "/en"}, contact]
    # Libredesk's list is just the topic's next articles; each article's own hand-picked "Related" is shown instead.
    theme["article"] = {**(theme.get("article") or {}), "hide_related": True}

    body = {k: hc[k] for k in UPDATE_KEYS if k in hc}
    body["template"] = "docs"
    body["custom_css"] = css
    body["theme"] = theme
    if dry:
        print(json.dumps({"custom_css": css, "theme": {k: theme[k] for k in list(THEME) + ["nav_links", "article"]}}, indent=1))
        return
    call("PUT", "/api/v1/help-centers/%d" % hc["id"], body)
    print("help centre %d: theme and custom_css set (upstream %s, sheet %s)" % (hc["id"], COMMIT, commit))


if __name__ == "__main__":
    main("--dry-run" in sys.argv[1:])
