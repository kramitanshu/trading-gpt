"""One polite HTTP session for every book source.

- Identifies itself honestly (python-requests' default User-Agent is blocked by many sites).
  Set TGPT_CONTACT_EMAIL in .env so site admins can reach you instead of blocking you.
- Retries timeouts, 429 and 5xx with exponential backoff and honours Retry-After.
- Never retries 403: if a site refuses automated access, we respect that.
"""
from __future__ import annotations

import os

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = (10, 90)  # connect, read (seconds)


def user_agent() -> str:
    contact = os.environ.get("TGPT_CONTACT_EMAIL", "").strip()
    suffix = f"; contact: {contact}" if contact else ""
    return f"trading-gpt-research/0.2 (personal research library, low request rate{suffix})"


def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=4,
        connect=3,
        read=3,
        backoff_factor=2,  # 2, 4, 8 s ...
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({"User-Agent": user_agent(), "Accept": "application/json, application/xml, */*"})
    return s


class SourceRefused(RuntimeError):
    """The site answered 403: it doesn't allow automated access from us right now."""


def check(resp: requests.Response, source: str) -> requests.Response:
    if resp.status_code == 403:
        raise SourceRefused(
            f"{source} refused automated access (403). Skip it with --sources, or browse the site "
            f"manually, download what you want, and add it with books-index-local."
        )
    resp.raise_for_status()
    return resp
