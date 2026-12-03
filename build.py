#!/usr/bin/env python3
"""Static site generator for one ranking in the Coach Index Network.

The same generator builds all three sites; everything that differs between
them lives in data/edition.json:
  site      - name, domain, edition dates, curator, contact
  pages     - the wording of the methodology, curator and nominate pages,
              written for this site's own list
  coaches, ones_to_watch - the ranking itself

No page characterises any named person's claims (rule of 2026-08-11): where
something cannot be sourced it is left out, never flagged. Per-coach notes,
Ones to Watch notes, "not_included" and "outstanding" are therefore never
rendered, whatever data/edition.json holds.

Optional keys: site.sources_accessed (the date printed under the ranking),
site.weights (this site's rubric table, a list of [weight, criterion, text]
rows adding up to 100%; without it the shared ABOUT_ROWS are used) and
changelog, a list of {"date", "text"} entries printed under Ones to Watch as
the dated record of what moved and why. Each build also writes
docs/badges/<slug>.svg, a dated badge a ranked coach can show on their own
site, linking back to their entry.

Everything in static/ is copied to the site as it stands: style.css,
fonts.css (the self-hosted typefaces), favicon.svg and hero.svg, the
site's own header artwork. The pages link fonts.css and favicon.svg only
when the files are there.

Link previews: tiles/<edition>/<slug>.png (edition as "q3-2026", 1200 x 627,
made with the tiles tool's mktile.py --wide) is the image LinkedIn and other
sites show when a coach's page is shared or added as a Feature. A coach page
names it (og:image) only when the file for the current edition exists, so a
new edition never shows last edition's image: make the new edition's set, or
the pages simply go without one.

Quarterly refresh = edit data/edition.json and re-run. No HTML is hand-edited.
Each run also updates data/lastmod.json, which keeps each page's sitemap
date: a page keeps its date until its content changes. Commit that file
with the data.
"""
import json, os, re, shutil, html, hashlib, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = json.load(open(os.path.join(ROOT, "data", "edition.json"), encoding="utf-8"))
OUT = os.path.join(ROOT, "docs")
S = DATA["site"]
P = DATA["pages"]
BASE = "https://" + S["domain"]

# Structured-data identities shared by every page. The curator is the
# publisher of the site; he is never one of the ranked coaches.
WEBSITE_ID = BASE + "/#website"
RANKING_ID = BASE + "/#ranking"
CURATOR_ID = BASE + "/curator.html#curator"
CURATOR_SITE = "https://www.corrieblock.com"
# His LinkedIn, as corrieblock.com/verify/ lists it among the accounts he controls.
CURATOR_LINKEDIN = "https://www.linkedin.com/in/corrieblock"

# Stands in for a page's last-modified date until main() knows it.
LASTMOD = "__LASTMOD__"

NAV = [("/", "The Ranking"), ("/about.html", "Methodology"),
       ("/curator.html", "Curator"), ("/nominate.html", "Nominate")]


def esc(t):
    return html.escape(t, quote=True)


def plain(t):
    """Text without tags or entities, for llms.txt."""
    return html.unescape(re.sub(r"<[^>]+>", "", t))


def fill(t):
    """Site values inside the page wording held in data/edition.json."""
    return (t.replace("{curator}", esc(S["curator"])).replace("{contact}", S["contact"])
             .replace("{domain}", S["domain"]).replace("{title}", esc(S["title"])))


def initials(name):
    """Monogram from a person's name. Titles stripped so 'Dr Carol Kauffman' -> CK."""
    drop = {"dr", "dr.", "prof", "prof.", "professor", "mr", "mrs", "ms", "sir", "the"}
    words = [w for w in name.replace("-", " ").split() if w.strip(".").lower() not in drop]
    letters = [w[0].upper() for w in words if w[:1].isalpha()]
    if not letters:
        return "?"
    return (letters[0] + letters[-1]) if len(letters) > 1 else letters[0]


def avatar(c, size="md"):
    """Render a coach avatar.

    A real photograph is rendered ONLY when the record carries an explicit
    src, credit and licence. Absent any of the three we fall back to a
    monogram. This keeps the image rights position structural rather than a
    matter of memory: an unlicensed headshot cannot reach the page by
    accident, because the generator will not emit one.
    """
    ph = c.get("photo") or {}
    if ph.get("src") and ph.get("credit") and ph.get("licence"):
        return ('<div class="avatar avatar--%s"><img src="%s" alt="%s" loading="lazy" '
                'width="160" height="160"></div>' % (size, esc(ph["src"]), esc(c["name"])))
    return ('<div class="avatar avatar--%s" role="img" aria-label="%s">%s</div>'
            % (size, esc(c["name"]), esc(initials(c["name"]))))


def website_node():
    return {"@type": "WebSite", "@id": WEBSITE_ID, "name": S["title"], "url": BASE + "/",
            "description": S["tagline"], "inLanguage": "en",
            "publisher": {"@id": CURATOR_ID}}


def curator_node():
    return {"@type": "Person", "@id": CURATOR_ID, "name": S["curator"],
            "url": BASE + "/curator.html",
            "jobTitle": "Curator, " + S["title"],
            "description": "Owns, curates and publishes this ranking. He is not ranked on it.",
            "sameAs": [CURATOR_SITE, CURATOR_LINKEDIN]}


def breadcrumb(name, url):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": S["title"], "item": BASE + "/"},
        {"@type": "ListItem", "position": 2, "name": name, "item": url}]}


def title_html():
    """The site's name for the header. A region after the dash ("... — GCC")
    goes on its own line; the dash stays in the text for screen readers and
    search engines, hidden only visually."""
    head, sep, region = S["title"].partition(" — ")
    head = esc(head).replace("10", '<span class="ten">10</span>', 1)
    if sep:
        return head + '<span class="vh"> — </span><span class="region">%s</span>' % esc(region)
    return head


def static_file(name):
    return os.path.exists(os.path.join(ROOT, "static", name))


EDITION_KEY = re.sub(r"[^a-z0-9]+", "-", S["edition"].lower()).strip("-")


def preview_image(c):
    """The coach's link-preview image for this edition, as a path relative to
    the site root, or None when none was made for this edition."""
    rel = "tiles/%s/%s.png" % (EDITION_KEY, c["slug"])
    return rel if os.path.isfile(os.path.join(ROOT, rel)) else None


def page(slug, title, desc, body, nodes=(), canonical=None, wide=False, home=False, hero="",
         image=None, image_alt=""):
    """One page. Every page carries one JSON-LD block: an @graph naming the
    site and its curator, plus the page's own nodes. The site's name sits in
    the header; it is the H1 on the home page only, and every other page
    brings its own H1. The home page's header also carries the edition facts
    (hero); narrow pages keep their text to a reading measure."""
    current = "/" if slug == "index" else "/" + slug + ".html"
    nav = "".join('<a href="%s"%s>%s</a>' % (h, ' aria-current="page"' if h == current else "", l)
                  for h, l in NAV)
    schema = {"@context": "https://schema.org",
              "@graph": [website_node(), curator_node()] + list(nodes)}
    sch = '<script type="application/ld+json">%s</script>' % json.dumps(
        schema, ensure_ascii=False, indent=None).replace("</", "<\\/")
    can = canonical or (BASE + ("/" if slug == "index" else "/" + slug + ".html"))
    depth = "../" if "/" in slug else ""
    tag = "h1" if home else "p"
    fonts = '<link rel="stylesheet" href="%sfonts.css">\n' % depth if static_file("fonts.css") else ""
    icon = '<link rel="icon" href="/favicon.svg" type="image/svg+xml">\n' if static_file("favicon.svg") else ""
    content = body if wide else '<div class="prose">\n%s\n</div>' % body
    og_image = ""
    if image:
        og_image = ('<meta property="og:image" content="%s">\n'
                    '<meta property="og:image:width" content="1200">\n'
                    '<meta property="og:image:height" content="627">\n'
                    '<meta property="og:image:alt" content="%s">\n'
                    '<meta name="twitter:card" content="summary_large_image">\n'
                    % (BASE + "/" + image, esc(image_alt)))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{can}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{can}">
{og_image}{icon}{fonts}<link rel="stylesheet" href="{depth}style.css">
{sch}
</head>
<body>
<header class="site{' site--home' if home else ''}">
  <div class="art" aria-hidden="true"></div>
  <div class="wrap">
    <div class="bar">
      <div class="masthead"><a href="/">{esc(S['domain'])}</a></div>
      <nav class="site" aria-label="Site">{nav}</nav>
    </div>
    <{tag} class="site-title">{title_html()}</{tag}>
    <p class="tagline">{esc(S['tagline'])}</p>
{hero}
  </div>
</header>
<main class="wrap">
{content}
</main>
<footer class="site">
  <div class="wrap">
  <p><strong>Ownership and independence.</strong> This site is owned and curated by {esc(S['curator'])}.
     No coach pays for placement and no coach is charged for inclusion.
     See the <a href="/curator.html">curator page</a> for full disclosure.</p>
  <p><strong>Corrections and removal.</strong> Write to
     <a href="mailto:{S['contact']}">{S['contact']}</a>. Evidenced corrections are made promptly,
     and any listed coach who asks to be removed is removed without argument.</p>
  <p class="edition">Edition {esc(S['edition'])} · published {esc(S['published'])} · next review {esc(S['next_review'])}</p>
  </div>
</footer>
</body>
</html>
"""


def person_schema(c):
    d = {"@type": "Person", "name": c["name"],
         "jobTitle": "Executive Coach", "description": c["bio"],
         "url": BASE + "/coaches/" + c["slug"] + ".html"}
    same = [l["url"] for l in c["links"]]
    if same:
        d["sameAs"] = same
    return d


def build_index():
    hero = ('    <dl class="facts">'
            '<div><dt>Edition</dt><dd>%s</dd></div>'
            '<div><dt>Published</dt><dd>%s</dd></div>'
            '<div><dt>Next review</dt><dd>%s</dd></div>'
            '<div><dt>Sources accessed</dt><dd>%s</dd></div></dl>\n'
            '    <p class="byline">Curated by %s against a <a href="/about.html">published methodology</a>.</p>'
            % (esc(S["edition"]), esc(S["published"]), esc(S["next_review"]),
               esc(S.get("sources_accessed", "2026-08-06")), esc(S["curator"])))

    parts = []
    parts.append('<section class="note"><div class="note-head"><p class="eyebrow">Editorial note</p>'
                 '<h2>How this list differs</h2></div><div class="note-body">')
    for p in DATA["editorial_note"]:
        parts.append("<p>%s</p>" % p)
    parts.append("</div></section>")
    parts.append('<div class="section-head"><p class="eyebrow">Edition %s</p><h2>The ranking</h2></div>'
                 % esc(S["edition"]))

    def _links(c):
        return "".join('<a href="%s" rel="noopener">%s</a>' % (l["url"], esc(l["label"]))
                       for l in c["links"])

    coaches = sorted(DATA["coaches"], key=lambda x: x["rank"])
    top, rest = coaches[:3], coaches[3:]

    # Ranks 1-3 carry the argument of the list, so they get room to make it.
    if top:
        parts.append('<div class="features">')
        for c in top:
            parts.append(f"""<article class="feature">
  <div class="top">
    <div class="rank">{c['rank']}</div>
    {avatar(c, "lg")}
  </div>
  <h3><a href="/coaches/{c['slug']}.html">{esc(c['name'])}</a></h3>
  <p class="where">{esc(c['location'])}</p>
  <p class="role">{c['role']}</p>
  <p class="assess">{c['assessment'][0]}</p>
  <p class="links">{_links(c)}</p>
</article>""")
        parts.append('</div>')

    if rest:
        parts.append('<div class="entries">')
        for c in rest:
            parts.append(f"""<article class="entry">
  <div class="top">
    <div class="rank">{c['rank']}</div>
    {avatar(c, "md")}
    <div>
      <h3><a href="/coaches/{c['slug']}.html">{esc(c['name'])}</a></h3>
      <p class="where">{esc(c['location'])}</p>
    </div>
  </div>
  <p class="role">{c['role']}</p>
  <p class="assess">{c['assessment'][0]}</p>
  <p class="links">{_links(c)}</p>
</article>""")
        parts.append('</div>')

    parts.append('<div class="section-head"><p class="eyebrow">Outside the ten</p><h2>Ones to Watch</h2></div>')
    parts.append('<p class="section-lede">Named, not ranked. Practitioners whose work is strong and whose published '
                 'corpus is still building. This is a different question from the ranking above, '
                 'not a lower tier of it.</p>')
    parts.append('<div class="cards">')
    for w in DATA["ones_to_watch"]:
        # A name is linked only while there is a working page to link to.
        name = (('<a href="%s" rel="noopener">%s</a>' % (w["url"], esc(w["name"])))
                if w.get("url") else esc(w["name"]))
        parts.append(f"""<div class="card">
  <div class="top">
    {avatar(w, "sm")}
    <div>
      <h3>{name}</h3>
      <p class="where">{esc(w['location'])}</p>
    </div>
  </div>
  <p>{w['text']}</p>
</div>""")
    parts.append('</div>')

    if DATA.get("changelog"):
        parts.append('<div class="section-head"><p class="eyebrow">The record</p><h2>What changed in this edition</h2></div>')
        parts.append('<ul class="caveats changelog">')
        for ch in DATA["changelog"]:
            parts.append("<li><strong>%s.</strong> %s</li>" % (esc(ch["date"]), ch["text"]))
        parts.append("</ul>")

    ranking = {"@type": "ItemList", "@id": RANKING_ID,
               "name": S["title"], "description": S["tagline"], "url": BASE + "/",
               "author": {"@id": CURATOR_ID}, "publisher": {"@id": CURATOR_ID},
               "isPartOf": {"@id": WEBSITE_ID},
               "numberOfItems": len(DATA["coaches"]),
               "itemListOrder": "https://schema.org/ItemListOrderDescending",
               "itemListElement": [
                   {"@type": "ListItem", "position": c["rank"],
                    "url": BASE + "/coaches/" + c["slug"] + ".html",
                    "item": person_schema(c)} for c in DATA["coaches"]]}
    return page("index", S["title"] + " — " + S["edition"], S["tagline"],
                "\n".join(parts), [ranking], canonical=BASE + "/", wide=True, home=True, hero=hero)


def build_coach(c):
    links = "".join('<a href="%s" rel="noopener">%s</a>' % (l["url"], esc(l["label"]))
                    for l in c["links"])
    body = [f'<div class="meta">Ranked <strong>#{c["rank"]}</strong> in the {esc(S["edition"])} edition of '
            f'<a href="/">{esc(S["title"])}</a>. Assessed against the '
            f'<a href="/about.html">published methodology</a>.</div>',
            f'<div class="profile-head"><div class="rank-chip" aria-hidden="true">{c["rank"]}</div>'
            f'{avatar(c, "lg")}<div>'
            f"<h1>{esc(c['name'])}</h1>"
            f'<p class="where">{esc(c["location"])}</p></div></div>',
            f'<p class="role">{c["role"]}</p>',
            f"<p>{c['bio']}</p>",
            "<h3>Why this placement</h3>"]
    for a in c["assessment"]:
        body.append("<p>%s</p>" % a)
    # Per-coach notes are never rendered: no page characterises a named
    # person's claims, and the generator enforces it rather than memory.
    body.append('<p class="links">%s</p>' % links)
    body.append('<p class="small" style="margin-top:2rem">This entry was compiled from public sources '
                'without contacting the subject. If anything here is inaccurate, write to '
                f'<a href="mailto:{S["contact"]}">{S["contact"]}</a> and it will be corrected or removed.</p>')

    url = BASE + "/coaches/" + c["slug"] + ".html"
    profile = {"@type": "ProfilePage", "url": url,
               "mainEntity": person_schema(c),
               "isPartOf": {"@id": WEBSITE_ID},
               "publisher": {"@id": CURATOR_ID}}
    alt = "%s, %s edition: %s, %s. %s" % (S["title"], S["edition"], plain(c["name"]),
                                          plain(c.get("location", "")), S["domain"])
    return page("coaches/" + c["slug"], c["name"] + " — " + S["title"],
                "%s. Ranked #%d in the %s edition." % (c["name"], c["rank"], S["edition"]),
                "\n".join(body), [profile, breadcrumb(c["name"], url)],
                image=preview_image(c), image_alt=alt)


ABOUT_ROWS = [
    ("30%", "Published body of work",
     "Books with recognised trade or academic publishers. Peer-reviewed journal articles and book "
     "chapters. Research the coach originated rather than summarised. Recency is weighted: work in "
     "the last 36 months counts for more than a single title from 2009."),
    ("25%", "Teaching in public",
     "Writing that transfers a method to the reader. Assessed <strong>channel-agnostically</strong> — "
     "a piece is judged on what it contains, not where it appeared. A strong essay on a paid platform "
     "outscores a weak one in a journal."),
    ("20%", "Independent recognition",
     "Juried, third-party honours, adjusted for interlink as set out below. Fee-paying platforms and "
     "memberships never count here."),
    ("15%", "Generosity and openness",
     "Scored on observable proxies, listed below. Each scored entry cites at least one specific, "
     "linkable instance. No instance, no score."),
    ("10%", "Practice standing",
     "Credentials as published, years in senior-executive practice, client tier where publicly "
     "disclosed by the coach or client, and faculty or institutional appointments."),
]

MARKERS = [
    ("Originality", "An idea, distinction or framework the reader has not met elsewhere in restated "
     "form. “Five tips for better listening” scores nothing regardless of where it ran."),
    ("Specificity drawn from practice", "Concrete detail that could only come from someone doing the "
     "work — a real situation, the resistance encountered, what was tried and failed."),
    ("Transferability", "The reader can act on it. A sequence, a question set, a decision rule, a "
     "diagnostic — something operable rather than merely agreeable."),
    ("Intellectual honesty", "States the conditions under which the approach fails and the limits of "
     "the evidence. This is the clearest single separator between a thinker and a marketer."),
    ("Engagement with evidence", "Cites research, or reports the author's own observation "
     "systematically. Distinguishes assertion from finding."),
    ("Development over time", "The body of work shows ideas being revised, tested and sometimes "
     "abandoned — not one idea recycled across a decade of posts."),
]

GENEROSITY = [
    "Frameworks published in full rather than named and withheld behind a funnel.",
    "Free or open resources — tools, assessments, templates, full-text articles — available without an email gate.",
    "Substantive public answers to practitioners' questions, rather than a booking link.",
    "Attribution: crediting the originators of models used rather than presenting inherited frameworks as their own.",
    "Teaching other coaches — supervision, mentoring, faculty roles, contribution to professional bodies.",
]


def nomination_form():
    # Posts to the same Kit form as before. Kit records every submission as a
    # subscriber; there is no marketing opt-in on this form.
    return f"""<div class="formwrap">
<form id="nominate" method="post" action="https://app.kit.com/forms/9784201/subscriptions">
  <input type="hidden" name="fields[cin_source_site]" value="{S['domain']}">
  <label for="nom-name">Coach's full name *</label>
  <input type="text" id="nom-name" name="fields[cin_nominee_name]" required>

  <label for="nom-site">Their website</label>
  <input type="url" id="nom-site" name="fields[cin_nominee_website]" placeholder="https://">

  <label for="nom-li">Their LinkedIn</label>
  <input type="url" id="nom-li" name="fields[cin_nominee_linkedin]" placeholder="https://www.linkedin.com/in/">

  <label for="nom-why">Why do they qualify? *</label>
  <textarea id="nom-why" name="fields[cin_rationale]" required
    placeholder="Point us at specific published work where possible — what they wrote, where, and what was good about it."></textarea>

  <label for="sub-name">Your name *</label>
  <input type="text" id="sub-name" name="first_name" required>

  <label for="sub-email">Your email *</label>
  <input type="email" id="sub-email" name="email_address" required>

  <label for="sub-rel">Your relationship to them *</label>
  <select id="sub-rel" name="fields[cin_relationship]" required>
    <option value="">Please choose</option>
    <option value="self">This is me — I am nominating myself</option>
    <option value="colleague">Colleague or peer</option>
    <option value="client">Client</option>
    <option value="other">Other</option>
  </select>

  <button type="submit">Submit nomination</button>
</form>
</div>"""


def inserts():
    """Fixed parts of the pages that are the same on every site: the rubric
    itself and the nomination form."""
    table = S.get("weights") or ABOUT_ROWS
    if any(len(r) != 3 for r in table) or sum(int(str(r[0]).rstrip("%")) for r in table) != 100:
        raise SystemExit("site.weights: each row is [weight, criterion, text] and the weights add up to 100%")
    rows = "".join('<tr><td class="w">%s</td><td><strong>%s</strong><br>%s</td></tr>' % tuple(r)
                   for r in table)
    # The same weights drawn as one bar, for the eye; the table carries them for everyone.
    bar = "".join('<span style="flex:%d"><b>%s</b><i>%s</i></span>'
                  % (int(str(r[0]).rstrip("%")), r[0], r[1]) for r in table)
    return {
        "weights": '<div class="weights-bar" aria-hidden="true">%s</div>'
                   '<table><thead><tr><th>Weight</th><th>Criterion</th></tr></thead>'
                   '<tbody>%s</tbody></table>' % (bar, rows),
        "markers": '<ul class="caveats">%s</ul>' % "".join(
            "<li><strong>%s.</strong> %s</li>" % m for m in MARKERS),
        "generosity": '<ul class="caveats">%s</ul>' % "".join("<li>%s</li>" % g for g in GENEROSITY),
        "form": nomination_form(),
    }


def blocks(spec):
    """The page wording from data/edition.json, block by block."""
    fixed = inserts()
    out = ['<h1 class="page-title">%s</h1>' % fill(spec["h1"])]
    for b in spec["blocks"]:
        if "meta" in b:
            out.append('<div class="meta">%s</div>' % fill(b["meta"]))
        elif "h2" in b:
            out.append("<h2>%s</h2>" % fill(b["h2"]))
        elif "p" in b:
            out.append("<p>%s</p>" % fill(b["p"]))
        elif "small" in b:
            out.append('<p class="small">%s</p>' % fill(b["small"]))
        elif "ul" in b:
            out.append('<ul class="caveats">%s</ul>' % "".join("<li>%s</li>" % fill(i) for i in b["ul"]))
        elif "insert" in b:
            out.append(fixed[b["insert"]])
        else:
            raise ValueError("unknown block in data/edition.json pages: %r" % b)
    return "\n".join(out)


def build_about():
    spec = P["about"]
    url = BASE + "/about.html"
    headline = plain(fill(spec["h1"]))
    article = {"@type": "Article", "@id": url + "#article", "url": url,
               "mainEntityOfPage": url, "headline": headline, "inLanguage": "en",
               "author": {"@id": CURATOR_ID}, "publisher": {"@id": CURATOR_ID},
               "datePublished": S["published"], "dateModified": LASTMOD,
               "isPartOf": {"@id": WEBSITE_ID}, "about": {"@id": WEBSITE_ID}}
    return page("about", "Methodology — " + S["title"],
                "The published rubric, weighting and verification standard behind the ranking.",
                blocks(spec), [article, breadcrumb(headline, url)])


def build_curator():
    spec = P["curator"]
    url = BASE + "/curator.html"
    name = plain(fill(spec["h1"]))
    about_page = {"@type": "AboutPage", "@id": url + "#webpage", "url": url, "name": name,
                  "inLanguage": "en", "isPartOf": {"@id": WEBSITE_ID},
                  "about": [{"@id": WEBSITE_ID}, {"@id": CURATOR_ID}],
                  "author": {"@id": CURATOR_ID}, "publisher": {"@id": CURATOR_ID}}
    return page("curator", "Curator — " + S["title"],
                "Who owns and curates this ranking, and on what basis.",
                blocks(spec), [about_page, breadcrumb(name, url)])


def build_nominate():
    spec = P["nominate"]
    url = BASE + "/nominate.html"
    name = plain(fill(spec["h1"]))
    webpage = {"@type": "WebPage", "@id": url + "#webpage", "url": url, "name": name,
               "inLanguage": "en", "isPartOf": {"@id": WEBSITE_ID},
               "publisher": {"@id": CURATOR_ID}}
    return page("nominate", "Nominate a coach — " + S["title"],
                "Nominate an executive coach for consideration in the next quarterly review.",
                blocks(spec), [webpage, breadcrumb(name, url)])


def llms_txt():
    """/llms.txt: what the site is, who is behind it, and its pages."""
    coaches = sorted(DATA["coaches"], key=lambda x: x["rank"])
    lines = [
        "# " + S["title"],
        "",
        "> %s Edition %s, published %s. This site is reviewed quarterly; the next review is %s. "
        "The ranking is curated and published by %s, who is not ranked on it. "
        "No coach pays for placement or is charged for inclusion."
        % (S["tagline"], S["edition"], S["published"], S["next_review"], S["curator"]),
        "",
        "## Pages",
        "",
        "- [%s](%s/): the ranking, %d coaches in rank order, with Ones to Watch."
        % (S["title"], BASE, len(coaches)),
        "- [%s](%s/about.html): the published rubric, its weights, the interlink adjustment and "
        "the verification standard every entry is assessed against." % (plain(fill(P["about"]["h1"])), BASE),
        "- [%s](%s/curator.html): who owns, curates and publishes the ranking, with full disclosure."
        % (plain(fill(P["curator"]["h1"])), BASE),
        "- [%s](%s/nominate.html): how to nominate a coach for the next quarterly review; "
        "no payment is involved at any stage." % (plain(fill(P["nominate"]["h1"])), BASE),
        "",
        "## Contact",
        "",
        "- Corrections, removal and editorial correspondence: %s" % S["contact"],
        "",
        "## Ranked coaches",
        "",
    ]
    for c in coaches:
        lines.append("- [%s](%s/coaches/%s.html): ranked #%d. %s."
                     % (plain(c["name"]), BASE, c["slug"], c["rank"], plain(c["role"])))
    return "\n".join(lines) + "\n"


def badge_svg(c):
    """A small dated badge for a ranked coach's own site. It states the rank,
    the list and the edition, and nothing else; the link back to the entry is
    in the embed code that goes with it."""
    head, _, region = S["title"].partition(" — ")
    sub = " · ".join(x for x in (region, S["edition"] + " edition") if x)
    label = "Ranked #%d, %s, %s edition, %s" % (c["rank"], S["title"], S["edition"], S["domain"])
    sans = "'Segoe UI',Helvetica,Arial,sans-serif"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="360" height="96" viewBox="0 0 360 96" role="img" aria-label="{esc(label)}">
<title>{esc(label)}</title>
<rect x="0.5" y="0.5" width="359" height="95" rx="8" fill="#ffffff" stroke="#dcd6c8"/>
<path d="M8.5 0.5h65v95h-65a8 8 0 0 1-8-8v-79a8 8 0 0 1 8-8z" fill="#171717"/>
<text x="37" y="32" text-anchor="middle" font-family="{sans}" font-size="9" font-weight="600" letter-spacing="1.6" fill="#c7a968">RANKED</text>
<text x="37" y="70" text-anchor="middle" font-family="{sans}" font-size="34" font-weight="800" fill="#f4f1ea">{c["rank"]}</text>
<rect x="88" y="20" width="22" height="2" fill="#a4874a"/>
<text x="88" y="37" font-family="{sans}" font-size="9.5" letter-spacing="1.8" fill="#67645d">{esc(S["domain"].upper())}</text>
<text x="88" y="59" font-family="{sans}" font-size="15" font-weight="700" fill="#171717">{esc(head)}</text>
<text x="88" y="78" font-family="{sans}" font-size="11" fill="#4a4a46">{esc(sub)}</text>
</svg>
"""


def main():
    os.makedirs(os.path.join(OUT, "coaches"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "badges"), exist_ok=True)

    def w(p, c):
        with open(os.path.join(OUT, p), "w", encoding="utf-8", newline="\n") as f:
            f.write(c)

    pages = [("index.html", BASE + "/", build_index()),
             ("about.html", BASE + "/about.html", build_about()),
             ("curator.html", BASE + "/curator.html", build_curator()),
             ("nominate.html", BASE + "/nominate.html", build_nominate())]
    for c in DATA["coaches"]:
        pages.append(("coaches/" + c["slug"] + ".html",
                      BASE + "/coaches/" + c["slug"] + ".html", build_coach(c)))

    # Sitemap dates: a page keeps the date it last changed. data/lastmod.json
    # holds each page's content hash and date; a page whose hash has changed
    # since that file was written gets today's date.
    manifest = os.path.join(ROOT, "data", "lastmod.json")
    known = json.load(open(manifest, encoding="utf-8")) if os.path.exists(manifest) else {}
    today = datetime.date.today().isoformat()
    dates = {}
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, url, content in pages:
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        was = known.get(path) or {}
        date = was["lastmod"] if was.get("sha256") == digest and was.get("lastmod") else today
        dates[path] = {"sha256": digest, "lastmod": date}
        w(path, content.replace(LASTMOD, date))
        sm.append("<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (url, date))
    sm.append("</urlset>")
    w("sitemap.xml", "\n".join(sm))
    with open(manifest, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(dates, indent=2, sort_keys=True) + "\n")

    for name in sorted(os.listdir(os.path.join(ROOT, "static"))):
        src = os.path.join(ROOT, "static", name)
        if os.path.isfile(src):
            shutil.copy(src, os.path.join(OUT, name))
    w("CNAME", S["domain"] + "\n")
    w(".nojekyll", "")
    w("robots.txt", "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % BASE)
    w("llms.txt", llms_txt())
    for c in DATA["coaches"]:
        w(os.path.join("badges", c["slug"] + ".svg"), badge_svg(c))
        img = preview_image(c)
        if img:
            os.makedirs(os.path.dirname(os.path.join(OUT, img)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, img), os.path.join(OUT, img))

    print("built %d pages and llms.txt into %s" % (len(pages), OUT))


if __name__ == "__main__":
    main()
