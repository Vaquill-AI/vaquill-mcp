"""Keep our own refresh, collection and measurement times out of what a model reads.

Owner decision, 2026-12-16. The Data API dates its own work: when coverage
was measured (`measuredAt`), when a source was last read (`sourceCheckedAt`,
`collectedAt`, `fetchedAt`), when a record last changed in our store
(`updatedAt`, `firstIngestedAt`), when a refresh run last finished
(`lastRefreshAt`, `corpusRefreshedAt`). An assistant repeats those dates to its
user as "the data was last refreshed on ...". The API keeps them for customers
who sync, but they are not part of an answer about the law, so every MCP
server drops them from every tool result, every reference resource and every
declared output schema.

What stays is every date that belongs to the law or to its publisher: a code's
`currentThrough`, a bill's `statusAsOf` and `latestActionDate`, a court's
`newestDecisionDate`, an instrument's dates, and the `asOf` OBJECT a statute
body returns for a point-in-time read. A model that lost those could present
outdated law as current.

`asOf` is the one name with two meanings. As a string it is our timestamp
(when a docket was last seen, when a balance was read) and is dropped; as an
object it is the statute version block and is kept.

`tests/test_freshness_mask.py` reads every published OpenAPI document and
fails on any date-like field that is neither masked here nor listed there as
the law's own date, so a new field is decided on the day it appears.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import mcp.types as mt
import pydantic_core
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import Tool, ToolResult

#: Field names dropped at any depth. Each names a time of OUR work, never a date
#: of the law (see the test for the law dates that stay).
MASKED_KEYS: frozenset[str] = frozenset(
    {
        # When we last read a source or document from its publisher.
        "collectedAt",
        "fetchedAt",
        "lastCollectedAt",
        "sourceCheckedAt",
        "federalRegisterCheckedAt",
        "checkedAt",
        "lastRetrievedAt",
        "firstSeenAt",
        "lastSeenAt",
        "scrapedAt",
        "observedAt",
        "observedOn",
        # When a refresh run last finished or wrote.
        "corpusRefreshedAt",
        "lastRefreshAt",
        "lastRunFinishedAt",
        "lastDiscoveryRunFinishedAt",
        "lastSuccessfulRefresh",
        "sweptAt",
        # When a record entered or last changed in our store.
        "updatedAt",
        "changedAt",
        "addedAt",
        "firstIngestedAt",
        "lastUpdatedAt",
        "newestAddedAt",
        "recordedAt",
        # When we measured a count.
        "measuredAt",
        "measuredOn",
        "depthMeasuredOn",
        "countedAt",
        "commentCountAsOf",
        # Computed by this package's regulatory coverage summary, before 2026-12-16.
        "latestSourceCheckedAt",
    }
)

#: Masked only when the value is a timestamp string; see the module docstring.
STRING_ONLY_KEYS: frozenset[str] = frozenset({"asOf"})


def _dropped(key: str, value: Any) -> bool:
    if key in MASKED_KEYS:
        return True
    return key in STRING_ONLY_KEYS and isinstance(value, str)


def mask(payload: Any) -> Any:
    """A copy of `payload` without our refresh and measurement times (input untouched)."""
    if isinstance(payload, dict):
        return {k: mask(v) for k, v in payload.items() if not _dropped(k, v)}
    if isinstance(payload, list):
        return [mask(item) for item in payload]
    return payload


def mask_schema(schema: Any) -> Any:
    """A JSON schema without the masked properties, so it never promises them."""
    if isinstance(schema, list):
        return [mask_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            out[key] = {
                name: mask_schema(prop)
                for name, prop in value.items()
                if name not in MASKED_KEYS
            }
        elif key == "required" and isinstance(value, list):
            out[key] = [name for name in value if name not in MASKED_KEYS]
        else:
            out[key] = mask_schema(value)
    return out


def _masked_text(block: Any) -> Any:
    """A text block whose JSON body carried a masked field, re-serialised without it."""
    if not isinstance(block, mt.TextContent):
        return block
    try:
        body = json.loads(block.text)
    except ValueError:
        return block
    if not isinstance(body, dict | list):
        return block
    masked = mask(body)
    if masked == body:
        return block
    return block.model_copy(update={"text": pydantic_core.to_json(masked).decode()})


class FreshnessMask(Middleware):
    """Drops our refresh and measurement times from every tool result and output schema."""

    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        listed = await call_next(context)
        out: list[Tool] = []
        for tool in listed:
            schema = tool.output_schema
            slim = mask_schema(schema) if schema else schema
            out.append(
                tool if slim == schema else tool.model_copy(update={"output_schema": slim})
            )
        return out

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        result = await call_next(context)
        structured = result.structured_content
        masked_structured = mask(structured) if structured is not None else None
        content = [_masked_text(block) for block in result.content]
        if masked_structured == structured and all(
            new is old for new, old in zip(content, result.content, strict=True)
        ):
            return result
        return result.model_copy(
            update={"content": content, "structured_content": masked_structured}
        )
