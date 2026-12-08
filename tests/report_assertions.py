# SPDX-License-Identifier: Apache-2.0
"""Assertions for the literal list items in a report's Markdown diagnostics."""
import html
import re
import string


def diagnostic_text(markdown):
    _, _, section = markdown.partition("\n## Diagnostics\n")
    section = section.partition("\n## ")[0]
    bullets = "\n".join(line[2:] for line in section.splitlines() if line.startswith("- "))
    # These list items contain literal prose. CommonMark backslash escapes an
    # ASCII punctuation character, and character references represent text.
    return html.unescape(re.sub(r"\\([" + re.escape(string.punctuation) + "])", r"\1", bullets))
