#!/usr/bin/env python3
"""Convert help-content/articles/*.md into JSON payloads for the Libredesk help-centre API.

Usage: hc_build.py <articles-dir> <out.json>
Links to other articles stay as  md:<file-slug>  placeholders; hc_import.py resolves them.
"""
import html, json, os, re, sys
import yaml

SUPPORT_OLD, SUPPORT_NEW = "help@pcf.network", "help@polkadot.com"
PIXEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../deploy/pcf/static/public/static/pcf/pixel")


def split_fm(text):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    return (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, text)


def inline(s, stats):
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)

    def link(m):
        text, url = m.group(1), html.unescape(m.group(2)).strip()
        if url.startswith("TODO"):
            stats["todo_links"] += 1
            return text
        if url.startswith("mailto:"):
            url = url.replace(SUPPORT_OLD, SUPPORT_NEW)
        elif re.match(r"^https?://", url):
            pass
        else:
            path = url.split("#")[0]
            if not path.endswith(".md"):
                stats["odd_links"].append(url)
                return text
            url = "md:" + os.path.basename(path)[:-3]
        return '<a href="%s">%s</a>' % (html.escape(url), text)

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, s)
    return s.replace(SUPPORT_OLD, SUPPORT_NEW)


def table(rows, stats):
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, body = cells[0], [r for r in cells[2:]]
    out = ["<table><thead><tr>"] + ["<th>%s</th>" % inline(c, stats) for c in head] + ["</tr></thead><tbody>"]
    for r in body:
        out.append("<tr>" + "".join("<td>%s</td>" % inline(c, stats) for c in r) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def lists(lines, stats):
    """One level of nesting: top-level items, indented (2+ spaces) children."""
    def kind(l):
        return "ol" if re.match(r"^\s*\d+\.\s", l) else "ul"
    top = kind(lines[0])
    out, i = ["<%s>" % top], 0
    while i < len(lines):
        item = re.sub(r"^\s*(\d+\.|[-*])\s+", "", lines[i])
        i += 1
        kids = []
        while i < len(lines) and re.match(r"^\s{2,}", lines[i]):
            kids.append(lines[i])
            i += 1
        sub = ""
        if kids:
            k = kind(kids[0])
            sub = "<%s>%s</%s>" % (k, "".join("<li>%s</li>" % inline(re.sub(r"^\s*(\d+\.|[-*])\s+", "", x), stats) for x in kids), k)
        out.append("<li>%s%s</li>" % (inline(item, stats), sub))
    out.append("</%s>" % top)
    return "".join(out)


def convert(md, stats):
    stats["review_notes"] += len(re.findall(r"<!--\s*REVIEW", md))
    md = re.sub(r"<!--.*?-->", "", md, flags=re.S)
    lines, out, i = md.split("\n"), [], 0
    is_li = lambda l: re.match(r"^(\d+\.|[-*])\s", l)
    while i < len(lines):
        l = lines[i]
        if not l.strip():
            i += 1
            continue
        if m := re.match(r"^(#{2,4})\s+(.*)$", l):
            n = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (n, inline(m.group(2).strip(), stats), n))
            i += 1
        elif l.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i]); i += 1
            out.append(table(rows, stats))
        elif l.startswith(">"):
            q = []
            while i < len(lines) and lines[i].startswith(">"):
                q.append(lines[i][1:].strip()); i += 1
            m = re.match(r"^\[!(\w+)\]$", q[0]) if q else None
            if m:
                variant = {"NOTE": "info", "INFO": "info", "TIP": "success", "WARNING": "warning",
                           "CAUTION": "warning", "IMPORTANT": "warning", "DANGER": "danger"}.get(m.group(1).upper(), "info")
                out.append('<div class="hc-callout hc-callout-%s"><p>%s</p></div>' % (variant, inline(" ".join(q[1:]), stats)))
            else:
                out.append("<blockquote><p>%s</p></blockquote>" % inline(" ".join(q), stats))
        elif is_li(l):
            block = []
            while i < len(lines) and (is_li(lines[i]) or (re.match(r"^\s{2,}\S", lines[i]) and block)):
                block.append(lines[i]); i += 1
            out.append(lists(block, stats))
        elif l.lstrip().startswith("<details") or l.lstrip().startswith("</details"):
            m = re.match(r"^<details><summary>(.*?)</summary>(.*)$", l.strip())
            out.append("<details><summary>%s</summary>" % inline(m.group(1), stats) if m else l.strip())
            i += 1
        else:
            p = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#{2,4}\s|\||>|<details|</details)", lines[i]) and not is_li(lines[i]):
                p.append(lines[i].strip()); i += 1
            out.append("<p>%s</p>" % inline(" ".join(p), stats))
    return "\n".join(out)


def main(src, dst):
    stats = {"review_notes": 0, "todo_links": 0, "odd_links": [], "flagged_articles": 0}
    collections = []
    for d in sorted(os.listdir(src)):
        cdir = os.path.join(src, d)
        if not os.path.isdir(cdir):
            continue
        cfm, _ = split_fm(open(os.path.join(cdir, "_collection.md")).read())
        arts = []
        for f in sorted(os.listdir(cdir)):
            if f.startswith("_") or not f.endswith(".md"):
                continue
            fm, body = split_fm(open(os.path.join(cdir, f)).read())
            if fm.get("flags"):
                stats["flagged_articles"] += 1
            excerpt = " ".join(str(fm.get("excerpt", "")).split())
            arts.append({
                "file_slug": f[:-3],
                "title": fm["title"],
                "excerpt": excerpt,
                "meta_description": excerpt[:300],
                "sort_order": int(fm.get("sort_order", 0)),
                "content": convert(body, stats),
            })
        collections.append({
            "name": cfm["name"], "slug": cfm.get("slug", d), "description": cfm.get("description", ""),
            "icon": cfm.get("icon_suggestion", ""), "sort_order": int(cfm.get("sort_order", 0)), "articles": arts,
        })
    # The help centre templates and desk_setup.py's canned replies link articles by file slug (the live slug).
    known = {a["file_slug"] for c in collections for a in c["articles"]}
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
    sources = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(root, "deploy/pcf/static/public/web-templates/help"))
               for f in fs if f.endswith(".html")]
    broken = []
    for path in sources + [os.path.join(root, "scripts/pcf/desk_setup.py")]:
        text = open(path).read()
        for t in re.findall(r'/articles/([a-z0-9_-]+)', text) + re.findall(r'\bart\("([^"]+)"', text):
            if t not in known:
                broken.append("%s -> %s" % (os.path.relpath(path, root), t))
    if broken:
        raise SystemExit("links to articles that don't exist:\n  " + "\n  ".join(sorted(set(broken))))
    # hc_import.py resolves md: links only after creating every article, so a dangling one must stop us here.
    slugs = {a["file_slug"] for c in collections for a in c["articles"]}
    dangling = sorted({"%s -> %s" % (a["file_slug"], t) for c in collections for a in c["articles"]
                       for t in re.findall(r'href="md:([^"]+)"', a["content"]) if t not in slugs})
    if dangling:
        raise SystemExit("links to articles that don't exist:\n  " + "\n  ".join(dangling))
    # The home page draws each topic's icon from pixel/<icon>.svg; a missing one would be a broken image.
    no_icon = sorted("%s (%r)" % (c["slug"], c["icon"]) for c in collections
                     if not c["icon"] or not os.path.isfile(os.path.join(PIXEL_DIR, c["icon"] + ".svg")))
    if no_icon:
        raise SystemExit("topics without a pixel icon in %s:\n  %s" % (PIXEL_DIR, "\n  ".join(no_icon)))
    json.dump({"collections": collections}, open(dst, "w"), ensure_ascii=False, indent=1)
    n = sum(len(c["articles"]) for c in collections)
    print(json.dumps({"collections": len(collections), "articles": n, **stats}, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
