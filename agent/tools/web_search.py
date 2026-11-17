"""Web Search and Content Retrieval Tool for my-agent.

Enables the agent to search the live web (e.g., tech careers, internships, documentation)
and fetch page contents without requiring API keys.
"""

from typing import Any
import urllib.error
import urllib.request
import re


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
        Formatted string containing titles, URLs, and snippets.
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

    return "\n".join(output_lines)


def fetch_page(url: str, max_chars: int = 4000) -> str:
    """Fetch the readable text content of a web page (e.g., job description or article).

    Args:
        url: Full web address starting with http:// or https://
        max_chars: Maximum characters of text to return (default 4000).

    Returns:
        Extracted plain text of the page.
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

        # Strip scripts and styles
        cleaned = re.sub(r"<(script|style)[^>]*>[\s\S]*?</\1>", "", html, flags=re.IGNORECASE)
        # Strip HTML tags
        text = re.sub(r"<[^>]+>", " ", cleaned)
        # Normalize whitespace
        text = re.sub(r"\s+", " ", text).strip()

        if len(text) > max_chars:
            text = text[:max_chars] + f"\n... (truncated to {max_chars} chars)"

        return f"Page content from {url}:\n\n{text}"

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
