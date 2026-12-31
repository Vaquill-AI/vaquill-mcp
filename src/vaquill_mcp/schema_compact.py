"""Compact the generated US input schemas (2026-12-07, the 35-tool catalogue).

`schema_slim` rewrote parameter prose and kept every enum, so the US catalogue still carried
~140k characters of definitions, almost all of it in input schemas: `search_us_statutes.source`
alone was a 9k enum of document types, `fields` a 6k enum of response keys. A definition is
resident in the model's context on every turn, and vendors put the useful ceiling for a whole
catalogue in the tens of thousands of tokens, so the US tools are compacted further here:

- a parameter in `_US_HIDDEN` is not published (the route still accepts it);
- an enum longer than `_MAX_ENUM` is dropped; the type stays and the API still validates the
  value, answering a wrong one with a 422 that lists the accepted values;
- `anyOf: [X, {"type": "null"}]` becomes `X` (optional is already said by `required`), and
  "a string or a list of strings" becomes a list of strings (the API accepts both);
- numeric bounds are dropped except on a page size (`limit`), and a `false` default is
  dropped (a boolean's default is false unless said otherwise);
- `examples`, `title`, a `null` default, `pattern`, `format` and string length bounds are dropped (the
  API still validates them);
- `cursor`, `limit`, `offset`, `page`, `dateFrom` and `dateTo` get one short line;
- a description is cut to its first sentence and at most `_MAX_DESC` characters.

Applied to the US tools and, since India 0.10.0, to the curated India tools.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

_MAX_ENUM = 24
_MAX_DESC = 80

#: Parameters a model never needs to choose. The REST route keeps all of them.
_US_HIDDEN: dict[str, frozenset[str]] = {
    "search_us_statutes": frozenset(
        {
            "fields", "excerptChars", "layout", "includePinpoint", "documentType", "article",
            "publishedFrom", "publishedTo", "changedSince", "includeBody", "source",
            "authority", "agency",
            # `offset` and `nextOffset` page every mode; the two together are a 422.
            "cursor",
        }
    ),
    "count_statute_sections": frozenset({"fields", "article", "actStatus"}),
    "list_statute_divisions": frozenset({"actStatus"}),
    "search_session_laws": frozenset(
        {"fields", "series", "includeUnverified", "offset", "instrumentType", "state"}
    ),
    "list_session_laws": frozenset(
        {
            "fields", "series", "instrumentType", "textStatus", "enactmentOutcome",
            "updatedSince", "isLaw",
        }
    ),
    # `states` is the same filter as `state`; every other API filter is published.
    "search_state_registers": frozenset({"fields", "states"}),
    "search_local_law": frozenset(
        {"excerptChars", "placeType", "changedSince", "includeBody", "offset", "groupBy"}
    ),
    "search_legislative_history": frozenset(
        {"includeNonCanonical", "updatedSince", "groupBy", "includeText", "jurisdiction"}
    ),
    "search_us_cases": frozenset({"offset", "passages", "courtSystem", "docketNumber"}),
    "get_us_statute_section_text": frozenset({"structured"}),
    "get_session_law_body": frozenset({"startChar", "expectTextSha256", "includeUnverified"}),
    "get_section_changes": frozenset({"sinceId", "beforeId", "order"}),
    "list_us_courts": frozenset({"isActive", "system"}),
    "get_section_dossier": frozenset({"bodyFormat"}),
    "search_us_bills": frozenset({"updatedSince", "offset", "jurisdiction", "sponsorId"}),
    "extract_citations": frozenset({"resolve"}),
}  # fmt: skip

_ACT_ID = "Section id (actId), e.g. `USC_T42_C21_S1983`."
#: Curated parameter text where the API's first sentence would be cut mid-thought.
_US_PARAM_TEXT: dict[tuple[str, str], str] = {
    (
        "search_legislative_history",
        "sources",
    ): (
        "Source codes to search. Leave empty for every served source; an unserved code is "
        "refused with the list of served ones."
    ),
    ("search_legislative_history", "limit"): "Rows per page (default 20). Use 10 or less.",
    ("search_legislative_history", "matchType"): (
        "`words` (default, any word) or `boolean`: AND, OR, NOT, parentheses, quoted "
        "phrases; no wildcards or proximity. Needs query."
    ),
    (
        "get_legislative_history_document",
        "passageLimit",
    ): "Passages per call (default 50). Use 10 for a first look, then page with passageCursor.",
    (
        "count_statute_sections",
        "query",
    ): "A Boolean expression to count (matchType `boolean`).",
    (
        "extract_citations",
        "state",
    ): "Two-letter state of the document, for citations naming no jurisdiction.",
    ("get_section_changes", "act_id"): _ACT_ID,
    ("get_section_cross_state", "act_id"): _ACT_ID,
    ("get_us_statute_section_text", "act_id"): _ACT_ID,
    ("get_section_dossier", "act_id"): _ACT_ID,
    ("get_us_case", "case_ids"): (
        "caseIds from search_us_cases or resolve_citations: `USCASE_` and 20 uppercase hex, "
        "e.g. `USCASE_1C4EE9310C9D69E89F2E`."
    ),
    (
        "get_section_dossier",
        "include",
    ): "Parts to return (section, body, definitions, changes, citedBy, cases...).",
    (
        "get_session_law_body",
        "session_law_id",
    ): "Session law id, e.g. `SSL_MN_2025R_G_Y2025_C1`.",
    (
        "get_session_law_body",
        "version",
    ): "A `version` from the law's versions, instead of the current text.",
    (
        "list_law_sources",
        "state",
    ): "Only this jurisdiction: a two-letter code or `federal`.",
    ("list_session_laws", "jurisdiction"): (
        "Two-letter code of one state, or `dc`, `pr`, `gu`, `vi`, `as`, `mp`; never `federal` "
        "or `us`."
    ),
    (
        "list_session_laws",
        "order",
    ): "`asc` (default) oldest session first; `desc` newest first.",
    (
        "list_session_laws",
        "session",
    ): "Session code as session.code reports it, e.g. `2025R`.",
    (
        "list_session_laws",
        "effectiveFrom",
    ): "Effective on or after this date (YYYY-MM-DD).",
    ("list_session_laws", "hasText"): "true: only laws whose text is served.",
    ("list_session_laws", "q"): "Title or bill number contains this text.",
    ("list_statute_divisions", "state"): "Two-letter code; required for state corpora.",
    (
        "list_statute_divisions",
        "excludeRepealed",
    ): "Leave out repealed, superseded or renumbered sections.",
    ("list_us_courts", "q"): "Words of the court's name or abbreviation, e.g. `ninth`.",
    (
        "list_us_courts",
        "include",
    ): "`coverage`: what we hold per court; `coverage.years`: per year.",
    (
        "search_local_law",
        "citesStatute",
    ): "Only sections citing these statute section ids (1 to 20).",
    (
        "search_local_law",
        "matchType",
    ): "`all` words (default), `any`, `phrase` or `boolean`.",
    (
        "search_session_laws",
        "approvedFrom",
    ): "Approved on or after this date (YYYY-MM-DD).",
    (
        "search_session_laws",
        "jurisdiction",
    ): "Two-letter state code, `dc`, `pr` or another territory.",
    (
        "search_session_laws",
        "query",
    ): (
        "Words, a quoted phrase, a citation, a code section or a bill number; with queryMode "
        "`boolean`, an expression."
    ),
    ("search_session_laws", "queryMode"): (
        "`keyword` (default) or `boolean`: AND, OR, NOT, parentheses, quoted phrases, "
        "`licens*`, `a /5 b`; matched within one passage."
    ),
    ("search_session_laws", "state"): "Same as jurisdiction.",
    ("search_state_registers", "agency"): "Agency name contains this text.",
    ("search_state_registers", "affectedRule"): (
        "A rule the notice affects, by citation or prefix, e.g. `16 TAC`."
    ),
    ("search_state_registers", "statutoryAuthority"): (
        "Statutory authority citation text, e.g. `Government Code, §2001`."
    ),
    ("search_state_registers", "docNumber"): (
        "The register's filing or document number, exact match."
    ),
    ("search_state_registers", "registerCite"): (
        "The register's printed cite, exact, e.g. `51 TexReg 7864`."
    ),
    ("search_state_registers", "rulemakingId"): (
        "All notices of one rulemaking, by a hit's `rulemakingId`. Needs one state."
    ),
    ("search_state_registers", "volume"): (
        "Volume as printed. Needs one state."
    ),
    ("search_state_registers", "issue"): (
        "Issue label as printed. Needs one state."
    ),
    ("search_state_registers", "page"): (
        "Printed register page the notice includes. Needs `volume` and one state."
    ),
    ("search_state_registers", "commentOpenOn"): (
        "Comments open on this day, YYYY-MM-DD."
    ),
    ("search_state_registers", "commentDeadlineFrom"): (
        "Comment deadline on or after, YYYY-MM-DD."
    ),
    ("search_state_registers", "commentDeadlineTo"): (
        "Comment deadline on or before, YYYY-MM-DD."
    ),
    ("search_state_registers", "effectiveDateFrom"): (
        "Effective on or after, YYYY-MM-DD."
    ),
    ("search_state_registers", "effectiveDateTo"): (
        "Effective on or before, YYYY-MM-DD."
    ),
    ("search_state_registers", "hearingDateFrom"): (
        "Hearing on or after, YYYY-MM-DD."
    ),
    ("search_state_registers", "hearingDateTo"): (
        "Hearing on or before, YYYY-MM-DD."
    ),
    ("search_state_registers", "filingDateFrom"): (
        "Filed on or after, YYYY-MM-DD."
    ),
    ("search_state_registers", "filingDateTo"): (
        "Filed on or before, YYYY-MM-DD."
    ),
    ("search_state_registers", "updatedFrom"): (
        "Added or changed in our store at or after this ISO 8601 time."
    ),
    ("search_state_registers", "updatedTo"): (
        "Added or changed in our store at or before this ISO 8601 time."
    ),
    ("search_state_registers", "includeBody"): (
        "Add each notice's full text; `limit` at most 20."
    ),
    ("search_state_registers", "sort"): (
        "Default `relevance` with `query`, else `newest`. `effectiveDate` is earliest first."
    ),
    (
        "search_state_registers",
        "noticeType",
    ): "The publisher's notice kind, e.g. `Proposed Rules`.",
    (
        "search_state_registers",
        "query",
    ): "Keywords over the notice title, body, agency and cite.",
    ("search_state_registers", "ruleAction"): "What the notice does.",
    ("search_state_registers", "year"): (
        "Register year; also matches notices with no issue date."
    ),
    ("search_state_registers", "state"): "One two-letter code or a list.",
    ("search_us_bills", "state"): "One two-letter code, or `us`.",
    ("search_us_bills", "query"): (
        "Words, a quoted phrase or a bill number; with matchType `boolean`, an expression."
    ),
    ("search_us_bills", "matchType"): (
        "`keyword` (default) or `boolean`: AND, OR, NOT, parentheses, quoted phrases, "
        "`tax*`, `a /5 b`, over the latest version's text, one passage at a time."
    ),
    ("search_us_bills", "actionFrom"): "An action on or after this date, YYYY-MM-DD.",
    ("search_us_bills", "actionTo"): "An action on or before this date, YYYY-MM-DD.",
    ("search_us_bills", "billType"): "Bill type, e.g. `hb`, `sb`, `hr`, `s`.",
    ("search_us_bills", "chamber"): "Chamber of origin.",
    (
        "search_us_bills",
        "codeCite",
    ): "A code section the bill cites, e.g. `Tax Code 11.13`.",
    ("search_us_bills", "sponsor"): "Sponsor name contains this text.",
    ("search_us_bills", "status"): "Only bills at one of these statuses.",
    ("search_us_bills", "subject"): "Subject term.",
    ("search_us_cases", "query"): (
        "Words (all must appear), up to 3 quoted phrases (OR lists too); 1 to 1000 characters, "
        "50 words. OR, NOT, -, * and w/n work, but not beside a word such as state's or u.s.c: "
        "search a citation on its own."
    ),
    ("search_us_cases", "minCitedBy"): "Only cases cited by at least this many cases.",
    ("search_us_cases", "sort"): "`decision_date` is newest first.",
    (
        "search_us_statutes",
        "actStatus",
    ): "Only these publisher statuses, e.g. `repealed`, `in_force`.",
    ("search_us_statutes", "chapter"): (
        "Chapter number, e.g. `21`. Send with `titleNumber` (USC/CFR), `code`, or one `state`."
    ),
    ("search_us_statutes", "part"): (
        "Part number, e.g. `240`. Send with `titleNumber` (CFR), `code`, or one `state`."
    ),
    ("search_us_statutes", "titleNumber"): (
        "USC or CFR title only (set corpusType). For state law use `code`."
    ),
    ("get_us_statute_section_text", "pinpoint"): (
        "One subsection, e.g. `(c)(1)`, no section number. Not with `asOf`."
    ),
    ("get_us_statute_section_text", "asOf"): (
        "Text as it stood on this date (`YYYY-MM-DD`), same cost. Not with `pinpoint`."
    ),
    ("search_india_cases", "limit"): "Results per page: at most 50 with `q`, 100 browsing.",
    ("search_acts", "limit"): "Results per page: at most 50 with `query`, 100 browsing.",
    ("search_us_statutes", "corpusType"): "One corpus token or a list of them.",
    ("search_us_statutes", "offset"): (
        "Results to skip: send the response's nextOffset, never compute it. Ranked modes "
        "stop at 70, `boolean` at 10,000."
    ),
    (
        "count_statute_sections",
        "corpusType",
    ): "Corpus tokens as in search_us_statutes, e.g. `USC`, `STATE`.",
    ("get_us_statute_section_text", "layout"): (
        "`reflowed` (default) joins line wraps; `source` keeps the publisher's. Pinpoint "
        "offsets belong to the layout served."
    ),
    ("search_us_statutes", "code"): "State codes, e.g. `tx_pe` (Texas Penal Code).",
    (
        "search_us_statutes",
        "excludeRepealed",
    ): "Leave out repealed, renumbered or expired sections.",
    (
        "search_us_statutes",
        "query",
    ): "A question or citation; with matchType `boolean`, an expression.",
    ("search_us_statutes", "yearFrom"): "Last amended in or after this year.",
}


_IN_ACT_ID = "Act id from search_acts or resolve_india_citations, e.g. `IND_central_20062`; never a name."
_IN_CASE_ID = "Judgment id from search_india_cases or resolve_india_cases, e.g. `2020_INSC_548`."
_IN_COURTS = "Up to 10 courtIds from list_india_courts."
#: Curated India parameter text (0.10.0): the API's prose cut to what a model needs to choose.
_IN_PARAM_TEXT: dict[tuple[str, str], str] = {
    **{
        (tool, "act_id"): _IN_ACT_ID
        for tool in (
            "get_act_section", "get_act_structure", "india_act_cited_by",
            "india_act_definitions", "india_act_record", "india_act_subordinate",
        )
    },
    ("get_act_section", "include"): (
        "`body` (the text), `history` (amendment events), `references` (acts it cites)."
    ),
    ("get_act_section", "historyCursor"): (
        "With include=history: the previous answer's `nextCursor`; omit for page one."
    ),
    ("get_act_section", "section_number"): "As the publisher writes it, e.g. `302` or `498A`.",
    ("get_act_section", "version"): (
        "A versionId from india_act_record include=versions; omit for the current text."
    ),
    ("get_changes", "actId"): "Only this act's events.",
    ("get_corresponding_provisions", "section"): (
        "A section of the repealed code (IPC, CrPC, IEA), e.g. `302`."
    ),
    ("get_corresponding_provisions", "newSection"): (
        "A section of the 2023 code (BNS, BNSS, BSA), e.g. `103`."
    ),
    ("get_coverage", "include"): "`filters`: the category, state and department values search_acts accepts.",
    ("get_india_case", "caseId"): _IN_CASE_ID,
    ("get_india_case", "include"): "`body` adds the full text; `segments` (with body) each passage's offset.",
    ("get_india_similar_cases", "caseId"): _IN_CASE_ID,
    ("get_india_similar_cases", "court"): _IN_COURTS,
    ("search_india_cases", "court"): _IN_COURTS,
    ("search_india_cases", "q"): "Words or a question, 2 to 500 characters. Omit to browse.",
    ("get_india_tribunal_matter", "matterId"): "Exactly as a list or search returned it.",
    ("india_act_record", "include"): "`versions` (stored text states) and/or `amendments` (amendment footnotes).",
    ("list_india_tribunal_matters", "bench"): "Exactly as a matter's `bench` spells it, e.g. `nclt_ahmedabad`.",
    ("list_india_tribunal_matters", "dateFrom"): "Text scopes: earliest document date, YYYY-MM-DD.",
    ("list_india_tribunal_matters", "dateTo"): "Text scopes: latest document date, YYYY-MM-DD.",
    ("list_india_tribunal_matters", "decidedFrom"): "Earliest decision date, YYYY-MM-DD.",
    ("list_india_tribunal_matters", "decidedTo"): "Latest decision date, YYYY-MM-DD.",
    ("list_india_tribunal_matters", "judge"): "Judge name words, e.g. `singh`; quotes for a phrase.",
    ("list_india_tribunal_matters", "party"): "Words in one party's name; quotes for a phrase.",
    ("list_india_tribunal_matters", "q"): "Words to search; omit to browse.",
    ("list_india_tribunal_matters", "scope"): (
        "With q: `metadata` (title, parties, case number), `text` (order text) or `all`."
    ),
    ("list_india_tribunal_matters", "stemming"): "Text scopes: also match word forms (default true).",
    ("list_india_tribunal_matters", "snippets"): "Text scopes: highlighted fragments with pages (default true).",
    ("resolve_india_cases", "inputs"): (
        "Up to 100 items, each `{citation}` (case id, neutral or SCR citation) or "
        "`{caseNumber, court}` (court: a courtId from list_india_courts)."
    ),
    ("resolve_india_citations", "citations"): "Up to 50 citations as a lawyer writes them.",
    ("resolve_india_citations", "asAtDate"): (
        "YYYY-MM-DD of the facts: before 2024-07-01 the IPC side, from then the BNS side."
    ),
    ("resolve_india_citations", "state"): "State slug; needed when a title names a different act per state.",
    ("search_acts", "query"): "Words or a question; omit to browse acts by the filters.",
    ("search_acts", "category"): "`central`, `state` or `regulatory`.",
    ("search_acts", "department"): "A regulator slug (`sebi`, `rbi`) or a state department name.",
    ("search_acts", "hasGazette"): "Browse only: acts with (true) or without the Gazette copy.",
    ("search_acts", "isSubordinate"): "Needs `query`. true: rules and orders only; false: principal acts.",
    ("search_acts", "legalSubject"): "Subject classifications. Needs `query`.",
    ("search_acts", "sectionNumber"): "Exact section number, e.g. `498A`. Needs `query`.",
    ("search_acts", "sort"): "Browse only: `year_desc` (default), `year_asc`, `title_asc`, `title_desc`.",
    ("search_acts", "state"): "State slug, or `central` for Union legislation.",
    ("search_acts", "yearFrom"): "Earliest enactment year.",
}  # fmt: skip
_GCC_PARAM_TEXT: dict[tuple[str, str], str] = {
    ("gcc_search", "query"): "A question in plain words, or a term. Arabic or English.",
    ("gcc_search", "matchType"): (
        "`any` (used when omitted): by meaning and words. `all`: by the words only."
    ),
}
_PARAM_TEXT = {**_US_PARAM_TEXT, **_IN_PARAM_TEXT, **_GCC_PARAM_TEXT}

_DROP_KEYS = (
    "examples", "example", "title", "pattern", "maxLength", "minLength", "format",
)  # fmt: skip
#: One short line for parameters whose API prose is longer than their meaning. Every argument
#: keeps a description (connector reviews, such as Harvey's, refuse an undescribed argument).
_GENERIC_TEXT: dict[str, str] = {
    "cursor": "nextCursor from the previous page.",
    "limit": "Results per page.",
    "offset": "Results to skip.",
    "page": "Page number.",
    "dateFrom": "Earliest date, YYYY-MM-DD.",
    "dateTo": "Latest date, YYYY-MM-DD.",
}
#: Keep the API's bounds: statute search's offset pages Boolean results to 10,000.
_KEEP_BOUNDS = frozenset({("search_us_statutes", "offset")})
#: Enums kept past `_MAX_ENUM`: a wrong value here was a live 422 (MCP log to 2026-12-07).
#: The session-law jurisdiction (56 codes) is stated in its text instead.
_KEEP_ENUM = frozenset({("search_us_statutes", "corpusType")})
#: list_statute_divisions takes one parameter per tree level, named after the `kind` of the node
#: it drills into; the tool description says so once instead of 15 times.
_DIVISION_LEVELS = frozenset(
    {
        "code", "chapter", "part", "article", "subchapter", "act", "title", "subtitle", "division",
        "subdivision", "subpart", "umbrella", "agency", "program", "subjectGroup",
    }
)  # fmt: skip
# Mappings keyed by a NAME (a parameter called `title` is not the `title` annotation).
_NAME_MAPS = ("properties", "$defs", "definitions")
# A sentence ends at `. ` unless the dot closes an abbreviation (`U.S.`, `e.g.`, `i.e.`, `No.`).
_SENTENCE_END = re.compile(
    r"(?<![A-Z]\.)(?<!e\.g\.)(?<!i\.e\.)(?<!No\.)(?<!vs\.)(?<=[.!?])\s"
)


def _short(text: str) -> str:
    first = _SENTENCE_END.split(text.strip(), maxsplit=1)[0]
    if len(first) <= _MAX_DESC:
        return first
    return first[: _MAX_DESC - 3].rsplit(" ", 1)[0].rstrip(",;:") + "..."


def _string_list_items(branches: list[Any]) -> dict[str, Any] | None:
    """The `items` schema when the branches mean "one string or a list of them", else None."""
    if len(branches) != 2 or not all(isinstance(b, dict) for b in branches):
        return None
    if sorted(b.get("type", "") for b in branches) != ["array", "string"]:
        return None
    arr = next(b for b in branches if b.get("type") == "array")
    plain = next(b for b in branches if b.get("type") == "string")
    items = arr.get("items") or {}
    if items.get("type") != "string" or plain.get("enum") != items.get("enum"):
        return None
    return {k: v for k, v in items.items() if k != "description"}


def _strip_nested_descriptions(node: Any) -> Any:
    """Descriptions inside a parameter's `items` or `anyOf` repeat the parameter's own."""
    if isinstance(node, list):
        return [_strip_nested_descriptions(v) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: v for k, v in node.items() if k != "description"}
    return {
        k: (
            {n: sub for n, sub in v.items()}
            if k in _NAME_MAPS and isinstance(v, dict)
            else _strip_nested_descriptions(v)
        )
        for k, v in out.items()
    }


def _compact(node: Any, keep_enum: bool = False) -> Any:
    if isinstance(node, list):
        return [_compact(v, keep_enum) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: v for k, v in node.items() if k not in _DROP_KEYS}
    if "default" in out and out["default"] in (None, False):
        del out["default"]
    any_of = out.get("anyOf")
    if isinstance(any_of, list):
        non_null = [
            s for s in any_of if not (isinstance(s, dict) and s.get("type") == "null")
        ]
        if len(non_null) == 1 and isinstance(non_null[0], dict):
            merged = {**non_null[0], **{k: v for k, v in out.items() if k != "anyOf"}}
            return _compact(merged, keep_enum)
        items = _string_list_items(non_null)
        if items is not None:
            # "one value or a list" is published as a list: one schema, and the API takes both.
            merged = {"type": "array", "items": items}
            merged.update({k: v for k, v in out.items() if k != "anyOf"})
            return _compact(merged, keep_enum)
        if len(non_null) < len(any_of):
            out["anyOf"] = non_null
    for bound in ("minimum", "maximum"):
        if isinstance(out.get(bound), float) and out[bound].is_integer():
            out[bound] = int(out[bound])
    enum = out.get("enum")
    if isinstance(enum, list) and len(enum) > _MAX_ENUM and not keep_enum:
        del out["enum"]
    if isinstance(out.get("description"), str):
        out["description"] = _short(out["description"])
    return {
        k: (
            {name: _compact(sub, keep_enum) for name, sub in v.items()}
            if k in _NAME_MAPS and isinstance(v, dict)
            else _compact(v, keep_enum)
        )
        for k, v in out.items()
    }


def _inline_defs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, list):
        return [_inline_defs(v, defs) for v in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/") and ref[8:] in defs:
        return _inline_defs(copy.deepcopy(defs[ref[8:]]), defs)
    return {k: _inline_defs(v, defs) for k, v in node.items()}


def _drop_unused_defs(schema: dict[str, Any]) -> None:
    defs = schema.get("$defs")
    if not isinstance(defs, dict):
        return
    body = json.dumps({k: v for k, v in schema.items() if k != "$defs"})
    used = set(re.findall(r'"#/\$defs/([^"]+)"', body + json.dumps(defs)))
    for name in [n for n in defs if n not in used]:
        del defs[name]
    if not defs:
        del schema["$defs"]


def compact_us_schema(tool_name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The compacted input schema for one US tool. Never mutates its argument."""
    hidden = _US_HIDDEN.get(tool_name, frozenset())
    schema = copy.deepcopy(schema)
    original = copy.deepcopy(schema.get("properties") or {})
    props = schema.get("properties")
    if isinstance(props, dict):
        schema["properties"] = {k: v for k, v in props.items() if k not in hidden}
        divisions = tool_name == "list_statute_divisions"
        for name, prop in schema["properties"].items():
            if not isinstance(prop, dict):
                continue
            if (tool_name, name) in _PARAM_TEXT:
                prop["description"] = _PARAM_TEXT[(tool_name, name)]
            elif divisions and name in _DIVISION_LEVELS:
                prop["description"] = f"A `{name}` node id."
            elif name in _GENERIC_TEXT:
                prop["description"] = _GENERIC_TEXT[name]
            if not name.lower().endswith("limit") or prop.get("minimum") in (0, 1):
                # Only a page size's ceiling helps a model choose; other bounds are API-checked.
                prop.pop("minimum", None)
            if not name.lower().endswith("limit"):
                prop.pop("maximum", None)
            if prop.get("minItems") == 1:
                prop.pop("minItems")
        if isinstance(schema.get("required"), list):
            schema["required"] = [r for r in schema["required"] if r not in hidden]
            if not schema["required"]:
                del schema["required"]
    out = _compact(schema)
    for tool, name in _KEEP_BOUNDS:
        if tool == tool_name and name in out.get("properties", {}):
            own = original[name]
            for key in ("minimum", "maximum"):
                if key in own:
                    out["properties"][name][key] = own[key]
    for tool, name in _KEEP_ENUM:
        if tool == tool_name and name in out.get("properties", {}):
            # The enum may sit in a `$defs` entry: inline it, so "one token or a list" folds
            # into one array schema carrying the list once.
            inlined = _inline_defs(
                schema["properties"][name], schema.get("$defs") or {}
            )
            out["properties"][name] = _compact(inlined, keep_enum=True)
    _drop_unused_defs(out)
    # Curated text is set last, whole: it is written to fit, and `_short` would cut it.
    for name in out.get("properties") or {}:
        if (tool_name, name) in _PARAM_TEXT:
            out["properties"][name]["description"] = _PARAM_TEXT[(tool_name, name)]
    for name, prop in (out.get("properties") or {}).items():
        if isinstance(prop, dict):
            out["properties"][name] = {
                k: (v if k == "description" else _strip_nested_descriptions(v))
                for k, v in prop.items()
            }
    return out
