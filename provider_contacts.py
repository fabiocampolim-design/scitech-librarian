# SPDX-License-Identifier: Apache-2.0
"""Optional per-provider contact disclosure, with an independent Unpaywall identity."""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

HOSTS = {"api.openalex.org": "openalex", "api.crossref.org": "crossref",
         "api.unpaywall.org": "unpaywall", "export.arxiv.org": "arxiv", "arxiv.org": "arxiv",
         "inspirehep.net": "inspire", "api.semanticscholar.org": "semanticscholar",
         "api.core.ac.uk": "core", "api.adsabs.harvard.edu": "ads", "api.elsevier.com": "scopus",
         "api.clarivate.com": "wos", "ieeexploreapi.ieee.org": "ieee"}


def provider_for_url(url):
    try:
        return HOSTS.get(urlsplit(url).hostname)
    except ValueError:
        return None


def contact_for(provider, fallback=None):
    """An explicitly present empty override suppresses the legacy fallback."""
    variable = "UNPAYWALL_EMAIL" if provider == "unpaywall" else re.sub(r"\W", "_", provider.upper()) + "_CONTACT_EMAIL"
    if variable in os.environ:
        return os.environ[variable].strip()
    return (os.environ.get("CONTACT_EMAIL", "") if fallback is None else fallback).strip()


def user_agent(url, version, fallback=None):
    provider = provider_for_url(url)
    contact = contact_for(provider, fallback) if provider else ""
    return f"scitech-librarian/{version}" + (f" (mailto:{contact})" if contact else "")
