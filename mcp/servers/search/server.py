#!/usr/bin/env python3
"""MCP Search Server — web search via SearXNG, with an optional
key-based API backend (brave / firecrawl / tavily) for reliability.

Provides three tools:
  - search_web(query, max_results)     General web search
  - search_recent(query, days, max_results)  Recent search (past N days)
  - search_news(query, max_results)   News-specific search

Backends:
  - SearXNG at configurable SEARXNG_URL (default: http://searxng:8080)
  - Optional API backend (SEARCH_API + SEARCH_API_KEY): scraping engines
    are largely IP-blocked from this host (brave 429, duckduckgo CAPTCHA,
    google 403; bing works but serves degraded first-word results for a
    deterministic subset of queries — verified 2026-11-29). With
    SEARCH_API set, SEARCH_API_MODE=primary uses the API first and falls
    back to SearXNG on error/empty; fallback is the reverse.

Transport: stdio (SSE in production)
"""

import os
import re
import logging
import urllib.parse
from typing import Optional

import httpx
from mcp.server import FastMCP

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SEARXNG_URL: str = os.environ.get("SEARXNG_URL", "http://searxng:8080")
HTTP_TIMEOUT: float = float(os.environ.get("SEARXNG_TIMEOUT", "10"))
# Optional comma-separated engine list to pass to SearXNG (e.g. "google,bing,mojeek").
# Empty = let SearXNG use its default engine set. Useful when the default set is
# rate-limited / CAPTCHA-blocked and you want to pin healthy engines.
SEARXNG_ENGINES: str = os.environ.get("SEARXNG_ENGINES", "").strip()
MAX_RESULTS_CAP: int = 20
SNIPPET_MAX_CHARS: int = 200

# Optional key-based API backend (see module docstring for why).
#   SEARCH_API: brave | firecrawl | tavily | "" (SearXNG only)
#   SEARCH_API_MODE: primary (API first, SearXNG on error/empty) | fallback
SEARCH_API: str = os.environ.get("SEARCH_API", "").strip().lower()
SEARCH_API_KEY: str = os.environ.get("SEARCH_API_KEY", "").strip()
SEARCH_API_MODE: str = os.environ.get("SEARCH_API_MODE", "primary").strip().lower()
SEARCH_API_TIMEOUT: float = float(os.environ.get("SEARCH_API_TIMEOUT", "15"))

logger = logging.getLogger("mcp_search")

# ---------------------------------------------------------------------------
# SearXNG client helpers
# ---------------------------------------------------------------------------

def _clean_html(text: str) -> str:
    """Remove HTML tags and decode common entities."""
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&#39;", "'")
    return text.strip()


def _truncate_snippet(text: str, max_chars: int = SNIPPET_MAX_CHARS) -> str:
    """Truncate text to max_chars, ending at a word boundary."""
    text = _clean_html(text)
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    last_space = truncated.rfind(" ")
    if last_space > max_chars * 0.5:
        truncated = truncated[:last_space]
    return truncated.rstrip() + "…"


def _publisher_from_item(item: dict) -> str:
    """Derive a publisher name from a SearXNG result.

    SearXNG news results carry no dedicated publisher field; the
    ``metadata`` field is engine-dependent:
      - bing news: "<age> | <Publisher>"  (e.g. "20h | Fortune on MSN")
      - reuters:   the news category       (e.g. "Business")
    Falls back to the URL's registrable domain.
    """
    metadata = item.get("metadata") or ""
    if " | " in metadata:
        candidate = metadata.split(" | ", 1)[1].strip()
        if candidate and len(candidate) <= 60:
            return candidate
    url = item.get("url", "")
    if url:
        try:
            host = urllib.parse.urlsplit(url).netloc.lower()
        except ValueError:
            host = ""
        if host.startswith("www."):
            host = host[4:]
        parts = host.split(".")
        if len(parts) >= 2:
            return ".".join(parts[-2:])
    return ""


def _published_date_from_item(item: dict) -> str:
    """ISO date (YYYY-MM-DD) from a SearXNG result, or '' when unavailable."""
    published = item.get("publishedDate")
    if not published:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(published))
    return m.group(1) if m else ""


def _format_result(item: dict) -> dict:
    """Format a single SearXNG result into a compact dict."""
    return {
        "title": item.get("title", "").strip()[:200],
        "url": item.get("url", "").strip(),
        "snippet": _truncate_snippet(item.get("content", "")),
        "source": _publisher_from_item(item),
        "published_date": _published_date_from_item(item),
    }


def _days_to_time_range(days: int) -> str:
    """Map a lookback window in days to a SearXNG time_range value."""
    if days <= 1:
        return "day"
    if days <= 7:
        return "week"
    if days <= 31:
        return "month"
    return "year"


async def _searxng_search(
    query: str,
    categories: str = "general",
    time_range: Optional[str] = None,
    max_results: int = 5,
) -> list[dict]:
    """Query SearXNG and return compact results."""
    max_results = min(max(1, max_results), MAX_RESULTS_CAP)

    url = f"{SEARXNG_URL}/search"
    params: dict[str, str] = {
        "q": query,
        "format": "json",
        "categories": categories,
        "language": "en",
    }
    if time_range:
        params["time_range"] = time_range
    if SEARXNG_ENGINES:
        params["engines"] = SEARXNG_ENGINES

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        logger.error("SearXNG request failed: %s", exc)
        raise RuntimeError(f"SearXNG request failed: {exc}") from exc

    results = data.get("results", [])
    if time_range and not results:
        # The active engine set may not support time_range (e.g. bing —
        # SearXNG then returns empty instead of ignoring the filter).
        # Retry unfiltered rather than failing the "recent" contract.
        logger.warning(
            "no results with time_range=%s (engine set may not support it) "
            "— retrying unfiltered; freshness unverified", time_range,
        )
        params.pop("time_range", None)
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()
            results = data.get("results", [])
        except Exception as exc:
            logger.error("SearXNG retry (unfiltered) failed: %s", exc)
    formatted = [_format_result(r) for r in results[:max_results]]
    return formatted


# ---------------------------------------------------------------------------
# API search backends (key-based — reliable from datacenter IPs)
# ---------------------------------------------------------------------------

def _api_result(title: str, url: str, snippet: str, published: str = "") -> dict:
    """Normalize an API result to the same shape as _format_result."""
    url = (url or "").strip()
    pub = ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(published or ""))
    if m:
        pub = m.group(1)
    return {
        "title": (title or "").strip()[:200],
        "url": url,
        "snippet": _truncate_snippet(snippet or ""),
        "source": _publisher_from_item({"url": url}),
        "published_date": pub,
    }


async def _brave_search(query: str, max_results: int, news: bool = False) -> list[dict]:
    """Brave Search API (free tier 2000 q/month): https://brave.com/search/api/"""
    base = "https://api.search.brave.com/res/v1/" + ("news/search" if news else "web/search")
    params: dict[str, str | int] = {"q": query, "count": max_results}
    async with httpx.AsyncClient(timeout=SEARCH_API_TIMEOUT) as client:
        resp = await client.get(
            base, params=params,
            headers={"Accept": "application/json",
                     "X-Subscription-Token": SEARCH_API_KEY},
        )
        resp.raise_for_status()
        data = resp.json()
    items = data.get("results", []) if news else data.get("web", {}).get("results", [])
    return [_api_result(it.get("title"), it.get("url"),
                        it.get("description"), it.get("page_age"))
            for it in items[:max_results]]


async def _firecrawl_search(query: str, max_results: int, news: bool = False) -> list[dict]:
    """Firecrawl search API (v2)."""
    async with httpx.AsyncClient(timeout=SEARCH_API_TIMEOUT) as client:
        resp = await client.post(
            "https://api.firecrawl.dev/v2/search",
            json={"query": query, "limit": max_results},
            headers={"Authorization": f"Bearer {SEARCH_API_KEY}",
                     "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
    items = data.get("data", [])
    return [_api_result(it.get("title"), it.get("url"), it.get("description"))
            for it in items[:max_results]]


async def _tavily_search(query: str, max_results: int, news: bool = False) -> list[dict]:
    """Tavily search API."""
    payload: dict[str, object] = {"query": query, "max_results": max_results}
    if news:
        payload["topics"] = ["news"]
    async with httpx.AsyncClient(timeout=SEARCH_API_TIMEOUT) as client:
        resp = await client.post(
            "https://api.tavily.com/search",
            json=payload,
            headers={"Authorization": f"Bearer {SEARCH_API_KEY}",
                     "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
    items = data.get("results", [])
    return [_api_result(it.get("title"), it.get("url"), it.get("content"),
                        it.get("published_date"))
            for it in items[:max_results]]


_API_BACKENDS = {
    "brave": _brave_search,
    "firecrawl": _firecrawl_search,
    "tavily": _tavily_search,
}


async def _search(
    query: str,
    categories: str = "general",
    time_range: Optional[str] = None,
    max_results: int = 5,
) -> list[dict]:
    """Route a query to the API backend (if configured) and/or SearXNG.

    primary: API first, SearXNG on error/empty. fallback: SearXNG first,
    API on empty. Unconfigured or unknown backend: SearXNG only.
    """
    news = categories == "news"
    backend = _API_BACKENDS.get(SEARCH_API)

    async def _api() -> list[dict]:
        if not backend or not SEARCH_API_KEY:
            return []
        try:
            return await backend(query, max_results, news=news)
        except Exception as exc:
            logger.warning("API search (%s) failed: %s", SEARCH_API, exc)
            return []

    async def _sx() -> list[dict]:
        try:
            return await _searxng_search(
                query, categories=categories, time_range=time_range,
                max_results=max_results,
            )
        except Exception as exc:
            logger.warning("SearXNG search failed: %s", exc)
            return []

    if SEARCH_API_MODE == "fallback":
        results = await _sx()
        if not results:
            results = await _api()
            if results:
                logger.info("served by %s (SearXNG empty)", SEARCH_API)
        return results

    results = await _api()
    if results:
        logger.info("served by %s", SEARCH_API)
    else:
        results = await _sx()
        if results:
            logger.info("served by searxng (API empty/error)")
    return results


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="mcp_search",
    host="0.0.0.0",
    instructions="Read-only web search via SearXNG. "
    "Results include title, URL, and a truncated snippet.",
)


@mcp.tool(
    name="search_web",
    description="Search the web for results matching the given query.",
)
async def search_web(query: str, max_results: int = 5) -> list[dict]:
    """General web search.

    Args:
        query: The search query string.
        max_results: Maximum number of results (default 5, cap 20).
    """
    return await _search(query, categories="general", max_results=max_results)


@mcp.tool(
    name="search_recent",
    description="Search for recently published results within the last N days.",
)
async def search_recent(query: str, days: int = 7, max_results: int = 5) -> list[dict]:
    """Recent search limited to the past N days.

    Args:
        query: The search query string.
        days: Number of days to look back (default 7).
        max_results: Maximum number of results (default 5, cap 20).
    """
    # Map days to SearXNG time_range values
    if days <= 1:
        time_range = "day"
    elif days <= 7:
        time_range = "week"
    elif days <= 31:
        time_range = "month"
    else:
        time_range = "year"

    return await _search(
        query, categories="general", time_range=time_range, max_results=max_results
    )


@mcp.tool(
    name="search_news",
    description=(
        "Search news sources for results matching the given query. "
        "Optionally restrict to results from the last N days (days)."
    ),
)
async def search_news(
    query: str, max_results: int = 5, days: Optional[int] = None
) -> list[dict]:
    """News-specific search.

    Args:
        query: The search query string.
        max_results: Maximum number of results (default 5, cap 20).
        days: Optional lookback window in days (1=day, <=7=week, <=31=month,
            else year). None = no freshness filter (original behavior).
    """
    time_range = _days_to_time_range(days) if days is not None else None
    return await _search(
        query, categories="news", time_range=time_range, max_results=max_results
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Run the MCP search server over SSE."""
    logging.basicConfig(level=logging.INFO)
    logger.info("Starting mcp_search on %s", SEARXNG_URL)
    if SEARCH_API and SEARCH_API_KEY:
        logger.info("API backend: %s (mode=%s)", SEARCH_API, SEARCH_API_MODE)
    else:
        logger.info("API backend: disabled (SearXNG only; engines=%s)",
                    SEARXNG_ENGINES or "default")
    #mcp.run(transport="sse")
    mcp.run(transport="sse")
    

if __name__ == "__main__":
    main()
