#!/usr/bin/env python3
"""Shared utilities for the annual year-end brief skill-runner jobs.

All external LLM and MCP access goes through the LiteLLM client supplied by
skill-runner (or the same HTTP interface for standalone use).  This module
contains no database credentials and writes nothing by itself.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("annual_brief_common")

LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "http://localhost:4000")
LITELLM_API_KEY = os.environ.get("LITELLM_API_KEY", "")


class SyncLiteLLMClient:
    """Small synchronous LiteLLM HTTP client for standalone skill runs."""

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None) -> None:
        self.base_url = (base_url or LITELLM_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else LITELLM_API_KEY

    def _post(self, path: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
            raise RuntimeError(f"LiteLLM HTTP error {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Cannot reach LiteLLM at {self.base_url}: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSON from LiteLLM: {exc}") from exc

    def chat_completion(
        self, model: str, messages: list[dict[str, str]], **kwargs: Any
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"model": model, "messages": messages}
        payload.update(kwargs)
        return self._post("/v1/chat/completions", payload, timeout=240)

    def mcp_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        server_id: Optional[str] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": tool_name, "arguments": arguments}
        if server_id:
            payload["server_id"] = server_id
        payload.update(kwargs)
        return self._post("/mcp-rest/tools/call", payload, timeout=90)


class _SyncAsyncWrapper:
    """Adapt the runner's async client to the synchronous skill interface."""

    def __init__(self, async_client: Any) -> None:
        self._client = async_client
        self.base_url = getattr(async_client, "base_url", LITELLM_BASE_URL)

    def chat_completion(
        self, model: str, messages: list[dict[str, str]], **kwargs: Any
    ) -> dict[str, Any]:
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                self._client.chat_completion(model, messages, **kwargs)
            )
        finally:
            loop.close()

    def mcp_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        server_id: Optional[str] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                self._client.mcp_call(
                    tool_name, arguments, server_id=server_id, **kwargs
                )
            )
        finally:
            loop.close()


def resolve_litellm_client(client: Any = None) -> Any:
    """Return a synchronous client with a chat_completion method.

    The investment job also needs mcp_call; the resolutions job only needs
    chat_completion, so do not require both methods at this boundary.
    """
    if client is None:
        return SyncLiteLLMClient()
    if hasattr(client, "chat_completion"):
        import inspect

        if inspect.iscoroutinefunction(client.chat_completion):
            return _SyncAsyncWrapper(client)
        return client
    return SyncLiteLLMClient()


def as_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """Convert database values to float without throwing on NULL/bad data."""
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _rows_from_result(result: Any) -> list[dict[str, Any]]:
    """Extract rows from the different LiteLLM MCP response envelopes."""
    if not isinstance(result, dict):
        return []
    candidates: list[Any] = []
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        candidates.append(structured)
    nested = result.get("result")
    if isinstance(nested, dict):
        candidates.append(nested)
    candidates.append(result)

    for candidate in candidates:
        for key in ("rows", "results", "data", "items", "matches"):
            value = candidate.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
            if isinstance(value, dict):
                return [value]

    for key in ("content", "output"):
        items = result.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            try:
                parsed = json.loads(item.get("text", ""))
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, list):
                return [entry for entry in parsed if isinstance(entry, dict)]
            if isinstance(parsed, dict):
                for nested_key in ("rows", "results", "data", "items", "matches"):
                    value = parsed.get(nested_key)
                    if isinstance(value, list):
                        return [entry for entry in value if isinstance(entry, dict)]
                    if isinstance(value, dict):
                        return [value]
                return [parsed]
    return []


def run_sql(client: Any, database: str, sql: str) -> list[dict[str, Any]]:
    """Execute a read-only SQL statement through mcp_mysql via LiteLLM."""
    result = client.mcp_call(
        "run_query", {"sql": sql, "database": database}, server_id="mcp_mysql"
    )
    if isinstance(result, dict) and result.get("isError"):
        # A failed investment query must not become an empty, apparently
        # valid dataset and get published as a financial brief.
        raise RuntimeError("InvestorHub MCP SQL query returned an error")
    return _rows_from_result(result)


def _items_from_result(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    candidates: list[Any] = []
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        candidates.append(structured)
    nested = result.get("result")
    if isinstance(nested, dict):
        candidates.append(nested)
    candidates.append(result)
    for candidate in candidates:
        for key in ("result", "results", "data", "items", "matches"):
            value = candidate.get(key)
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
            if isinstance(value, dict) and value:
                for nested_key in ("result", "results", "data", "items", "matches"):
                    nested_value = value.get(nested_key)
                    if isinstance(nested_value, list) and nested_value:
                        return [entry for entry in nested_value if isinstance(entry, dict)]
    for key in ("content", "output"):
        items = result.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            try:
                parsed = json.loads(item.get("text", ""))
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, list):
                return [entry for entry in parsed if isinstance(entry, dict)]
            if isinstance(parsed, dict):
                for nested_key in ("result", "results", "data", "items", "matches"):
                    value = parsed.get(nested_key)
                    if isinstance(value, list):
                        return [entry for entry in value if isinstance(entry, dict)]
    return []


def _normalize_news_item(item: dict[str, Any]) -> dict[str, str]:
    snippet = item.get("snippet") or item.get("content") or item.get("description") or ""
    return {
        "title": str(item.get("title") or item.get("name") or "Untitled"),
        "url": str(item.get("url") or item.get("link") or ""),
        "snippet": str(snippet)[:500],
        "source": str(item.get("source") or item.get("engine") or "web"),
        "date": str(item.get("date") or item.get("publishedAt") or item.get("published") or ""),
    }


def search_news(
    client: Any, query: str, max_results: int = 5, days: int = 45
) -> list[dict[str, str]]:
    """Search recent public news through mcp_search via LiteLLM."""
    result = client.mcp_call(
        "search_news",
        {"query": query, "max_results": max_results, "days": days},
        server_id="mcp_search",
    )
    items = [_normalize_news_item(item) for item in _items_from_result(result)]
    return [item for item in items if item["title"]][:max_results]


def search_web(
    client: Any, query: str, max_results: int = 5
) -> list[dict[str, str]]:
    """Search the public web through mcp_search via LiteLLM."""
    result = client.mcp_call(
        "search_web", {"query": query, "max_results": max_results}, server_id="mcp_search"
    )
    items = [_normalize_news_item(item) for item in _items_from_result(result)]
    return [item for item in items if item["title"]][:max_results]


def _parse_json_content(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
    return json.loads(text.strip())


def _completion_content(result: dict[str, Any]) -> tuple[str, str]:
    """Extract content and finish metadata without exposing response text."""
    choices = result.get("choices") or []
    if not choices:
        raise RuntimeError("LiteLLM returned no choices")
    choice = choices[0]
    content = choice.get("message", {}).get("content")
    finish_reason = choice.get("finish_reason", "unknown")
    if not content and finish_reason != "length":
        raise RuntimeError(f"LiteLLM returned empty content (finish_reason={finish_reason})")
    return str(content or ""), str(finish_reason)


def _parse_json_object(content: str) -> dict[str, Any]:
    parsed = _parse_json_content(content)
    if not isinstance(parsed, dict):
        raise ValueError("LiteLLM JSON response was not an object")
    return parsed


def chat_json(
    client: Any,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int = 4096,
    temperature: float = 0.2,
) -> dict[str, Any]:
    """Request a JSON object, retrying once if the response is incomplete."""
    kwargs: dict[str, Any] = {
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        result = client.chat_completion(model, messages, **kwargs)
    except Exception:
        # Some aliases do not support response_format.  Retry once without it;
        # the parser still accepts a fenced JSON object when necessary.
        kwargs.pop("response_format", None)
        result = client.chat_completion(model, messages, **kwargs)

    content, finish_reason = _completion_content(result)
    try:
        if finish_reason == "length":
            raise ValueError("LiteLLM response was truncated")
        parsed = _parse_json_object(content)
    except ValueError as exc:
        # A malformed or token-limited response must not abort the whole brief.
        # Retry once with more output room and without the optional response
        # format constraint; never accept a response marked as truncated.
        retry_kwargs = dict(kwargs)
        retry_kwargs["max_tokens"] = min(max_tokens * 2, 32768)
        retry_kwargs.pop("response_format", None)
        usage = result.get("usage") or {}
        logger.warning(
            "LiteLLM JSON response was invalid or truncated "
            "(finish_reason=%s, completion_tokens=%s, content_chars=%s); "
            "retrying once with max_tokens=%s",
            finish_reason,
            usage.get("completion_tokens"),
            len(content),
            retry_kwargs["max_tokens"],
        )
        retry_result = client.chat_completion(model, messages, **retry_kwargs)
        retry_content, retry_finish = _completion_content(retry_result)
        if retry_finish == "length":
            retry_usage = retry_result.get("usage") or {}
            logger.warning(
                "LiteLLM JSON retry was truncated "
                "(finish_reason=%s, completion_tokens=%s, content_chars=%s)",
                retry_finish,
                retry_usage.get("completion_tokens"),
                len(retry_content),
            )
            raise RuntimeError("LiteLLM JSON response was truncated after retry") from exc
        try:
            parsed = _parse_json_object(retry_content)
        except ValueError as retry_exc:
            raise RuntimeError(f"LiteLLM returned invalid JSON after retry: {retry_exc}") from retry_exc
    return parsed


def escape_html(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _md_inline(text: str) -> str:
    """Escape Markdown inline content and convert safe HTTP links/bold/code."""
    links: list[str] = []

    def stash_link(match: re.Match[str]) -> str:
        label = escape_html(match.group(1))
        url = match.group(2)
        if not url.startswith(("https://", "http://")):
            return escape_html(match.group(0))
        links.append(
            f'<a href="{escape_html(url)}" rel="noopener noreferrer" target="_blank">{label}</a>'
        )
        return f"\x00LINK{len(links) - 1}\x00"

    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", stash_link, str(text))
    text = escape_html(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return re.sub(r"\x00LINK(\d+)\x00", lambda m: links[int(m.group(1))], text)


def md_to_html(markdown: str) -> str:
    """Render the small Markdown subset used by the annual briefs.

    Supports headings, paragraphs, pipe tables, nested bullets, and horizontal
    rules.  All source text is escaped; no raw HTML is accepted.
    """
    lines = markdown.splitlines()
    out: list[str] = []
    paragraph: list[str] = []
    list_stack: list[tuple[int, str]] = []
    li_stack: list[int] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            out.append(f"<p>{_md_inline(' '.join(paragraph))}</p>")
            paragraph = []

    def close_all_lists() -> None:
        while li_stack:
            depth = li_stack.pop()
            out.append("</li>")
            if list_stack and list_stack[-1][0] == depth:
                out.append(f"</{list_stack.pop()[1]}>")
        while list_stack:
            out.append(f"</{list_stack.pop()[1]}>")

    def is_table_row(line: str) -> bool:
        return line.strip().startswith("|") and line.strip().endswith("|") and line.count("|") >= 2

    def is_table_separator(line: str) -> bool:
        if not (line.strip().startswith("|") and line.strip().endswith("|")):
            return False
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        stripped = raw.strip()
        if not stripped:
            flush_paragraph()
            close_all_lists()
            i += 1
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            close_all_lists()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_md_inline(heading.group(2))}</h{level}>")
            i += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            flush_paragraph()
            close_all_lists()
            out.append("<hr>")
            i += 1
            continue

        if is_table_row(stripped) and i + 1 < len(lines) and is_table_separator(lines[i + 1]):
            flush_paragraph()
            close_all_lists()

            def parse_row(row: str) -> list[str]:
                return [cell.strip() for cell in row.strip().strip("|").split("|")]

            headers = parse_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and is_table_row(lines[i]):
                rows.append(parse_row(lines[i]))
                i += 1
            out.append('<div class="table-wrap"><table><thead><tr>')
            out.append("".join(f"<th>{_md_inline(cell)}</th>" for cell in headers))
            out.append("</tr></thead><tbody>")
            for row in rows:
                cells = (row + [""] * len(headers))[: len(headers)]
                out.append("<tr>" + "".join(f"<td>{_md_inline(cell)}</td>" for cell in cells) + "</tr>")
            out.append("</tbody></table></div>")
            continue

        item = re.match(r"^(\s*)([-*+]\s+|\d+[.)]\s+)(.*)$", raw)
        if item:
            flush_paragraph()
            indent = len(item.group(1).expandtabs(4))
            list_type = "ol" if item.group(2)[0].isdigit() else "ul"
            while li_stack and li_stack[-1] >= indent:
                depth = li_stack.pop()
                out.append("</li>")
                if depth > indent and list_stack and list_stack[-1][0] == depth:
                    out.append(f"</{list_stack.pop()[1]}>")
            if list_stack and list_stack[-1][0] == indent and list_stack[-1][1] != list_type:
                out.append(f"</{list_stack.pop()[1]}>")
            if not list_stack or list_stack[-1][0] != indent:
                out.append(f"<{list_type}>")
                list_stack.append((indent, list_type))
            out.append(f"<li>{_md_inline(item.group(3).strip())}")
            li_stack.append(indent)
            i += 1
            continue

        flush_paragraph()
        close_all_lists()
        paragraph.append(stripped)
        i += 1

    flush_paragraph()
    close_all_lists()
    return "\n".join(out)


_HTML_CSS = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; padding: 0 16px; background: #f4f5f7; color: #1a1d21;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
  line-height: 1.55; font-size: 16px; -webkit-text-size-adjust: 100%; }
.wrap { max-width: 860px; margin: 0 auto; padding: 24px 0 40px; }
header.brief h1 { font-size: 1.7rem; margin: 0 0 6px; line-height: 1.25; }
.meta { color: #5a6472; font-size: .95rem; }
.card { background: #fff; border: 1px solid #e2e5ea; border-radius: 14px;
  padding: 20px; margin: 18px 0; box-shadow: 0 1px 3px rgba(16,24,40,.05); }
.card h2 { font-size: 1.25rem; margin: 0 0 10px; }
.card h3 { font-size: 1.08rem; margin: 18px 0 7px; }
.card p { margin: 8px 0; }
.card ul, .card ol { margin: 8px 0; padding-left: 22px; }
.card li { margin: 5px 0; }
.table-wrap { overflow-x: auto; margin: 10px 0; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { border: 1px solid #dde1e7; padding: 7px 9px; text-align: left; vertical-align: top; }
th { background: #eef1f5; white-space: nowrap; }
tbody tr:nth-child(even) { background: #f7f8fa; }
a { color: #1d4ed8; }
footer { color: #5a6472; font-size: .85rem; margin-top: 28px; }
@media (prefers-color-scheme: dark) {
  body { background: #15181d; color: #e8eaed; }
  .card { background: #20242b; border-color: #363c46; }
  th { background: #2c323b; }
  tbody tr:nth-child(even) { background: #252a32; }
  .meta, footer { color: #b0b7c3; }
}
"""


def render_html(title: str, markdown: str, footer_note: str = "") -> str:
    """Render a self-contained, escaped HTML page for the public drop zone."""
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    note = f"<p>{escape_html(footer_note)}</p>" if footer_note else ""
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape_html(title)}</title><style>{_HTML_CSS}</style></head><body>"
        f'<div class="wrap"><header class="brief"><h1>{escape_html(title)}</h1>'
        f'<p class="meta">Generated {escape_html(generated)}</p></header>'
        f'<main class="card">{md_to_html(markdown)}</main>'
        f"<footer>{note}<p>Self-contained annual brief; source links are provided where available.</p></footer>"
        "</div></body></html>"
    )


def atomic_write(path: Path, content: str, mode: int = 0o644) -> bool:
    """Atomically write text; return False when content is unchanged."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and path.read_text(encoding="utf-8") == content:
            return False
    except OSError:
        pass
    import tempfile

    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return True


def public_url(path: Path, public_root: Path, public_base: str) -> str:
    """Map a file below the public drop zone to its public HTTPS URL."""
    try:
        relative = path.resolve().relative_to(public_root.resolve())
        return f"{public_base.rstrip('/')}/{relative.as_posix()}"
    except (ValueError, OSError):
        return f"{public_base.rstrip('/')}/briefs/{path.name}"


def compound_return(rows: list[dict[str, Any]], years: list[int]) -> Optional[float]:
    """Compound annual total returns; require one full-data row for every year."""
    by_year: dict[int, dict[str, Any]] = {}
    for row in rows:
        year = as_float(row.get("year"))
        if year is not None:
            by_year[int(year)] = row
    value = 1.0
    for year in years:
        row = by_year.get(year)
        if not row or str(row.get("hasFullData", "0")) not in ("1", "1.0", "true", "True"):
            return None
        annual = as_float(row.get("totalReturn"))
        if annual is None or annual <= -1:
            return None
        value *= 1.0 + annual
    return value - 1.0


def annualized_return(cumulative: Optional[float], years: int) -> Optional[float]:
    if cumulative is None or cumulative <= -1 or years <= 0:
        return None
    return (1.0 + cumulative) ** (1.0 / years) - 1.0


def pct(value: Optional[float], digits: int = 1, signed: bool = True) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:+.{digits}f}%" if signed else f"{value * 100:.{digits}f}%"
