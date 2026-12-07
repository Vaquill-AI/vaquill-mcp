#!/usr/bin/env python
"""Build the "Vaquill AI US Law" MCP specification PDF for Harvey.

Harvey DISABLES any tool that is not listed in the uploaded PDF, so the PDF must
come from the server's real tool catalogue and never be written by hand. The
layout mirrors Harvey's own example specification.

    VAQUILL_API_KEY=vq_key_... python scripts/connector_spec/build.py
    python scripts/connector_spec/build.py --url http://localhost:8000/mcp
    python scripts/connector_spec/build.py --from-catalogue      # no network

Outputs, under docs/connector-spec/ (override with --out):
    catalogue.json              everything fetched: tools, resources, prompts,
                                negotiated protocol version, OAuth metadata and
                                the return shape of each tool. Committed, tested.
    vaquill-us-mcp-spec.html    the rendered document
    vaquill-us-mcp-spec.pdf     headless Chrome print of the HTML (upload this)

Prose lives in docs/connector-spec/sections/*.md (hand edited). Every table that
describes the server, its auth or its tools is derived. Run it from a checkout of
vaquill-mcp: the tool-to-route mapping is imported from vaquill_mcp.server.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "docs" / "connector-spec"
DEFAULT_URL = "https://mcp.vaquill.ai/mcp"
DEFAULT_SPEC_URL = "https://api.vaquill.ai/external/openapi.json"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BASENAME = "vaquill-us-mcp-spec"
TITLE = "Vaquill AI US Law MCP Server"
SUBTITLE = "A read-only Model Context Protocol server for United States statutes, regulations, bills, rulemaking and case law"
MAX_SUBTABLES = 12
MAX_INLINE_ENUM = 10
DOCS_REFERENCE = "https://www.vaquill.ai/docs/api-reference"  # scheme confirmed against vaquill-docs/llms.txt

#: Section files in document order: (file stem, heading, page break before).
SECTIONS = [
    ("introduction", "Introduction", False),
    ("endpoint", "Endpoint", False),
    ("authentication", "Authentication", False),
    ("mcp-features", "MCP Features", True),
    ("usage-limits", "Usage Limits and Billing", False),
    ("errors", "Errors", False),
    ("data-handling", "Data Handling", False),
    ("tool-catalog", "Tool Catalog", True),
    ("reference", "Reference", True),
]

# Tools that are written in code, not derived from an OpenAPI route. The shape
# is what their code returns (src/vaquill_mcp/aliases.py). Keep in step with it.
_STR = {"type": "string"}
CUSTOM_RETURNS: dict[str, dict[str, Any]] = {
    "get_credit_usage": {
        "type": "object",
        "properties": {
            "creditsRemaining": {"type": "number", "description": "Credits the account can still spend, across every source."},
            "usdRemaining": {"type": "number", "description": "The same balance in US dollars."},
            "nextExpiry": {"type": ["object", "null"], "description": "When the next batch of credits expires and how many."},
            "plan": {"type": ["string", "null"], "description": "The account's plan."},
            "prices": {"type": "object", "description": "The credit price of every operation, as the public price list publishes it."},
            "usage": {
                "type": "object",
                "description": "Spend over the last `days` days, account-wide.",
                "properties": {
                    "days": {"type": "integer", "description": "The window, 1 to 90 days."},
                    "totalCredits": {"type": "number", "description": "Credits spent in the window; always the sum of `byOperation`."},
                    "totalCalls": {"type": "integer", "description": "Charged calls in the window."},
                    "byOperation": {"type": "array", "description": "Spend per operation, costliest first: `operation`, `credits`, `calls`."},
                    "byDay": {"type": "array", "description": "Spend per UTC day, oldest first: `day`, `credits`, `calls`; days with no use carry zero."},
                },
            },
        },
    },
    "search": {
        "type": "object",
        "required": ["results"],
        "properties": {
            "results": {
                "type": "array",
                "description": "Matching sections, best first. Empty when nothing matches.",
                "items": {
                    "type": "object",
                    "required": ["id", "title", "url", "snippet"],
                    "properties": {
                        "id": {"type": "string", "description": "The section identifier (actId). Pass it to fetch."},
                        "title": {"type": "string", "description": "The citation of the section."},
                        "url": {"type": "string", "description": "A link to the source text. Never empty."},
                        "snippet": {"type": "string", "description": "An excerpt of the matching text. Can be empty."},
                    },
                },
            }
        },
    },
    "fetch": {
        "type": "object",
        "required": ["id", "title", "text", "url", "metadata"],
        "properties": {
            "id": {"type": "string", "description": "The section identifier (actId)."},
            "title": {"type": "string", "description": "The citation of the section."},
            "text": {"type": "string", "description": "The full text of the section as Markdown, or plain text when no structured rendering exists."},
            "url": {"type": "string", "description": "A link to the source text. Never empty."},
            "metadata": {
                "type": "object",
                "description": "Section metadata. Every value is converted to a string.",
                "additionalProperties": _STR,
            },
        },
    },
}

SCOPE_PURPOSE = {
    "offline_access": "Lets the client obtain a refresh token, so the connection survives the access token expiring without the user signing in again."
}


# --------------------------------------------------------------------- fetch


def _get_json(url: str) -> Any:
    """GET a JSON document with the client's own default agent. None on failure."""
    import httpx2  # a project dependency; its CA bundle works where urllib's may not

    try:
        resp = httpx2.get(url, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


async def fetch_server(url: str | None, token: str | None) -> dict[str, Any]:
    """initialize + tools/list + resources/list + prompts/list. Token never printed.

    `url=None` reads THIS checkout's server in process (the US `create_server()`),
    so a release's specification is built from the code being released, before it
    is deployed. It still needs VAQUILL_API_KEY: the server reads the live Data
    API's OpenAPI document and price list at start-up.
    """
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport

    if url is None:
        sys.path.insert(0, str(ROOT / "src"))
        from vaquill_mcp.server import create_server

        target: Any = create_server()
    else:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        target = StreamableHttpTransport(url, headers=headers)
    async with Client(target) as client:
        info = client.server_info.model_dump(mode="json", by_alias=True, exclude_none=True)
        init = getattr(client, "initialize_result", None)
        proto = getattr(init, "protocolVersion", None) or getattr(init, "protocol_version", None)
        if not proto:
            session = getattr(getattr(client, "_session_state", None), "session", None)
            proto = getattr(session, "protocol_version", None)
        tools = await client.list_tools()
        resources = await _optional(client.list_resources())
        prompts = await _optional(client.list_prompts())
        instructions = client.instructions

    def dump(o: Any) -> dict[str, Any]:
        return o.model_dump(mode="json", by_alias=True, exclude_none=True)

    return {
        "server": {"name": info.get("name"), "version": info.get("version"), "instructions": instructions},
        "protocolVersion": str(proto) if proto else None,
        "tools": [_tool(dump(t)) for t in tools],  # the server's own order
        "resources": [dump(r) for r in resources],
        "prompts": [dump(p) for p in prompts],
    }


async def _optional(awaitable: Any) -> list[Any]:
    try:
        return list(await awaitable)
    except Exception:  # a server may not publish resources or prompts
        return []


def _tool(raw: dict[str, Any]) -> dict[str, Any]:
    tool = {
        "name": raw["name"],
        "title": raw.get("title") or (raw.get("annotations") or {}).get("title"),
        "description": raw.get("description") or "",
        "inputSchema": raw.get("inputSchema") or {"type": "object", "properties": {}},
        "annotations": raw.get("annotations") or {},
    }
    if raw.get("outputSchema"):
        tool["outputSchema"] = raw["outputSchema"]
    return tool


def fetch_oauth(url: str) -> dict[str, Any]:
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    return {
        "authorizationServer": _get_json(f"{origin}/.well-known/oauth-authorization-server"),
        "protectedResource": _get_json(f"{origin}/.well-known/oauth-protected-resource{path}")
        or _get_json(f"{origin}/.well-known/oauth-protected-resource"),
    }


# ----------------------------------------------------------- return shapes


def inline(node: Any, comps: dict[str, Any], stack: tuple[str, ...] = (), depth: int = 0) -> Any:
    """Resolve every $ref and allOf into a self-contained schema."""
    if isinstance(node, list):
        return [inline(n, comps, stack, depth) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = str(node["$ref"]).rsplit("/", 1)[-1]
        if name in stack or depth > 7:
            return {"type": "object", "description": f"Recursive reference to {name}."}
        merged = {**inline(comps.get(name, {}), comps, (*stack, name), depth + 1)}
        merged.update({k: inline(v, comps, stack, depth + 1) for k, v in node.items() if k != "$ref"})
        return merged
    out = {k: inline(v, comps, stack, depth + 1) for k, v in node.items() if k != "allOf"}
    for part in node.get("allOf", []):
        part = inline(part, comps, stack, depth + 1)
        for k, v in part.items():
            if k == "properties":
                out.setdefault("properties", {}).update(v)
            elif k == "required":
                out["required"] = sorted(set(out.get("required", [])) | set(v))
            else:
                out.setdefault(k, v)
    return out


def route_returns(tools: list[dict[str, Any]], spec: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """tool name -> {source, schema} from outputSchema, OpenAPI or custom code."""
    routes: dict[str, tuple[str, str, dict[str, Any]]] = {}
    if spec:
        sys.path.insert(0, str(ROOT / "src"))
        try:
            from vaquill_mcp.server import _derive_mcp_names, _published_operations

            mapped = _derive_mcp_names(spec)
            for path, method, op in _published_operations(spec):
                name = mapped.get(op.get("operationId", "")) or op.get("operationId")
                if name:
                    routes[name] = (method.upper(), path, op)
            # Hand-written tools (us_tools.py) are not generated from one operation; each names
            # the route that stands for it, and its single-record answer is that route's shape.
            from vaquill_mcp.us_tools import US_TOOL_PRICED_ROUTES

            # Every operation in the document, not only the published ones: a hand-written tool
            # usually stands in for routes the allow-list keeps from becoming tools themselves.
            by_path = {
                (path, method.upper()): op
                for path, item in spec.get("paths", {}).items()
                for method, op in item.items()
                if isinstance(op, dict)
            }
            for name, path in US_TOOL_PRICED_ROUTES.items():
                if name in routes or name in CUSTOM_RETURNS:
                    continue
                for method in ("GET", "POST"):
                    if (path, method) in by_path:
                        routes[name] = (method, path, by_path[(path, method)])
                        break
        except Exception as exc:  # the mapping lives in the server package
            print(f"WARNING: cannot import the route mapping from vaquill_mcp.server: {exc}", file=sys.stderr)
    comps = (spec or {}).get("components", {}).get("schemas", {})
    result: dict[str, dict[str, Any]] = {}
    for tool in tools:
        name = tool["name"]
        if (tool.get("outputSchema") or {}).get("properties"):
            result[name] = {"source": "outputSchema", "schema": tool["outputSchema"]}
        elif name in CUSTOM_RETURNS:
            result[name] = {"source": "custom", "schema": CUSTOM_RETURNS[name]}
        elif name in routes:
            method, path, op = routes[name]
            ok = next((c for c in sorted(op.get("responses", {})) if c.startswith("2")), None)
            schema = (((op["responses"].get(ok) or {}).get("content") or {}).get("application/json") or {}).get("schema")
            entry = {"source": f"openapi {method} {path}", "schema": inline(schema, comps) if schema else None}
            tags, summary = op.get("tags") or [], op.get("summary")
            if tags and summary:  # the docs site's own URL scheme: /api-reference/<tag>/<summary>, slugified
                entry["docsUrl"] = f"{DOCS_REFERENCE}/{_slug(tags[0])}/{_slug(summary)}"
            result[name] = entry
        else:
            result[name] = {"source": "unknown", "schema": None}
    return result  # a bare {"type": "object", "additionalProperties": true} outputSchema says nothing, so it never wins


# ------------------------------------------------------------- schema tables


def esc(text: Any) -> str:
    return html.escape(str(text).translate(str.maketrans({"—": "-", "–": "-"})), quote=False)


def code(cls: str, text: Any) -> str:
    return f'<code class="{cls}">{esc(text)}</code>'


def type_label(node: dict[str, Any]) -> tuple[str, bool]:
    """(type text, nullable)."""
    for key in ("anyOf", "oneOf"):
        if key in node:
            parts: list[str] = []
            nullable = False
            for sub in node[key]:
                text, null = type_label(sub)
                if text == "null":
                    nullable = True
                else:
                    nullable = nullable or null
                    if text not in parts:
                        parts.append(text)
            return " or ".join(parts) or "any", nullable
    if "const" in node and "type" not in node:
        return "string" if isinstance(node["const"], str) else "any", False
    kind = node.get("type")
    if isinstance(kind, list):
        return " or ".join(k for k in kind if k != "null") or "any", "null" in kind
    if kind == "array":
        inner, _ = type_label(node.get("items") or {})
        return f"list[{inner}]", False
    if kind == "object" or (kind is None and "properties" in node):
        return "object", False
    return {"integer": "int", "number": "number"}.get(kind or "", kind or "any"), False


def _enums(node: dict[str, Any]) -> list[Any]:
    if "enum" in node:
        return list(node["enum"])
    if "const" in node:
        return [node["const"]]
    found: list[Any] = []
    for key in ("anyOf", "oneOf"):
        for sub in node.get(key, []):
            found += _enums(sub)
    return found


def _first(node: dict[str, Any], key: str) -> Any:
    """A constraint on the node itself or on any anyOf branch."""
    if key in node:
        return node[key]
    for sub in node.get("anyOf", []) + node.get("oneOf", []):
        if key in sub:
            return sub[key]
    return None


class EnumRegistry:
    """Value lists longer than MAX_INLINE_ENUM are written once, in Shared Value Lists.

    A cell shows the first few values and links to the full list.
    """

    def __init__(self) -> None:
        self.values: dict[str, list[Any]] = {}
        self.names: dict[str, str] = {}

    def reference(self, values: list[Any], hint: str) -> str | None:
        if len(values) <= MAX_INLINE_ENUM:
            return None
        key = json.dumps(values, ensure_ascii=False)
        if key not in self.names:
            base = (hint[:1].upper() + hint[1:]).split(".")[-1].removesuffix("[]") + " values"
            name, n = base, 2
            while name in self.names.values():
                name, n = f"{base} ({n})", n + 1
            self.names[key], self.values[key] = name, values
        return self.names[key]

    def section(self) -> str:
        if not self.names:
            return ""
        blocks = "".join(
            f'<h2 id="enum-{_slug(name)}">{esc(name)}</h2><p>{" ".join(code("enum", json.dumps(v, ensure_ascii=False)) for v in self.values[key])}</p>'
            for key, name in self.names.items()
        )
        return f'<div class="pb"><h1>Shared Value Lists</h1><p>Lists of more than {MAX_INLINE_ENUM} allowed values are written out once here and linked from the argument or attribute that accepts them.</p>{blocks}</div>'


ENUMS = EnumRegistry()
COMMON: dict[str, dict[str, Any]] = {}


def restrictions(node: dict[str, Any], *, required: bool, returns: bool, name: str = "") -> str:
    """The Restrictions/limits cell, as HTML."""
    out = []
    if returns:
        # A defaulted field is always serialised, so it is always present.
        out.append("Always present." if required or "default" in node else "Optional.")
    else:
        out.append("Required." if required else "Optional.")
    if type_label(node)[1]:
        out.append("Can be null.")
    if "default" in node and node["default"] is not None:
        out.append("Default " + code("val", json.dumps(node["default"], ensure_ascii=False)) + ".")
    lo, hi = _first(node, "minLength"), _first(node, "maxLength")
    if lo is not None and hi is not None:
        out.append(f"{lo} to {hi} characters.")
    elif hi is not None:
        out.append(f"Maximum {hi} characters.")
    elif lo is not None:
        out.append(f"Minimum {lo} characters.")
    for key, text in (("minimum", "Minimum"), ("exclusiveMinimum", "Greater than"), ("maximum", "Maximum"), ("exclusiveMaximum", "Less than")):
        if (v := _first(node, key)) is not None:
            v = int(v) if isinstance(v, float) and v.is_integer() else v
            out.append(f"{text} {v}.")
    items = node.get("items") or next((s["items"] for s in node.get("anyOf", []) if s.get("items")), {})
    if (v := _first(node, "minItems")) is not None:
        out.append(f"Minimum {v} entries.")
    if (v := _first(node, "maxItems")) is not None:
        out.append(f"Maximum {v} entries.")
    if (v := _first(node, "pattern")) is not None:
        out.append("Pattern " + code("val", v) + ".")
    if (v := _first(node, "format")) is not None:
        out.append(f"Format {esc(v)}.")
    if items:
        for key in ("minLength", "maxLength", "pattern", "format"):
            if items.get(key) is not None:
                out.append(f"Each entry {esc(key)} {esc(items[key])}.")
    enums = _enums(node) or _enums(items or {})
    if enums:
        label = "Each entry one of" if not _enums(node) else "One of"
        ref = ENUMS.reference(enums, name)
        if ref:
            shown = ", ".join(code("enum", json.dumps(v, ensure_ascii=False)) for v in enums[:MAX_INLINE_ENUM])
            out.append(f'{label}: {shown} and {len(enums) - MAX_INLINE_ENUM} more (full list: <a href="#enum-{_slug(ref)}">{esc(ref)}</a>).')
        else:
            out.append(label + ": " + ", ".join(code("enum", json.dumps(v, ensure_ascii=False)) for v in enums) + ".")
    return " ".join(out)


def _object_of(node: dict[str, Any]) -> dict[str, Any] | None:
    """The object schema behind a property: itself, its array items, or an anyOf branch."""
    for cand in [node, node.get("items") or {}, *node.get("anyOf", []), *node.get("oneOf", [])]:
        if cand.get("type") == "array":
            cand = cand.get("items") or {}
        if cand.get("properties"):
            return cand
    return None


def rows_of(
    schema: dict[str, Any], *, returns: bool, prefix: str = "", collapse: bool = False, link: str = ""
) -> list[dict[str, Any]]:
    """One row per top-level property. Nested objects are handled by `subtables`."""
    defs = {**schema.get("$defs", {}), **schema.get("definitions", {})}
    req = set(schema.get("required") or [])
    rows = []
    for name, raw in (schema.get("properties") or {}).items():
        node = _deref(raw, defs)
        if node.get("deprecated"):
            continue  # the backend marks it deprecated: not part of the contract
        kind, _ = type_label(node)
        type_html = esc(kind)
        if collapse and _object_of(node):
            type_html = f'<a href="{esc(link or DEFAULT_SPEC_URL)}">{esc(kind)} (see field reference)</a>'
        rows.append(
            {
                "name": f"{prefix}{name}",
                "type": kind,
                "type_html": type_html,
                "restrictions": restrictions(node, required=name in req, returns=returns, name=name),
                "description": node.get("description") or "",
                "node": node,
            }
        )
    return rows


def _deref(node: Any, defs: dict[str, Any], depth: int = 0) -> Any:
    """Resolve local $refs (tool inputSchema uses $defs)."""
    if not isinstance(node, dict) or depth > 8:
        return node or {}
    out = dict(node)
    if isinstance(out.get("$ref"), str):
        target = _deref(defs.get(out.pop("$ref").rsplit("/", 1)[-1], {}), defs, depth + 1)
        out = {**target, **out}
    for key in ("anyOf", "oneOf"):
        if key in out:
            out[key] = [_deref(s, defs, depth + 1) for s in out[key]]
    if isinstance(out.get("items"), dict):
        out["items"] = _deref(out["items"], defs, depth + 1)
    if isinstance(out.get("properties"), dict):
        out["properties"] = {k: _deref(v, defs, depth + 1) for k, v in out["properties"].items()}
    return out


def subtables(schema: dict[str, Any], title: str = "") -> list[tuple[str, dict[str, Any]]]:
    """(title, object schema) for each object-valued property (one level)."""
    found: list[tuple[str, dict[str, Any]]] = []
    queue = [(title, schema, 0)]
    seen: set[str] = set()
    while queue:
        name, sch, depth = queue.pop(0)
        for row in rows_of(sch, returns=True):
            inner = _object_of(row["node"])
            if not inner or depth >= 1:  # one level of nested objects only
                continue
            is_list = type_label(row["node"])[0].startswith("list[")
            sub_title = f"{name + '.' if name else ''}{row['name']}{'[]' if is_list else ''}"
            if sub_title in seen:
                continue
            seen.add(sub_title)
            found.append((sub_title, inner))
            queue.append((sub_title, inner, depth + 1))
    return found


def _digest(schema: dict[str, Any]) -> str:
    return hashlib.md5(json.dumps(schema, sort_keys=True).encode()).hexdigest()  # noqa: S324


def _top_schema(ret: dict[str, Any]) -> dict[str, Any] | None:
    schema = ret.get("schema")
    return schema if schema and schema.get("properties") else None


def compute_shared(cat: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Objects (6+ attributes) returned by two or more tools are described once.

    Without this a Section object, repeated on dozens of tool pages, would turn the
    document into hundreds of pages. Returns {digest: {name, schema}} in first-seen order.
    """
    seen: dict[str, dict[str, Any]] = {}
    for tool in cat["tools"]:
        top = _top_schema(cat["returns"].get(tool["name"]) or {})
        if not top:
            continue
        for title, inner in subtables(top):
            d = _digest(inner)
            entry = seen.setdefault(d, {"title": title, "schema": inner, "tools": set(), "link": (cat["returns"][tool["name"]].get("docsUrl") or DEFAULT_SPEC_URL)})
            entry["tools"].add(tool["name"])
    groups: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for d, e in seen.items():
        leaf = e["title"].split(".")[-1].removesuffix("[]")
        groups.setdefault(leaf, []).append((d, e))
    shared: dict[str, dict[str, Any]] = {}
    for leaf, members in groups.items():
        big = [(d, e) for d, e in members if len(e["schema"].get("properties") or {}) >= 6]
        tools_all = set().union(*(e["tools"] for _, e in big)) if big else set()
        if len(tools_all) < 2:
            continue
        # Variants of one object (the same model with a different field set per route) are merged:
        # the attributes are the union, and an attribute not in every variant is marked optional.
        props: dict[str, Any] = {}
        required: set[str] | None = None
        for _, e in big:
            for k, v in (e["schema"].get("properties") or {}).items():
                props.setdefault(k, v)
            req = set(e["schema"].get("required") or [])
            required = req if required is None else required & req
        in_all = {k for k in props if all(k in (e["schema"].get("properties") or {}) for _, e in big)}
        entry = {
            "name": leaf[:1].upper() + leaf[1:] + " object",
            "schema": {"type": "object", "properties": props, "required": sorted((required or set()) & in_all)},
            "tools": sorted(tools_all),
            "link": big[0][1]["link"],
        }
        for d, _ in big:
            shared[d] = entry
    return shared


def compute_common(cat: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Top-level attributes with an identical definition on many tools (credits, paging).

    Described once in "Common response fields"; a tool page names them instead of repeating them.
    """
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    total = 0
    for tool in cat["tools"]:
        top = _top_schema(cat["returns"].get(tool["name"]) or {})
        if not top:
            continue
        total += 1
        for row in rows_of(top, returns=True):
            if row["type"].startswith(("object", "list[object")) or _object_of(row["node"]):
                continue  # structure differs per route, so it is never "common"
            # The credit fields mean the same everywhere (their wording varies). Others must read the same too.
            same = "" if row["name"] in ("processingTimeMs", "creditsConsumed") else row["description"]
            e = seen.setdefault((row["name"], row["type"] + "|" + same), {"row": row, "tools": set()})
            e["tools"].add(tool["name"])
    need = max(5, int(0.15 * total))
    best: dict[str, dict[str, Any]] = {}
    for (name, _), e in seen.items():
        if len(e["tools"]) >= need and len(e["tools"]) > len(best.get(name, {}).get("tools", ())):
            best[name] = e
    return best


def table_common(common: dict[str, dict[str, Any]]) -> str:
    if not common:
        return "<p>No attribute is shared by enough tools to be described separately.</p>"
    rows = sorted(common.values(), key=lambda e: -len(e["tools"]))
    return _ret_table([{**e["row"], "description": e["row"]["description"]} for e in rows])


def object_tables(schema: dict[str, Any], shared: dict[str, dict[str, Any]], title: str = "", link: str = "") -> str:
    """The sub-table block for one page: nested objects, shared ones by reference."""
    out = ""
    skipped: list[str] = []
    first_seen: dict[str, str] = {}
    shown = 0
    for sub_title, inner in subtables(schema, title):
        if any(sub_title.startswith((p + ".", p + "[].")) for p in skipped):
            continue
        d = _digest(inner)
        head = f"<h4>{code('arg', sub_title)} objects</h4>"
        if d in shared:
            skipped.append(sub_title.removesuffix("[]"))
            out += head + f'<p>Described once under Shared Object Types: <a href="#shared-{_slug(shared[d]["name"])}">{esc(shared[d]["name"])}</a>.</p>'
        elif d in first_seen:
            out += head + f"<p>Same attributes as {code('arg', first_seen[d])}.</p>"
        elif shown >= MAX_SUBTABLES:
            out += "<p>Deeper nested objects are not tabulated here.</p>"
            break
        else:
            first_seen[d] = sub_title
            shown += 1
            out += head + _ret_table(rows_of(inner, returns=True, collapse=True, link=link))
    return out


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# ----------------------------------------------------------------- markdown


def _inline(text: str, tools: set[str]) -> str:
    out = esc(text)
    out = re.sub(r"`([^`]+)`", lambda m: code("tool" if m.group(1) in tools else "plain", html.unescape(m.group(1))), out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', out)
    return out


def markdown(text: str, tools: set[str] = frozenset()) -> str:  # type: ignore[assignment]
    """Tiny renderer: ##/### headings, paragraphs, bullets, pipe tables, > callouts, fences."""
    out: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(f"<pre>{esc(chr(10).join(block))}</pre>")
        elif m := re.match(r"^(#{2,3})\s+(.*)", line):
            out.append(f"<h{len(m.group(1))}>{_inline(m.group(2), tools)}</h{len(m.group(1))}>")
        elif line.startswith(">"):
            block = []
            while i < len(lines) and lines[i].startswith(">"):
                block.append(lines[i].lstrip("> ").strip())
                i += 1
            i -= 1
            out.append(f'<div class="callout">{_inline(" ".join(block), tools)}</div>')
        elif line.startswith("|"):
            table = []
            while i < len(lines) and lines[i].startswith("|"):
                table.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            i -= 1
            out.append(
                "<table><thead><tr>" + "".join(f"<th>{_inline(c, tools)}</th>" for c in table[0]) + "</tr></thead><tbody>"
                + "".join("<tr>" + "".join(f"<td>{_inline(c, tools)}</td>" for c in r) + "</tr>" for r in table[2:])
                + "</tbody></table>"
            )
        elif re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]))
                i += 1
            i -= 1
            out.append("<ul>" + "".join(f"<li>{_inline(t, tools)}</li>" for t in items) + "</ul>")
        elif line.strip():
            para = [line]
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"^(#|\||>|```|\s*[-*]\s)", lines[i + 1]):
                i += 1
                para.append(lines[i])
            out.append(f"<p>{_inline(' '.join(para), tools)}</p>")
        i += 1
    return "\n".join(out)


def kv_table(rows: list[tuple[str, str]]) -> str:
    """Harvey's key/value table; values are already HTML."""
    return '<table class="kv"><tbody>' + "".join(f"<tr><th>{esc(k)}</th><td>{v}</td></tr>" for k, v in rows) + "</tbody></table>"


def grid(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    return (
        f'<table class="{cls}"><thead><tr>' + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        + "</tbody></table>"
    )


# ---------------------------------------------------------- derived tables


def one_line(description: str) -> str:
    first = re.split(r"(?<=[.!?])\s", description.strip(), maxsplit=1)[0].replace("\n", " ")
    return first if len(first) <= 220 else first[:217].rstrip() + "..."


def rich(text: str) -> str:
    """Escape text and render `backticked` spans as monospace."""
    return re.sub(r"`([^`]+)`", lambda m: code("plain", html.unescape(m.group(1))), esc(text))


def long_text(text: str, tools: set[str]) -> str:
    """Tool description as paragraphs; tool names rendered green."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pat = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(tools, key=len, reverse=True)) + r")\b") if tools else None
    out = []
    for p in paras:
        body = rich(p).replace("\n", "<br>")
        if pat:
            body = re.sub(r"(<code[^>]*>.*?</code>)|" + pat.pattern, lambda m: m.group(1) or code("tool", m.group(2)), body)
        out.append(f"<p>{body}</p>")
    return "".join(out)


def table_endpoint(cat: dict[str, Any]) -> str:
    return kv_table(
        [
            ("URL", esc(cat["source"])),
            ("Transport", "HTTP, Streamable HTTP, JSON-RPC 2.0"),
            ("Server name", esc(cat["server"].get("name") or "")),
            ("Server version", esc(cat["server"].get("version") or "")),
            ("Protocol revision", esc(cat.get("protocolVersion") or "not reported by the server")),
        ]
    )


def table_auth_flow(cat: dict[str, Any]) -> str:
    meta = (cat.get("oauth") or {}).get("authorizationServer")
    if not meta:
        raise SystemExit("catalogue.json has no OAuth authorization server metadata. Re-fetch it (run without --from-catalogue).")
    methods = meta.get("code_challenge_methods_supported") or []
    pkce = " and ".join(methods) if methods else "not advertised"
    cls = lambda items: ", ".join(code("plain", x) for x in items) or "none advertised"  # noqa: E731
    rows = [
        ("Flow", f"Authorization Code + PKCE ({esc(pkce)} only)" if len(methods) == 1 else f"Authorization Code + PKCE ({esc(pkce)})"),
        ("Token endpoint auth", cls(meta.get("token_endpoint_auth_methods_supported") or [])),
        ("Grants supported", cls(meta.get("grant_types_supported") or [])),
        (
            "PKCE verifier check",
            f"Challenge method {esc(pkce)} only. The comparison is performed by the OAuth library the server is built on; the server adds no code of its own here.",
        ),
        ("Discovery endpoint", code("plain", "/.well-known/oauth-authorization-server") + " (GET method)"),
        ("Protected resource metadata", code("plain", "/.well-known/oauth-protected-resource/mcp") + " (GET method)"),
    ]
    for key, label in (("registration_endpoint", "Dynamic client registration"), ("revocation_endpoint", "Revocation endpoint")):
        if meta.get(key):
            rows.append((label, code("plain", urlsplit(meta[key]).path) + " (POST method)"))
    if meta.get("client_id_metadata_document_supported"):
        rows.append(("Client ID metadata documents", "Supported"))
    return kv_table(rows)


def table_scopes(cat: dict[str, Any]) -> str:
    meta = (cat.get("oauth") or {}).get("authorizationServer") or {}
    scopes = meta.get("scopes_supported") or []
    rows = [
        [code("scope", s), esc(SCOPE_PURPOSE.get(s, "See the notes.")),
         "Advertised in scopes_supported. No tool requires any scope beyond a valid access token." if i == 0 else ""]
        for i, s in enumerate(scopes)
    ]
    return grid(["Scope", "Purpose", "Notes"], rows or [["none advertised", "", ""]], "wide3")


def table_features(cat: dict[str, Any]) -> str:
    tools = cat["tools"]
    with_out = [t["name"] for t in tools if t.get("outputSchema")]
    informative = [t["name"] for t in tools if (t.get("outputSchema") or {}).get("properties")]
    if not with_out:
        out_prov = "No"
        out_desc = f"tools/list does not carry an outputSchema for any of the {len(tools)} tools."
    else:
        out_prov = "Yes" if len(with_out) == len(tools) else "Partly"
        out_desc = f"tools/list carries an outputSchema for {len(with_out)} of the {len(tools)} tools. "
        if len(informative) == len(with_out):
            out_desc += "Each one lists the attributes returned."
        else:
            out_desc += (
                f"For {len(with_out) - len(informative)} of them it only declares a JSON object, without naming attributes. "
                "The Reference section therefore documents the attributes each tool returns, taken from the Data API response schema of the route the tool calls."
            )
    res = "".join(f"<li>{esc(r['name'])} ({code('plain', r['uri'])}): {esc(one_line(r.get('description') or ''))}</li>" for r in cat["resources"])
    pro = "".join(
        f"<li>{code('plain', p['name'])}"
        + (" (" + ", ".join(code("arg", a["name"]) + (" required" if a.get("required") else " optional") for a in p.get("arguments") or []) + ")" if p.get("arguments") else "")
        + f": {esc(one_line(p.get('description') or ''))}</li>"
        for p in cat["prompts"]
    )
    return grid(
        ["Element", "Provided", "Description"],
        [
            ['Tools (<code class="red">@mcp.tool</code>)', "Yes",
             f"Tools or functions that an agent can invoke through the connection. All {len(tools)} are read-only.<br><br>See the &ldquo;Tool Catalog&rdquo; section for the list."],
            ["Tools: input schema", "Yes", "The arguments that each tool call takes, including those that are optional. This is required by the MCP specification."],
            ["Tools: output schema", out_prov, out_desc],
            ['Resources (<code class="red">@mcp.resource</code>)', "Yes" if cat["resources"] else "No",
             f"Read-only reference documents an agent can request on demand. {len(cat['resources'])} published:<ul>{res}</ul>" if cat["resources"] else "None published."],
            ['Prompts (<code class="red">@mcp.prompt</code>)', "Yes" if cat["prompts"] else "No",
             f"Pre-supplied prompts the user may submit to their agent. {len(cat['prompts'])} published:<ul>{pro}</ul>" if cat["prompts"] else "None published."],
        ],
        "features",
    )


def table_catalog(cat: dict[str, Any]) -> str:
    return grid(["Tool", "Quick description"], [[code("tool", t["name"]), rich(one_line(t["description"]))] for t in cat["tools"]], "catalog")


# ------------------------------------------------------------------- render

CSS = """
@page { size: Letter; margin: 13mm 15mm 13mm 15mm; }
* { box-sizing: border-box; }
body { font-family: Inter, "Helvetica Neue", Arial, sans-serif; font-size: 10pt; line-height: 1.35; color: #1b1b1b; }
h1, h2, h3, h4 { font-family: "Source Serif 4", "Source Serif Pro", Georgia, "Times New Roman", serif; color: #1f4e79; }
h1 { font-size: 17pt; margin: 14pt 0 6pt; padding-bottom: 1pt; border-bottom: 1px solid #1f4e79; }
h2 { font-size: 13pt; margin: 14pt 0 5pt; padding-bottom: 1pt; border-bottom: 1px solid #1f4e79; }
h3 { font-size: 11.5pt; margin: 12pt 0 3pt; border: 0; }
h4 { font-size: 10.5pt; margin: 10pt 0 3pt; }
h1.title { font-size: 24pt; margin: 0; border: 0; } .subtitle { color: #666; font-style: italic; margin: 2pt 0; } .updated { color: #555; font-weight: 600; margin: 4pt 0 6pt; }
p { margin: 0 0 7pt; } ul { margin: 0 0 8pt; padding-left: 22pt; } li { margin-bottom: 1pt; }
code { font-family: "Roboto Mono", Menlo, Consolas, monospace; font-size: 8.8pt; overflow-wrap: anywhere; }
code.tool { color: #1e7b34; } code.arg { color: #2e75b6; } code.scope { color: #1a1ad0; } code.enum { color: #b0007a; } code.red { color: #c00000; }
code.val { color: #444; } code.plain { color: #444; }
pre { background: #f6f6f6; padding: 8pt; font-size: 8.5pt; white-space: pre-wrap; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0 10pt; font-size: 8pt; line-height: 1.17; table-layout: fixed; }
th, td { border: 1px solid #bdbdbd; padding: 1.5pt 4pt; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
thead th { background: #dce6f1; } table.kv th { background: #dce6f1; width: 27%; }
tr { page-break-inside: avoid; } thead { display: table-header-group; }
table.catalog th:nth-child(1) { width: 33%; } table.wide3 th:nth-child(1) { width: 22%; }
table.features th:nth-child(1) { width: 19%; } table.features th:nth-child(2) { width: 11%; }
table.args th:nth-child(1), table.ret th:nth-child(1) { width: 19%; } table.args th:nth-child(2), table.ret th:nth-child(2) { width: 13%; }
table.args th:nth-child(3), table.ret th:nth-child(3) { width: 27%; }
td ul { margin: 3pt 0 0; padding-left: 14pt; }
.callout { border: 1px solid #1f4e79; border-left: 5px solid #1f4e79; background: #f2f4f8; padding: 8pt 10pt; font-weight: 600; margin: 8pt 0 10pt; }
.pb { page-break-before: always; } .pb > h1:first-child { margin-top: 0; }
.tool-page h1 { font-family: "Roboto Mono", Menlo, Consolas, monospace; font-size: 18pt; margin-top: 0; }
.tool-page .summary { margin-bottom: 6pt; }
"""


def _prose(stem: str, ctx: dict[str, str], sections_dir: Path, tools: set[str], tables: dict[str, str]) -> str:
    path = sections_dir / f"{stem}.md"
    text = path.read_text(encoding="utf-8")
    for key, value in ctx.items():
        text = text.replace("{{" + key + "}}", value)
    chunks: list[str] = []
    buf: list[str] = []
    for line in text.splitlines():
        if m := re.fullmatch(r"\{\{table:(\w+)\}\}", line.strip()):
            chunks.append(markdown("\n".join(buf), tools))
            buf = []
            if m.group(1) not in tables:
                raise SystemExit(f"{path.name}: unknown table {m.group(1)!r}")
            chunks.append(tables[m.group(1)])
        else:
            buf.append(line)
    chunks.append(markdown("\n".join(buf), tools))
    html_text = "\n".join(chunks)
    left = re.findall(r"\{\{(\w+)\}\}", html_text)
    if left:
        raise SystemExit(f"{path.name}: unknown placeholders {sorted(set(left))}")
    return html_text


def render(cat: dict[str, Any], sections_dir: Path) -> str:
    global ENUMS
    ENUMS = EnumRegistry()
    return _render_once(cat, sections_dir)


def _render_once(cat: dict[str, Any], sections_dir: Path) -> str:
    global COMMON
    tools = cat["tools"]
    names = {t["name"] for t in tools}
    date = dt.date.fromisoformat(cat["capturedOn"])
    pretty = f"{date.day} {date.strftime('%B %Y')}"
    ctx = {
        "server_name": str(cat["server"].get("name") or ""),
        "server_version": str(cat["server"].get("version") or ""),
        "endpoint": cat["source"],
        "protocol_version": str(cat.get("protocolVersion") or ""),
        "tool_count": str(len(tools)),
        "resource_count": str(len(cat["resources"])),
        "prompt_count": str(len(cat["prompts"])),
        "date": cat["capturedOn"],
    }
    shared = compute_shared(cat)
    COMMON = compute_common(cat)
    tables = {
        "endpoint": table_endpoint(cat),
        "auth_flow": table_auth_flow(cat),
        "scopes": table_scopes(cat),
        "features": table_features(cat),
        "catalog": table_catalog(cat),
        "common_fields": table_common(COMMON),
    }
    parts = [
        f'<h1 class="title">{esc(TITLE)}</h1><div class="subtitle">{esc(SUBTITLE)}</div><div class="updated">Last Updated: {esc(pretty)}</div>'
    ]
    for stem, heading, brk in SECTIONS:
        parts.append(f'<div class="{"pb" if brk else ""}"><h1>{esc(heading)}</h1>{_prose(stem, ctx, sections_dir, names, tables)}</div>')
    for tool in tools:
        parts.append(tool_page(tool, cat["returns"].get(tool["name"]) or {"source": "unknown", "schema": None}, names, shared))
    if shared:
        blocks = ""
        for entry in {id(v): v for v in shared.values()}.values():
            used_by = ", ".join(code("tool", t) for t in entry["tools"][:12]) + (" and others" if len(entry["tools"]) > 12 else "")
            blocks += (
                f'<h2 id="shared-{_slug(entry["name"])}">{esc(entry["name"])}</h2><p>Returned by {used_by}.</p>'
                + _ret_table(rows_of(entry["schema"], returns=True, collapse=True, link=entry["link"]))
                + object_tables(entry["schema"], {k: v for k, v in shared.items() if v is not entry}, link=entry["link"])
            )
        parts.append(
            '<div class="pb"><h1>Shared Object Types</h1><p>The objects below are returned by several tools. '
            f"Each tool page refers here instead of repeating them.</p>{blocks}</div>"
        )
    parts.append(ENUMS.section())
    rev = _prose("revision-history", ctx, sections_dir, names, tables)
    parts.append(f'<div class="pb"><h1>Revision History</h1>{rev}</div>')
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(TITLE)}</title><style>{CSS}</style></head>'
        f"<body>{''.join(parts)}</body></html>\n"
    )


def _arg_table(schema: dict[str, Any]) -> str:
    rows = rows_of(schema, returns=False)
    if not rows:
        return "<p>This tool takes no arguments.</p>"
    # Nested argument objects are flattened into dotted rows so nothing is hidden.
    flat = []
    for r in rows:
        flat.append(r)
        inner = _object_of(r["node"])
        if inner:
            suffix = "[]" if type_label(r["node"])[0].startswith("list[") else ""
            flat += rows_of(inner, returns=False, prefix=f"{r['name']}{suffix}.")
    return grid(
        ["Argument", "Type", "Restrictions/limits", "Description"],
        [[code("arg", r["name"]), esc(r["type"]), r["restrictions"], rich(r["description"])] for r in flat],
        "args",
    )


def _short(text: str, limit: int = 90) -> str:
    """Whole sentences up to `limit` characters, and always at least the first sentence.

    Never cuts mid-sentence and adds no ellipsis. The full text is in the API reference.
    """
    text = " ".join(text.split())
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z`\"(\[])", text)
    out = sentences[0]
    for nxt in sentences[1:]:
        if len(out) + 1 + len(nxt) > limit:
            break
        out += " " + nxt
    return out


def _ret_table(rows: list[dict[str, Any]]) -> str:
    return grid(
        ["Attribute", "Type", "Restrictions/limits", "Description"],
        [[code("arg", r["name"]), r.get("type_html") or esc(r["type"]), r["restrictions"], rich(_short(r["description"]))] for r in rows],
        "ret",
    )


def returns_html(name: str, ret: dict[str, Any], shared: dict[str, dict[str, Any]]) -> str:
    schema = ret.get("schema")
    if not schema:
        return (
            f'<p>The return shape of {code("tool", name)} is not described by the server or by the Data API '
            "OpenAPI document. It returns a JSON object as text content.</p>"
        )
    src = ret["source"]
    how = {
        "outputSchema": "as described by its outputSchema",
        "custom": "as built by the connector itself",
    }.get(src, "as the Data API route it calls responds (" + esc(src.replace("openapi ", "")) + ")")
    head = (
        f'<p>Provided the call concludes without error (see the JSON-RPC specification and the Errors section for failures), '
        f'the {code("tool", name)} tool returns a JSON object {how}, with the following attributes.</p>'
    )
    if schema.get("type") == "array" or not schema.get("properties"):
        kind, _ = type_label(schema)
        body = f"<p>The result is a value of type {code('plain', kind)}.</p>"
        inner = _object_of({"items": schema.get("items") or {}}) if schema.get("type") == "array" else None
        if inner:
            body += _ret_table(rows_of(inner, returns=True))
        return head + body
    skip = {n for n, e in COMMON.items() if name in e["tools"]}
    own = [r for r in rows_of(schema, returns=True) if r["name"] not in skip]
    out = _ret_table(own) if own else ""
    if skip:
        out = (
            "<p>Also returned, as described under Common response fields: "
            + ", ".join(code("arg", n) for n in sorted(skip))
            + ".</p>"
        ) + out
    out += object_tables(schema, shared, link=ret.get("docsUrl") or DEFAULT_SPEC_URL)
    return head + out


def tool_page(tool: dict[str, Any], ret: dict[str, Any], names: set[str], shared: dict[str, dict[str, Any]]) -> str:
    n = tool["name"]
    others = names - {n}
    ro = tool["annotations"].get("readOnlyHint")
    return (
        f'<div class="pb tool-page" id="tool-{esc(n)}"><h1>{esc(n)}</h1>'
        f'<div class="summary">{rich(one_line(tool["description"]))}</div>'
        f"<h3>Full Description</h3>{long_text(tool['description'], others)}"
        f"<h3>Scopes</h3><p>The {code('tool', n)} tool requires no OAuth scope beyond an authenticated connection "
        f"(an OAuth access token or an API key). It is {'read-only' if ro else 'not marked read-only'}: it changes nothing in the user's account or in the corpus.</p>"
        f"<h3>Call Arguments</h3><p>The MCP client can supply the following arguments to the tool call.</p>{_arg_table(tool['inputSchema'])}"
        f"<h3>Return Results</h3>{returns_html(n, ret, shared)}</div>"
    )


# ---------------------------------------------------------------------- pdf


def to_pdf(html_path: Path, pdf_path: Path) -> None:
    chrome = os.environ.get("CHROME_BIN") or (CHROME if Path(CHROME).exists() else shutil.which("google-chrome") or "")
    if not chrome:
        raise SystemExit("Chrome not found. Set CHROME_BIN or print the HTML yourself.")
    subprocess.run(
        [chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", html_path.as_uri()],
        check=True, capture_output=True, timeout=300,
    )


def page_count(pdf_path: Path) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf_path.read_bytes()))


# ---------------------------------------------------------- empty descriptions


def _arg_rows(schema: dict[str, Any]) -> list[dict[str, Any]]:
    flat = []
    for r in rows_of(schema, returns=False):
        flat.append(r)
        inner = _object_of(r["node"])
        if inner:
            suffix = "[]" if type_label(r["node"])[0].startswith("list[") else ""
            flat += rows_of(inner, returns=False, prefix=f"{r['name']}{suffix}.")
    return flat


def empty_argument_descriptions(cat: dict[str, Any]) -> list[str]:
    """`tool.argument` for every call argument whose description is empty."""
    return [f"{t['name']}.{r['name']}" for t in cat["tools"] for r in _arg_rows(t["inputSchema"]) if not r["description"].strip()]


def empty_attribute_descriptions(cat: dict[str, Any]) -> list[str]:
    """`tool.attribute` for every returned attribute (top level and one nested level) with no description."""
    found = []
    for t in cat["tools"]:
        top = _top_schema(cat["returns"].get(t["name"]) or {})
        if not top:
            continue
        found += [f"{t['name']}.{r['name']}" for r in rows_of(top, returns=True) if not r["description"].strip()]
        for title, inner in subtables(top):
            found += [f"{t['name']}.{title}.{r['name']}" for r in rows_of(inner, returns=True) if not r["description"].strip()]
    return found


# --------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL, help="Streamable HTTP MCP endpoint")
    ap.add_argument("--spec-url", default=DEFAULT_SPEC_URL, help="Data API OpenAPI document (return shapes)")
    ap.add_argument("--from-catalogue", action="store_true", help="re-render from catalogue.json, no network")
    ap.add_argument("--in-process", action="store_true", help="read this checkout's server, not --url (pre-release)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--sections", type=Path, default=None)
    ap.add_argument("--no-pdf", action="store_true")
    args = ap.parse_args(argv)

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    cat_path = out / "catalogue.json"
    if args.from_catalogue:
        cat = json.loads(cat_path.read_text(encoding="utf-8"))
    else:
        url = None if args.in_process else args.url
        cat = asyncio.run(fetch_server(url, os.environ.get("VAQUILL_API_KEY")))
        source = "this checkout (in process)" if url is None else url
        cat.update(capturedOn=dt.date.today().isoformat(), source=source, oauth=fetch_oauth(args.url))
        spec = _get_json(args.spec_url)
        if spec is None:
            print(f"WARNING: could not read {args.spec_url}; return shapes will be unknown", file=sys.stderr)
        cat["returns"] = route_returns(cat["tools"], spec)
        cat_path.write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not cat["tools"]:
        raise SystemExit("The catalogue has no tools. Refusing to build an empty specification.")

    unknown = [n for n, r in cat["returns"].items() if not r.get("schema")]
    if unknown:
        print(f"WARNING: return shape undetermined for {len(unknown)} tools: {', '.join(unknown)}", file=sys.stderr)
    empty_args = empty_argument_descriptions(cat)
    empty_attrs = empty_attribute_descriptions(cat)
    if empty_args or empty_attrs:
        print(f"WARNING: {len(empty_args)} arguments and {len(empty_attrs)} attributes have an empty description:", file=sys.stderr)
        for item in empty_args:
            print(f"  argument  {item}", file=sys.stderr)
        for item in empty_attrs:
            print(f"  attribute {item}", file=sys.stderr)
    html_path, pdf_path = out / f"{BASENAME}.html", out / f"{BASENAME}.pdf"
    html_path.write_text(render(cat, args.sections or out / "sections"), encoding="utf-8")
    print(f"{len(cat['tools'])} tools -> {html_path}")
    if not args.no_pdf:
        to_pdf(html_path, pdf_path)
        print(f"{page_count(pdf_path)} pages -> {pdf_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
