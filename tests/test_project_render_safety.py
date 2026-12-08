# SPDX-License-Identifier: Apache-2.0
from contextlib import redirect_stderr
import io
import json
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import render
import report


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.text = []
        self.paragraphs = []
        self.paragraph_start = 0

    def handle_data(self, data):
        self.text.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.urls.append(dict(attrs).get("href"))
        elif tag == "p":
            self.paragraph_start = len(self.text)

    def handle_endtag(self, tag):
        if tag == "p":
            self.paragraphs.append("".join(self.text[self.paragraph_start:]))


class LiteralRenderingTests(unittest.TestCase):
    def test_only_http_targets_become_links(self):
        targets = ["local:example", "data:text/plain,example", "file:example", "//example.org"]
        rows = [[("link", "Local reference", url)] for url in targets]
        url = "https://example.org/a_(b)%20c?x=1&y=2#part"
        rows.append([("link", "x|y", url)])
        nodes = [("table", ["Citation"], rows)]
        urls = Links()
        urls.feed(render.render_html("", nodes))
        expected = "https://example.org/a_%28b%29%20c?x=1&y=2#part"
        self.assertEqual(urls.urls, [expected])
        md = render.render_md("", nodes)
        self.assertEqual(md.count("]("), 1)
        self.assertIn(r"x\|y", md)
        tex = render.render_tex("", nodes)
        self.assertEqual(tex.count(r"\href{"), 1)
        for document in (md, tex, render.render_html("", nodes)):
            self.assertIn("Local reference", document)
            self.assertIn("local:example", document)

    @unittest.skipUnless(shutil.which("pandoc"), "optional Markdown consumer")
    def test_gfm_keeps_rejected_labels_and_targets_visible_without_links(self):
        rows = [[("link", "reader@example.org", "ftp://example.org/ref")],
                [("link", "www.example.org", "mailto:reader@example.org")],
                [("link", "https://example.org/label", "www.example.org")],
                [("link", "Citation", "https://example.org/?a=1&b=2")]]
        nodes = [("table", ["Reference"], rows),
                 ("p", "Authors: editor@example.org. See https://example.org/paper.", "literal")]
        result = subprocess.run(["pandoc", "-f", "gfm", "-t", "html"], input=render.render_md("", nodes),
                                check=True, text=True, capture_output=True)
        parser = Links()
        parser.feed(result.stdout)
        self.assertEqual(parser.urls, ["https://example.org/?a=1&b=2", "https://example.org/paper"])
        for text in ("reader@example.org (ftp://example.org/ref)", "www.example.org (mailto:reader@example.org)",
                     "https://example.org/label (www.example.org)", "Authors: editor@example.org."):
            self.assertIn(text, "".join(parser.text))

    def check_complete_uri_candidates(self, document):
        parser = Links()
        parser.feed(document)
        self.assertEqual(parser.urls, ["https://example.org/alice's-paper", "https://example.org/index"])
        visible = "".join(parser.text)
        self.assertIn("See 'https://example.org/alice's-paper'.", visible)
        self.assertIn("See ftp://example.org/?next=https://example.org/paper.", visible)
        self.assertIn("See urn:example:https://example.org/nested.", visible)

    candidate_prose = [("p", "See 'https://example.org/alice's-paper'.", "literal"),
                       ("p", "See ftp://example.org/?next=https://example.org/paper.", "literal"),
                       ("p", "See urn:example:https://example.org/nested.", "literal"),
                       ("p", "See <https://example.org/index>.", "literal")]

    def test_html_links_only_complete_uri_candidates(self):
        self.check_complete_uri_candidates(render.render_html("", self.candidate_prose))

    @unittest.skipUnless(shutil.which("pandoc"), "optional Markdown consumer")
    def test_gfm_links_only_complete_uri_candidates(self):
        result = subprocess.run(["pandoc", "-f", "gfm", "-t", "html"],
                                input=render.render_md("", self.candidate_prose),
                                check=True, capture_output=True, text=True)
        self.check_complete_uri_candidates(result.stdout)

    def test_prose_reference_boundaries_in_html_and_gfm(self):
        first = "https://example.org/one"
        second = "https://example.org/two"
        apostrophe = "https://example.org/alice's-paper"
        nested = f"ftp://example.org/?next=({second})"
        cases = [
            (f"See {apostrophe}.", [apostrophe]),
            (f"See '{apostrophe}'.", [apostrophe]),
            (f"See “{nested}”.", []),
            (f"See «{nested}».", []),
            (f"Access—{first}.", [first]),
            (f"Access–{first}.", [first]),
            (f"See '{first}'/'{second}'.", [first, second]),
            (f"See ‘{first}’/‘{second}’.", [first, second]),
            (f"See “{apostrophe}”, then «{second}».", [apostrophe, second]),
            (f"See “({first})”.", [first]),
            (f"See [{first}]—see also {second}.", [first, second]),
            (f"See »{first}«.", [first]),
            ("See 'https://example.org/'tis'.", ["https://example.org/'tis"]),
            ("See 'https://example.org/one'/uncertain.", []),
            (f"See urn:example:({second}).", []),
            (f'See ftp://example.org/?next="{second}".', []),
            (f"See {first}?next={second}.", [f"{first}?next={second}"]),
        ]
        self.check_prose_references(cases)

    def test_references_in_enclosed_phrases(self):
        first = "https://example.org/one"
        second = "https://example.org/two"
        apostrophe = "https://example.org/alice's-paper"
        nested = f"ftp://example.org/?next=({second})"
        self.check_prose_references([
            (f"Sources ({first} and {second}).", [first, second]),
            (f"Sources ({first} and {second})—see the appendix.", [first, second]),
            (f"See “{first} is the reference” for details.", [first]),
            (f'Sources "{first} and {second}".', [first, second]),
            (f"See '{apostrophe}, then {second}'.", [apostrophe, second]),
            (f"See «the references {first} and {second}».", [first, second]),
            (f"出典「{first} and {second}」", [first, second]),
            (f"Sources [{first}, {nested} and {second}].", [first, second]),
            (f"Sources “{nested} and {first}”.", [first]),
            (f"See '{first}'/uncertain. Another source is '{second}'.", [second]),
        ])

    def test_closing_quotes_separate_references_from_adjacent_prose(self):
        first = "https://example.org/one"
        second = "https://example.org/two"
        self.check_prose_references([
            (f'“ftp://example.org/?next=”{first}”. A second source is {second}.', [second]),
            (f'See "ftp://example.org/?next="({first})"".', []),
            ("出典「DOI: https://example.org/paper」を参照。", ["https://example.org/paper"]),
            ("Sources (DOI: https://example.org/paper)and details.", ["https://example.org/paper"]),
            (f"出典「{first}」を参照。", [first]),
            (f"出典『{first}』と『{second}』を参照。", [first, second]),
            (f"“{first}”and «{second}»appear together.", [first, second]),
            (f'Compare "{first}"with the appendix.', [first]),
            ("出典「https://example.org/O'Brien「A」B」を参照。",
             ["https://example.org/O'Brien%E3%80%8CA%E3%80%8DB"]),
            (f"出典「ftp://example.org/?next=({first})」と「{second}」を参照。", [second]),
            ("See ‘https://example.org/Alice’s-paper’ in the appendix.",
             ["https://example.org/Alice%E2%80%99s-paper"]),
        ])

    def check_prose_references(self, cases):
        for prose, hrefs in cases:
            nodes = [("p", prose, "literal")]
            documents = {"html": render.render_html("", nodes)}
            if shutil.which("pandoc"):
                result = subprocess.run(["pandoc", "-f", "gfm", "-t", "html", "--wrap=none"],
                                        input=render.render_md("", nodes), check=True,
                                        capture_output=True, text=True)
                documents["gfm"] = result.stdout
            for kind, document in documents.items():
                with self.subTest(prose=prose, consumer=kind):
                    parser = Links()
                    parser.feed(document)
                    self.assertEqual(parser.paragraphs, [prose])
                    self.assertEqual(parser.urls, hrefs)

    def test_doi_less_record_keeps_inert_identifier_in_text_and_builtin_companion(self):
        rows = report._rec_rows({}, [{"title": "Synthetic β", "url": "urn:example:item"}])
        text = render.render_txt("", [("table", report.REC_HDR, rows)])
        self.assertIn("urn:example:item", text)
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "report.pdf"
            render._pdf_builtin(text, pdf)
            self.assertIn(b"urn:example:item", pdf.read_bytes())
            self.assertEqual(pdf.with_suffix(".txt").read_text(encoding="utf-8"), text)

    def test_html_bracketed_url_preserves_ipv6_and_adjacent_punctuation(self):
        nodes = [("p", "See [(https://[2001:db8::1]/item[x]?a=1&b=2)].")]
        parser = Links()
        parser.feed(render.render_html("", nodes))
        self.assertEqual(parser.urls, ["https://[2001:db8::1]/item%5Bx%5D?a=1&b=2"])
        self.assertIn("https://[2001:db8::1]/item[x]?a=1&b=2", parser.text)
        self.assertIn(")].", parser.text)

    def test_tex_target_encodes_literal_delimiters(self):
        nodes = [("table", ["source"], [[("link", "Source", r"https://example.org/{sample}\note")]])]
        tex = render.render_tex("", nodes)
        self.assertIn(r"\href{https://example.org/\%7Bsample\%7D\%5Cnote}", tex)

    def test_html_inline_url_keeps_parameters_and_excludes_prose_punctuation(self):
        nodes = [("p", "See (https://example.org/a(b)?x=1&y=2).")]
        parser = Links()
        parser.feed(render.render_html("", nodes))
        self.assertEqual(parser.urls, ["https://example.org/a%28b%29?x=1&y=2"])

    @unittest.skipUnless(shutil.which("pandoc"), "optional Markdown consumer")
    def test_markdown_consumer_keeps_literal_nodes(self):
        nodes = [("h", 2, "Paper\n\n# Another heading"),
                 ("p", "  > quoted\n\n<img> [sample](file:sample) *stars*"),
                 ("table", ["A|B"], [["x|y"]]),
                 ("code", "example\n```\n# still code")]
        document = render.render_md("", nodes)
        result = subprocess.run(["pandoc", "-f", "gfm", "-t", "json"], text=True, check=True,
                                capture_output=True, input=document)
        blocks = json.loads(result.stdout)["blocks"]
        self.assertEqual([b["t"] for b in blocks], ["Header", "Para", "Table", "CodeBlock"])
        self.assertEqual(blocks[-1]["c"][-1], nodes[-1][1])
        for tag in ("RawInline", "RawBlock", "Link", "Emph"):
            self.assertNotIn(f'"t":"{tag}"', result.stdout.replace(" ", ""))

    @unittest.skipUnless(shutil.which("pandoc"), "optional Markdown consumer")
    def test_consumer_sees_exact_diagnostic_paths(self):
        paths = ["/tmp/draft_[evidence]_/records/A_ads.json", r"C:\review\_draft_\[records]\A_ads.json"]
        nodes = [("h", 2, "Diagnostics"), ("ul", [f"Unreadable evidence at {p}" for p in paths], "literal")]
        result = subprocess.run(["pandoc", "-f", "gfm", "-t", "plain", "--wrap=none"],
                                input=render.render_md("", nodes), check=True, text=True, capture_output=True)
        for path in paths:
            self.assertIn("Unreadable evidence at " + path, result.stdout)

    def test_tex_diagnostic_terminator_and_multiline_heading_stay_literal(self):
        nodes = [("h", 2, "A\n\nB"), ("code", "first\n" + r"\end{Verbatim}" + "\nlast")]
        tex = render.render_tex("", nodes)
        self.assertIn(r"\section*{A B}", tex)
        self.assertNotIn("\n" + r"\end{Verbatim}" + "\nlast", tex)

    @unittest.skipUnless(all(shutil.which(name) for name in ("xelatex", "pdfinfo", "pdftotext")),
                         "optional TeX and PDF consumers")
    def test_pdf_consumers_read_literal_diagnostics_prose_and_link_target(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            tex = folder / "paper.tex"
            cmd = ["xelatex", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode", tex.name]
            tex.write_text(render.render_tex("Baseline", []), encoding="utf-8")
            if subprocess.run(cmd, cwd=folder, capture_output=True).returncode:
                self.skipTest("local TeX packages/fonts cannot compile the baseline report")
            nodes = [("h", 2, "A & 10% #1"),
                     ("code", "A_B\n" + r"\end{Verbatim}" + "\n" + r"\Sample{literal}"),
                     ("table", ["Citation"], [[("link", "A_B", r"https://example.org/{sample}\note"
                                                "?x=1&y=2#part")]])]
            tex.write_text(render.render_tex("Example", nodes), encoding="utf-8")
            result = subprocess.run(cmd, cwd=folder, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout[-2000:])
            pdf = str(tex.with_suffix(".pdf"))
            text = subprocess.check_output(["pdftotext", pdf, "-"]).decode("utf-8")
            for token in ("A & 10% #1", "A_B", r"\end{Verbatim}", r"\Sample{literal}"):
                self.assertIn(token, text)
            links = subprocess.check_output(["pdfinfo", "-url", pdf]).decode()
            self.assertIn("https://example.org/%7Bsample%7D%5Cnote?x=1&y=2#part", links)

    @unittest.skipUnless(shutil.which("pandoc"), "optional Markdown consumer")
    def test_pandoc_fallback_reader_preserves_table_label_and_plain_prose(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            md = folder / "paper.md"
            tex = folder / "paper.tex"
            pdf = folder / "paper.pdf"
            nodes = [("p", "<sample> $10 #2", "literal"),
                     ("table", ["Reference"], [[("link", "x|y", "https://example.org/?x=1&y=2")]])]
            md.write_text(render.render_md("", nodes), encoding="utf-8")

            def observe_reader(cmd, cwd):
                # Inspect the real Pandoc reader without depending on its PDF engine/fonts.
                if cmd[0] == "xelatex":
                    return False
                options = [arg for arg in cmd if arg.startswith("--from=")]
                result = subprocess.run(["pandoc", *options, "-t", "json", md.name], cwd=cwd,
                                        check=True, capture_output=True)
                pdf.write_bytes(result.stdout)
                return True

            warnings = io.StringIO()
            with redirect_stderr(warnings), \
                 patch.object(render.shutil, "which", side_effect=lambda name: name in ("xelatex", "pandoc")), \
                 patch.object(render, "_run", side_effect=observe_reader):
                self.assertEqual(render.make_pdf(tex, md, "", pdf), "pandoc")
            self.assertIn("xelatex failed or reported missing characters", warnings.getvalue())
            ast = json.loads(pdf.read_bytes())
            self.assertEqual([part["c"] for part in ast["blocks"][0]["c"] if part["t"] == "Str"],
                             ["<sample>", "$10", "#2"])
            self.assertIn('"x|y"', json.dumps(ast))
            self.assertIn('"https://example.org/?x=1&y=2"', json.dumps(ast))

    def test_manual_build_tries_another_installed_engine_after_typesetting_failure(self):
        from docs import build_manual
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            src = folder / "guide.md"
            src.write_text("# Guide")
            pdf = folder / "guide.pdf"
            attempts = []

            def run(cmd, cwd, **kwargs):
                engines = [arg for arg in cmd if arg.startswith("--pdf-engine=")]
                if not engines:
                    return True
                attempts.extend(engines)
                if engines == ["--pdf-engine=xelatex"]:
                    pdf.write_bytes(b"second renderer")
                    return True
                return False

            with patch.object(build_manual, "HERE", folder), patch.object(build_manual, "_run", side_effect=run), \
                 patch.object(build_manual.shutil, "which", return_value=True), patch("builtins.print"):
                build_manual.build_one(src, folder / "guide.html", pdf)
            self.assertEqual(attempts, ["--pdf-engine=lualatex", "--pdf-engine=xelatex"])
            self.assertEqual(pdf.read_bytes(), b"second renderer")

    def test_manual_build_rejects_zero_exit_with_glyph_loss(self):
        from docs import build_manual
        warning = b"[WARNING] Missing character: There is no U+7532 in font."
        source_text = "# Guide\n\nManual title 甲乙丙 test.\n"
        for clean_second_engine in (True, False):
            with self.subTest(clean_second_engine=clean_second_engine), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                src, html, pdf = (folder / ("guide." + ext) for ext in ("md", "html", "pdf"))
                src.write_text(source_text, encoding="utf-8")
                attempts = []

                def run(cmd, **kwargs):
                    engine = next((arg.split("=", 1)[1] for arg in cmd if arg.startswith("--pdf-engine=")), None)
                    if engine is None:
                        html.write_bytes(b"HTML from pandoc")
                        return subprocess.CompletedProcess(cmd, 0, b"", warning)
                    attempts.append(engine)
                    if engine == "xelatex" and clean_second_engine:
                        pdf.write_bytes(b"faithful second renderer")
                        return subprocess.CompletedProcess(cmd, 0, b"", b"[WARNING] Different warning.")
                    pdf.write_bytes(b"lossy candidate")
                    # Pandoc normally writes this warning to stderr. Check both
                    # captured channels, as the report renderer already does.
                    streams = (warning, b"") if engine == "lualatex" else (b"", warning)
                    return subprocess.CompletedProcess(cmd, 0, *streams)

                with patch.object(build_manual, "HERE", folder), patch.object(build_manual.shutil, "which", return_value=True), \
                     patch.object(build_manual.subprocess, "run", side_effect=run), patch("builtins.print"):
                    build_manual.build_one(src, html, pdf)
                self.assertEqual(html.read_bytes(), b"HTML from pandoc")
                if clean_second_engine:
                    self.assertEqual(attempts, ["lualatex", "xelatex"])
                    self.assertEqual(pdf.read_bytes(), b"faithful second renderer")
                else:
                    self.assertEqual(attempts, ["lualatex", "xelatex", "pdflatex"])
                    self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
                    self.assertIn(b"guide.md", pdf.read_bytes())
                    self.assertEqual(src.read_text(encoding="utf-8"), source_text)

    def test_unicode_companion_name_remains_resolvable_in_builtin_font(self):
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "β.pdf"
            render._pdf_builtin("李", pdf)
            self.assertEqual(pdf.with_suffix(".txt").read_text(encoding="utf-8"), "李")
            self.assertIn(b"%CE%B2.txt", pdf.read_bytes())

    def test_missing_glyph_and_unsafe_engine_settings_cannot_yield_a_success(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            tex, md, pdf = (folder / ("source." + fmt) for fmt in ("tex", "md", "pdf"))
            md.write_text("β", encoding="utf-8")
            tex.write_text(render.render_tex("β", []), encoding="utf-8")
            calls = []

            def synthetic_engine(cmd, **kwargs):
                calls.append(cmd)
                pdf.write_bytes(b"synthetic missing glyph")
                (folder / "source.log").write_bytes(b"Missing character: There is no glyph.")
                if cmd[0] == "pandoc":
                    kwargs["stdout"].write(b"[WARNING] Missing character: example.")
                return subprocess.CompletedProcess(cmd, 0)

            warnings = io.StringIO()
            with redirect_stderr(warnings), patch.object(render.shutil, "which", side_effect=lambda name: name), \
                 patch.object(render.subprocess, "run", side_effect=synthetic_engine):
                how = render.make_pdf(tex, md, "β", pdf)
            self.assertEqual(how, "builtin")
            for engine in ("xelatex", "lualatex", "pdflatex"):
                self.assertIn(engine + " failed or reported missing characters", warnings.getvalue())
            self.assertIn("using the builtin PDF writer", warnings.getvalue())
            self.assertIn(b"U+03B2", pdf.read_bytes())
            self.assertTrue(all("-no-shell-escape" in cmd for cmd in calls if cmd[0] != "pandoc"))
            pandoc, = [cmd for cmd in calls if cmd[0] == "pandoc"]
            self.assertIn("--pdf-engine-opt=-no-shell-escape", pandoc)
            self.assertIn("--fail-if-warnings", pandoc)
            self.assertTrue(any("-raw_tex" in arg and "-raw_html" in arg for arg in pandoc))
