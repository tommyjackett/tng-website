#!/usr/bin/env python3
"""Apply search-title and description overrides from data/seo-overrides.json.

These overrides are the source of truth for <title>, meta description, og:title,
og:description, and the JSON-LD description on the listed episode pages. They do
not change the slug, canonical, og:url, H1, or JSON-LD name/url.

Why this exists separately from apply_summaries.py: summary-overrides.json is the
2-to-4 sentence page summary. apply_summaries.py would otherwise also write a
truncated copy of that summary into the meta and og descriptions (that is why
the EP 139 description was cut off mid-word). When an episode is in this file,
apply_summaries.py leaves those tags to this script, and still updates only the
on-page summary body.

Usage:
  python3 .github/scripts/apply_seo_overrides.py          # apply
  python3 .github/scripts/apply_seo_overrides.py --check  # validate + report, write nothing

Standard library only. Refuses to write anything if any override fails validation.
Does not touch pages that are not in the overrides file.
"""
import html
import json
import os
import re
import sys
import tempfile

OVERRIDES = "data/seo-overrides.json"
CATALOGUE = "data/catalogue.json"
TITLE_RE = re.compile(r"(<title>)(.*?)(</title>)", re.S)
META_RE = re.compile(r'(<meta name="description" content=")[^"]*(">)')
OG_TITLE_RE = re.compile(r'(<meta property="og:title" content=")[^"]*(">)')
OG_DESC_RE = re.compile(r'(<meta property="og:description" content=")[^"]*(">)')
JSONLD_RE = re.compile(
    r'(<script type="application/ld\+json">)(.*?)(</script>)', re.S
)
EMDASH = re.compile(r"[—–]")


def esc_attr(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def atomic_write(path, text):
    fd, tmp = tempfile.mkstemp(
        dir=os.path.dirname(os.path.abspath(path)) or ".", prefix=".seo-tmp-"
    )
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def patch_jsonld(blob, description, expected_name, expected_url):
    data = json.loads(blob)
    if data.get("name") != expected_name:
        raise ValueError(f"JSON-LD name is {data.get('name')!r}, expected {expected_name!r}")
    if data.get("url") != expected_url:
        raise ValueError(f"JSON-LD url is {data.get('url')!r}, expected {expected_url!r}")
    # Insert description after name; keep every other key and its value.
    out = {}
    inserted = False
    for key, value in data.items():
        out[key] = value
        if key == "name":
            out["description"] = description
            inserted = True
    if not inserted:
        out["description"] = description
    return json.dumps(out, ensure_ascii=False, separators=(", ", ": "))


def main():
    check = "--check" in sys.argv[1:]
    ov = json.load(open(OVERRIDES, encoding="utf-8"))
    cat = json.load(open(CATALOGUE, encoding="utf-8"))
    by_ep = {int(e["episodeNumber"]): e for e in cat}
    errs = []
    plan = {}
    for k, rec in ov.items():
        if not isinstance(rec, dict):
            errs.append(f"EP {k}: override must be an object with slug, title, description")
            continue
        slug = rec.get("slug") or ""
        title = rec.get("title") or ""
        description = rec.get("description") or ""
        if not slug or not title or not description:
            errs.append(f"EP {k}: need slug, title and description")
            continue
        if EMDASH.search(title) or EMDASH.search(description):
            errs.append(f"EP {k}: title or description contains an em or en dash")
        try:
            epn = int(k)
        except ValueError:
            errs.append(f"EP {k}: key is not an episode number")
            continue
        e = by_ep.get(epn)
        if not e:
            errs.append(f"EP {k}: not in data/catalogue.json; refusing to touch it")
            continue
        if e.get("slug") != slug:
            errs.append(f"EP {k}: slug {slug!r} does not match catalogue {e.get('slug')!r}")
            continue
        path = slug + ".html"
        if not os.path.isfile(path):
            errs.append(f"EP {k}: {path} missing")
            continue
        page = open(path, encoding="utf-8", newline="").read()
        if (
            len(TITLE_RE.findall(page)) != 1
            or len(META_RE.findall(page)) != 1
            or len(OG_TITLE_RE.findall(page)) != 1
            or len(OG_DESC_RE.findall(page)) != 1
            or len(JSONLD_RE.findall(page)) != 1
        ):
            errs.append(
                f"EP {k}: {path} does not have exactly one title / description / og:title / og:description / JSON-LD block"
            )
            continue
        expected_name = e.get("title")
        expected_url = "https://thenumbersgamepodcast.com.au/" + slug
        try:
            def repl_ld(m, desc=description, name=expected_name, url=expected_url):
                return m.group(1) + patch_jsonld(m.group(2), desc, name, url) + m.group(3)

            out = TITLE_RE.sub(lambda m: m.group(1) + esc_attr(title) + m.group(3), page, count=1)
            out = META_RE.sub(lambda m: m.group(1) + esc_attr(description) + m.group(2), out, count=1)
            out = OG_TITLE_RE.sub(lambda m: m.group(1) + esc_attr(title) + m.group(2), out, count=1)
            out = OG_DESC_RE.sub(lambda m: m.group(1) + esc_attr(description) + m.group(2), out, count=1)
            out = JSONLD_RE.sub(repl_ld, out, count=1)
        except (ValueError, json.JSONDecodeError) as exc:
            errs.append(f"EP {k}: {exc}")
            continue
        plan[path] = out
    for m in errs:
        print(f"ERROR {m}")
    if errs:
        print(f"apply_seo_overrides: FAILED ({len(errs)} problems), nothing written")
        return 1
    if check:
        print(f"apply_seo_overrides --check: {len(ov)} overrides valid; would rewrite {len(plan)} pages")
        return 0
    written = 0
    for path, text in plan.items():
        current = open(path, encoding="utf-8", newline="").read()
        if current != text:
            atomic_write(path, text)
            written += 1
    print(f"apply_seo_overrides: rewrote {written} pages ({len(plan) - written} already current)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
