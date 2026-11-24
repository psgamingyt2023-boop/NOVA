"""Source-aware public web research through NOVA's configured metasearch service.

NOVA can operate its own SearXNG instance. Public web queries do not require a
Google API key; enabled engines are controlled by the SearXNG administrator.
This module does not access private Google accounts or bypass access controls.
"""
import ipaddress
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class ResearchNotConfigured(RuntimeError):
    pass


class ResearchUnavailable(RuntimeError):
    pass


def _endpoint() -> str:
    raw = os.getenv("NOVA_SEARCH_URL", "").strip()
    if not raw:
        raise ResearchNotConfigured(
            "NOVA public research is not configured. Set NOVA_SEARCH_URL to the HTTPS address of NOVA's SearXNG service."
        )
    parsed = urlsplit(raw)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.port not in (None, 443)
    ):
        raise ResearchNotConfigured("NOVA search endpoint must be a trusted HTTPS host on the standard port.")
    try:
        address = ipaddress.ip_address(parsed.hostname)
        if not address.is_global:
            raise ResearchNotConfigured("NOVA search endpoint cannot use a private or local IP address.")
    except ValueError:
        # Hostnames are allowed because the configured service normally has DNS.
        if not re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname):
            raise ResearchNotConfigured("NOVA search endpoint hostname is invalid.")
    return raw.rstrip("/")


def search_public_web(query: str, limit: int = 6) -> dict:
    """Search public web sources and return normalized, bounded citations."""
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise ValueError("Research query must contain 1 to 500 characters.")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Research result limit must be between 1 and 10.")

    endpoint = _endpoint()
    url = endpoint + "/search?" + urlencode({
        "q": query.strip(),
        "format": "json",
        "language": "en",
        "safesearch": 1,
    })
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "NOVA-Research/1.0 (+public web research)",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=12) as response:
            raw = response.read(1_000_000)
        payload = json.loads(raw.decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ResearchUnavailable("NOVA's public research service is temporarily unavailable.") from error

    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ResearchUnavailable("NOVA's research service returned an invalid response.")

    results = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = row.get("title")
        link = row.get("url")
        snippet = row.get("content") or row.get("snippet") or ""
        parsed = urlsplit(link) if isinstance(link, str) else None
        if (
            not isinstance(title, str) or not title.strip()
            or not parsed or parsed.scheme not in {"https", "http"}
            or not parsed.hostname or parsed.username or parsed.password
        ):
            continue
        normalized_url = link[:2000]
        if normalized_url in seen:
            continue
        seen.add(normalized_url)
        results.append({
            "title": title.strip()[:300],
            "url": normalized_url,
            "snippet": str(snippet).strip()[:1200],
            "source": (parsed.hostname or "")[:253],
        })
        if len(results) >= limit:
            break

    return {
        "query": query.strip(),
        "results": results,
        "result_count": len(results),
        "notice": "Public web results only. Source availability and accuracy must be checked; private Google account data is not accessed.",
    }
