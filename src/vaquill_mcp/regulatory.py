"""Seven tools over the Indian regulatory corpus (`/api/v1/in/reg`).

Five read the corpus. Two are account tools (balance and pricing), added
2026-11-26 because this server charges credits and published no way to see
what was left; see `TOOL_NAMES`.

WHY THIS MODULE DECLARES TOOLS BY HAND, WHEN `remote.py` SAYS NOT TO
===================================================================

Every other tool here is DERIVED from a published OpenAPI document, and that is
the right default. It is not taken for this corpus, although the proxy router
that serves `/in/reg` IS mounted and the India document does describe its five
routes (`tests/fixtures/openapi_in.json`; `server.py` excludes them from the
India server with a RouteMap, and says why). They are declared by hand because
this is a separate origin with a closed catalogue, and the product is the part
a generated tool cannot carry: the written descriptions, the error table below,
the two account tools, and a file tool that returns an embedded
resource. These tools are therefore declared, in ONE place, as a closed set. The
tool count IS the endpoint count (docs/prd-regulatory-api/10-mcp-design.md,
section 1): adding one more is a deliberate edit that `test_regulatory_tools.py`
fails on, not something a convenience wrapper can slide in. The two account
tools were exactly that edit, and `TOOL_ROUTES` grew with them.

If this module is ever converted to spec generation, it should shrink to the
descriptions and the error table, and the tools should come from the provider.

ONE SCOPE
=========

A key that holds `reg:read` can call all five CORPUS tools: every publisher,
every operation, every document. There is no per-publisher scope and no
per-tool scope, and nothing here tests for one. A 403 means the key lacks
`reg:read`.

The two account tools are OUTSIDE that scope, deliberately: the balance route
accepts any valid key regardless of scope and pricing accepts none at all. So a
caller whose key is missing `reg:read` can still read the price list and their
balance, and can therefore tell a permission problem from an empty account.
Widening `SCOPE` to cover them would be a lie about the upstream.

WHAT THE TOOLS MUST NOT DO
==========================

* Substitute a default for an argument. An unset argument sends NOTHING, so the
  upstream's own default applies and is the only one. `facets=False` and
  `includePaused=False` are SENT as `false`: a truthiness test would drop them,
  and a dropped filter is a wrong answer with a 200. ONE exception, on purpose:
  `get_regulatory_document` with `include` body and no `bodyMaxChars` sends
  `DEFAULT_BODY_MAX_CHARS`, because the upstream's own default is no limit and
  a long filing is over 2 MB of text in the model's context. The page says so
  (`bodyLength`, `bodyNextOffset`), so nothing is cut silently.
* Join a list with commas. A list is a REPEATED key (`publisherId=a&publisherId=b`);
  the upstream rejects a comma with a 400, which the model reads and corrects.
* Collapse `content_not_archived` (404: we never held the bytes, never retry)
  into `archive_unavailable` (502: our archive failed, a retry is worth
  something). Reporting an outage as "the regulator published nothing" is the
  failure this corpus is sold to prevent.
* Relay an upstream 401 as a transport 401. Claude starts a sign-in on one and
  ChatGPT keys off `www-authenticate`, so a problem a firm cannot fix would send
  its client into a login loop. Every failure here is a tool error carrying
  text, never a protocol-level auth failure.
* Name the upstream host, the bearer, an archive storage key, or the service
  behind the proxy, in a tool result or a log line. Failures are raised OUTSIDE
  the `except` that caught the transport error, so no `__context__` carries an
  httpx message (which is the full URL) into a traceback.
* Log `q`, a cursor, an id or a response body. Fault lines carry the tool name,
  the status, the machine code and a request id, and nothing else.
* Cache a document or a file. Nothing here stores a response.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any, Literal

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from fastmcp.utilities.types import File
from mcp.types import EmbeddedResource
from pydantic import Field

from vaquill_mcp import ops_alerts
from vaquill_mcp.descriptions import TOOL_DESCRIPTIONS, TOOL_TITLES
from vaquill_mcp.instructions import instructions_for
from vaquill_mcp.log_redaction import quiet_http_client_loggers
from vaquill_mcp.ordering import DeterministicToolOrder

logger = logging.getLogger(__name__)

#: The one corpus key `instructions_for` and the factory below use.
CORPUS = "REG"

#: Every route sits under the same prefix as the India legislation surface
#: (`/api/v1/in/...`). One constant, so a prefix change is one edit.
_PREFIX = "/api/v1/in/reg"

TOOL_NAMES: tuple[str, ...] = (
    "search_regulatory_documents",
    "get_regulatory_document",
    "get_regulatory_document_file",
    "list_regulatory_changes",
    "get_regulatory_coverage",
    # The two account tools, added 2026-11-26. This server charges credits on
    # four of its five data tools, and until now it published no way to see the
    # balance: a connection here could watch its cost lines and still fail on
    # insufficient credits with nothing to diagnose it. That was MASKED while
    # India published these regulatory tools a second time alongside
    # `get_india_credit_balance`; removing those duplicates exposed it.
    #
    # The NAMES are deliberately the ones the India server already uses, not
    # new spellings. Both hit the same two routes and the balance is one
    # account-wide ledger (the API says so: "the US GET
    # /api/v1/credits/balance reports the same number"), so a third name for
    # one number is the drift that `search_` versus `list_regulatory_documents`
    # just cost us. A model moving between the two servers sees one name.
    "get_india_credit_balance",
    "get_pricing_in",
)

#: Where each tool goes, with `{id}` left in for the two per-document routes.
#: ONE table, read by the tools below and by the price lookup, so a route cannot
#: be changed in one place and still be priced against its old spelling: that is
#: the drift `_pricing_endpoint_for_route` exists to end for the derived tools.
TOOL_ROUTES: dict[str, str] = {
    "search_regulatory_documents": f"{_PREFIX}/documents",
    "get_regulatory_document": f"{_PREFIX}/documents/{{id}}/detail",
    "get_regulatory_document_file": f"{_PREFIX}/documents/{{id}}/file",
    "list_regulatory_changes": f"{_PREFIX}/changes",
    "get_regulatory_coverage": f"{_PREFIX}/sources",
    # NOT under `_PREFIX`: these two are account-level, not regulatory, and
    # they are the same India routes the legislation server reads.
    "get_india_credit_balance": "/api/v1/in/credits/balance",
    "get_pricing_in": "/api/v1/in/api-credits/pricing",
}

#: The only permission the five CORPUS tools need (the two account tools need
#: none; see ONE SCOPE above). Stated once so the 403 text and the
#: docs cannot drift apart.
SCOPE = "reg:read"

#: The file route returns archived bytes, which this server base64-encodes into
#: a single MCP message. 10 MiB is a safety rail on that message, not a product
#: statement about the corpus. A larger file is refused with text, never cut.
FILE_MAX_BYTES = 10 * 1024 * 1024

#: What `get_regulatory_document` asks for when `include` has body and the model
#: gave no `bodyMaxChars`. The upstream default is no limit, and the longest
#: measured body is over 2 MB. A page is cut visibly: `bodyNextOffset` is
#: non-null until the end.
DEFAULT_BODY_MAX_CHARS = 20000

#: An error body is a small JSON envelope. Reading more than this is a sign the
#: response is not one.
_ERROR_BODY_MAX_BYTES = 64 * 1024

# ---------------------------------------------------------------------------
# Descriptions
# ---------------------------------------------------------------------------
# What a model reads, and the product. Each is under 500 characters, states no
# credit number (costs are never hand-written here), and claims nothing the
# corpus cannot support: no "complete", no "in force", no amendment history.
# Every one is pinned by `test_model_facing_text_snapshot`-style tests in
# `test_regulatory_tools.py`, so a wording change is a reviewed change.

DESCRIPTIONS: dict[str, str] = {
    "search_regulatory_documents": (
        "Search Indian regulatory publications: circulars, orders, notices and "
        "press releases from named government regulators. Not case law, statute "
        "text or commentary. Capture began 2026-08-23. Not an in-force view. q "
        "also matches reference numbers. Every sort pages: pass nextCursor back "
        "while hasMore is true. total null means not measured; 0 means none; "
        "totalIsExact false means total is a floor. Cite sourceUrl, carry "
        "sourceCredit. A future publishedAt (cause lists) is genuine."
    ),
    "get_regulatory_document": (
        "One regulatory document by id, from a search or change result; never "
        "guess one. include body for the extracted text (cheaper than the file), "
        "versions for every capture, diff for the lines added and removed "
        "(addedSample, removedSample) between the two most recent captures and "
        "whether the title changed. Body comes 20000 characters at a time: while "
        "bodyNextOffset is not null, call again with it as bodyOffset. versionId, "
        "from versions, reads an older body. Check fileAvailability before the file."
    ),
    "get_regulatory_document_file": (
        "The archived original of one document, returned as a file, not text; "
        "for text use get_regulatory_document with include body. Check "
        "fileAvailability first. content_not_archived means we never held the "
        "bytes: do not retry. archive_unavailable means our archive failed: "
        "retry later. Neither means the regulator did not publish it."
    ),
    "list_regulatory_changes": (
        "What is new, changed or retracted. Ordered by our capture, not "
        "publishedAt, so an older document can appear after a newer one: do not "
        "re-sort. To follow the feed, call once with since and direction "
        "forward, then send the cursor of the last item you handled with "
        "direction forward. Empty items means keep your cursor; nextCursor is "
        "null at the newest change. Store the cursor outside the conversation. "
        "Without direction the feed reads backwards into history. Never combine "
        "since with cursor."
    ),
    "get_regulatory_coverage": (
        "What the corpus covers and how fresh each source is. Use it before "
        "saying nothing was published. Pass publisherId for one publisher's "
        "sources; without it you get one summary row per publisher, and view "
        "sources lists every source (large). A stale or failing source means "
        "our crawl is behind, not that the publisher stopped: say so. A null "
        "time means not yet checked, never fine."
    ),
    # The balance text is taken from the shared table rather than restated: it
    # is already written as a cross-surface claim ("shared by the India and
    # United States APIs", "not a separate India allowance"), which is exactly
    # what it has to say here, and ONE string means the two servers cannot
    # start describing the same number differently.
    "get_india_credit_balance": TOOL_DESCRIPTIONS["get_india_credit_balance"].strip(),
    # Pricing is NOT taken from the shared table, which calls the endpoint
    # "the India legislation API". From this server that would be wrong in the
    # one way that costs money: the response prices the whole India surface,
    # these regulatory routes included, and a caller told otherwise would go
    # looking for a second pricing endpoint that does not exist.
    "get_pricing_in": (
        "Credit-to-price conversion and per-endpoint costs for the India API, "
        "billed in US dollars. Covers these regulatory endpoints and the "
        "legislation ones in a single response. Use when estimating a workflow "
        "or comparing endpoint charges. No authentication is required."
    ),
}

_PUBLISHER = (
    "Publisher ids, lower case, e.g. ['sebi', 'rbi'], as get_regulatory_coverage "
    "lists them. A list of separate values, never one comma-joined string."
)
_SOURCE = (
    "Source ids (a publisher's sub-sources, as get_regulatory_coverage lists "
    "them). A list of separate values, never comma-joined."
)
_DOC_TYPE = (
    "Document types as returned in results, or listed by a search with facets "
    "true. A list of separate values."
)
_CURSOR = (
    "Opaque. Pass back exactly the nextCursor of the previous page. Do not "
    "parse, edit or construct one."
)
_LIMIT = "Page size, 1 to 100. Omit for the default of 25."
_DATE = "ISO date, YYYY-MM-DD, as the publisher dated it."
_LANE = (
    "Lanes: rulebook, announcements, enforcement, transactions, pipeline, "
    "compliance. Separate values."
)

_Items = Annotated[str, Field(min_length=1, max_length=64)]
_Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
#: A date, or an ISO instant such as 2026-11-30T09:00:00Z or ...+05:30. Loose on
#: purpose: it refuses prose, and the upstream validates the instant itself.
_DayOrInstant = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}(?:[Tt ][0-9:.+Zz-]{5,})?$")]
_Lane = Annotated[str, Field(pattern=r"^[a-z][a-z-]*$")]

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class RegulatoryToolError(ToolError):
    """A failure the model reads as text and can act on.

    `code` is the machine reason and is also the first word of the text, so a
    model and a test branch on the same thing. `retryable` says whether trying
    again can change the answer: it is the field that keeps `content_not_archived`
    (never) and `archive_unavailable` (later) apart.
    """

    def __init__(
        self, code: str, message: str, *, status: int = 0, retryable: bool = False
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.status = status
        self.retryable = retryable


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', re.IGNORECASE)
_UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")

#: Text that must never reach a model, whatever the upstream put in a message.
_LEAK_MARKERS = (
    "vq_key_",
    "bearer ",
    "http://",
    "https://",
    "tracker-web",
    "v1_api_token",
    "reg_upstream",
    "x-powered-by",
    "next.js",
)

_DO_NOT_ANSWER = (
    "Do not report that the document or regulation does not exist, and do not "
    "answer from memory. Tell the user the lookup failed."
)


def _package_version() -> str:
    """The package version for `serverInfo.version`, never the FastMCP library's own."""
    from vaquill_mcp import __version__

    return __version__


def _safe_message(response: httpx2.Response, message: object) -> str | None:
    """An upstream 400's message, or None when it should not be shown.

    The message names the field the caller got wrong, which is what lets a model
    fix its call, so it is the one piece of upstream text relayed. It is dropped
    whole when it carries anything that looks like a credential, a URL, a
    service name, or the exact bearer or host THIS request used: a message
    cannot be partly scrubbed with any confidence.
    """
    if not isinstance(message, str):
        return None
    text = _CONTROL_RE.sub(" ", message).strip()
    if not text:
        return None
    lowered = text.lower()
    request = response.request
    sensitive = [m for m in _LEAK_MARKERS]
    auth = request.headers.get("authorization", "")
    token = auth.split(" ", 1)[-1].strip() if auth else ""
    if token:
        sensitive.append(token.lower())
    if request.url.host:
        sensitive.append(request.url.host.lower())
    if any(s and s in lowered for s in sensitive):
        return None
    return text[:300]


def _validation_message(detail: list[object]) -> str | None:
    """`field: reason` for the first few entries of a list-shaped `detail`."""
    parts: list[str] = []
    for entry in detail[:3]:
        if not isinstance(entry, dict) or not isinstance(entry.get("msg"), str):
            continue
        loc = entry.get("loc")
        names = [x for x in loc if isinstance(x, str)] if isinstance(loc, (list, tuple)) else []
        field = next((n for n in reversed(names) if n not in ("query", "body", "path")), "")
        parts.append(f"{field}: {entry['msg']}" if field else entry["msg"])
    return "; ".join(parts) or None


def _envelope(body: bytes) -> tuple[str | None, object]:
    """`(code, message)` from the error envelope, whichever of its shapes arrived.

    The backend wraps `{"error": {...}}` in FastAPI's `{"detail": ...}` on some
    paths and not others, so all three spellings are read: `{"error": {}}`,
    `{"detail": {"error": {}}}` and `{"detail": {}}`.
    """
    import json

    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    node: object = parsed.get("error")
    if not isinstance(node, dict):
        detail = parsed.get("detail")
        if isinstance(detail, list):
            # FastAPI's own validation answer: a LIST of `{loc, msg, type}`. It
            # carries the field and the reason, which is exactly what lets a
            # model fix its call, so it is read rather than dropped.
            return None, _validation_message(detail)
        node = detail.get("error") if isinstance(detail, dict) and isinstance(
            detail.get("error"), dict
        ) else detail
    if not isinstance(node, dict):
        return None, None
    code = node.get("code")
    return (code.lower() if isinstance(code, str) else None), node.get("message")


def _retry_after(response: httpx2.Response) -> int | None:
    raw = response.headers.get("retry-after", "").strip()
    return max(1, min(60, int(raw))) if raw.isascii() and raw.isdigit() else None


def _request_id(response: httpx2.Response, code_body: bytes) -> str | None:
    value = response.headers.get("x-request-id", "").strip()
    return value if _REQUEST_ID_RE.match(value) else None


def _again(seconds: int | None) -> str:
    return f"Retry in {seconds} seconds." if seconds else "Retry shortly."


def classify_failure(
    tool: str, response: httpx2.Response, body: bytes
) -> RegulatoryToolError:
    """The section 6 table of the design, as one pure function.

    Takes the response and its (capped) body and returns the error to raise. It
    never relays upstream text except a 400's message, after `_safe_message`.
    """
    status = response.status_code
    code, message = _envelope(body)
    is_file = tool == "get_regulatory_document_file"
    retry = _retry_after(response)
    ref = _request_id(response, body)
    incident = f" Incident reference: {ref}." if ref else ""

    if status in (400, 422):
        # The backend's answer to a publisherId or sourceId it does not know
        # ("SEBI" for "sebi") is a 422 from the proxy and a 400 from the tracker
        # for a malformed one. Read as a fault it told the model the corpus was
        # down and invited a retry of the same wrong id. Both get the hint.
        shown = _safe_message(response, message)
        hint = " Valid ids come from get_regulatory_coverage."
        return RegulatoryToolError(
            "invalid_request",
            f"{shown} Fix the parameter and call again.{hint}"
            if shown
            else f"The request was not accepted. Check the parameters and call again.{hint}",
            status=status,
        )
    if status == 404:
        if is_file and code == "content_not_archived":
            return RegulatoryToolError(
                "content_not_archived",
                "We hold no archived file for this document: it may come from a "
                "metadata-only source, or the id may not exist. Do not retry. "
                "Check fileAvailability from get_regulatory_document, or use "
                "include body there for the text. This does not mean the "
                "regulator did not publish it.",
                status=404,
            )
        return RegulatoryToolError(
            "not_found",
            "No document with that id. Use an id from search_regulatory_documents "
            "or list_regulatory_changes; do not guess one.",
            status=404,
        )
    if status == 402:
        return RegulatoryToolError(
            "insufficient_credits",
            "The account behind this API key has no credits left for this call. "
            "Do not retry. Ask the account owner to add credits.",
            status=402,
        )
    if status == 401:
        return RegulatoryToolError(
            "unauthorized",
            "The API key was not accepted. Check the key configured for this "
            "connector. Do not retry.",
            status=401,
        )
    if status == 403:
        return RegulatoryToolError(
            "forbidden",
            f"This API key cannot read the regulatory corpus. It needs the "
            f"{SCOPE} permission. Do not retry.",
            status=403,
        )
    if status == 429 or (status == 503 and code == "busy"):
        return RegulatoryToolError(
            "busy",
            f"The corpus is busy. {_again(retry)}",
            status=status,
            retryable=True,
        )
    if status == 502 and is_file and code == "archive_unavailable":
        # NOT content_not_archived. Our archive failed; the document exists.
        return RegulatoryToolError(
            "archive_unavailable",
            "Our archive could not return this file just now. Retry in a little "
            "while. This does not mean the document is missing or was never "
            "published.",
            status=502,
            retryable=True,
        )
    if status == 502 and code == "upstream_response_too_large":
        # The same document is too large on every attempt, so a retry only
        # spends another credit.
        return RegulatoryToolError(
            "response_too_large",
            "This response is larger than the service relays. Do not retry. For a "
            "file, cite the document's sourceUrl and carry its sourceCredit instead.",
            status=502,
        )
    if status == 502:
        return RegulatoryToolError(
            "bad_upstream_response",
            f"The corpus returned an unusable response. {_DO_NOT_ANSWER}{incident}",
            status=502,
            retryable=True,
        )
    if 400 <= status < 500 and status not in (408, 425):
        # Any other 4xx is the request, not the service: retrying it unchanged
        # cannot change the answer.
        return RegulatoryToolError(
            "request_refused",
            f"The service refused this request (HTTP {status}). Do not retry it "
            f"unchanged. {_DO_NOT_ANSWER}{incident}",
            status=status,
        )
    return RegulatoryToolError(
        "upstream_unavailable",
        f"The corpus is temporarily unreachable. {_DO_NOT_ANSWER} {_again(retry)}",
        status=status,
        retryable=True,
    )


def _unreachable() -> RegulatoryToolError:
    return RegulatoryToolError(
        "upstream_unavailable",
        f"The corpus is temporarily unreachable. {_DO_NOT_ANSWER} Retry shortly.",
        retryable=True,
    )


def _too_large() -> RegulatoryToolError:
    return RegulatoryToolError(
        "response_too_large",
        "This file is larger than this connector returns. Use "
        "get_regulatory_document with include body for the text instead.",
        status=200,
    )


def _log_fault(tool: str, error: RegulatoryToolError, response: httpx2.Response | None) -> None:
    """Fields only. No URL, no host, no header, no parameter, no body."""
    logger.warning(
        "regulatory_fault tool=%s status=%s code=%s retryable=%s request_id=%s",
        tool,
        error.status or None,
        error.code,
        error.retryable,
        (
            _request_id(response, b"")
            if response is not None
            else None
        ),
    )


# ---------------------------------------------------------------------------
# Query building and the HTTP call
# ---------------------------------------------------------------------------


def build_query(**params: object) -> list[tuple[str, str]]:
    """Turn tool arguments into query pairs, with no default of our own.

    * `None` means the caller did not say: NOTHING is sent.
    * A bool is sent as `true` or `false`. It is tested with `is None`, never
      truthiness, because `False` is a real answer.
    * A list is a REPEATED key, in the order given, never a comma join.
    """
    pairs: list[tuple[str, str]] = []
    for name, value in params.items():
        if value is None:
            continue
        if isinstance(value, bool):
            pairs.append((name, "true" if value else "false"))
        elif isinstance(value, (list, tuple)):
            pairs.extend((name, str(item)) for item in value)
        else:
            pairs.append((name, str(value)))
    return pairs


async def _get(
    client: httpx2.AsyncClient,
    tool: str,
    path: str,
    pairs: list[tuple[str, str]],
    *,
    max_bytes: int,
) -> tuple[httpx2.Response, bytes]:
    """GET and return `(response, body)` for a 200, or raise a mapped error.

    The body is streamed and stopped at `max_bytes` so a file cannot be pulled
    into memory whole. Every raise happens AFTER the `try`/`except` has closed,
    so the exception carries no `__context__`: an httpx error's message is the
    full URL, and a traceback printing it would put the host in a log.
    """
    response: httpx2.Response | None = None
    body = b""
    over = False
    failed = False
    try:
        async with client.stream("GET", path, params=pairs) as streamed:
            response = streamed
            cap = max_bytes if streamed.status_code == 200 else _ERROR_BODY_MAX_BYTES
            chunks: list[bytes] = []
            size = 0
            async for chunk in streamed.aiter_bytes():
                size += len(chunk)
                if size > cap:
                    over = True
                    break
                chunks.append(chunk)
            body = b"".join(chunks)
    except httpx2.HTTPError:
        failed = True

    if failed or response is None:
        error = _unreachable()
        _log_fault(tool, error, None)
        raise error
    if response.status_code == 200:
        if over:
            error = _too_large()
            _log_fault(tool, error, response)
            raise error
        return response, body
    error = classify_failure(tool, response, b"" if over else body)
    _log_fault(tool, error, response)
    raise error


async def _get_json(
    client: httpx2.AsyncClient, tool: str, path: str, pairs: list[tuple[str, str]]
) -> dict[str, Any]:
    response, body = await _get(client, tool, path, pairs, max_bytes=16 * 1024 * 1024)
    parsed: object = None
    try:
        import json

        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        parsed = None
    if not isinstance(parsed, dict):
        # A 200 that is not a JSON object is the upstream failing, and must read
        # as that: passing it through would hand the model something it cannot use
        # and nothing to say about it.
        error = RegulatoryToolError(
            "bad_upstream_response",
            f"The corpus returned an unusable response. {_DO_NOT_ANSWER}",
            status=502,
            retryable=True,
        )
        _log_fault(tool, error, response)
        raise error
    return parsed


def _file_name(response: httpx2.Response, doc_id: int) -> str:
    match = _FILENAME_RE.search(response.headers.get("content-disposition", ""))
    raw = match.group(1) if match else ""
    name = _UNSAFE_NAME_RE.sub("_", raw.rsplit("/", 1)[-1]).strip("._")[:120]
    return name or f"regulatory-document-{doc_id}"


# ---------------------------------------------------------------------------
# Coverage summary
# ---------------------------------------------------------------------------

#: Worse is higher. `paused` is deliberate, so it ranks below `current`; a status
#: this table does not know ranks ABOVE `failing`, so a new value is loud, never
#: hidden behind a healthy-looking publisher.
_STATUS_SEVERITY = {"paused": 0, "current": 1, "stale": 2, "never_checked": 3, "failing": 4}
_UNKNOWN_SEVERITY = 5

_COVERAGE_HINT = (
    "Call again with publisherId for one publisher's sources, or "
    'view="sources" for every source (large).'
)


def summarise_coverage(body: dict[str, Any]) -> dict[str, Any]:
    """One row per publisher from the per-source `/sources` answer.

    Corpus-level fields (everything but `sources`) pass through unchanged. Each
    row carries `sourceCount`, `documentCount`, `worstRetrievalStatus` (the most
    severe of its sources) and `latestSourceCheckedAt` (null only when no source
    has ever been reached, which reads as not yet checked, never as fine). A
    body without a `sources` list is returned as it came: there is nothing to
    summarise, and inventing an empty summary would read as an empty corpus.
    """
    sources = body.get("sources")
    if not isinstance(sources, list):
        return body
    rows: dict[str, dict[str, Any]] = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        key = str(source.get("publisherId"))
        row = rows.setdefault(
            key,
            {
                "publisherId": source.get("publisherId"),
                "publisherLabel": source.get("publisherLabel"),
                "sourceCount": 0,
                "documentCount": 0,
                "worstRetrievalStatus": None,
                "latestSourceCheckedAt": None,
            },
        )
        row["sourceCount"] += 1
        count = source.get("documentCount")
        if isinstance(count, int) and not isinstance(count, bool):
            row["documentCount"] += count
        status = source.get("retrievalStatus")
        if isinstance(status, str):
            severity = _STATUS_SEVERITY.get(status, _UNKNOWN_SEVERITY)
            worst = row["worstRetrievalStatus"]
            if worst is None or severity > _STATUS_SEVERITY.get(worst, _UNKNOWN_SEVERITY):
                row["worstRetrievalStatus"] = status
        checked = source.get("sourceCheckedAt")
        # One ISO format upstream, so the string order is the time order.
        if isinstance(checked, str) and (
            row["latestSourceCheckedAt"] is None or checked > row["latestSourceCheckedAt"]
        ):
            row["latestSourceCheckedAt"] = checked
    summary = {k: v for k, v in body.items() if k != "sources"}
    summary["publishers"] = list(rows.values())
    summary["hint"] = _COVERAGE_HINT
    return summary


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

_READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "openWorldHint": False,
}


def _annotations(name: str) -> dict[str, object]:
    return {**_READ_ONLY, "title": TOOL_TITLES[name]}


def _described(tool: str, costs: dict[str, str] | None) -> str:
    """The description a model reads: the hand-written text plus a price line.

    The price is NEVER written in `DESCRIPTIONS` (a test fails on a number
    there). It arrives from the live pricing matrix, exactly as it does for every
    derived tool, because a hand-keyed price is the thing that drifted silently
    for a month (CHANGELOG 0.3.0). No entry means no line, never a guessed one.
    """
    line = (costs or {}).get(tool, "")
    return f"{DESCRIPTIONS[tool]} {line}" if line else DESCRIPTIONS[tool]


def _flatten_optional(schema: dict[str, Any]) -> bool:
    """Hoist a parameter's `description` out of a doubled nullable wrapper.

    On Python 3.10, `Annotated[T | None, Field(description=...)]` renders as
    `anyOf[{anyOf[T, null], description}, null]`: the description sits one level
    DEEPER than on 3.11+, which renders the flat
    `anyOf[T, null] + description`. Measured 2026-11-10 on one fastmcp (4.0.1)
    across two interpreters, so it is the interpreter and not the library, and
    `Optional[...]` spells the same thing. It bit here as a snapshot failure on
    the py3.10 CI leg alone while 3.11, 3.12 and 3.13 passed.

    It is not cosmetic. Clients read `properties.<p>.description`, so on 3.10
    every optional parameter publishes NO description at the place a model looks
    for one, and the list-of-enum parameters bury their allowed values two
    `anyOf` levels down. The text a model reads is exactly what this file exists
    to control, and it was version-dependent.

    Fixing it here rather than respelling 20 annotations keeps one rule in one
    place: whatever the interpreter emits, what we publish is flat. Returns True
    when it changed something, so a test can assert the 3.10 shape is actually
    reached rather than passing vacuously on a newer interpreter.
    """
    changed = False
    for prop in (schema.get("properties") or {}).values():
        branches = prop.get("anyOf")
        if not isinstance(branches, list) or len(branches) != 2:
            continue
        inner, tail = branches
        if not isinstance(inner, dict) or tail != {"type": "null"}:
            continue
        # The doubled wrapper: the first branch is ITSELF `anyOf[T, null]` and
        # carries the description the outer property should be publishing.
        if "description" not in inner or not isinstance(inner.get("anyOf"), list):
            continue
        prop["anyOf"] = inner["anyOf"]
        prop["description"] = inner["description"]
        changed = True
    return changed


class _FlattenOptionalParams(Middleware):
    """Publish the flat parameter shape whatever the interpreter emits.

    `list_tools` is the one surface every client and the text snapshot read
    through, and the Tool it yields is the registered object itself (measured:
    `get_tool` and `list_tools` return the same instance and a mutation through
    one is visible in the other), so flattening here is what a model actually
    sees. Scoped to `TOOL_NAMES` so a tool this module did not define is left
    exactly as its own server built it.
    """

    async def on_list_tools(self, context, call_next):  # type: ignore[no-untyped-def]
        tools = await call_next(context)
        for tool in tools:
            if tool.name in TOOL_NAMES:
                _flatten_optional(tool.parameters)
        return tools


def register_regulatory_tools(
    mcp: FastMCP, client: httpx2.AsyncClient, costs: dict[str, str] | None = None
) -> None:
    """Publish exactly the tools in `TOOL_NAMES` on `mcp`.

    `costs` is `{tool: "Cost: 1 credit."}` from `regulatory_costs`. Omitted, the
    descriptions carry no price line, which is what the stdio server and the
    offline tests want.

    `client` carries the credential (a fixed header for one user, an `httpx2.Auth`
    that reads the caller's key per request for the hosted server). It never
    reaches a tool parameter: a model that can see a credential can print it.
    """

    @mcp.tool(
        name="search_regulatory_documents",
        title=TOOL_TITLES["search_regulatory_documents"],
        description=_described("search_regulatory_documents", costs),
        annotations=_annotations("search_regulatory_documents"),
    )
    async def search_regulatory_documents(
        q: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=200,
                description="Words to search for. Omit to list by filters alone.",
            ),
        ] = None,
        publisherId: Annotated[list[_Items] | None, Field(description=_PUBLISHER)] = None,
        sourceId: Annotated[list[_Items] | None, Field(description=_SOURCE)] = None,
        docType: Annotated[list[_Items] | None, Field(description=_DOC_TYPE)] = None,
        lane: Annotated[list[_Lane] | None, Field(max_length=10, description=_LANE)] = None,
        id: Annotated[  # noqa: A002 - the wire name
            list[Annotated[int, Field(ge=1)]] | None,
            Field(
                max_length=100,
                description="Fetch these document ids in one call, instead of searching.",
            ),
        ] = None,
        publishedFrom: Annotated[_Day | None, Field(description=_DATE)] = None,
        publishedTo: Annotated[_Day | None, Field(description=_DATE)] = None,
        firstSeenFrom: Annotated[
            _DayOrInstant | None,
            Field(
                description=(
                    "ISO date or instant: only documents that entered our corpus at "
                    "or after it. Use this, not publishedFrom, for what is new to us."
                )
            ),
        ] = None,
        firstSeenTo: Annotated[
            _DayOrInstant | None,
            Field(
                description=(
                    "ISO date (through that UTC day) or instant: only documents that "
                    "entered our corpus by then."
                )
            ),
        ] = None,
        hasBody: Annotated[
            bool | None,
            Field(description="True for documents with extracted text, false for those without."),
        ] = None,
        sort: Annotated[
            Literal["relevance", "published", "first_seen"] | None,
            Field(
                description=(
                    "Order of results. Default: relevance when q is given, published "
                    "otherwise. relevance requires q."
                )
            ),
        ] = None,
        facets: Annotated[
            bool | None,
            Field(description="True to also return the filter values available."),
        ] = None,
        limit: Annotated[int | None, Field(ge=1, le=100, description=_LIMIT)] = None,
        cursor: Annotated[
            str | None, Field(min_length=1, max_length=512, description=_CURSOR)
        ] = None,
    ) -> dict[str, Any]:
        return await _get_json(
            client,
            "search_regulatory_documents",
            TOOL_ROUTES["search_regulatory_documents"],
            build_query(
                q=q,
                publisherId=publisherId,
                sourceId=sourceId,
                docType=docType,
                lane=lane,
                id=id,
                publishedFrom=publishedFrom,
                publishedTo=publishedTo,
                firstSeenFrom=firstSeenFrom,
                firstSeenTo=firstSeenTo,
                hasBody=hasBody,
                sort=sort,
                facets=facets,
                limit=limit,
                cursor=cursor,
            ),
        )

    @mcp.tool(
        name="get_regulatory_document",
        title=TOOL_TITLES["get_regulatory_document"],
        description=_described("get_regulatory_document", costs),
        annotations=_annotations("get_regulatory_document"),
    )
    async def get_regulatory_document(
        id: Annotated[  # noqa: A002 - the wire name
            int,
            Field(ge=1, description="Document id from a search or change result."),
        ],
        include: Annotated[
            list[Literal["body", "versions", "diff"]] | None,
            Field(description="Extra parts to return. Omit for metadata only."),
        ] = None,
        bodyOffset: Annotated[
            int | None,
            Field(
                ge=0,
                description="Start the body at this character: the last bodyNextOffset.",
            ),
        ] = None,
        bodyMaxChars: Annotated[
            int | None,
            Field(
                ge=1,
                le=1_000_000,
                description=f"Most body characters. Omit for {DEFAULT_BODY_MAX_CHARS}.",
            ),
        ] = None,
        versionId: Annotated[
            int | None,
            Field(
                ge=1,
                description="A versionId from versions: that capture's body.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        if bodyMaxChars is None and include and "body" in include:
            bodyMaxChars = DEFAULT_BODY_MAX_CHARS
        return await _get_json(
            client,
            "get_regulatory_document",
            TOOL_ROUTES["get_regulatory_document"].format(id=int(id)),
            build_query(
                include=include,
                bodyOffset=bodyOffset,
                bodyMaxChars=bodyMaxChars,
                versionId=versionId,
            ),
        )

    @mcp.tool(
        name="get_regulatory_document_file",
        title=TOOL_TITLES["get_regulatory_document_file"],
        description=_described("get_regulatory_document_file", costs),
        annotations=_annotations("get_regulatory_document_file"),
    )
    async def get_regulatory_document_file(
        id: Annotated[  # noqa: A002 - the wire name
            int,
            Field(ge=1, description="Document id from a search or change result."),
        ],
    ) -> EmbeddedResource:
        response, body = await _get(
            client,
            "get_regulatory_document_file",
            TOOL_ROUTES["get_regulatory_document_file"].format(id=int(id)),
            [],
            max_bytes=FILE_MAX_BYTES,
        )
        mime = response.headers.get("content-type", "").split(";", 1)[0].strip()
        return File(data=body, name=_file_name(response, int(id))).to_resource_content(
            mime_type=mime or "application/octet-stream"
        )

    @mcp.tool(
        name="list_regulatory_changes",
        title=TOOL_TITLES["list_regulatory_changes"],
        description=_described("list_regulatory_changes", costs),
        annotations=_annotations("list_regulatory_changes"),
    )
    async def list_regulatory_changes(
        since: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=40,
                description=(
                    "ISO date or timestamp, for a first call only. Never combine with cursor."
                ),
            ),
        ] = None,
        q: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=200,
                description=(
                    "Words to search for, matched against each changed document's "
                    "current version. A document with no current version cannot match."
                ),
            ),
        ] = None,
        direction: Annotated[
            Literal["forward", "backward"] | None,
            Field(
                description=(
                    "forward reads from the cursor or since toward the newest change; "
                    "backward (the default) reads into history. Use forward to follow the feed."
                )
            ),
        ] = None,
        publisherId: Annotated[list[_Items] | None, Field(description=_PUBLISHER)] = None,
        sourceId: Annotated[list[_Items] | None, Field(description=_SOURCE)] = None,
        docType: Annotated[list[_Items] | None, Field(description=_DOC_TYPE)] = None,
        lane: Annotated[list[_Lane] | None, Field(max_length=10, description=_LANE)] = None,
        changeKind: Annotated[
            list[Literal["new", "rechanged", "retracted"]] | None,
            Field(description="Kinds of change to include. Omit for all."),
        ] = None,
        limit: Annotated[int | None, Field(ge=1, le=100, description=_LIMIT)] = None,
        cursor: Annotated[
            str | None, Field(min_length=1, max_length=512, description=_CURSOR)
        ] = None,
    ) -> dict[str, Any]:
        return await _get_json(
            client,
            "list_regulatory_changes",
            TOOL_ROUTES["list_regulatory_changes"],
            build_query(
                since=since,
                q=q,
                publisherId=publisherId,
                sourceId=sourceId,
                docType=docType,
                lane=lane,
                changeKind=changeKind,
                direction=direction,
                limit=limit,
                cursor=cursor,
            ),
        )

    @mcp.tool(
        name="get_regulatory_coverage",
        title=TOOL_TITLES["get_regulatory_coverage"],
        description=_described("get_regulatory_coverage", costs),
        annotations=_annotations("get_regulatory_coverage"),
    )
    async def get_regulatory_coverage(
        publisherId: Annotated[list[_Items] | None, Field(description=_PUBLISHER)] = None,
        includePaused: Annotated[
            bool | None,
            Field(description="True to include sources we have paused."),
        ] = None,
        view: Annotated[
            Literal["publishers", "sources"] | None,
            Field(
                description=(
                    "publishers: one row per publisher (default without publisherId). "
                    "sources: every source (default with publisherId; large unfiltered)."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        # `view` is ours: it is never sent. Unfiltered, the upstream answer is
        # about 174 KB, so the summary is computed here from that one response.
        body = await _get_json(
            client,
            "get_regulatory_coverage",
            TOOL_ROUTES["get_regulatory_coverage"],
            build_query(publisherId=publisherId, includePaused=includePaused),
        )
        if (view or ("sources" if publisherId else "publishers")) == "publishers":
            return summarise_coverage(body)
        return body

    # The two ACCOUNT tools. They are not about regulatory documents at all:
    # they answer "what does this cost" and "can I afford it", which a
    # connection to this server could not ask before 2026-11-26. See TOOL_NAMES
    # for why they reuse the India server's names rather than taking new ones.
    #
    # Neither takes a parameter and neither needs `reg:read`: the balance route
    # accepts any valid key with no scope, and pricing needs no key at all. So
    # a caller whose key lacks `reg:read` can still discover that, rather than
    # being unable to tell a permission problem from an empty balance.
    @mcp.tool(
        name="get_india_credit_balance",
        title=TOOL_TITLES["get_india_credit_balance"],
        description=_described("get_india_credit_balance", costs),
        annotations=_annotations("get_india_credit_balance"),
    )
    async def get_india_credit_balance() -> dict[str, Any]:
        return await _get_json(
            client,
            "get_india_credit_balance",
            TOOL_ROUTES["get_india_credit_balance"],
            [],
        )

    @mcp.tool(
        name="get_pricing_in",
        title=TOOL_TITLES["get_pricing_in"],
        description=_described("get_pricing_in", costs),
        annotations=_annotations("get_pricing_in"),
    )
    async def get_pricing_in() -> dict[str, Any]:
        return await _get_json(
            client,
            "get_pricing_in",
            TOOL_ROUTES["get_pricing_in"],
            [],
        )

    # Flatten every tool on the way out, in ONE place, so a sixth tool is
    # covered the day it is added. It runs as middleware rather than inline
    # here because the registered Tool is only reachable through an async
    # accessor and this function is sync; `list_tools` is also the exact
    # chokepoint every client and the snapshot test read through.
    #
    # Two routes that look right and are not, both measured 2026-11-10 on
    # fastmcp 4.0.1: `Tool.from_function` on the same callable returns a Tool
    # whose `parameters` is EQUAL but a DIFFERENT dict object, so mutating it
    # changes nothing the server publishes while every local test still passes;
    # and re-adding with `add_tool` does flatten the real one but logs
    # "Component already exists".
    mcp.add_middleware(_FlattenOptionalParams())


def regulatory_costs(entries: list[dict]) -> dict[str, str]:
    """`{tool: price line}` from the `costs` array of the public pricing matrix.

    The same derivation the OpenAPI-built tools use: the pricing endpoint is the
    route with the version prefix and every path parameter removed, so
    `/api/v1/in/reg/documents/{id}/detail` is priced as
    `/in/reg/documents/detail`. A tool whose route has no row is OMITTED rather
    than priced wrongly, and `fetch_regulatory_costs` says so out loud.
    """
    from vaquill_mcp.server import _format_cost, _pricing_endpoint_for_route

    by_endpoint: dict[str, list[dict]] = {}
    for entry in entries:
        endpoint = entry.get("endpoint")
        if endpoint:
            by_endpoint.setdefault(endpoint, []).append(entry)

    costs: dict[str, str] = {}
    for tool, route in TOOL_ROUTES.items():
        matches = by_endpoint.get(_pricing_endpoint_for_route(route))
        line = _format_cost(matches) if matches else ""
        if line:
            costs[tool] = line
    return costs


def fetch_regulatory_costs(base_url: str) -> dict[str, str]:
    """Fetch the public pricing matrix for India and derive the price lines.

    Jurisdiction `IN`, and it must be passed: it selects the India route
    (`/api/v1/in/api-credits/pricing`), so these tools can never be labelled with
    United States prices.

    A tool left without a price is logged at WARNING by name. A missing price
    row is otherwise silent, and a tool that does not say what it costs is the
    exact failure the cost-line guard exists to catch.
    """
    from vaquill_mcp.server import _fetch_public_costs

    costs = regulatory_costs(_fetch_public_costs(base_url, "IN"))
    # `get_pricing_in` is excluded from the unpriced warning rather than given a
    # price: the matrix HAS no row for the pricing endpoint itself, by design,
    # and the India server's copy of this tool carries no cost line either
    # (its description already states "No authentication is required"). Warning
    # about it every boot would be noise, and a check whose output is the same
    # whether or not anything is wrong cannot find the thing it was written for.
    unpriced = [t for t in TOOL_NAMES if t not in costs and t != "get_pricing_in"]
    if unpriced:
        logger.warning(
            "No price in the pricing matrix for: %s. Their descriptions carry no "
            "cost line this session.",
            ", ".join(unpriced),
        )
    return costs


def create_regulatory_server(
    client: httpx2.AsyncClient | None = None,
    *,
    auth: object | None = None,
    costs: dict[str, str] | None = None,
) -> FastMCP:
    """A server whose whole catalogue is `TOOL_NAMES`.

    A SEPARATE server rather than more tools on the US or India one, because
    one connection should see one corpus (a client pays for every tool in every
    turn) and because the live catalogues' exact-count tests and snapshots are
    what protect the connector people already use.

    `auth` is per-SERVER, for the reason `remote.create_remote_server` gives:
    FastMCP reads it when it builds each HTTP app, so the OAuth mount and the
    `/s/{api_key}` mount cannot share one instance. `costs` is
    `regulatory_costs(...)`; see `_described`.

    `client` is supplied by a hosted entry point, which owns its credential and
    its lifetime. Without one, a client is built from the same environment the
    stdio server reads (`VAQUILL_API_KEY`, `VAQUILL_BASE_URL`,
    `VAQUILL_TIMEOUT`) and closed with the server.
    """
    # The httpx2 INFO line is the full request URL: host, path and `?q=`.
    # Held down here as well as in `remote_main`, because this server must not
    # depend on a different entry point having done it.
    quiet_http_client_loggers()

    lifespan = None
    if client is None:
        import contextlib

        from vaquill_mcp import __version__
        from vaquill_mcp.client_identity import make_client_stamp
        from vaquill_mcp.config import get_api_key, get_base_url, get_timeout

        from vaquill_mcp.remote import _build_transport

        user_agent = f"vaquill-mcp/{__version__}"
        owned = httpx2.AsyncClient(
            base_url=get_base_url(),
            headers={
                "Authorization": f"Bearer {get_api_key()}",
                "User-Agent": user_agent,
            },
            event_hooks={"request": [make_client_stamp(user_agent)]},
            timeout=httpx2.Timeout(get_timeout(), connect=10.0),
            transport=_build_transport(),
        )
        client = owned

        @contextlib.asynccontextmanager
        async def lifespan(_server: FastMCP):  # type: ignore[no-redef]
            try:
                yield
            finally:
                await owned.aclose()

    # `icons` and `website_url` are what the OAuth consent screen renders: it
    # reads `icons[0]` and `website_url` off this object, so without them the
    # screen a user checks before granting access shows FastMCP's own logo.
    from mcp.types import Icon

    from vaquill_mcp.brand_assets import square_icon

    mcp = FastMCP(
        name="Vaquill Indian Regulatory",
        version=_package_version(),
        instructions=instructions_for(CORPUS),
        lifespan=lifespan,
        auth=auth,
        icons=[
            Icon(
                src="https://www.vaquill.ai/brand/lockup/vaquill-lockup-color-512w.png",
                mime_type="image/png",
            ),
            square_icon(),
        ],
        website_url="https://www.vaquill.ai",
    )
    register_regulatory_tools(mcp, client, costs)
    mcp.add_middleware(DeterministicToolOrder())
    mcp.add_middleware(ops_alerts.FailureAlerts())
    return mcp
