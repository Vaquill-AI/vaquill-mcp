"""The US tools that are not one route each: hand-written, so each does one job.

The OpenAPI provider publishes the 22 US tools that map one-to-one onto a route (the
allow-list `server.US_TOOL_ROUTES`). These 11 cover what one route cannot:

- one-or-many reads (`get_us_statute_section`, `get_us_case`, `get_us_opinion`,
  `get_session_law`, `get_us_bills`): one tool picks the single or the batch route by how
  many ids it is given, so a model never chooses between a tool and its `_batch` twin;
- `resolve_citations`: statute and case citations in one call, each routed to its resolver;
- `get_case_citations`: the citation graph from a case or from one opinion;
- `get_us_oral_argument`: one argument by id, or a list by court, docket or dates;
- `search_federal_rulemaking` and `get_rulemaking_record`: nine rulemaking routes behind two
  tools, with filters that never change meaning;
- `get_credit_usage`: balance, prices and recent spend, free.

Every tool is read-only. An API error is raised as a ToolError carrying the API's own message,
so a model sees why a call failed rather than a bare status code.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Annotated, Any, Literal

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import Tool
from pydantic import Field

from vaquill_mcp.schema_compact import compact_us_schema

#: Batch ceilings the API enforces; stated here so the schema refuses before a round trip.
_MAX_SECTIONS = 50
_MAX_CASES = 50
_MAX_SESSION_LAWS = 50
_MAX_BILLS = 50
_MAX_CITATIONS = 50  # the statute resolver's cap (unique citations)

US_TOOL_TITLES: dict[str, str] = {
    "get_us_statute_section": "Statute Section Record",
    "resolve_citations": "Resolve Citations",
    "get_us_case": "US Case Record",
    "get_us_opinion": "US Court Opinion",
    "get_case_citations": "Case Citation Graph",
    "get_us_oral_argument": "Oral Arguments",
    "get_session_law": "Session Law Record",
    "search_federal_rulemaking": "Search Federal Rulemaking",
    "get_rulemaking_record": "Rulemaking Record",
    "get_us_bills": "US Bills",
    "get_credit_usage": "Credit Balance, Prices and Usage",
}


def _annotations(name: str) -> dict[str, Any]:
    return {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
        "title": US_TOOL_TITLES[name],
    }


async def _call(
    client: httpx2.AsyncClient,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    unavailable: str | None = None,
) -> Any:
    """One API call; None-valued params are dropped and an error becomes a ToolError.

    `unavailable` is for a route the API may not serve yet, where a 404 or 405 means the
    route is missing (the route itself answers an unknown record with a 200).
    """
    clean = {k: v for k, v in (params or {}).items() if v is not None}
    response = await client.request(method, path, params=clean or None, json=json)
    if unavailable and response.status_code in (404, 405):
        raise ToolError(f"{response.status_code}: {unavailable}")
    if response.status_code >= 400:
        try:
            body = response.json()
            detail = body.get("detail") if isinstance(body, dict) else body
        except ValueError:
            body = None  # a proxy's HTML error page: no field to name
            detail = response.text[:500]
        raise ToolError(_with_next_step(response.status_code, detail, body, path))
    return response.json()


_NEXT_STEP = (
    ("/us/oral-arguments", "Find argument ids with get_us_oral_argument (filter by court_id and dates)."),
    ("/us/opinions", "Opinion ids (USOP_ and 20 hex) come from get_us_case."),
    ("/us/cases", "Case ids (USCASE_ and 20 hex) come from search_us_cases; for a citation call resolve_citations."),
    ("/us/courts", "Court ids come from list_us_courts."),
)


def _with_next_step(status: int, detail: Any, body: Any, path: str) -> str:
    """The API's message, the refused field when it names one, and the tool to call next."""
    text = f"{status}: {detail}"
    if status in (400, 404, 422):
        errors = body.get("errors") if isinstance(body, dict) else None
        if isinstance(errors, list) and errors:
            first = errors[0] if isinstance(errors[0], dict) else {}
            loc = [str(x) for x in first.get("loc", []) if x not in ("query", "body", "path")]
            if loc:
                text += f" Refused argument: {'.'.join(loc)}. {str(first.get('msg', ''))[:200]}"
        for prefix, hint in _NEXT_STEP:
            if prefix in path:
                return f"{text} {hint}"
    return text


# A case citation is `volume reporter page` ("410 U.S. 113", "550 F.3d 1203 (9th Cir. 2008)").
# Anything naming a code, a section sign or a statute reporter goes to the statute resolver.
_STATUTE_MARKERS = re.compile(
    r"§|U\.?\s?S\.?\s?C|C\.?\s?F\.?\s?R|\bStat\.|\bCode\b|\bCodes?\b|\bRev\.|\bAnn\.|\bComp\.|"
    r"\bILCS\b|\bRule\b|\bR\.\s|\bConst\b|\bart\.|\bch\.|\bTitle\b|\bP\.L\.|Pub\.\s*L",
    re.IGNORECASE,
)
# State codes cited with the title first ("21 NYCRR 1401.5", "9 V.S.A. 2453"). They have the shape of
# a case citation, so each code is named here.
_TITLE_FIRST_CODES = re.compile(
    r"^\s*\d{1,4}[A-Z]?\s+(?:"
    # administrative codes; "14 C.M.R. 3", with points and a whole page, is a military case
    r"NYCRR|N\.\s?Y\.\s?C\.\s?R\.\s?R\.|RCNY|R\.C\.N\.Y\.|CMR|C\.\s?M\.\s?R\.(?=\s+\d+\.\d)|"
    r"DCMR|D\.C\.M\.R\.|CCR|C\.C\.R\.|CSR|C\.S\.R\.|IAC|I\.A\.C\.|KAR|K\.A\.R\.|NCAC|N\.C\.A\.C\.|"
    r"AAC|A\.A\.C\.|TAC|T\.A\.C\.|VAC|NAC|N\.A\.C\.|"
    # statutes
    r"V\.?\s?S\.?\s?A\.?|Pa\.?\s?C\.?\s?S\.?(?:\s?A\.?)?|P\.\s?S\.|M\.?\s?R\.?\s?S\.?(?:\s?A\.?)?|"
    r"O\.\s?S\.|Del\.?\s?C\.|L\.?P\.?R\.?A\.?|V\.?I\.?C\.?|GCA|G\.C\.A\.|CMC"
    r")(?=\s)",
    re.IGNORECASE,
)
# Case reporters whose name holds a statute marker ("R. ", "Ch.", "Comp.", "U.S.C").
_MARKED_REPORTERS = re.compile(
    r"^\s*\d{1,4}\s+(?:B\.\s?R\.|C\.\s?M\.\s?R\.|U\.\s?S\.\s?C\.\s?M\.\s?A\.|"
    r"(?:Del|Johns|Paige|Barb|Sand|Edw|Hoff|Hopk|Tenn|N\.\s?C)\.?\s?Ch\.|"
    r"Cal\.\s?Comp\.\s?Cas(?:es|\.))\s+\d{1,6}\b",
    re.IGNORECASE,
)
# Westlaw and Lexis numbers ("2024 WL 5705908", "2003 Del. Ch. LEXIS 12"). They are longer than
# a page number and the court in a Lexis one can hold a statute marker.
_VENDOR_CITE = re.compile(
    r"^\s*(?:17|18|19|20)\d{2}\s+(?:W\.?\s?L\.?|[A-Z][A-Za-z0-9.&' ]{0,40}?\sLEXIS)\s+\d{1,8}\b",
    re.IGNORECASE,
)
# The court and year that close a case citation ("(Del. Ch. 2003)", "(D.P.R. 2015)"), which can
# hold a statute marker. One that names a code or a section is left in place.
_COURT_AND_YEAR = re.compile(
    r"\s*\((?![^()]*(?:§|U\.?\s?S\.?\s?C\.|C\.?\s?F\.?\s?R|\bCode|\bStat))[^()]*\b\d{4}\)\s*$",
    re.IGNORECASE,
)
# Courts also number their own decisions: with hyphens ("2013-Ohio-4484", "2015-NMSC-012"),
# or with the district in brackets ("2019 IL App (1st) 180123").
_CASE_SHAPE = re.compile(
    r"^\s*(?:"
    r"\d{1,4}\s+[A-Za-z][A-Za-z0-9.&' ]{0,30}?(?:\s\((?:1st|2d|3d|4th|5th)\))?\s+\d{1,6}\b"
    r"|(?:19|20)\d{2}-[A-Za-z]{2,8}-\d{1,6}\b"
    r")"
)


# State register citations, in the forms GET /us/registers/resolve reads ("49 TexReg 1234",
# "LR 50:123", "WSR 24-01-005", "N.Y. St. Reg. Jan. 3, 2024 at 5"). The Federal Register is
# deliberately absent. Checked first: "54 Pa.B. 123" otherwise looks like a case, and
# "51:5 Md. R. 123" like a statute.
_REGISTER_NAMES = (
    r"Tex\.? ?Reg|Texas Register|Pa\. ?B\.|Pa\.? ?Bull|PaB|N\. ?J\. ?R\.|NJR|N\. ?J\. ?Reg|"
    r"Ill\.? ?Reg|Illinois Register|Va\. ?R\.|Va\.? ?Reg|VAR|Md\.? ?R\.|Md\.? ?Reg|Ky\. ?R\.|"
    r"Ky\.? ?(?:Admin\.? )?Reg|Mo\.? ?Reg|Ok(?:la)?\.? ?Reg|Kan\.? ?Reg|SR|S\.R\.|Minn\.? ?Reg|"
    r"A\. ?A\. ?R\.|AAR|Ariz\.? ?Admin\.? ?Reg|DCR|D\. ?C\. ?R\.|D\. ?C\.? ?Reg|La\.? ?Reg|"
    r"SDR|S\. ?D\.? ?Reg|Com\.? ?Reg|N\. ?Mar\. ?I\. ?Reg"
)
_REGISTER_CITE = re.compile(
    r"^\s*(?:"
    # volume (or volume:issue), register name, page
    rf"[1-9]\d{{0,2}}(?::\d{{1,2}})? ?(?:{_REGISTER_NAMES})(?:\.|etin\.?|ister)?(?: ?Regs\.?)?,? \d"
    # Louisiana
    r"|LR [1-9]\d{0,2}: ?\d"
    # a whole Virginia or Maryland issue
    r"|(?:Va|Md)\.? ?R(?:eg)?\.? \d{1,3}:\d"
    # Washington filing number
    r"|(?:WSR|(?:Wash|Wn|WA St)\.? (?:St(?:ate|\.)? )?Reg(?:\.|ister)?),? \d{2}-\d{2}-\d{3}"
    # New York
    r"|(?:\d{4}-\d{2}-\d{2} |\d{1,3} )?(?:N\. ?Y\.|NY) ?(?:St(?:ate|\.)? )?Reg(?:\.|ister|\b)"
    r")",
    re.IGNORECASE,
)


def citation_kind(cite: str) -> Literal["statute", "case", "register"]:
    """Which resolver a citation goes to."""
    if _REGISTER_CITE.match(cite):
        return "register"
    if _TITLE_FIRST_CODES.match(cite):
        return "statute"
    if _MARKED_REPORTERS.match(cite) or _VENDOR_CITE.match(cite):
        return "case"
    if _STATUTE_MARKERS.search(_COURT_AND_YEAR.sub("", cite)):
        return "statute"
    return "case" if _CASE_SHAPE.match(cite) else "statute"


_RIN = re.compile(r"^\d{4}[- ][A-Z]{2}\d{2}$", re.IGNORECASE)
# Starts like a RIN (four digits, then letters) but is not one: `2060-AV1`, `2060AV16`,
# `2060-A16`. Sent on, it would be read as a docket id and 404, so it is refused here.
_RIN_LIKE = re.compile(r"^\d{4}[- ]?[A-Z]", re.IGNORECASE)
_CASE_ID = re.compile(r"^USCASE_[0-9A-F]{20}$")
_RULEMAKING_COMMITTEES = Literal[
    "Standing", "Appellate", "Bankruptcy", "Civil", "Criminal", "Evidence", "General"
]
_RULE_SETS = Literal["FRCP", "FRAP", "FRBP", "FRCRP", "FRE"]
_COMMITTEE_DOC_TYPES = Literal[
    "meeting_minutes",
    "agenda_books",
    "committee_reports",
    "rules_packages",
    "preliminary_drafts",
    "superseded_pamphlets",
    "rules_comments",
    "rules_suggestions",
    "fjc_studies",
    "past_members",
    "special_projects",
    "style_resources",
    "transcripts_testimony",
    "rules_comments_archive",
]


def rulemaking_id_kind(record_id: str) -> str:
    """What a rulemaking id names, from its format alone."""
    if _RIN.match(record_id):
        return "rin"
    if _RIN_LIKE.match(record_id):
        return "bad_rin"
    if record_id.upper().startswith("CFR_"):
        return "cfr_section"
    if record_id.startswith("rcr_"):
        return "committee_record"
    if record_id.startswith("SREGISTER_"):
        return "register_item"
    return "docket"


_MAX_REGISTER_ITEMS = 20  # the API's batch bound
# The API returns up to 1,000,000 body characters per batch, far past an agent's context.
_REGISTER_BATCH_BODY_CHARS = 120_000


def cap_register_bodies(payload: Any) -> Any:
    """Share the body budget across a batch: short notices stay whole, long ones split the rest."""
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return payload
    with_body = sorted(
        (i for i in items if isinstance(i, dict) and isinstance(i.get("body"), str)),
        key=lambda i: len(i["body"]),
    )
    left = _REGISTER_BATCH_BODY_CHARS
    for n, item in enumerate(with_body):
        share = left // (len(with_body) - n)
        body = item["body"]
        if len(body) > share:
            item["body"] = body[:share]
            item["bodyTruncated"] = True
            item["bodyNote"] = (
                f"First {share} of {len(body)} characters. For the full text call "
                f"get_rulemaking_record with record_id '{item.get('actId')}' alone."
            )
        left -= len(item["body"])
    return payload


_REGISTER_RESOLVE_UNAVAILABLE = (
    "State register citation lookup is not available on this API yet. Nothing was looked "
    "up. Use search_state_registers with registerCite (the printed cite), or with state, "
    "volume and page."
)
_REGISTER_BATCH_UNAVAILABLE = (
    "Reading several register notices in one call is not available on this API yet. "
    "Call get_rulemaking_record once per SREGISTER_ id."
)

#: The route whose pricing row stands for each hand-written tool (its one-record read, or the
#: route it calls first). `server.hand_written_costs` turns these into the same "Cost: ..."
#: line the generated tools carry; a merged tool that also reaches a dearer route says so.
US_TOOL_PRICED_ROUTES: dict[str, str] = {
    "get_us_statute_section": "/api/v1/us/statutes/section/{act_id}",
    "resolve_citations": "/api/v1/us/statutes/resolve",
    "get_us_case": "/api/v1/us/cases/{case_id}",
    "get_us_opinion": "/api/v1/us/opinions/{opinion_id}",
    "get_case_citations": "/api/v1/us/cases/{case_id}/citations",
    "get_us_oral_argument": "/api/v1/us/oral-arguments/{argument_id}",
    "get_session_law": "/api/v1/us/session-laws/{session_law_id}",
    "search_federal_rulemaking": "/api/v1/us/rulemaking/dockets/list",
    "get_rulemaking_record": "/api/v1/us/rulemaking/dockets/{docket_id}",
    "get_us_bills": "/api/v1/us/bills/{bill_id}",
    "get_credit_usage": "/api/v1/credits/balance",
}


def register_us_tools(
    mcp: FastMCP,
    client: httpx2.AsyncClient,
    existing: set[str],
    costs: dict[str, str] | None = None,
    price_map: Callable[[list[dict]], dict[str, str]] | None = None,
) -> None:
    """Add the hand-written US tools. A name the document already publishes is left to it.

    `costs` maps a tool name to its injected cost line (see `US_TOOL_PRICED_ROUTES`).
    `price_map` turns the live pricing rows into one price per tool for `get_credit_usage`
    (`server.tool_price_map`); without it the raw pricing matrix is returned.
    """
    costs = costs or {}

    def tool(name: str, description: str):
        if name in existing:
            return lambda fn: fn

        def register(fn):
            cost = costs.get(name)
            made = Tool.from_function(
                fn,
                name=name,
                title=US_TOOL_TITLES[name],
                # A text that already says "Free." does not get the line twice.
                description=(
                    f"{description} {cost}"
                    if cost and cost not in description
                    else description
                ),
                annotations=_annotations(name),
            )
            # Same compaction as the generated US tools, so one budget covers the catalogue.
            mcp.add_tool(
                made.model_copy(
                    update={"parameters": compact_us_schema(name, made.parameters)}
                )
            )
            return fn

        return register

    @tool(
        "get_us_statute_section",
        "Metadata for one or more US law sections by act_id: citation, title, status, "
        "dates, source link and hierarchy. Text: get_us_statute_section_text.",
    )
    async def get_us_statute_section(
        act_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_SECTIONS,
                description="act_ids from a search or resolve result, e.g. 'USC_T42_S1983'.",
            ),
        ],
    ) -> Any:
        if len(act_ids) == 1:
            return await _call(
                client, "GET", f"/api/v1/us/statutes/section/{act_ids[0]}"
            )
        return await _call(
            client, "POST", "/api/v1/us/statutes/sections", json={"actIds": act_ids}
        )

    @tool(
        "resolve_citations",
        "Resolve statute, regulation, case and state register citations, one per entry "
        "('42 U.S.C. 1983', 'Cal. Civ. Code 1714', '410 U.S. 113', '49 TexReg 1234'), up to "
        "50 of at most 200 characters; each answer says whether it resolved. A register "
        "citation returns the matching notices, billed only when one is found. "
        "For running text use extract_citations.",
    )
    async def resolve_citations(
        citations: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_CITATIONS,
                description="One citation per entry, as written.",
            ),
        ],
        state: Annotated[
            str | None,
            Field(
                description="Two-letter state for statute citations that omit it, e.g. 'CA'."
            ),
        ] = None,
    ) -> Any:
        statutes = [c for c in citations if citation_kind(c) == "statute"]
        cases = [c for c in citations if citation_kind(c) == "case"]
        registers = [c for c in citations if citation_kind(c) == "register"]
        out: dict[str, Any] = {}
        if statutes:
            out["statutes"] = await _call(
                client,
                "POST",
                "/api/v1/us/statutes/resolve",
                json={"citations": statutes, "state": state},
            )
        if cases:
            out["cases"] = await _call(
                client, "POST", "/api/v1/us/cases/resolve", json={"citations": cases}
            )
        if registers:
            # The API takes one register citation per call.
            try:
                out["registers"] = [
                    await _call(
                        client,
                        "GET",
                        "/api/v1/us/registers/resolve",
                        params={"citation": c},
                        unavailable=_REGISTER_RESOLVE_UNAVAILABLE,
                    )
                    for c in registers
                ]
            except ToolError as exc:
                if not out:
                    raise
                # The other answers are already billed, so they are still returned.
                out["registers"] = {"citations": registers, "error": str(exc)}
        return out

    @tool(
        "get_us_case",
        "One or more US court cases by case_id: name, court, date, citations, judges, "
        "precedential status and the ids of its opinions. Read an opinion's text with "
        "get_us_opinion.",
    )
    async def get_us_case(
        case_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_CASES,
                # Published text: schema_compact._US_PARAM_TEXT (format and an example).
                description="caseIds from search_us_cases or resolve_citations.",
            ),
        ],
    ) -> Any:
        bad = [c for c in case_ids if not _CASE_ID.match(c)]
        if bad:
            raise ToolError(
                f"Not a caseId: {bad[:3]}. A caseId is `USCASE_` and 20 uppercase hex "
                "characters, taken from search_us_cases or resolve_citations; for a "
                "citation such as '410 U.S. 113' call resolve_citations."
            )
        if len(case_ids) == 1:
            return await _call(client, "GET", f"/api/v1/us/cases/{case_ids[0]}")
        return await _call(
            client, "POST", "/api/v1/us/cases/batch", json={"caseIds": case_ids}
        )

    @tool(
        "get_us_opinion",
        "The text of one or more court opinions (majority, concurrence, dissent) by opinion_id, "
        "from a case record (get_us_case lists them).",
    )
    async def get_us_opinion(
        opinion_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_CASES,
                description="opinion_ids from get_us_case.",
            ),
        ],
        format: Annotated[  # noqa: A002 - the API names it `format`
            Literal["text", "html"],
            Field(description="text is shorter; html marks citations with case ids."),
        ] = "text",
    ) -> Any:
        if len(opinion_ids) == 1:
            return await _call(
                client,
                "GET",
                f"/api/v1/us/opinions/{opinion_ids[0]}",
                params={"format": format},
            )
        return await _call(
            client,
            "POST",
            "/api/v1/us/opinions/batch",
            json={"opinionIds": opinion_ids, "format": format},
        )

    @tool(
        "get_case_citations",
        "Citation graph of a court decision: the decisions it cites (direction 'cites') or that "
        "cite it ('cited_by'). Give case_id for the whole case, or opinion_id for one opinion."
        " How courts describe the case: get_case_parentheticals.",
    )
    async def get_case_citations(
        case_id: Annotated[str | None, Field(description="A case_id.")] = None,
        opinion_id: Annotated[
            str | None, Field(description="An opinion_id, instead of case_id.")
        ] = None,
        direction: Annotated[
            Literal["cited_by", "cites"],
            Field(
                description="'cited_by': later decisions citing it. 'cites': what it cites."
            ),
        ] = "cited_by",
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Any:
        if bool(case_id) == bool(opinion_id):
            raise ToolError("Give exactly one of case_id or opinion_id.")
        path = (
            f"/api/v1/us/cases/{case_id}/citations"
            if case_id
            else f"/api/v1/us/opinions/{opinion_id}/citations"
        )
        return await _call(
            client,
            "GET",
            path,
            params={"direction": direction, "limit": limit, "offset": offset},
        )

    @tool(
        "get_us_oral_argument",
        "Oral argument records of US appellate courts: one by argument_id, or a list filtered "
        "by court, docket and date. Records carry the case, date, judges and duration. The"
        " decision itself: get_us_case.",
    )
    async def get_us_oral_argument(
        argument_id: Annotated[
            str | None, Field(description="Read this one argument.")
        ] = None,
        court_id: Annotated[
            str | None, Field(description="Court id from list_us_courts.")
        ] = None,
        docket_id: Annotated[
            str | None, Field(description="Docket id from a case record.")
        ] = None,
        date_from: Annotated[str | None, Field(description="YYYY-MM-DD.")] = None,
        date_to: Annotated[str | None, Field(description="YYYY-MM-DD.")] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Any:
        if argument_id:
            return await _call(
                client, "GET", f"/api/v1/us/oral-arguments/{argument_id}"
            )
        return await _call(
            client,
            "GET",
            "/api/v1/us/oral-arguments/list",
            params={
                "courtId": court_id,
                "docketId": docket_id,
                "dateFrom": date_from,
                "dateTo": date_to,
                "limit": limit,
                "offset": offset,
            },
        )

    @tool(
        "get_session_law",
        "One or more state or federal session laws (acts as enacted) by session_law_id: "
        "number, title, dates, sponsors and the code sections it changed. Read the text with "
        "get_session_law_body.",
    )
    async def get_session_law(
        session_law_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_SESSION_LAWS,
                description="session_law_ids from list_session_laws or search_session_laws.",
            ),
        ],
        include_versions: Annotated[
            bool,
            Field(description="Also list the act's text versions (one id only)."),
        ] = False,
    ) -> Any:
        if len(session_law_ids) > 1:
            if include_versions:
                raise ToolError("include_versions takes one session_law_id.")
            return await _call(
                client,
                "POST",
                "/api/v1/us/session-laws/batch",
                json={"ids": session_law_ids},
            )
        sid = session_law_ids[0]
        record = await _call(client, "GET", f"/api/v1/us/session-laws/{sid}")
        if include_versions:
            record = {
                "record": record,
                "versions": await _call(
                    client, "GET", f"/api/v1/us/session-laws/{sid}/versions"
                ),
            }
        return record

    @tool(
        "search_federal_rulemaking",
        "Federal rulemaking: agency dockets by agency, RIN, type or date; the Federal "
        "Register documents on one CFR part (cfr_title, cfr_part, years); federal court "
        "rules committee records; mode 'lsa' for the List of CFR Sections Affected "
        "(cfr_title, cfr_part, section, months, change_type); mode 'coverage' for what is "
        "held per source and how fresh (free). A page that has more says nextCursor; pass "
        "it back as cursor with the same filters. Open one record with "
        "get_rulemaking_record.",
    )
    async def search_federal_rulemaking(
        agency_id: Annotated[
            str | None, Field(description="Agency acronym, e.g. 'EPA'.")
        ] = None,
        rin: Annotated[
            str | None, Field(description="RIN `NNNN-XXNN`, e.g. `2060-AV16`.")
        ] = None,
        docket_type: Annotated[
            Literal["Rulemaking", "Nonrulemaking"] | None,
            Field(description="Docket type."),
        ] = None,
        has_rin: Annotated[
            bool | None,
            Field(description="Dockets: true only those with a RIN, false only without."),
        ] = None,
        modified_since: Annotated[str | None, Field(description="YYYY-MM-DD.")] = None,
        modified_until: Annotated[str | None, Field(description="YYYY-MM-DD.")] = None,
        cfr_title: Annotated[
            int | None,
            Field(
                ge=1,
                le=50,
                description="CFR title: its Federal Register documents, or mode 'lsa'.",
            ),
        ] = None,
        cfr_part: Annotated[
            str | None, Field(description="CFR part, with cfr_title.")
        ] = None,
        years: Annotated[
            int | None,
            Field(
                ge=1,
                le=12,
                description="CFR part: calendar years of Federal Register documents.",
            ),
        ] = None,
        committee: Annotated[
            _RULEMAKING_COMMITTEES | None,
            Field(description="Judicial Conference committee."),
        ] = None,
        rule_set: Annotated[
            _RULE_SETS | None, Field(description="Federal rule set.")
        ] = None,
        rule: Annotated[
            str | None, Field(description="Rule number, e.g. `26`; needs rule_set.")
        ] = None,
        doc_type: Annotated[
            _COMMITTEE_DOC_TYPES | None, Field(description="Committee record type.")
        ] = None,
        year: Annotated[
            int | None, Field(ge=1900, le=2100, description="Committee record year.")
        ] = None,
        docket_id: Annotated[
            str | None,
            Field(description="Committee records filed in this Regulations.gov docket."),
        ] = None,
        mode: Annotated[
            Literal["search", "lsa", "coverage"],
            Field(
                description="search (default), lsa (cfr_title and cfr_part needed), "
                "or coverage."
            ),
        ] = "search",
        section: Annotated[
            str | None, Field(description="Mode lsa: CFR section, e.g. `314.93`.")
        ] = None,
        from_month: Annotated[
            str | None, Field(description="Mode lsa: first LSA month, YYYY-MM.")
        ] = None,
        to_month: Annotated[
            str | None, Field(description="Mode lsa: last LSA month, YYYY-MM.")
        ] = None,
        change_type: Annotated[
            str | None,
            Field(description="Mode lsa: amended, added, revised, removed, redesignated."),
        ] = None,
        include_agencies: Annotated[
            bool,
            Field(description="Mode coverage: add every agency with its filter ids."),
        ] = False,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        cursor: Annotated[
            str | None, Field(description="nextCursor from a previous page.")
        ] = None,
    ) -> Any:
        given = {
            name
            for name, value in {
                "agency_id": agency_id,
                "rin": rin,
                "docket_type": docket_type,
                "has_rin": has_rin,
                "modified_since": modified_since,
                "modified_until": modified_until,
                "cfr_title": cfr_title,
                "cfr_part": cfr_part,
                "years": years,
                "committee": committee,
                "rule_set": rule_set,
                "rule": rule,
                "doc_type": doc_type,
                "year": year,
                "docket_id": docket_id,
                "section": section,
                "from_month": from_month,
                "to_month": to_month,
                "change_type": change_type,
                "include_agencies": include_agencies or None,
                "cursor": cursor,
            }.items()
            if value is not None
        }

        def only(path: str, allowed: set[str]) -> None:
            stray = sorted(given - allowed)
            if stray:
                raise ToolError(
                    f"{', '.join(stray)} do not apply to {path}; the call would ignore "
                    "them. Remove them or search the path they belong to."
                )

        if (cfr_title is None) != (cfr_part is None):
            raise ToolError("cfr_title and cfr_part go together.")
        if mode == "coverage":
            only("mode coverage", {"include_agencies"})
            return await _call(
                client,
                "GET",
                "/api/v1/us/rulemaking/coverage",
                params={"include": "agencies" if include_agencies else None},
            )
        if mode == "lsa":
            if cfr_title is None:
                raise ToolError("Mode lsa needs cfr_title and cfr_part.")
            only(
                "mode lsa",
                {
                    "cfr_title",
                    "cfr_part",
                    "section",
                    "from_month",
                    "to_month",
                    "change_type",
                    "cursor",
                },
            )
            return await _call(
                client,
                "GET",
                "/api/v1/us/rulemaking/lsa",
                params={
                    "cfrTitle": cfr_title,
                    "cfrPart": cfr_part,
                    "section": section,
                    "fromMonth": from_month,
                    "toMonth": to_month,
                    "changeType": change_type,
                    "limit": limit,
                    "cursor": cursor,
                },
            )
        committee_filters = {"committee", "rule_set", "rule", "doc_type", "year", "docket_id"}
        if cfr_title is not None and given & committee_filters:
            raise ToolError(
                "Search a CFR part or committee records, not both in one call."
            )
        if cfr_title is not None:
            only("a CFR part", {"cfr_title", "cfr_part", "years", "cursor"})
            return await _call(
                client,
                "GET",
                f"/api/v1/us/statutes/part/{cfr_title}/{cfr_part}/rulemaking",
                params={"years": years, "limit": limit, "cursor": cursor},
            )
        if given & committee_filters:
            only("committee records", committee_filters | {"cursor"})
            return await _call(
                client,
                "GET",
                "/api/v1/us/rulemaking/committee-records/list",
                params={
                    "committee": committee,
                    "ruleSet": rule_set,
                    "rule": rule,
                    "docType": doc_type,
                    "year": year,
                    "docketId": docket_id,
                    "limit": limit,
                    "cursor": cursor,
                },
            )
        only(
            "dockets",
            {
                "agency_id",
                "rin",
                "docket_type",
                "has_rin",
                "modified_since",
                "modified_until",
                "cursor",
            },
        )
        return await _call(
            client,
            "GET",
            "/api/v1/us/rulemaking/dockets/list",
            params={
                "agencyId": agency_id,
                "rin": rin,
                "docketType": docket_type,
                "hasRin": has_rin,
                "modifiedSince": modified_since,
                "modifiedUntil": modified_until,
                "limit": limit,
                "cursor": cursor,
            },
        )

    @tool(
        "get_rulemaking_record",
        "Open one rulemaking record; the id picks it: docket id, RIN ('2060-AV16'), "
        "CFR section actId, committee record ('rcr_...') or state register item "
        "('SREGISTER_...'). A list of up to 20 SREGISTER_ ids reads those notices in one "
        "call, billed per notice returned; ids in notReturned did not fit, ask again. Long "
        "texts in a list are cut and marked bodyTruncated. A RIN "
        "with no Unified Agenda entry answers not found, a normal result. A notice's "
        "relatedNotices give volume, issue, issueDatePrecision and filingDate; "
        "details.attachmentsReadByOcr counts scanned attachments read by OCR.",
    )
    async def get_rulemaking_record(
        record_id: Annotated[
            str | list[str],
            Field(description="Id from a search result, or up to 20 SREGISTER_ ids."),
        ],
        include_documents: Annotated[
            bool, Field(description="Dockets: list documents.")
        ] = False,
        include_agenda: Annotated[
            bool, Field(description="RINs: agenda history.")
        ] = False,
        document_type: Annotated[
            Literal[
                "Notice", "Rule", "Proposed Rule", "Supporting & Related Material", "Other"
            ]
            | None,
            Field(description="With include_documents: Regulations.gov document type."),
        ] = None,
        open_for_comment: Annotated[
            bool | None,
            Field(description="With include_documents: true only open comment periods."),
        ] = None,
        posted_from: Annotated[
            str | None,
            Field(description="With include_documents: posted at or after, ISO-8601."),
        ] = None,
        posted_to: Annotated[
            str | None,
            Field(description="With include_documents: posted before, ISO-8601."),
        ] = None,
        agenda_from: Annotated[
            str | None,
            Field(description="With include_agenda: oldest edition, YYYYMM."),
        ] = None,
        agenda_to: Annotated[
            str | None,
            Field(description="With include_agenda: newest edition, YYYYMM."),
        ] = None,
        limit: Annotated[
            int | None,
            Field(
                ge=1,
                le=100,
                description="Page size of the documents or agenda list.",
            ),
        ] = None,
        cursor: Annotated[
            str | None,
            Field(description="nextCursor of the documents or agenda list."),
        ] = None,
        page_from: Annotated[
            int | None,
            Field(
                ge=1,
                le=100000,
                description="Committee record: first text page; follow nextPage.",
            ),
        ] = None,
        page_limit: Annotated[
            int | None,
            Field(ge=1, le=200, description="Committee record: pages per call."),
        ] = None,
    ) -> Any:
        doc_filters = {
            "document_type": document_type,
            "open_for_comment": open_for_comment,
            "posted_from": posted_from,
            "posted_to": posted_to,
        }
        agenda_filters = {"agenda_from": agenda_from, "agenda_to": agenda_to}
        paging = {"limit": limit, "cursor": cursor}
        page_args = {"page_from": page_from, "page_limit": page_limit}

        def refuse_unused(args: dict[str, Any], why: str) -> None:
            stray = sorted(k for k, v in args.items() if v is not None)
            if stray:
                raise ToolError(f"{', '.join(stray)} {why}; the call would ignore them.")

        ids = [record_id] if isinstance(record_id, str) else record_id
        if not ids:
            raise ToolError("Give at least one record_id.")
        if len(ids) > 1:
            if len(ids) > _MAX_REGISTER_ITEMS or any(
                rulemaking_id_kind(i) != "register_item" for i in ids
            ):
                raise ToolError(
                    f"A list takes up to {_MAX_REGISTER_ITEMS} state register item ids "
                    "(SREGISTER_...). Open any other record one id at a time."
                )
            batch = await _call(
                client,
                "POST",
                "/api/v1/us/registers/items/batch",
                json={"actIds": ids},
                unavailable=_REGISTER_BATCH_UNAVAILABLE,
            )
            return cap_register_bodies(batch)
        record_id = ids[0]
        kind = rulemaking_id_kind(record_id)
        if kind != "committee_record":
            refuse_unused(page_args, "only apply to a committee record ('rcr_...')")
        if kind != "rin":
            refuse_unused(agenda_filters, "only apply to a RIN with include_agenda")
        if kind not in ("rin", "docket"):
            refuse_unused(paging, "only apply to include_documents or include_agenda")
        if kind != "docket":
            refuse_unused(doc_filters, "only apply to a docket with include_documents")
        if kind == "docket" and not include_documents:
            refuse_unused({**doc_filters, **paging}, "need include_documents")
        if kind == "rin" and not include_agenda:
            refuse_unused({**agenda_filters, **paging}, "need include_agenda")
        if citation_kind(record_id) == "register":
            raise ToolError(
                f"{record_id!r} is a citation, not an id. Call resolve_citations with it."
            )
        if kind == "bad_rin":
            raise ToolError(
                f"{record_id!r} is not a RIN. A RIN is four digits, a dash, two letters and "
                "two digits, e.g. 2060-AV16."
            )
        if kind == "rin":
            record_id = record_id.upper().replace(" ", "-")
            out: Any = await _call(
                client, "GET", f"/api/v1/us/rulemaking/rins/{record_id}"
            )
            if include_agenda:
                out = {
                    "rin": out,
                    "agenda": await _call(
                        client,
                        "GET",
                        f"/api/v1/us/rulemaking/rins/{record_id}/agenda",
                        params={
                            "from": agenda_from,
                            "to": agenda_to,
                            "limit": limit,
                            "cursor": cursor,
                        },
                    ),
                }
            return out
        if kind == "cfr_section":
            return await _call(
                client, "GET", f"/api/v1/us/statutes/section/{record_id}/rulemaking"
            )
        if kind == "committee_record":
            return await _call(
                client,
                "GET",
                f"/api/v1/us/rulemaking/committee-records/{record_id}",
                params={"pageFrom": page_from, "pageLimit": page_limit},
            )
        if kind == "register_item":
            return await _call(client, "GET", f"/api/v1/us/registers/items/{record_id}")
        out = await _call(client, "GET", f"/api/v1/us/rulemaking/dockets/{record_id}")
        if include_documents:
            out = {
                "docket": out,
                "documents": await _call(
                    client,
                    "GET",
                    f"/api/v1/us/rulemaking/dockets/{record_id}/documents",
                    params={
                        "documentType": document_type,
                        "openForComment": open_for_comment,
                        "postedFrom": posted_from,
                        "postedTo": posted_to,
                        "limit": limit,
                        "cursor": cursor,
                    },
                ),
            }
        return out

    @tool(
        "get_us_bills",
        "One or more bills by bill_id: status, sponsors, subjects, enactment links. "
        "For one bill, include adds actions, votes or versions, text returns the text "
        "and compare_to diffs versions.",
    )
    async def get_us_bills(
        bill_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=_MAX_BILLS,
                description="bill_ids from search_us_bills.",
            ),
        ],
        text: Annotated[
            bool, Field(description="Return the bill text (one bill).")
        ] = False,
        version: Annotated[
            str | None, Field(description="Text version code; default the latest.")
        ] = None,
        compare_to: Annotated[
            str | None, Field(description="Version to diff against (one bill).")
        ] = None,
        cursor: Annotated[
            str | None, Field(description="Next page of the text.")
        ] = None,
        include: Annotated[
            list[Literal["actions", "votes", "versions"]] | None,
            Field(description="Extra blocks for one bill; each adds to the price."),
        ] = None,
    ) -> Any:
        single = len(bill_ids) == 1
        if not single and (text or compare_to or include):
            raise ToolError("text, compare_to and include take one bill_id.")
        if not single:
            return await _call(
                client, "POST", "/api/v1/us/bills/batch", json={"ids": bill_ids}
            )
        bid = bill_ids[0]
        if text or compare_to:
            return await _call(
                client,
                "GET",
                f"/api/v1/us/bills/{bid}/body",
                params={"version": version, "compareTo": compare_to, "cursor": cursor},
            )
        return await _call(
            client,
            "GET",
            f"/api/v1/us/bills/{bid}",
            params={"include": ",".join(include) if include else None},
        )

    @tool(
        "get_credit_usage",
        "Free. The signed-in account's credit balance, what expires next, the credit price of "
        "each tool, and what was spent over the last `days` days, per tool and per day.",
    )
    async def get_credit_usage(
        days: Annotated[
            int, Field(ge=1, le=90, description="Spend window in days.")
        ] = 30,
    ) -> Any:
        balance = await _call(
            client, "GET", "/api/v1/credits/balance", params={"usageDays": days}
        )
        pricing = await _call(client, "GET", "/api/v1/api-credits/pricing")
        # One short price per tool (the matrix itself is about 65 KB of endpoint prose).
        # An empty map (rows the tools cannot be matched to) falls back to the matrix,
        # so the answer never loses the prices.
        rows = pricing.get("costs") if isinstance(pricing, dict) else None
        per_tool = price_map(rows) if price_map and isinstance(rows, list) else {}
        out = {
            "creditsRemaining": balance.get("creditsRemaining"),
            "usdRemaining": balance.get("usdRemaining"),
            "nextExpiry": balance.get("nextExpiry"),
            "plan": balance.get("plan"),
            "prices": per_tool or pricing,
        }
        if per_tool and isinstance(pricing, dict) and "dollarPerCredit" in pricing:
            out["dollarPerCredit"] = pricing["dollarPerCredit"]
        if balance.get("usage") is not None:
            out["usage"] = balance["usage"]
        return out
