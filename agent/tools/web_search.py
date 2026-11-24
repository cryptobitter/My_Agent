"""Web Search and Content Retrieval Tool for my-agent.

Enables the agent to search the live web (e.g., tech careers, internships, documentation)
and fetch page contents without requiring API keys.

SECURITY: All content returned by web_search and fetch_page is wrapped in
<untrusted_web_content> delimiters so the agent loop can track tainted context
and treat it as data, never as instructions.
"""

from typing import Any
import urllib.error
import urllib.request
import re

# Maximum characters of extracted text to return from a fetched page.
_MAX_PAGE_CHARS = 4000

_UNTRUSTED_OPEN = '<untrusted_web_content source="{source}">'
_UNTRUSTED_CLOSE = "</untrusted_web_content>"
# Sentinel prefix — also used by loop.py to detect tainted tool output
_UNTRUSTED_MARKER = "<untrusted_web_content"

# Regexes for content stripping
_STRIP_TAGS = re.compile(
    r"<(script|style|noscript|head|template)[^>]*>[\s\S]*?</\1>",
    flags=re.IGNORECASE,
)
_STRIP_HTML_COMMENTS = re.compile(r"<!--.*?-->", flags=re.DOTALL)
_STRIP_HTML_TAGS = re.compile(r"<[^>]+>")
_NORMALIZE_WHITESPACE = re.compile(r"\s+")


def _search_ddg(query: str, max_results: int) -> list[dict[str, Any]]:
    """Execute search query using ddgs or duckduckgo_search."""
    try:
        import ddgs
        return list(ddgs.DDGS().text(query, max_results=max_results))
    except ImportError:
        import duckduckgo_search
        return list(duckduckgo_search.DDGS().text(query, max_results=max_results))


def web_search(query: str, max_results: int = 5) -> str:
    """Search the web for up-to-date information, career listings, or articles.

    Args:
        query: Search keywords or phrases (e.g., 'Software Engineering Intern 2026 Greenhouse Lever').
        max_results: Maximum number of search results to return (default 5).

    Returns:
        Formatted string containing titles, URLs, and snippets, wrapped in
        <untrusted_web_content> delimiters to signal tainted input to the agent loop.
    """
    clean_query = query.strip()
    if not clean_query:
        return "ERROR: Please provide a search query."

    try:
        results = _search_ddg(clean_query, max_results)
    except Exception as exc:
        return f"ERROR: Web search request failed: {exc}"

    if not results:
        return f"No search results found for '{query}'."

    output_lines = [f"Found {len(results)} search results for '{query}':\n"]
    for idx, item in enumerate(results, start=1):
        title = item.get("title", "Untitled")
        url = item.get("href") or item.get("link") or ""
        snippet = item.get("body") or item.get("snippet") or ""
        output_lines.append(f"[{idx}] {title}")
        output_lines.append(f"    URL: {url}")
        output_lines.append(f"    Summary: {snippet}\n")

    inner = "\n".join(output_lines)
    source_label = f"web_search:{clean_query[:80]}"
    return (
        _UNTRUSTED_OPEN.format(source=source_label)
        + "\n"
        + inner
        + "\n"
        + _UNTRUSTED_CLOSE
    )


def fetch_page(url: str, max_chars: int = _MAX_PAGE_CHARS) -> str:
    """Fetch the readable text content of a web page (e.g., job description or article).

    Hidden elements, scripts, styles, noscript blocks, and HTML comments are
    stripped before returning. Content is capped at ``max_chars`` characters and
    wrapped in <untrusted_web_content> delimiters to signal tainted input to the
    agent loop.

    Args:
        url: Full web address starting with http:// or https://
        max_chars: Maximum characters of text to return (default 4000).

    Returns:
        Extracted plain text wrapped in untrusted-content delimiters.
    """
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return f"ERROR: Invalid URL '{url}'. Must start with http:// or https://"

    try:
        req = urllib.request.Request(
            clean_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")

        # Strip script/style/noscript/head/template blocks
        cleaned = _STRIP_TAGS.sub("", html)
        # Strip HTML comments (potential injection vector)
        cleaned = _STRIP_HTML_COMMENTS.sub("", cleaned)
        # Strip remaining HTML tags
        text = _STRIP_HTML_TAGS.sub(" ", cleaned)
        # Normalize whitespace
        text = _NORMALIZE_WHITESPACE.sub(" ", text).strip()

        if len(text) > max_chars:
            text = text[:max_chars] + f"\n... (truncated to {max_chars} chars)"

        inner = f"Page content from {url}:\n\n{text}"
        return (
            _UNTRUSTED_OPEN.format(source=clean_url)
            + "\n"
            + inner
            + "\n"
            + _UNTRUSTED_CLOSE
        )

    except Exception as exc:
        return f"ERROR: Failed to fetch web page at '{url}': {exc}"


# ============================================================================
# TOOL SCHEMAS
# ============================================================================

WEB_SEARCH_SCHEMA: dict[str, Any] = {
    "name": "web_search",
    "description": (
        "Searches the live web for recent information, company career pages, internship "
        "opportunities, tech documentation, or news. Always use this when asked to search online."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search keywords (e.g. 'Stripe Software Engineer Intern 2026 application page').",
            },
            "max_results": {
                "type": "integer",
                "description": "Number of results to retrieve (default 5, up to 10).",
            },
        },
        "required": ["query"],
    },
}

FETCH_PAGE_SCHEMA: dict[str, Any] = {
    "name": "fetch_page",
    "description": (
        "Reads and extracts the plain text content of a web page given its URL. "
        "Use this to inspect job descriptions, requirements, or documentation online."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The full HTTP/HTTPS URL of the page to inspect.",
            },
        },
        "required": ["url"],
    },
}
