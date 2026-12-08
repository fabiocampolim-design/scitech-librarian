#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
render.py -- renderers for scitech-librarian reports.

report.py builds a format-neutral document (a list of nodes); this module
turns it into Markdown, HTML, LaTeX and plain text, draws the PRISMA 2020
flow (ASCII / SVG / TikZ) and produces the PDF (LaTeX engines -> pandoc ->
a built-in stdlib writer). Not a command-line tool. Stdlib only.

Document model
--------------
  ("h", level, text)   ("p", text)   ("ul", [items])   ("code", text)
  ("table", headers, rows)   ("prisma", numbers)   ("hr",)
Table cells are strings or ("link", text, url). Paragraphs and lists support
`inline code`. An optional third field "literal" preserves backticks in data.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import i18n as _i18n

VERSION_LABEL = "scitech-librarian"


# ---------------------------------------------------------------------------
# PRISMA flow diagram helpers
# ---------------------------------------------------------------------------

def _tr(pn: dict):
    """The translator for a PRISMA-numbers dict (report.build stores the
    report language under pn['lang']; absent = English)."""
    return _i18n.translator(pn.get("lang"))


def _flow_boxes(pn: dict) -> list[tuple[str, list[str]]]:
    """(key, lines) for the ASCII / TikZ / SVG renderers. The 'other' boxes
    exist only when records came in via other methods."""
    _ = _tr(pn)
    m = _.num                                   # None -> '--'
    ident = [f"{b}: {m(k)}" for b, k in pn["identified_by"].items()]
    if "db_acquired" in pn:
        ident.extend([_("Database records acquired (n = {n})", n=m(pn["db_acquired"])),
                      _("Database hits not acquired (n = {n})", n=m(pn["db_unacquired"]))])
    exclusions = [f"{r} (n = {m(k)})" for r, k in pn["excluded_reasons"].items()]
    if not exclusions:
        exclusions.append(_("(n = {n})", n=m(pn.get("fulltext_excluded"))))
    boxes = [
        ("id-left", [_("Records identified from databases"), _("(n = {n})", n=m(pn["identified"]))] + ident),
        ("id-right", [_("Records removed before screening:"),
                      _("automation tools (venue filter) (n = {n})", n=m(pn["automation_removed"])),
                      _("duplicates removed (n = {n})", n=m(pn.get("db_duplicates_removed", pn["duplicates_removed"])))]),
        ("sc-left", [_("Unique acquired records (n = {n})", n=m(pn.get("db_unique", pn.get("to_screen")))),
                     _("Records screened (n = {n})", n=m(pn["screened"]))]),
        ("sc-right", [_("Records excluded (n = {n})", n=m(pn["excluded"]))]),
        ("sc-left2", [_("Reports sought for retrieval (n = {n})", n=m(pn["sought"]))]),
        ("sc-right2", [_("Reports not retrieved (n = {n})", n=m(pn["not_retrieved"]))]),
        ("sc-left3", [_("Reports assessed for eligibility (n = {n})", n=m(pn["assessed"]))]),
        ("sc-right3", [_("Reports excluded:")] + exclusions),
        ("in-left", [_("Studies included in review (n = {n})", n=m(pn["studies_included"])),
                     _("Reports of included studies (n = {n})", n=m(pn["reports_included"]))]),
    ]
    if pn.get("other_by"):
        other = [_("Records identified via other methods"), _("(n = {n})", n=m(pn["other"]))]
        other.extend(f"{k}: {m(v)}" for k, v in pn["other_by"].items())
        if "other_only" in pn:
            other.extend([_("Within-route duplicates (n = {n})", n=m(pn["other_duplicates"])),
                          _("Also found in databases (n = {n})", n=m(pn["cross_route"])),
                          _("Unique to this route (n = {n})", n=m(pn["other_only"]))])
        excluded = pn.get("other_title_excluded")
        eligible = pn.get("other_only")
        if eligible is not None and excluded is not None:
            eligible -= excluded
        else:
            eligible = None
        assessments = [_("Reports assessed for eligibility (n = {n})", n=m(pn["other_assessed"]))]
        if pn["other_excluded_reasons"]:
            assessments.extend(_("excluded: {r} (n = {n})", r=r, n=m(k))
                               for r, k in pn["other_excluded_reasons"].items())
        else:
            assessments.append(_("Reports excluded:") + " " + _("(n = {n})", n=m(pn.get("other_fulltext_excluded"))))
        boxes += [
            ("ot-id", other),
            ("ot-screen", [_("Excluded at title screening (n = {n})", n=m(excluded)),
                           _("Eligible for retrieval (n = {n})", n=m(eligible))]),
            ("ot-sought", [_("Reports sought for retrieval (n = {n})", n=m(pn["other_sought"])),
                           _("not retrieved (n = {n})", n=m(pn["other_not_retrieved"]))]),
            ("ot-assessed", assessments),
        ]
    if pn.get("other_by") and not pn["identified_by"]:
        boxes = [(key, lines) for key, lines in boxes if key.startswith("ot-") or key == "in-left"]
    return boxes


# Database records and records identified through other methods follow
# separate PRISMA routes. Only the included-studies node is shared.
_FLOW_ROWS = (
    ("id-left", "id-right", "ot-id"),
    ("sc-left", "sc-right", "ot-screen"),
    ("sc-left2", "sc-right2", "ot-sought"),
    ("sc-left3", "sc-right3", "ot-assessed"),
    ("in-left", None, None),
)
_FLOW_EDGES = (
    ("id-left", "sc-left"), ("sc-left", "sc-left2"), ("sc-left2", "sc-left3"),
    ("sc-left3", "in-left"), ("id-left", "id-right"), ("sc-left", "sc-right"),
    ("sc-left2", "sc-right2"), ("sc-left3", "sc-right3"),
    ("ot-id", "ot-screen"), ("ot-screen", "ot-sought"), ("ot-sought", "ot-assessed"), ("ot-assessed", "in-left"),
)


def _flow_layout(boxes):
    columns = [i for i in range(3) if any(row[i] in boxes for row in _FLOW_ROWS)]
    if "id-left" not in boxes:
        return [(key,) for key in ("ot-id", "ot-screen", "ot-sought", "ot-assessed", "in-left")]
    return [tuple(key if key in boxes else None for key in (row[i] for i in columns))
            for row in _FLOW_ROWS]


def _ascii_flow(pn: dict) -> str:
    _ = _tr(pn)
    boxes = dict(_flow_boxes(pn))
    W = 44

    def box(lines):
        wrapped = [w for ln in lines for w in (textwrap.wrap(ln, W - 4) or [""])]
        top = "+" + "-" * (W - 2) + "+"
        return [top] + [f"| {w:<{W - 4}} |" for w in wrapped] + [top]

    def pair(left, right, arrow=True):
        L, R = box(left), box(right) if right else []
        h = max(len(L), len(R))
        L += [" " * W] * (h - len(L))
        R += [" " * W] * (h - len(R))
        mid = h // 2
        out = []
        for i in range(h):
            conn = " --> " if (arrow and right and i == mid) else "     "
            out.append(L[i] + conn + R[i])
        return out

    arrow = [" " * (W // 2) + "|", " " * (W // 2) + "v"]
    if "ot-id" in boxes and "id-left" in boxes:
        # Keep both routes visible within the 100-column plain-text PDF.
        # A side outcome is shown inside the database lane with its own arrow.
        def lanes(left, right):
            size = max(len(left), len(right))
            pipe = " " * (W // 2) + "|"
            return [f"{(left[i] if i < len(left) else pipe):<{W}}     "
                    + (right[i] if i < len(right) else pipe) for i in range(size)]
        lines = lanes([_("IDENTIFICATION")], [_("IDENTIFICATION VIA OTHER METHODS")])
        for primary, side, other in _FLOW_ROWS[:-1]:
            left = box(boxes[primary] + ["--> " + line for line in boxes[side]])
            if primary == "sc-left":
                left.insert(0, _("SCREENING"))
            lines += lanes(left, box(boxes[other]) if other else [])
            if primary != "sc-left3":
                lines += lanes(arrow, arrow if other else [])
        lines += [" " * (W // 2) + "+" + "-" * (W + 4) + "+",
                  " " * (W // 2) + "v", _("INCLUDED")]
    elif "id-left" in boxes:
        lines = [_("IDENTIFICATION")] + pair(boxes["id-left"], boxes["id-right"])
        lines += arrow + [_("SCREENING")] + pair(boxes["sc-left"], boxes["sc-right"])
        lines += arrow + pair(boxes["sc-left2"], boxes["sc-right2"])
        lines += arrow + pair(boxes["sc-left3"], boxes["sc-right3"])
        lines += arrow + [_("INCLUDED")]
    else:
        lines = [_("IDENTIFICATION VIA OTHER METHODS")] + box(boxes["ot-id"])
        lines += arrow + box(boxes["ot-screen"]) + arrow + box(boxes["ot-sought"]) + arrow + box(boxes["ot-assessed"])
        lines += arrow + [_("INCLUDED")]
    lines += box(boxes["in-left"])
    return "\n".join(ln.rstrip() for ln in lines)


def _svg_flow(pn: dict) -> str:
    _ = _tr(pn)
    boxes = dict(_flow_boxes(pn))
    bw, lh, pad, gap = 300, 15, 10, 60
    x_left = 110
    y = 20
    els, positions = [], {}
    layout = _flow_layout(boxes)
    labels = {"id-left": _("Identification"), "ot-id": _("Other methods"),
              "sc-left": _("Screening"), "in-left": _("Included")}

    def draw(key, x, y0):
        lines = [w for ln in boxes[key] for w in textwrap.wrap(ln, 42) or [""]]
        h = len(lines) * lh + 2 * pad
        els.append(f'<rect x="{x}" y="{y0}" width="{bw}" height="{h}" rx="4" '
                   f'fill="var(--box)" stroke="var(--line)"/>')
        for i, ln in enumerate(lines):
            els.append(f'<text x="{x + pad}" y="{y0 + pad + lh * (i + 1) - 4}" '
                       f'font-size="11" fill="var(--fg)">{html.escape(ln)}</text>')
        positions[key] = (x, y0, h)
        return h

    for row in layout:
        heights = []
        for column, key in enumerate(row):
            if not key:
                continue
            x = x_left + column * (bw + gap)
            if key in labels:
                els.append(f'<text x="{x}" y="{y - 4}" font-size="11" font-weight="bold" '
                           f'fill="var(--fg)">{html.escape(labels[key])}</text>')
            heights.append(draw(key, x, y))
        y += max(heights) + 32
    for start, end in _FLOW_EDGES:
        if start not in positions or end not in positions:
            continue
        xa, ya, ha = positions[start]
        xb, yb, hb = positions[end]
        if ya == yb:
            path = f"M{xa + bw},{ya + ha // 2} L{xb},{yb + hb // 2}"
        elif xa == xb:
            path = f"M{xa + bw // 2},{ya + ha} V{yb}"
        else:
            path = f"M{xa + bw // 2},{ya + ha} V{yb + hb // 2} H{xb + bw}"
        els.append(f'<path data-from="{start}" data-to="{end}" d="{path}" fill="none" '
                   'stroke="var(--line)" marker-end="url(#arr)"/>')
    width = x_left + len(layout[0]) * (bw + gap) - gap + 20
    return (f'<svg class="prisma" viewBox="0 0 {width} {y}" width="100%" '
            f'style="max-width:{width}px" xmlns="http://www.w3.org/2000/svg">'
            f'<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" '
            f'orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="var(--line)"/></marker></defs>'
            + "".join(els) + "</svg>")


def _tikz_flow(pn: dict) -> str:
    _ = _tr(pn)
    boxes = dict(_flow_boxes(pn))
    layout = _flow_layout(boxes)
    names = {"id-left": "id", "ot-id": "ot", "in-left": "inc"}
    labels = {"id-left": "Identification", "ot-id": "Other methods",
              "sc-left": "Screening", "in-left": "Included"}
    width = 48 if len(layout[0]) == 3 else 62
    out = [
        "\\begin{center}\\begin{tikzpicture}[",
        f"  box/.style={{draw, rounded corners=2pt, text width={width}mm, align=left, font=\\scriptsize}},",
        "  lab/.style={font=\\scriptsize\\bfseries}]",
        "\\matrix[row sep=8mm, column sep=4mm, ampersand replacement=\\&] {",
    ]
    for row in layout:
        cells = []
        for key in row:
            if key:
                name = names.get(key, key)
                content = " \\\\ ".join(_tex(line) for line in boxes[key])
                cells.append(f"\\node[box] ({name}) {{{content}}};")
            else:
                cells.append("")
        out.append(" \\& ".join(cells) + r" \\")
    out.append("};")
    for key, label in labels.items():
        if key in boxes:
            out.append(f"\\node[lab, above=0mm of {names.get(key, key)}.north west, anchor=south west]"
                       f" {{{_tex(_(label))}}};")
    for start, end in _FLOW_EDGES:
        if start in boxes and end in boxes:
            a, b = names.get(start, start), names.get(end, end)
            if start == "ot-assessed" and "id-left" in boxes:
                out.append(f"\\draw[->] ({a}.south) |- ({b}.east);")
            else:
                out.append(f"\\draw[->] ({a}) -- ({b});")
    out.append("\\end{tikzpicture}\\end{center}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------

def _cell_text(c) -> str:
    return c[1] if isinstance(c, tuple) else str(c)


def _http_url(value):
    """Normalize the target before quoting it for any markup language."""
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]", value):
        return None
    try:
        value = re.sub(r"%(?![0-9a-fA-F]{2})", "%25", value.strip())
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or re.search(r"[\s\\{}<>]", parts.netloc)):
            return None
        # Keep IPv6 brackets in the authority, but encode delimiters in paths.
        safe = "/:?&=;,+@!'%~-"
        return urlunsplit((parts.scheme, quote(parts.netloc, safe="[]:.@-%"),
                           quote(parts.path, safe=safe), quote(parts.query, safe=safe),
                           quote(parts.fragment, safe=safe)))
    except (ValueError, UnicodeError):
        return None


def _render_cell(cell, escape=str, link=None):
    label = escape(_cell_text(cell))
    if isinstance(cell, tuple):
        url = _http_url(cell[2])
        if url:
            return link(label, url) if link else label
        if isinstance(cell[2], str) and cell[2] != cell[1]:
            return f"{label} ({escape(cell[2])})"
    return label


def _md_text(value):
    # One node occupies one block or cell. In particular, an embedded blank
    # line, tab or leading indent cannot begin another Markdown block.
    text = re.sub(r"[\r\n\t\f\v]+", " ", str(value))
    text = re.sub(r"([\\`*\[\]|<>~$^{}#])", r"\\\1", text)
    text = re.sub(r"(?<!\w)_|_(?!\w)", r"\\_", text)
    text = re.sub(r"&(?=#?\w+;)", "&amp;", text)
    # GFM creates links from bare emails, scheme URLs and www hostnames even
    # without link markup. Character references preserve their visible text.
    return re.sub(r":(?=//)|(?<=www)\.|@(?=[\w-]+\.[\w-])", lambda m: f"&#{ord(m[0])};", text, flags=re.IGNORECASE)


def _md_link(label, url):
    return f"[{label}]({html.escape(url, quote=False)})"


def _md_code(text):
    runs = re.findall(r"`+", text)
    fence = "`" * max(3, 1 + max(map(len, runs), default=0))
    return f"{fence}\n{text}\n{fence}\n"


def _md_prose(text, literal=False):
    # Legacy paragraphs can contain authored inline code. Bibliographic
    # paragraphs bypass that convention, including backticks in abstracts.
    parts = [text] if literal else re.split(r"(`[^`\r\n]+`)", text)
    escaped = "".join(part if i % 2 else _inline_links(part, _md_text, _md_link)
                      for i, part in enumerate(parts)).strip()
    return re.sub(r"^([-+=:%])|^(\d+)([.)])(?=\s)", lambda m: (
        "\\" + m[1] if m[1] else m[2] + "\\" + m[3]), escaped)


def render_md(title: str, nodes: list) -> str:
    out = []
    for nd in nodes:
        k = nd[0]
        literal = len(nd) > 2 and nd[2] == "literal"
        if k == "h":
            out.append("#" * nd[1] + " " + _md_text(nd[2]) + "\n")
        elif k == "p":
            out.append(_md_prose(nd[1], literal=literal) + "\n")
        elif k == "ul":
            out.append("\n".join(f"- {_md_prose(it, literal=literal)}" for it in nd[1]) + "\n")
        elif k == "code":
            out.append(_md_code(nd[1]))
        elif k == "table":
            out.append("| " + " | ".join(map(_md_text, nd[1])) + " |")
            out.append("|" + "---|" * len(nd[1]))
            for row in nd[2]:
                out.append("| " + " | ".join(_render_cell(c, _md_text, _md_link) for c in row) + " |")
            out.append("")
        elif k == "prisma":
            out.append(_md_code(_ascii_flow(nd[1])))
        elif k == "hr":
            out.append("---\n")
    return "\n".join(out)


def render_txt(title: str, nodes: list, width: int = 88) -> str:
    out = []
    for nd in nodes:
        k = nd[0]
        if k == "h":
            t = nd[2]
            out.append("")
            out.append(t.upper() if nd[1] == 1 else t)
            out.append(("=" if nd[1] == 1 else "-" if nd[1] == 2 else "~")[0] * min(len(t), width))
        elif k == "p":
            out.append(textwrap.fill(nd[1], width))
            out.append("")
        elif k == "ul":
            for it in nd[1]:
                out.append(textwrap.fill(it, width, initial_indent="  * ", subsequent_indent="    "))
            out.append("")
        elif k == "code":
            out.extend("    " + ln for ln in nd[1].splitlines())
            out.append("")
        elif k == "table":
            out.append(_txt_table(nd[1], nd[2], width))
        elif k == "prisma":
            out.append(_ascii_flow(nd[1]))
            out.append("")
    return "\n".join(out).strip() + "\n"


def _txt_table(headers, rows, width) -> str:
    cells = [[_render_cell(c) for c in r] for r in rows]
    ncol = len(headers)
    widths = [max([len(headers[i])] + [len(r[i]) for r in cells if i < len(r)]) for i in range(ncol)]
    while sum(widths) + 3 * (ncol - 1) > width and max(widths) > 12:
        widths[widths.index(max(widths))] -= 1
    lines = []

    def fmt(r):
        wrapped = [textwrap.wrap(r[i] if i < len(r) else "", widths[i]) or [""] for i in range(ncol)]
        h = max(len(w) for w in wrapped)
        return ["   ".join((w[j] if j < len(w) else "").ljust(widths[i])
                           for i, w in enumerate(wrapped)).rstrip() for j in range(h)]

    lines += fmt(headers)
    lines.append("   ".join("-" * w for w in widths))
    for r in cells:
        lines += fmt(r)
    return "\n".join(lines) + "\n"


_CSS = """
:root{--fg:#1b1b1b;--bg:#fff;--muted:#666;--line:#999;--box:#f6f6f6;--acc:#2a5db0}
@media(prefers-color-scheme:dark){:root{--fg:#e6e6e6;--bg:#151515;--muted:#aaa;--line:#888;--box:#222;--acc:#7aa7ff}}
body{font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg);max-width:1100px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.6rem}h2{border-bottom:1px solid var(--line);padding-bottom:.2rem;margin-top:2rem}
h4{margin:1.2rem 0 .2rem}table{border-collapse:collapse;width:100%;font-size:.88rem;margin:.6rem 0 1rem}
th,td{border:1px solid var(--line);padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:var(--box)}
pre{background:var(--box);padding:.6rem;overflow-x:auto;font-size:.82rem;white-space:pre-wrap}
a{color:var(--acc)}.wrap{overflow-x:auto}.meta{color:var(--muted)}
@media print{body{max-width:none;font-size:11pt}h2{page-break-after:avoid}}
"""


def render_html(title: str, nodes: list, lang: str = "en") -> str:
    e = html.escape
    out = [f"<!doctype html><html lang=\"{_i18n.html_lang(lang)}\"><head><meta charset=\"utf-8\">"
           f"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
           f"<title>{e(title)}</title><style>{_CSS}</style></head><body>"]
    for nd in nodes:
        k = nd[0]
        literal = len(nd) > 2 and nd[2] == "literal"
        if k == "h":
            out.append(f"<h{nd[1]}>{e(nd[2])}</h{nd[1]}>")
        elif k == "p":
            out.append(f"<p>{_html_inline(nd[1], literal=literal)}</p>")
        elif k == "ul":
            out.append("<ul>" + "".join(f"<li>{_html_inline(i, literal=literal)}</li>" for i in nd[1]) + "</ul>")
        elif k == "code":
            out.append(f"<pre>{e(nd[1])}</pre>")
        elif k == "table":
            def cell(value):
                return _render_cell(value, e, lambda label, url: f'<a href="{e(url)}">{label}</a>')
            out.append('<div class="wrap"><table><thead><tr>'
                       + "".join(f"<th>{e(h)}</th>" for h in nd[1]) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>"
                                 for r in nd[2]) + "</tbody></table></div>")
        elif k == "prisma":
            out.append(_svg_flow(nd[1]))
        elif k == "hr":
            out.append("<hr>")
    out.append("</body></html>")
    return "\n".join(out)


_URI_SCHEME = re.compile(r"(?<![A-Za-z0-9.+-])[A-Za-z][A-Za-z0-9.+-]*:")
_GROUP_END = {"(": ")", "[": "]", "{": "}", "<": ">"}
_QUOTE_END = {"'": "'", '"': '"', "‘": "’", "“": "”", "«": "»", "‹": "›",
              "»": "«", "›": "‹", "‚": "‘", "„": "“", "「": "」", "『": "』"}
_ENCLOSURE_END = {**_GROUP_END, **_QUOTE_END}
_APOSTROPHES = {"'", "’"}


def _update_enclosures(text, start, stop, enclosures):
    # Only punctuation outside URI candidates can enclose a prose phrase.
    for pos in range(start, stop):
        ch = text[pos]
        after_word = pos > 0 and text[pos - 1].isalnum()
        if ch in _APOSTROPHES and after_word and text[pos + 1:pos + 2].isalnum():
            continue
        if enclosures and ch == _ENCLOSURE_END[enclosures[-1]]:
            enclosures.pop()
        elif ch in _ENCLOSURE_END and (ch not in "'\"" or not after_word or pos + 1 == stop):
            enclosures.append(ch)


def _apostrophe_uri_end(text, pos, apostrophe):
    # An apostrophe can close the quotation or belong to the URI itself,
    # as in an author's surname. Look past it to distinguish these cases.
    closing = None
    ambiguous = False
    while pos < len(text) and not text[pos].isspace():
        ch = text[pos]
        if closing is not None:
            if ch in _QUOTE_END and _URI_SCHEME.match(text, pos + 1):
                break
            if unicodedata.category(ch)[0] not in ("P", "S"):
                # Punctuation between a possible close and more URI text
                # leaves the extent unclear unless a later quote closes it.
                if pos > closing + 1:
                    ambiguous = True
                closing = None
        if ch == apostrophe and closing is None:
            closing = pos
        pos += 1
    return (closing, True) if closing is not None else (pos, not ambiguous)


def _bare_uri(text):
    # Remove surrounding prose punctuation without dropping balanced path
    # delimiters or IPv6 authority brackets.
    excess = {close: text.count(close) - text.count(opening)
              for opening, close in (("(", ")"), ("[", "]"), ("{", "}"))}
    stop = len(text)
    while stop:
        last = text[stop - 1]
        if excess.get(last, 0) > 0:
            excess[last] -= 1
        elif last not in ".,;:!?":
            break
        stop -= 1
    return text[:stop]


def _prose_uris(text):
    """Yield the span and normalized target of each complete HTTP(S) reference."""
    cursor = 0
    enclosures = []
    while scheme := _URI_SCHEME.search(text, cursor):
        start = scheme.start()
        _update_enclosures(text, cursor, start, enclosures)
        before = text[start - 1] if start else " "
        opening = enclosures[-1] if enclosures else None
        closing = _ENCLOSURE_END.get(opening)
        end = scheme.end()
        if closing in _APOSTROPHES:
            end, unambiguous = _apostrophe_uri_end(text, end, closing)
            if not unambiguous:
                # An ambiguous close cannot establish quote context for the
                # next citation. Resume after the entire unclear token.
                enclosures.pop()
                cursor = end
                continue
        else:
            depth = 0
            while end < len(text) and not text[end].isspace():
                ch = text[end]
                if ch == closing:
                    if not depth:
                        break
                    depth -= 1
                elif ch == opening:
                    depth += 1
                end += 1
        # Advance past the outer token before deciding whether it can be
        # linked. Even invalid references can contain an apparent inner URI.
        cursor = end
        if scheme.group().lower() not in ("http:", "https:"):
            # A close immediately followed by another URI (possibly wrapped
            # in punctuation) may be part of the outer query. Keep that whole
            # token literal. Prose and separately quoted citations still resume.
            after = end + 1
            while after < len(text) and text[after] in _GROUP_END:
                after += 1
            if text[end:end + 1] == closing and _URI_SCHEME.match(text, after):
                while cursor < len(text) and not text[cursor].isspace():
                    cursor += 1
                enclosures.pop()
            continue
        raw = text[start:end]
        if any(ch in raw for ch in '<>"'):
            continue
        if not (before == opening or before.isspace()
                or unicodedata.category(before) in {"Ps", "Pi", "Pf", "Pd"}):
            continue
        # Whitespace ends a reference even inside a bracketed or quoted
        # phrase. Preserve URI punctuation inside a directly enclosed target.
        if before != opening or text[end:end + 1] != closing:
            raw = _bare_uri(raw)
        target = _http_url(raw)
        if target:
            yield start, start + len(raw), target


def _inline_links(text, escape, link):
    out = []
    end = 0
    for start, stop, url in _prose_uris(text):
        out.extend((escape(text[end:start]), link(escape(text[start:stop]), url)))
        end = stop
    out.append(escape(text[end:]))
    return "".join(out)


def _html_inline(text: str, literal=False) -> str:
    def link(label, url):
        return f'<a href="{html.escape(url)}">{label}</a>'

    parts = [text] if literal else re.split(r"(`[^`\r\n]+`)", text)
    return "".join(f"<code>{html.escape(part[1:-1])}</code>" if i % 2
                   else _inline_links(part, html.escape, link) for i, part in enumerate(parts))


_TEX_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
            "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\^{}",
            # a cell starting with [ right after \\ would be read as an optional
            # argument (real data: "[WITHDRAWN] ..." titles)
            "[": "{[}", "]": "{]}"}


def _tex(s: str) -> str:
    return "".join(_TEX_ESC.get(ch, ch) for ch in re.sub(r"[\r\n\t\f\v]+", " ", str(s)))


def _tex_inline(s: str) -> str:
    parts = re.split(r"(`[^`]+`)", s)
    return "".join(f"\\texttt{{{_tex(p[1:-1])}}}" if p.startswith("`") and p.endswith("`") and len(p) > 1
                   else _tex(p) for p in parts)


def render_tex(title: str, nodes: list, version: str = "", lang: str = "en") -> str:
    # English keeps \today (byte-identical to earlier releases); the other
    # languages get the date written out, since no babel package is loaded.
    date = "\\today" if _i18n.normalize(lang) == "en" else _tex(_i18n.date(lang))
    out = [
        "\\documentclass[10pt,a4paper]{article}",
        "\\usepackage{iftex}",
        "\\ifPDFTeX\\usepackage[utf8]{inputenc}\\usepackage[T1]{fontenc}\\usepackage{lmodern}",
        "\\else\\usepackage{fontspec}\\fi",
        "\\usepackage[margin=2cm]{geometry}\\usepackage{longtable}\\usepackage{array}",
        "\\usepackage{tikz}\\usetikzlibrary{positioning,arrows.meta}",
        "\\usepackage{xurl}\\usepackage[hidelinks]{hyperref}",
        "\\setlength{\\parskip}{4pt}\\setlength{\\parindent}{0pt}\\setlength{\\tabcolsep}{3pt}",
        "\\tikzset{>={Latex}}",
        f"\\title{{{_tex(title)}}}\\author{{{VERSION_LABEL} {_tex(version)}}}\\date{{{date}}}",
        "\\begin{document}\\maketitle",
    ]
    sec = {1: None, 2: "section", 3: "subsection", 4: "subsubsection"}
    for nd in nodes:
        k = nd[0]
        literal = len(nd) > 2 and nd[2] == "literal"
        if k == "h":
            if sec.get(nd[1]):
                out.append(f"\\{sec[nd[1]]}*{{{_tex(nd[2])}}}")
        elif k == "p":
            out.append((_tex(nd[1]) if literal else _tex_inline(nd[1])) + "\n")
        elif k == "ul":
            escape = _tex if literal else _tex_inline
            out.append("\\begin{itemize}" + "".join(f"\\item {escape(i)}" for i in nd[1])
                       + "\\end{itemize}")
        elif k == "code":
            lines = [w for ln in nd[1].expandtabs().splitlines()
                     for w in (textwrap.wrap(ln, 105, replace_whitespace=False,
                                             drop_whitespace=False) or [""])]
            out.append(r"{\scriptsize\ttfamily\raggedright\setlength{\parskip}{0pt}")
            for line in lines:
                out.append(r"\noindent\strut " + _tex(line).replace(" ", r"\ ") + r"\par")
            out.append("}")
        elif k == "table":
            out.append(_tex_table(nd[1], nd[2]))
        elif k == "prisma":
            out.append(_tikz_flow(nd[1]))
        elif k == "hr":
            out.append("\\hrule")
    out.append("\\end{document}")
    return "\n".join(out)


def _tex_table(headers, rows) -> str:
    """Column widths proportional to content length (capped), so a table
    whose long text sits in the last column still reads."""
    n = len(headers)
    lens = []
    for i in range(n):
        vals = [len(_cell_text(r[i])) for r in rows if i < len(r)] + [len(headers[i])]
        lens.append(min(max(vals), 60) + 4)
    total = sum(lens)
    # usable width: \linewidth minus 2*\tabcolsep (3pt) per column, so a
    # ten-column counts table does not run off the page
    usable = 0.98 - 0.0125 * n
    widths = [max(0.045, usable * ln / total) for ln in lens]
    scale = usable / sum(widths)
    spec = "".join(f"p{{{w * scale:.3f}\\linewidth}}" for w in widths)

    def href(label, url):
        target = re.sub(r"([%&#_])", r"\\\1", url)
        return f"\\href{{{target}}}{{{label}}}"

    lines = ["{\\scriptsize\\begin{longtable}{" + spec + "}", "\\hline",
             " & ".join(f"\\textbf{{{_tex(h)}}}" for h in headers) + " \\\\ \\hline",
             "\\endhead"]
    for r in rows:
        r = list(r) + [""] * (n - len(r))
        lines.append(" & ".join(_render_cell(c, _tex, href) for c in r[:n]) + " \\\\")
    lines += ["\\hline", "\\end{longtable}}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PDF: LaTeX -> pandoc -> built-in text writer
# ---------------------------------------------------------------------------

def _pdf_builtin(text: str, path: Path, *, unicode_source: Path | None = None, save_unicode=None) -> None:
    """Minimal stdlib PDF: Courier 8pt, wrapped monospaced text, page breaks.
    Ugly but dependency-free -- the guarantee that --format pdf never fails."""
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        if save_unicode:
            unicode_source = save_unicode(text)
        if unicode_source is None:
            # Preserve any existing, unrelated text report alongside the PDF.
            unicode_source = path.with_suffix(".txt")
            suffix = 1
            while True:
                try:
                    with unicode_source.open("x", encoding="utf-8") as output:
                        output.write(text)
                    break
                except FileExistsError:
                    if unicode_source.read_bytes() == text.encode("utf-8"):
                        break
                    suffix += 1
                    unicode_source = path.with_name(f"{path.stem}.unicode-{suffix}.txt")
        name = unicode_source.name
        reference = name if name.isascii() else quote(name) + " (percent-encoded filename)"
        notice = ("This PDF uses U+ codes for characters outside its built-in font.\n"
                  f"Original Unicode text: {reference}")
        text = notice + "\n\n" + text
        supported = set(bytes(range(256)).decode("cp1252", errors="ignore"))
        text = "".join(ch if ch in supported else f"[U+{ord(ch):04X}]" for ch in text)
    lines = [w for ln in text.splitlines() for w in (textwrap.wrap(ln, 100,
             replace_whitespace=False, drop_whitespace=False) or [""])]
    per_page = 70
    pages = [lines[i:i + per_page] for i in range(0, max(len(lines), 1), per_page)]

    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objs = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    # WinAnsiEncoding: the Latin-1 bytes below render as accented letters
    # (StandardEncoding, the default, leaves é ç ã ü blank or wrong)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    page_ids = []
    kids_placeholder = add(b"")
    for pg in pages:
        stream = "BT /F1 8 Tf 10 TL 36 806 Td " + " ".join(f"({esc(ln)}) Tj T*" for ln in pg) + " ET"
        sb = stream.encode("cp1252")
        cid = add(b"<< /Length " + str(len(sb)).encode() + b" >>\nstream\n" + sb + b"\nendstream")
        pid = add(f"<< /Type /Page /Parent {kids_placeholder} 0 R /MediaBox [0 0 595 842] "
                  f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {cid} 0 R >>".encode())
        page_ids.append(pid)
    objs[kids_placeholder - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] "
                                  f"/Count {len(page_ids)} >>").encode()
    catalog = add(f"<< /Type /Catalog /Pages {kids_placeholder} 0 R >>".encode())
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n"
            ).encode()
    path.write_bytes(bytes(out))


def missing_glyphs(messages) -> bool:
    """Check binary diagnostic output for TeX or Pandoc's missing-character warning."""
    return any(b"missing character:" in message.lower() for message in messages)


def _run(cmd: list, cwd: Path, timeout: int = 1800) -> bool:
    # 30 min per pass: a full-level report on a few thousand records is >1000
    # pages and takes xelatex several minutes.
    try:
        with tempfile.TemporaryFile() as log:
            r = subprocess.run(cmd, cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            if r.returncode:
                return False
            log.seek(0)
            return not missing_glyphs(log)
    except (OSError, subprocess.SubprocessError):
        return False


def make_pdf(tex_path: Path, md_path: Path, txt: str, pdf_path: Path, *, save_unicode=None) -> str:
    """Try LaTeX engines, then pandoc, then the built-in writer. Returns the
    name of the method that produced the file. If supplied, save_unicode(text)
    persists UTF-8 text and returns its path when the builtin font lacks a glyph."""
    cwd = pdf_path.parent
    stem = tex_path.stem
    for eng in ("xelatex", "lualatex", "pdflatex"):
        if shutil.which(eng):
            cmd = [eng, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "./" + tex_path.name]
            ok = all(_run(cmd, cwd) for _ in range(2))
            produced = cwd / f"{stem}.pdf"
            log = cwd / f"{stem}.log"
            if ok and log.is_file():
                with log.open("rb") as messages:
                    ok = not missing_glyphs(messages)
            for ext in (".aux", ".log", ".out", ".toc"):
                try:
                    (cwd / f"{stem}{ext}").unlink()
                except OSError:
                    pass
            if ok and produced.exists():
                if produced != pdf_path:
                    produced.replace(pdf_path)
                return eng
            print(f"warning: {eng} failed or reported missing characters. Trying a PDF fallback.",
                  file=sys.stderr)
    if shutil.which("pandoc") and md_path.exists():
        reader = "markdown_strict+pipe_tables+backtick_code_blocks+all_symbols_escapable-raw_tex-raw_html"
        if _run(["pandoc", "--from=" + reader,
                 "--fail-if-warnings", "--pdf-engine-opt=-no-shell-escape", "-o", pdf_path.name,
                 "--", md_path.name], cwd) and pdf_path.exists():
            return "pandoc"
    print("warning: using the builtin PDF writer. Typesetting was unavailable or unsuccessful.",
          file=sys.stderr)
    _pdf_builtin(txt, pdf_path, save_unicode=save_unicode)
    return "builtin"


