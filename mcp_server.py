"""
MCP stdio server exposing research tools for the Software Architect Agent.

Tools:
  - search_web(query, max_results)  — DuckDuckGo search via duckduckgo-search
  - search_tavily(query)            — Tavily AI search (requires TAVILY_API_KEY)
  - crawl_url(url)                  — Web crawling via crawl4ai

Run standalone:
    uv run python mcp_server.py

The agent connects via stdio transport automatically.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

from mcp.server.fastmcp import FastMCP

from logging_config import get_logger

logger = get_logger("mcp_server")

mcp = FastMCP("architect-tools")


# ─────────────────────────────────────────────────────────────────────────────
# Tool: search_web
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def search_web(query: str, max_results: int = 5) -> str:
    """
    Search the web using DuckDuckGo. Returns a formatted summary of results.

    Args:
        query: Search query string
        max_results: Maximum number of results to return (default 5)

    Returns:
        Formatted string with titles, URLs, and snippets
    """
    logger.info("MCP search_web: query='%s' max_results=%d", query[:80], max_results)
    try:
        from duckduckgo_search import DDGS

        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append(r)

        if not results:
            return f"No results found for: {query}"

        lines = [f"## Search Results for: {query}", ""]
        for i, r in enumerate(results, 1):
            title = r.get("title", "No title")
            url = r.get("href", "")
            body = r.get("body", "")[:300]
            lines.append(f"### {i}. {title}")
            if url:
                lines.append(f"**URL:** {url}")
            if body:
                lines.append(f"{body}...")
            lines.append("")

        result_text = "\n".join(lines)
        logger.info("MCP search_web: returned %d results", len(results))
        return result_text

    except ImportError:
        msg = "duckduckgo-search is not installed. Run: uv add duckduckgo-search"
        logger.error("MCP search_web: %s", msg)
        return msg
    except Exception as exc:
        logger.error("MCP search_web: error: %s", exc)
        return f"Search failed: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool: search_tavily
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def search_tavily(query: str) -> str:
    """
    Search using Tavily AI search API (requires TAVILY_API_KEY environment variable).

    Args:
        query: Search query string

    Returns:
        Formatted search results with AI-generated answer and sources
    """
    logger.info("MCP search_tavily: query='%s'", query[:80])

    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        msg = "TAVILY_API_KEY environment variable not set. Add it to .env"
        logger.warning("MCP search_tavily: %s", msg)
        return msg

    try:
        from tavily import TavilyClient

        client = TavilyClient(api_key=api_key)
        response = client.search(query, max_results=5, include_answer=True)

        lines = [f"## Tavily Search: {query}", ""]

        if response.get("answer"):
            lines += ["### AI Answer", "", response["answer"], ""]

        results = response.get("results", [])
        if results:
            lines.append("### Sources")
            lines.append("")
            for i, r in enumerate(results, 1):
                title = r.get("title", "No title")
                url = r.get("url", "")
                content = r.get("content", "")[:400]
                lines.append(f"**{i}. {title}**  ")
                if url:
                    lines.append(f"URL: {url}")
                if content:
                    lines.append(content)
                lines.append("")

        result_text = "\n".join(lines)
        logger.info("MCP search_tavily: returned answer + %d sources", len(results))
        return result_text

    except ImportError:
        msg = "tavily-python is not installed. Run: uv add tavily-python"
        logger.error("MCP search_tavily: %s", msg)
        return msg
    except Exception as exc:
        logger.error("MCP search_tavily: error: %s", exc)
        return f"Tavily search failed: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool: crawl_url
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def crawl_url(url: str) -> str:
    """
    Crawl a URL and extract its text content using crawl4ai.

    Args:
        url: URL to crawl

    Returns:
        Extracted text content (markdown format, max ~5000 chars)
    """
    logger.info("MCP crawl_url: url='%s'", url[:120])
    try:
        from crawl4ai import AsyncWebCrawler

        async with AsyncWebCrawler(verbose=False) as crawler:
            result = await crawler.arun(url=url)

        if not result.success:
            msg = f"Crawl failed for {url}: {result.error_message}"
            logger.warning("MCP crawl_url: %s", msg)
            return msg

        content = result.markdown or result.extracted_content or ""
        # Truncate to reasonable size
        if len(content) > 5000:
            content = content[:5000] + "\n\n*[Content truncated at 5000 chars]*"

        logger.info("MCP crawl_url: extracted %d chars from %s", len(content), url[:60])
        return f"## Content from {url}\n\n{content}"

    except ImportError:
        msg = "crawl4ai is not installed. Run: uv add crawl4ai"
        logger.error("MCP crawl_url: %s", msg)
        return msg
    except Exception as exc:
        logger.error("MCP crawl_url: error: %s", exc)
        return f"Crawl failed: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logger.info("Starting MCP server 'architect-tools' on stdio transport")
    mcp.run()  # stdio transport (default)
