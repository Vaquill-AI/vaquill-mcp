"""LLM-optimized tool descriptions for Vaquill MCP tools.

Each description tells the LLM WHEN to use the tool and WHAT it returns.
Kept concise (under 500 characters) for efficient context usage.

These override the verbose OpenAPI descriptions, which are multi-paragraph
markdown with tables, paging contracts and worked examples -- far too long for
a tool description.

Credit costs are intentionally NOT written here. They are injected at server
startup from the live API (each jurisdiction's own `/api-credits/pricing/all`) by
``server.py`` so the numbers can never drift from ``CREDIT_PRICING`` in the
backend. See ``server.py`` (``_pricing_endpoint_for_route`` + ``_format_cost``).

SCOPE: both jurisdictions. US (52 published tools: statutes, regulations,
constitutions, court rules, agency guidance, state session laws, rulemaking, citation
extraction and 15 case-law tools) and
India (33 published tools: Central and State Acts, case law and
tribunal matters; regulator publications are on reg-mcp). Both counts include the
`search` / `fetch` aliases, which are titled here but described in aliases.py.
The law-change alert tools (boards and watches) were removed from the MCP
catalogue on 2026-09-29 and have no entries here. India was retired on
2026-08-20 and RESTORED on 2026-09-01, so an instruction to strip "Indian"
descriptions is obsolete: the IN entries below are live and shipping.

Every tool in BOTH catalogues must have an entry in ``TOOL_DESCRIPTIONS`` and in
``TOOL_TITLES``. ``tests/test_derived_catalogue.py`` asserts that in both
directions, so a missing entry and an orphaned one each fail.
"""

TOOL_DESCRIPTIONS: dict[str, str] = {
    # --- Added 2026-09-19 -------------------------------------------------
    # Sixteen tools that the API had been publishing for weeks with no curated
    # entry. They surfaced when the committed OpenAPI fixtures were refreshed:
    # the September India redesign took that document from 6 paths to 19, and
    # `/us/statutes/count` and the two credit-balance routes landed on the US
    # one, while the fixtures here still described the old shape. Until this,
    # every one of them shipped its raw multi-paragraph OpenAPI description
    # into every agent's context on every turn.
    # Boolean counting added 2026-10-23 with the backend's `query` +
    # `matchType: "boolean"` on /us/statutes/count. A natural-language query is
    # still refused there (a ranked window has no total), so the description
    # says which kind of query counts rather than that none does.
    "count_statute_sections": (
        "Exact section count for a jurisdiction, corpus, code, title, chapter or "
        "part, or the number of sections matching a Boolean expression (`query` "
        "with matchType `boolean`, syntax as search_us_statutes). Use to size a job "
        "before walking divisions or paging a Boolean search. A natural-language "
        "question cannot be counted. `isExact` false means an upper bound (phrases, "
        "proximity, or filters beyond corpusType, state and status). A zero count "
        "may indicate a wrong filter. "
    ),
    "get_act_section": (
        "One provision of an Indian act: citation, position and references. "
        "include=body adds the publisher's text (amendments are NOT applied: read "
        "include=history before calling it current law), history the first 100 "
        "amendment events, references the outbound references; combine them. "
        "version (a versionId from india_act_record with include=versions) reads an "
        "earlier corpus state; its dates are when the corpus observed the text, not "
        "legal effective dates. "
    ),
    "india_act_record": (
        "One act's record: title, standing, links to its text, PDF and HTML, and "
        "counts. publisherStatus, servedStatus and repealClaim are separate "
        "statements on whether it remains law, not one verdict. include=versions "
        "adds the stored states of its text (versionId feeds get_act_section); "
        "include=amendments adds the recorded amendments with amending act and "
        "effective date. An empty amendment list means none was recorded, NOT "
        "that the act was never amended. "
    ),
    "get_act_structure": (
        "An act's table of contents, with chapters and parts where the "
        "publisher supplies them and provisions listed beneath. Use when "
        "locating a section or planning a traversal of the act. hasHierarchy "
        "is false for most acts, where nodes is a flat section list rather "
        "than an error. Section numbers sort numerically with alphabetic "
        "suffixes attached. "
    ),
    "get_coverage": (
        "India corpus counts for acts and provisions by jurisdiction, "
        "regulator and status, plus coverage depth. Use to check whether the "
        "corpus supports a question before searching, or to read an empty "
        "result. The depth block separates text coverage from much thinner "
        "parsed amendment coverage; actsClaimingAmendmentsWithoutEvents marks "
        "missing records, not an absence of amendments. Pass include filters "
        "for data.filters, the category, state and department values "
        "search_acts accepts. "
    ),
    "get_india_credit_balance": (
        "The spendable credit balance: one account-wide ledger shared with the United "
        "States API. Free. Pass usageDays (1 to 90) to add what the account spent over "
        "that period, by kind of call and by day. Read bySource before assuming credits "
        "will last: subscription credits expire at the period end, purchased credits "
        "persist. Use before a large job, or when a call fails for lack of credits. "
    ),
    "india_act_cited_by": (
        "Paged inbound citations from provisions elsewhere in the corpus that "
        "name an act. Use when finding provisions that mention the act, "
        "rather than following its outbound references. Matching uses the "
        "act's title, not its identifier, so title variants and line breaks "
        "can be missed. Read matchBasis and treat results as a floor. total "
        "counts distinct citing provisions across all pages. "
    ),
    "india_act_definitions": (
        "Extracted defined terms and their defining provisions, plus a "
        "separate definitionSections list. Use when a question turns on an "
        "act's own meaning of a term. Extraction covers only a minority of "
        "acts, so an empty result does not mean the act defines nothing. "
        "definitionSections identifies provisions to read even without "
        "extracted terms. results (the terms) is paged; definitionSections is not. "
    ),
    "india_act_subordinate": (
        "Paged rules, regulations, notifications and orders the publisher "
        "records as made under an act. Use when looking beyond the parent "
        "statute to its subordinate instruments. Matching uses the parent's "
        "title, not parent_act_id, which is an India Code identifier that "
        "does not address this corpus. Check matchBasis. total counts "
        "distinct instruments across all pages, while count is rows on this "
        "page. "
    ),
    # ------------------------------------------------------------------
    # US statutes, regulations, constitutions and court rules
    # ------------------------------------------------------------------
    # The Boolean operator summary lives on the `matchType` parameter and the
    # paging contract on `offset`, because this string is capped at 500 chars
    # (`test_descriptions_are_concise`). The 422/503 rule is here because it
    # holds for every matchType, not only Boolean.
    "search_us_statutes": (
        "Search US federal and state statutes, regulations, constitutions and court "
        "rules. Default ranks by meaning; matchType `boolean` returns only sections "
        "satisfying a terms-and-connectors expression, pageable to the end. A result's "
        "act_id feeds the other statute tools; never hand-build one. For a citation, "
        "use resolve_statute_citation. `citationOutsideFilters`: the cited section "
        "exists outside your filters. 422: change the request, never resend it "
        "unchanged. 503: retry with backoff."
    ),
    "get_us_statute_section_text": (
        "The full text of a US statute, regulation or rule section by act_id. Returns styled "
        "HTML (with cross-references and paragraph numbering as officially published) and "
        "plain text. Use when you need the actual statutory language to quote, draft against, "
        "or analyze rather than just cite. A section the publisher prints as images answers "
        "`bodyUnavailable: true` with `image_only_source` and no text, and is not charged."
    ),
    "get_section_cross_state": (
        "Provisions in OTHER states that address the same subject as a given state statute "
        "section, ranked by similarity. State statutes only. Use for fifty-state surveys, "
        "multi-jurisdiction compliance, or to check whether a client's home-state rule is "
        "typical or an outlier."
    ),
    "get_section_changes": (
        "What our refreshes have observed changing on one section over time: when it was "
        "added, amended or removed, newest first. This is our capture history, not the "
        "publisher's -- an empty list means we recorded no change, never that the section was "
        "never amended. For the publisher's own history, read amendmentHistory on the section."
    ),
    "list_statute_divisions": (
        "Walk the statutory hierarchy: list the level directly below what you pass, in "
        "statutory order. Which level that is depends on the code, so read `level` and each "
        "node's `kind` and pass its `identifier` back as the filter that kind names, until "
        "`isLeaf` is true and `actId` is set. One listing can mix kinds. `name` is null when "
        "the publisher prints no heading. A filter that does not fit the corpus is a 422 "
        "before any charge; an empty level is refunded; `nextCursor` means page on."
    ),
    # ------------------------------------------------------------------
    # US state session laws (acts as enacted), added 2026-10-05. v1 is STATE
    # acts only: a federal `SAL_` id is a 404 pointing at the statutes tools.
    # ------------------------------------------------------------------
    "list_session_laws": (
        "List one US state's session laws (acts as enacted, v1 covers state "
        "acts only). jurisdiction is REQUIRED, a two-letter state code. Filter "
        "by session, approval date or effective date, for example everything "
        "taking effect on a date. Rows include laws whose text is not served "
        "(textStatus not_held or withheld); pass hasText=true for readable "
        "ones. Page with cursor = nextCursor. An empty page is still charged."
    ),
    "get_session_law_body": (
        "The text of one US state session law exactly as printed, about 30,000 "
        "characters per page; follow nextCursor while hasMore is true, each "
        "page charged. Check amendatoryMarkup: if lost, struck language may "
        "read as law. A withheld or not-held law answers available: false with "
        "a reason and is not charged: withheld means we hold the text but a "
        "measured defect keeps it back, so read the source instead."
    ),
    "search_session_laws": (
        "Keyword search (not semantic) over the ENACTED text of US state "
        "session laws, best first, each with the passage that matched and a "
        "snippet. Send plain words, a quoted phrase (verbatim), a citation, a "
        "code section or a bill number. Words must match the act's own "
        "vocabulary: `teeth cleaning` will not find `dental hygienist`. Struck "
        "language is never searched. There is no 'no good match' flag, so read "
        "the snippet. An empty result is still charged."
    ),
    # --- India: Acts & Legislation (VAQUILL_JURISDICTION=IN) -----------------
    # Published only by the India OpenAPI document, so a US deployment never
    # sees them. Kept in this shared file because descriptions.py is the
    # vocabulary BOTH jurisdictions key on, and splitting it per jurisdiction
    # would give the drift it exists to prevent somewhere new to hide.
    "search_acts": (
        "Search Indian legislation down to the individual section: Central and "
        "State Acts and the statutory instruments made under them, including "
        "those of regulators such as SEBI and RBI (not their circulars or "
        "orders). Send no "
        "query to browse acts by the same filters. Supports "
        "boolean and phrase queries; filters by category, state, year and "
        "status. A ranked search pages to at most 100 results: narrow with "
        "filters to go deeper. The returned actId feeds every acts tool. "
    ),
    "get_corresponding_provisions": (
        "Map a repealed Indian criminal code to the 2023 code that replaced "
        "it, section by section: IPC to BNS and CrPC to BNSS, in force from 1 "
        "July 2024. Pass either side ('ipc' or 'bns' both work). Use whenever "
        "a source or the user cites an old section number, so you answer "
        "under the provision in force. Pass section (repealed code, e.g. 302) "
        "and/or newSection (successor, e.g. 103) for one row, not the whole "
        "table. 'iea'/'bsa' return 404 until that mapping lands."
    ),
    # --- India: case law and tribunals; acts versions and feed ---------------
    "get_changes": (
        "The act-level change feed of the nightly corpus sync, oldest first: "
        "acts newly loaded, text replaced, or amendment record updated, each "
        "with its versionId after the change. Use to see what moved since a "
        "date (since, YYYY-MM-DD) or to keep a copy current: pass the last "
        "nextCursor back unchanged. Pass actId for one act's events (stored "
        "versions: india_act_record include=versions). Dates are when the sync "
        "observed the change, not legal effective dates. Acts only: no case "
        "law or tribunal changes. "
    ),
    "search_india_cases": (
        "Search Supreme Court and High Court judgments by meaning and words, narrowed "
        "by court, courtType and dates; for a known citation use "
        "resolve_india_cases instead. Each result is one judgment with its best-matching "
        "passage as snippet: read it with get_india_case (include=body). The query is "
        "matched as given, with no mapping between old and new statute names, so try "
        "both (IPC and BNS). Send no q to browse by decision date instead, newest "
        "first (order decided_asc for oldest), cheaper and unranked. "
    ),
    "get_india_case": (
        "The record of one judgment: title, court, decision date, case number, "
        "reporter citations, bench, disposition and parties. include=body adds the "
        "full text, stitched from its stored passages (check complete: when false, "
        "missingChunkIndexes lists the gaps and the text charge is refunded); "
        "include=body,segments adds each passage's offset. decisionDate is null when "
        "the stored date is missing or implausible: read dateQuality. Judgments can "
        "be very long. "
    ),
    "get_india_similar_cases": (
        "Judgments whose text is semantically closest to a given judgment, best "
        "first, never including itself. Use to extend research from one good "
        "judgment to its neighbours, narrowed by court, courtType and decision "
        "dates. Similarity is of meaning only: it does not say that one "
        "judgment relies on, follows or departs from another, and this is not a "
        "citator. meta.partial true means one source failed and the list may be "
        "missing judgments. "
    ),
    "list_india_courts": (
        "The court registry: every courtId you can pass as court, with its "
        "name, type (supreme_court or high_court), state, the raw court strings "
        "that mean it (aliases) and its judgment count. Free. Call it before "
        "filtering case law by court, so a query uses an id that exists. A "
        "court with no count has not been measured, which is not the same as "
        "holding nothing. "
    ),
    "list_india_tribunal_forums": (
        "The fifteen forums whose matters are held (NCLT, ITAT, CAT, DRT, APTEL "
        "and others), each with its record count and document coverage. Free. "
        "Call it first: it carries the code every other tribunal tool takes. "
        "Four of the fifteen are regulators or boards, not tribunals: forumType "
        "says which. hasOrderList says whether a forum keeps an order list. "
        "files is per forum because document coverage differs widely. "
    ),
    "list_india_tribunal_matters": (
        "Browse or search matters before Indian tribunals, regulators and boards. "
        "Without q: by forum, bench, year, decision date, judge, party or exact "
        "caseNumber, newest decision first. With q: a ranked search; scope metadata "
        "(default) matches title, parties and case number, scope text the parsed text "
        "of documents with snippets and page numbers, scope all both. A metadata miss "
        "does not show a document is silent on your point. Paged by cursor, no total. "
        "decisionDate can be withheld: read dateQuality. "
    ),
    "get_india_tribunal_matter": (
        "Everything held about one matter, identified by the pair (tribunal, "
        "matterId) exactly as a list or search returned them: title, parties, "
        "bench, members, case number, decision date and its quality, document "
        "availability and the full order list (orders) where the forum keeps one. This is the "
        "authority on decisionDate, which can differ from a list row's: read "
        "dateQuality and dateBasis. A record of what a forum published, not a "
        "citator: it says nothing about whether the matter is still good law. "
    ),
    # ------------------------------------------------------------------
    # US case law (court opinions), added 2026-11-21. Federal and state courts.
    # An entry is inert until the live document carries its route. `get_us_court` has no
    # entry: that route is excluded from the catalogue (see `_ROUTE_MAPS`).
    # The graph tools list citations and counts only and never promise "good law".
    # The citator and statute-link tools have their own backend flag, off at
    # launch, so no other tool's text may send a model to them. The citator's
    # own text says it is a model-computed signal.
    # ------------------------------------------------------------------
    "search_us_cases": (
        "Full-text keyword search over the opinions of US federal and state "
        "courts, best match first: one result per case, with the opinion that "
        "matched and a snippet. Use to find decisions by topic, phrase, party or "
        "judge. Narrow with courtIds (ids from list_us_courts), state, "
        "dateFrom/dateTo, publicationStatus, judgeId. For a known citation use "
        "resolve_case_citations; for statutes use search_us_statutes. Page with "
        "limit and offset while hasMore; an empty page is charged."
    ),
    "get_case_parentheticals": (
        "How later decisions describe a case in a parenthetical, such as (holding "
        "that ...): the text and the decision and opinion that wrote it, best "
        "scored first. Use for a short account of what a case is cited for, then "
        "read the opinion before relying on it. Page with limit and offset while "
        "hasMore; an empty page is charged. An unknown id is a 404, not charged."
    ),
    "list_us_courts": (
        "List US courts by courtId, with level, system, state and dates; narrow by "
        "those or by q, words of the name. Use to find the courtId search_us_cases "
        "takes. Pass include=coverage for what we hold per court (decisions, first "
        "and last year, newest date) before saying we have or lack a court's "
        "decisions: a thin court is not proof no decisions exist. "
        "include=coverage.years adds counts per year. Page with limit and offset "
        "while hasMore."
    ),
    # Unpublished while the route is off. Restore when it is served.
    # "get_case_treatment": (
    #     "The citator for one case: a red, yellow or green `status` with its "
    #     "reason and the sentence behind it, its direct appellate history, and "
    #     "later decisions citing it with their treatment (overruled, followed, "
    #     "distinguished...), most negative first. Treatments are computed by a "
    #     "model: read each evidenceText, this is not legal advice. Green means no "
    #     "negative signal found, not confirmed good law. Page with limit and "
    #     "offset while hasMore; an empty page is charged."
    # ),
    "get_case_statutes": (
        "The statutes, regulations and rules a case cites: normalized citation, "
        "mentionCount, pinpoints, and an actId when it resolved to exactly one "
        "section, which get_us_statute_section_text accepts. resolvedOnly keeps "
        "only those. Use to go from a decision to the law it applies. The sentence "
        "around a citation is not included: read the opinion for context. Page with "
        "limit and offset while hasMore."
    ),
}


# ---------------------------------------------------------------------------
# Per-PARAMETER descriptions
# ---------------------------------------------------------------------------
# Same job as TOOL_DESCRIPTIONS one level down, and a much bigger lever than it.
# Measured on the published documents 2026-09-02: the US catalogue is 51,854
# bytes of tool definition, of which tool descriptions are 12.8% and INPUT
# SCHEMAS are 86.0%. Two thirds of that schema mass is parameter prose inherited
# verbatim from the OpenAPI, where it exists to generate the public API
# reference and is right to be long. A tool definition is resident in the
# model's working memory on every turn, so the MCP layer is the wrong place to
# pay for it.
#
# WHAT A REWRITE MUST KEEP. Everything a caller needs to get the call right and
# to read the answer right:
#   - the operative meaning of the parameter,
#   - any constraint that turns into a 4xx (pairings, mutual exclusions),
#   - any caveat where the obvious reading is WRONG. `excludeRepealed` not
#     promising the remainder is good law, and `changedSince` being observation
#     rather than effect, both stay: this is a legal API and those two are the
#     difference between a correct answer and a confidently wrong one.
#
# WHAT IT DROPS. Prose the machine-readable schema already carries (a gloss of
# every `enum` value), API-design rationale, and worked paging examples.
#
# Only `search_us_statutes.source` had 3,529 characters spent restating 46 enum
# values that sit in the schema three lines below it.
#
# The mechanism, and why this is hand-written rather than truncated
# mechanically, is in schema_slim.py. Both directions are guarded in
# tests/test_schema_slim.py: an entry naming a parameter no document publishes
# fails, and an uncurated parameter over the budget fails.

# Keyed by (tool_name, parameter_name). Preferred, because the same name means
# different things on different tools: `corpusType` is a 15-value corpus filter
# on search and a resolution constraint on resolve_statute_citation, and one
# shared entry would be wrong on one of them.
# The same `section_number` text on four India tools, so it is written once.
_IN_SECTION_NUMBER = (
    "Section number as the publisher writes it, e.g. `302` or `498A`; an alphanumeric "
    "suffix is part of the number, not a sub-provision. Near spellings (`498-A`, "
    "`Sec. 302`, `302(1)`) are tried when the exact one misses. A miss is a 404 "
    "with the act's nearest numbers in `didYouMean`."
)

# `act_id` is a DIFFERENT identifier in each jurisdiction: a US section id
# (`USC_T42_C21_S1983`) and an India act id (`IND_central_20062`). Until
# 2026-11-25 it was one bare entry in PARAM_DESCRIPTIONS, so eleven India tools
# told the model to send a United States Code section id. Every tool that takes
# it is now named under its own jurisdiction, and
# `test_every_act_id_tool_is_described_for_its_own_jurisdiction` fails on a tool
# that is in neither tuple.
_US_ACT_ID = (
    "Section identifier, e.g. `USC_T42_C21_S1983` (Title 42, Chapter 21, Section "
    "1983, written 42 U.S.C. 1983). Take it from a search result rather than "
    "assembling it: the title and section are derivable from a citation but the "
    "CHAPTER is not, so hand-built ids usually 404."
)
_IN_ACT_ID = (
    "India act identifier, e.g. `IND_central_20062` (the Bharatiya Nyaya Sanhita, "
    "2023). Take it from search_acts or resolve_india_citations. An act name or "
    "citation (`IPC`, `The Companies Act, 2013`) is not an id: it returns 404 with "
    "`suggestedRequest`, the call that finds the id."
)
US_ACT_ID_TOOLS: tuple[str, ...] = (
    "get_section_changes",
    "get_section_cross_state",
    "get_section_dossier",
    "get_us_statute_section_text",
)
IN_ACT_ID_TOOLS: tuple[str, ...] = (
    "get_act_section",
    "get_act_structure",
    "india_act_cited_by",
    "india_act_definitions",
    "india_act_record",
    "india_act_subordinate",
)

PARAM_DESCRIPTIONS_BY_TOOL: dict[tuple[str, str], str] = {
    **{(tool, "act_id"): _US_ACT_ID for tool in US_ACT_ID_TOOLS},
    **{(tool, "act_id"): _IN_ACT_ID for tool in IN_ACT_ID_TOOLS},
    # --- India case law and tribunals: parameter text in tool names, not REST routes ---
    ("get_act_section", "version"): (
        "A versionId from india_act_record with include=versions, to read this provision "
        "as it stood in that stored version. Omit for the current text. The response "
        "carries a `version` block whose dates are when the corpus sync observed the "
        "text, not legal effective dates."
    ),
    ("get_act_section", "historyCursor"): (
        "Only with include=history: pass the `nextCursor` from the previous answer to "
        "read the next page of amendment events. Omit for the first page. A null "
        "`nextCursor` means the record is complete."
    ),
    **{
        (tool, "court"): (
            "Restrict to one or more courts by courtId, repeated as `court=a&court=b`, at "
            "most 10. Take ids from list_india_courts. An unknown id is refused with a 422 "
            "and is not charged."
        )
        for tool in ("search_india_cases", "get_india_similar_cases")
    },
    **{
        (tool, "caseId"): (
            "The judgment's corpus id, e.g. `2020_INSC_548`, as search_india_cases or "
            "resolve_india_cases returns it."
        )
        for tool in ("get_india_case", "get_india_similar_cases")
    },
    **{
        (tool, "tribunal"): "The forum's `code`, from list_india_tribunal_forums."
        for tool in ("get_india_tribunal_matter",)
    },
    **{
        (tool, "matterId"): (
            "The matter's id within its forum, exactly as a list or search returned it, "
            "prefix included. The prefix is never parsed to infer the forum: pass "
            "`tribunal` separately."
        )
        for tool in ("get_india_tribunal_matter",)
    },
    # `tribunal` became REQUIRED on search (and on list whenever caseNumber is sent) in the
    # 2026-11-27 audit: unscoped, both queries timed out or 503'd, so the backend refuses them
    # up front with a free 400. Say so here, or a model omits it and spends a turn on the 400.
    ("list_india_tribunal_matters", "tribunal"): (
        "Narrow to one forum by its `code` from list_india_tribunal_forums. Required "
        "whenever caseNumber is sent: an unscoped case-number lookup is refused, free. An "
        "unknown code is refused and is not charged."
    ),
    **{
        (tool, "year"): (
            "The decision year as stored. Some matters carry a year but no decisionDate "
            "(mostly APTEL and CAT), so a year filter can return rows with no date: read "
            "dateQuality on each matter."
        )
        for tool in ("list_india_tribunal_matters",)
    },
    **{
        (tool, "bench"): (
            "The bench or seat, matched exactly as the forum spells it, usually a slug such "
            "as `nclt_ahmedabad` or `cat_cis_guwahati` (DRT and DRAT use `DRAT Allahabad`). "
            "Copy the value from a matter's `bench`: a composed name matches nothing. On NCLT the stored bench often names a different "
            "city from the one in caseNumber: check caseNumber before relying on it."
        )
        for tool in ("list_india_tribunal_matters",)
    },
    **{
        (tool, "isJudgment"): (
            "Narrow to judgments (`true`) or to everything else (`false`). Read per forum: "
            "`false` is a case listing with no document in some forums and an order sheet "
            "in others (see `files` in list_india_tribunal_forums)."
        )
        for tool in ("list_india_tribunal_matters",)
    },
    ("list_india_tribunal_matters", "caseNumber"): (
        "The forum's own case number, matched exactly. Copy it from a matter rather than "
        "retyping: forums punctuate differently (`O.A./796/2024`, `C.P. (IB)/46/BEN/2019`, "
        "`ITA 1073/DEL/2014`). Not a text search: send words as q."
    ),
    ("list_india_tribunal_matters", "q"): (
        "Omit to browse. Words to find, all required, as whole words in any order; double "
        "quotes require a phrase. What is searched depends on scope: with the default "
        "(metadata) a miss does not show that a document is silent on the point."
    ),
    # US case law, added 2026-11-21. Only the parameters whose inherited text says too
    # little for a model to use them well; the rest keep the API's own short prose.
    ("search_us_cases", "query"): (
        "Words, or a quoted phrase, matched against opinion text. Keyword matching, "
        "not meaning: use the opinion's own vocabulary (`qualified immunity`, not "
        "`police cannot be sued`)."
    ),
    ("search_us_cases", "dateFrom"): "Earliest decision date, YYYY-MM-DD. Optional.",
    ("search_us_cases", "dateTo"): "Latest decision date, YYYY-MM-DD. Optional.",
    ("search_us_cases", "publicationStatus"): (
        "Only decisions with one of these publication statuses; omit for all. A "
        "result's `publicationStatus` says which one it has."
    ),
    ("count_statute_sections", "excludeRepealed"): (
        "Only sections with an affirmatively dead status are excluded. "
        "Sections with no recorded status are kept. US Code follows the current "
        "release point, so a section repealed after it closed is counted until "
        "the next refresh."
    ),
    ("get_section_changes", "sinceId"): (
        "Return only changes with an `id` greater than this, to poll forward. Implies "
        "`order=asc`. Ids only grow, so this is exact; carry the response `cursor` "
        "forward."
    ),
    ("list_session_laws", "order"): (
        "`asc` (default) sorts by session code, then law id; `desc` is the exact "
        "reverse (newest session first). Law ids sort as text. Keep the same `order` "
        "across pages: changing it with a cursor is a 422."
    ),
    ("search_session_laws", "session"): (
        "One session, by the code `session.code` reports (`2025R`, `2025S1`). "
        "Case-sensitive. Applies to every kind of match, so a narrow session can leave "
        "fewer than `limit` laws on a page."
    ),
    ("search_us_statutes", "excerptChars"): (
        "Characters of matching text in each `excerpt`, 100 to 600 (default 500). A "
        "ranking preview, not the section: use `includeBody` or "
        "`get_us_statute_section_text` for the full text."
    ),
    ("search_acts", "cursor"): (
        "The nextCursor of the previous page; omit for the first. Bound to the "
        "query: change a filter and an old cursor is refused. A ranked search "
        "reaches at most 100 results: narrow with filters to go deeper."
    ),
    ("search_acts", "query"): (
        "Optional. With it, a ranked search over provisions (one row per provision). "
        "Without it the call browses acts (one row per act) by the filters, ordered "
        "by sort, at the browse price. Provision filters (provisionType, "
        "sectionType, legalSubject, sectionNumber, isSubordinate, matchType, "
        "excludeRepealed) are search-only."
    ),
    ("search_acts", "sectionNumber"): (
        "Exact section number in the publisher's numbering, which is not an "
        "integer: `498A` and `2-A` occur, and the suffix is part of the number. "
        "get_act_structure lists an act's section numbers."
    ),
    ("search_acts", "sort"): (
        "Browse only (no query): `year_desc` (default), `year_asc`, `title_asc`, "
        "`title_desc`, or `relevance` with actTitle; `popular` is an old alias of "
        "`year_desc`. Implausible years (before 1700) sort last. Refused with a query."
    ),
    ("search_acts", "yearFrom"): (
        "Earliest enactment year, inclusive, on the publisher's own year field, "
        "which is sometimes corrupt (a value below 1800 finds those rows). A "
        "subordinate instrument is often filed under its parent Act's year."
    ),
    ("list_india_tribunal_matters", "judge"): (
        "Matters whose judges list names this judge, whole words, any case "
        "(`singh` matches `N N Singh`, not `Singhania`); quotes match a phrase. "
        "Only CAT, DRT, TDSAT and some RERA matters record judges."
    ),
    ("list_india_tribunal_matters", "party"): (
        "Matters whose petitioner or respondent holds these words, whole words, "
        "in one party; quotes match a phrase (`\"Union of India\"`). IBBI records "
        "no parties and some forums only the petitioner: use q for the title."
    ),
    ("list_india_tribunal_matters", "scope"): (
        "With q: `metadata` (default) searches title, parties and case "
        "number, `text` the parsed text of documents, with snippets and "
        "page numbers, `all` both. Text coverage is partial: see textCoverage "
        "on list_india_tribunal_forums."
    ),
    ("india_act_record", "amendmentsType"): (
        "With include=amendments: keep one footnote class. Nominal and verbal "
        "spellings are both accepted (`substitution`, `substituted`)."
    ),
    ("get_corresponding_provisions", "act_code"): (
        "`ipc` and `bns` return the same mapping, as do `crpc` and `bnss`. "
        "Case-insensitive. `iea` and `bsa` are accepted but return 404 "
        "until their mapping is available."
    ),
    ("list_statute_divisions", "excludeRepealed"): (
        "Only sections with an affirmatively dead status, including "
        "repealed, superseded or renumbered, are excluded. Sections with no "
        "recorded status are kept, not treated as repealed."
    ),
    ("search_acts", "department"): (
        "Accepts both regulator slugs such as `sebi` and `rbi` and "
        "free-text state department names such as `Law Department`. Values "
        "are not limited to a fixed enum or a uniform slug format. "
        "get_coverage with include filters lists the values with the most data "
        "behind them."
    ),
    ("search_acts", "legalSubject"): (
        "Accepts one value or a list, matched against subject "
        "classifications assigned at ingest."
    ),
    ("search_acts", "matchType"): (
        "One of `any` (default, ranked by meaning), `all` (every word), "
        "`phrase` (the exact phrase) or `boolean`: `query` is a terms-and-connectors "
        "expression (AND, OR, NOT, \"phrases\", wildcards, `~N` fuzzy, `/N` and `+N` "
        "proximity) answered exhaustively with an exact `total`, or refused uncharged "
        "when it cannot be answered exactly. `all` and `phrase` use the same exhaustive "
        "index when they can; otherwise they filter the top ranked candidates only, so "
        "narrow with structured filters first."
    ),
    # --- Added 2026-11-27, with the India act-record consolidation -------------
    # The backend folded five routes into the ones below (the old routes are
    # deprecated and are not tools), and rewrote several descriptions past the
    # 260-character budget. Tool names, never routes: a model calls tools.
    ("get_act_section", "include"): (
        "`body`, `history` and/or `references`, comma-separated. `body` adds the "
        "provision's text (billed at the body price). `history` adds the first 100 "
        "recorded amendment events, `references` the acts and sections cited, at no "
        "extra charge."
    ),
    ("get_changes", "actId"): (
        "Only this act's change events, from an id returned as `actId` on a "
        "row or by resolve_india_citations. Order and paging are unchanged and "
        "`withdrawnCandidates` is empty. An id with no row in the window gives "
        "an empty page and a `note`, not an error."
    ),
    ("get_coverage", "include"): (
        "`filters` adds `data.filters`: the category, state and department "
        "values (with counts) that search_acts accepts, with "
        "`truncated` naming any partial list. Comma-separated. Omit for the "
        "census alone."
    ),
    ("get_corresponding_provisions", "newSection"): (
        "A section of the SUCCESSOR code, e.g. `103` for the BNS or `482` for "
        "the BNSS. An unbracketed value also matches its sub-provisions (`103` "
        "returns `103(1)` and `103(2)`); `103(1)` returns only itself. Combine "
        "with `section` to require both. A filter that matches nothing "
        "returns an empty list with a note, not a 404."
    ),
    **{
        (tool, "state"): (
            "Jurisdiction slug. `central` means Union legislation: every act "
            "whose category is `central` plus the regulator instruments filed "
            "under state `central`, so the union of the two, not a subset. "
            "Counts per jurisdiction: get_coverage."
        )
        for tool in ("search_acts",)
    },
    **{
        (tool, "asAtDate"): (
            "YYYY-MM-DD the conduct or document belongs to; it picks a side of "
            "the 2023 recodification. Without it a criminal section number "
            "resolves to both the old code and its replacement. Before "
            "2024-07-01 the old code answers (IPC, CrPC, Evidence Act); from "
            "that date the new one (BNS, BNSS, BSA)."
        )
        for tool in ("resolve_india_citations",)
    },
    # Three parameters the API added in early September 2026 that had no curated
    # entry, found 2026-09-03 when the OpenAPI fixtures were regenerated: their
    # inherited prose was 865 + 656 + 1,147 = 2,668 characters riding in every
    # agent's context on every turn. The API reference is the right place for the
    # long version; each one below keeps the fact a CALLER cannot guess and drops
    # the rest.
    ("get_us_statute_section_text", "asOf"): (
        "Text as it stood on this date (`YYYY-MM-DD`), same cost. A future date returns "
        "the text the publisher already prints for that day, when we hold it. For a past "
        "date read `asOf.engine` first. `observed_change` is a RECONSTRUCTION from "
        "observed changes, not an archive: `asOf.isBounded` true means no change "
        "affecting the date was observed, limited by when capture began, not by the law. "
        "`stored_edition` (U.S. Code, CFR_ANNUAL, Copyright Compendium, OFAC FAQs) is a "
        "held published edition, and there `isBounded` true means the date is inside "
        "one. A section we cannot rebuild, or a date no held text covers, returns "
        '`source: "unavailable"` with no text and is refunded.'
    ),
    ("get_us_statute_section_text", "pinpoint"): (
        "Return one subsection in `pinpoint` beside the whole body. Parenthesised "
        "labels, outermost first, without the section number: `(c)`, `(c)(1)`, "
        "`(d-1)`. Same cost. Malformed, or sent with `asOf`, is an uncharged 422. "
        "Read `pinpoint.matched`: a missing subsection is `matched: false`, never "
        "the whole section."
    ),
    ("get_us_statute_section_text", "format"): (
        "Which representations to return. `both` (default) is `html` + `plain`, the "
        "same text twice, so `plain` or `html` alone roughly halves the payload at the "
        "same price. `all` adds `markdown` (a third full copy, opt-in). `markdown` "
        "returns only `markdown`, falling back to `plain` with a `note` when the "
        "section has no structured rendering. `content` and `operative` return only "
        "the split text, about 1 KB instead of 30 KB on a long section. The split covers "
        "US Code, CFR, state statute, state constitution, state court rule and some "
        "federal rule sections. A section that cannot be split, including every state "
        "regulation, returns `plain` with a `note` and a null `content`, so read `note` "
        "instead of assuming it is empty."
    ),
    ("search_us_statutes", "layout"): (
        "Line breaks in each inline `body`, read only with includeBody. `reflowed` "
        "(default) joins hard-wrapped lines, `source` keeps the publisher's. Same "
        "cost. `bodyLayout` on each row says which was served."
    ),
    ("list_us_courts", "include"): (
        "`coverage` adds what we hold for each court: dated decisions, first and "
        "last year, newest decision and last addition. `coverage.years` also counts "
        "them per year. Free either way."
    ),
    ("search_us_cases", "sort"): (
        "`relevance` (default), `decision_date` (newest first), `decision_date_asc` "
        "or `cited_by`. The last three reorder the best matches, not every match, "
        "so narrow the query when order matters."
    ),
    ("get_us_statute_section_text", "layout"): (
        "Line breaks in the returned text. `reflowed` (default) joins page-width "
        "wraps into sentences. `source` keeps the publisher's line breaks exactly. "
        "Same cost. `pinpoint` offsets (`charStart`, `charEnd`) belong to the "
        "layout you asked for, so never mix offsets across layouts. The response's "
        "`layout` says which was served."
    ),
    ("get_us_statute_section_text", "structured"): (
        "When true, also returns a `subsections` tree for pincite addressing and "
        "`markdown` as that tree in nested lists, at the same cost. It overrides the "
        "table-preserving markdown that `format=all` or `markdown` would otherwise "
        "give, so leave it off when you need the tables."
    ),
    ("list_statute_divisions", "article"): (
        "Article to drill into: a constitution's article or amendment (`Article III`, "
        "`Amendment XIV`), or any state-code node with `kind: article` (New York's "
        "codes, Delaware's UCC articles outside a chapter). Can be combined with "
        "`chapter`. Pass the `identifier` exactly as the listing returned it."
    ),
    ("list_statute_divisions", "code"): (
        "Code to drill into, from a node with `kind: code`: a state code (`tx_pe`), a "
        "federal rule set (`frcp`), or a state court rule set (`SCR61`, with "
        "`corpusType=STATE_RULES` and `state`)."
    ),
    ("list_statute_divisions", "subchapter"): (
        "Subchapter to list, from a node with `kind: subchapter`: a U.S. Code "
        "subchapter (with `titleNumber` and `chapter`) or a state or court-rule "
        "subchapter (with `code`). Case-insensitive."
    ),
    ("list_statute_divisions", "act"): (
        "State codes and court rules only: the act to list, from a node with `kind: act` (an "
        "Illinois act inside an ILCS chapter, a Pennsylvania unconsolidated act). "
        "Needs `code`."
    ),
    ("list_statute_divisions", "division"): (
        "Division to list, from a node with `kind: division`: a U.S. Code division "
        "(Title 54, 42 U.S.C. ch. 157; needs `titleNumber`) or a state or regulation "
        "code division (California; needs `code` and the levels above it)."
    ),
    ("list_statute_divisions", "part"): (
        "Part to drill into, from a node with `kind: part`: a CFR part, a U.S. Code "
        "part (needs `titleNumber`), or a part of a state code or court rule set "
        "(needs `code`). Pass the `identifier` exactly as the listing returned it."
    ),
    ("list_statute_divisions", "subtitle"): (
        "Subtitle to list, from a node with `kind: subtitle`: a U.S. Code subtitle "
        "(needs `titleNumber`) or a state code subtitle (needs `code` and the `title` "
        "it sits in)."
    ),
    ("search_us_statutes", "article"): (
        "Article label(s) to scope to, exactly as `list_statute_divisions` returns "
        "them (`Amendment XIV`, `Article IV`, New York's `2-A`). Needs `corpusType` "
        "`CONSTITUTION`, `STATE_CONSTITUTION` (plus `state`), or `STATE` / "
        "`REGULATION` (plus `code`); otherwise 422 before any charge."
    ),
    ("search_us_statutes", "agency"): (
        "Federal Register agency: slug (`environmental-protection-agency`), full name "
        "or acronym (`EPA`); a list matches any. An ambiguous acronym (`FS`) or an "
        "unknown agency is a 422, never a charge. Only `FEDERAL_REGISTER` and "
        "`EXECUTIVE_ACTION` carry an agency."
    ),
    ("get_act_section", "section_number"): _IN_SECTION_NUMBER,
    ("search_us_statutes", "includeBody"): (
        "Return each hit's full text inline on `body`, instead of one "
        "`/section/{actId}/body` call per hit. Buys latency, not a discount: the "
        "search price PLUS the body price for every row that returns text, see "
        "get_credit_usage. ⚠️ It multiplies with `limit`, so a large limit makes one "
        "expensive call. Rows with no text are not charged, so read `creditsConsumed`. "
        "Prefer this over a bigger `excerptChars`: an excerpt is windowed around "
        "the match and can start mid-section, so it is not safe to quote."
    ),
    ("search_us_statutes", "includePinpoint"): (
        "Name the subsection each hit matched, in `pinpoints` keyed by `actId` (e.g. "
        "`625 ILCS 5/11-601(c)(1)`, with its text and offsets). Free: the price and "
        "the results do not change, and it never fails the search. A hit it cannot "
        "name says why in `reason`; `located: false` means your words did not point "
        "at a subsection. Adds a few hundred ms per page."
    ),
    # --- search_us_statutes: 19,242 bytes, 38% of the whole US catalogue -----
    ("search_us_statutes", "source"): (
        "The named body of law within a `corpusType` that folds several together: "
        "`FEDERAL_RULES` into `frcp`/`fre`/`sct`, `CFR` into `far`/`dfars`, "
        "`AGENCY_GUIDANCE` into ~34 agency sources, `AGENCY_ADJUDICATION` into "
        "`olc_opinion`/`mspb_precedential`/`mspb_nonprecedential`. Every result "
        "carries its own `source`, so a hit's value can be passed straight back."
    ),
    # 🔴 This sentence RESTATES the `enum` sitting beside it, which is the one
    # thing `schema_slim` never touches. It is written out anyway because the
    # bare tokens do not say which ones need `state`, and that pairing is the
    # single most common 422. The cost is that it goes stale silently: it sat
    # missing `AGENCY_ADJUDICATION` and `STATUTE_COMPILATION` after both landed
    # on 2026-09-03, so an agent reading the description would never pass either
    # even though the enum accepted them. `test_schema_slim.py::
    # test_a_description_that_lists_enum_values_lists_all_of_them` now fails on
    # exactly that, so the next token cannot drift the same way.
    ("search_us_statutes", "corpusType"): (
        "Restrict to one corpus, or several as a list. Federal: `USC`, "
        "`USC_ANNUAL` (published past editions), `CFR`, `CFR_ANNUAL` (same, "
        "superseded by construction), `CONSTITUTION`, `FEDERAL_RULES`, "
        "`FEDERAL_REGISTER`, `FEDERAL_REGISTER_NOTICE` (a curated slice, "
        "not the whole series), `EXECUTIVE_ACTION`, `AGENCY_GUIDANCE`, "
        "`SENTENCING_GUIDELINES`, `US_TAX_TREATY` (IRS income tax treaties "
        "and technical explanations), `US_TREATY` (the Senate treaty record: "
        "treaties, resolutions of advice and consent, Treaty Documents), "
        "`SESSION_LAW` (Statutes "
        "at Large, as enacted), `STATUTE_COMPILATION` (an act as amended "
        "through a stated later law), `AGENCY_ADJUDICATION` (DOJ Office of "
        "Legal Counsel opinions and MSPB decisions), `FEDERAL_LOCAL_RULES` "
        "(courts of appeals' circuit rules). Pair with `state`: "
        "`STATE`, `REGULATION`, `STATE_RULES`, `STATE_CONSTITUTION`, "
        "`STATE_AGENCY_GUIDANCE`, `STATE_AG_OPINION`, `STATE_REGISTER` "
        "(register notices as printed, not codified law), `JURY_INSTRUCTION` "
        "(pattern text, not law), `ETHICS_OPINION` (persuasive, not binding), "
        "`STATE_EXECUTIVE_ORDER` (governors' orders, not federal "
        "`EXECUTIVE_ACTION`), `MUNICIPAL_CODE` (city or county ordinances as "
        "codified). Those four may return no results until loaded. "
        "Also: `FEDERAL_BILL` (bills, not law), `FEDERAL_RULES_ANNUAL` (past "
        "texts), `FEDERAL_RULES_PROPOSED` (pending amendments), `UNIFORM_ACT` "
        "(model text), `TRIBAL_CODE`, `JUDGE_PROCEDURES` (federal judges' standing "
        "orders and practices), `COURT_FORM`, `MILITARY_JUSTICE`, "
        "`STATE_ETHICS_DISCIPLINE`, `STATE_PUC_ORDER`, `STATE_LICENSING_ACTION`. "
        "Omit for all. "
        "Currency: attorney general opinions (`STATE_AG_OPINION`), register notices "
        "(`STATE_REGISTER`), statute compilations (`STATUTE_COMPILATION`) and the "
        "four above return "
        "`goodLawStatus` `unknown` by design. Annual editions (`CFR_ANNUAL`, "
        "`USC_ANNUAL`) return `not_good_law` because a later edition supersedes them."
    ),
    ("search_us_statutes", "changedSince"): (
        "Only sections we OBSERVED changing on or after this date (`YYYY-MM-DD`). "
        "Observed, not effective: the date we saw it, an upper bound on when it took "
        "effect. Capture began long after the corpus did and events sweep at 24 "
        "months, so empty means no captured change, never that nothing was amended."
    ),
    ("search_us_statutes", "excludeRepealed"): (
        "Drop sections whose own status says they are not operative (repealed, "
        "renumbered, transferred, expired, superseded, omitted, and the rest). "
        "Removes what we KNOW is dead; it does not promise the remainder is good "
        "law. Read `goodLawStatus` per result to tell them apart: `good_law` is "
        "checked, `unknown` means no currency verdict is asserted."
    ),
    ("search_us_statutes", "actStatus"): (
        "Positively scope to raw publisher statuses: `repealed` for dead law only, "
        "`in_force` for sections affirmatively marked current. The inverse of "
        "`excludeRepealed`, and what a compliance diff asking what was LOST needs. "
        "Combining a dead status with `excludeRepealed: true` is rejected 422."
    ),
    ("search_us_statutes", "state"): (
        "Jurisdiction. A 2-letter code for one of the 52 supported US jurisdictions "
        "(50 states + DC + PR), or `federal` for USC / CFR / Constitution / federal "
        "rules. Pass a list to search several at once. Case-insensitive. Omit to "
        "search every jurisdiction. Leave it unset when the query is a citation that "
        "already names its jurisdiction (`42 U.S.C.`, `C.F.R.`, `Fed. R. Civ. P.`, "
        "`U.S. Const.`): a state filter excludes federal law. Never carry a state over "
        "from an earlier question."
    ),
    # 🔴 Longer than the budget on purpose (see `uncurated_overruns`): this is
    # the ONE place a model reads the Boolean syntax, and each clause below is a
    # mistake that otherwise costs a wrong result set rather than an error. A
    # space making a phrase, lowercase connectors being words, and legal-service
    # precedence (OR tightest) all differ from what a model assumes by default.
    # The full grammar is in the `vaquill://guide` resource, which costs nothing
    # per turn; this keeps what a first call needs to be right.
    ("search_us_statutes", "matchType"): (
        "`any` (default) ranks by meaning, for a question. `all`: every word; "
        "`phrase`: the words in order. `boolean`: `query` is a terms-and-connectors "
        "expression and ONLY sections satisfying it return, ranked; use it for exact "
        "logic (alternatives, exclusions, proximity, word forms), not for a question "
        "or a citation. Operators are UPPERCASE: `AND` `OR` `NOT`, `/s` same "
        "sentence, `/p` same paragraph, `/5` within 5 words (`+s` `+p` `+5`: left "
        'term first), `"exact phrase"`, `retaliat*` (3+ characters first, at most '
        "20), `wom?n`, `atleast3(term)`, `( )`. Adjacent bare words are a PHRASE, "
        "so write `AND`; lowercase and/or/not are words; no stemming. OR binds "
        "tightest, then /N, /s, /p, AND, NOT: parenthesize. Check `parsedQuery`, "
        "and fix what `queryWarnings` names. A 422 is free and names the error and "
        "position, or says the expression is too heavy to verify: narrow "
        "`state`/`corpusType` or use fewer /s /p. Empty means no match in scope; "
        "loosen before calling it absent."
    ),
    ("search_us_statutes", "query"): (
        "A natural-language question or a citation; with matchType `boolean`, an "
        'expression such as `"security deposit" /s (return OR refund) NOT '
        "commercial`. 2 to 500 characters."
    ),
    ("count_statute_sections", "query"): (
        "A Boolean expression to count, with matchType `boolean` (syntax as on "
        "search_us_statutes). Omit to count the whole scope. A natural-language "
        "question cannot be counted: rank it with search_us_statutes."
    ),
    ("search_us_statutes", "code"): (
        "Restrict to specific state statutory codes, e.g. `tx_pe` for the Texas Penal "
        "Code. Values are the `actId`s from list_statute_divisions. List allowed, "
        "across states. The only way to scope below a whole jurisdiction: `state=tx` "
        "alone searches all ~15 Texas codes."
    ),
    ("search_us_statutes", "fields"): (
        'Return only these result fields, e.g. `["title", "excerpt"]`. A result '
        "carries 40+ fields, most null on any given row. `actId` and `citation` are "
        "always included. Unknown names are rejected 422. Omit for the full object."
    ),
    ("search_us_statutes", "yearFrom"): (
        "Only sections last amended in or after this year; pair with `yearTo` for a "
        "window. Tracks the publisher's own amendment credit, not when we rebuilt "
        "the corpus. About a fifth of sections carry no credit and are excluded once "
        "either bound is set."
    ),
    ("search_us_statutes", "yearTo"): (
        "Only sections last amended in or before this year. This filters the LAST "
        "amendment, so a section amended in 2025 is excluded by `yearTo=2024` even "
        "though it existed in 2024. A currency filter, not point-in-time retrieval."
    ),
    ("search_us_statutes", "chapter"): (
        "One or more chapters within a title or code, e.g. `21` for USC Title 42 "
        "Chapter 21. Pass a hit's `parent.chapter` back to search its neighbors. "
        "Chapter numbers repeat across titles, so pair with `titleNumber` (USC) or "
        "`code` (state); an unpaired chapter is rejected."
    ),
    ("search_us_statutes", "part"): (
        "One or more parts within a title, e.g. `240` for 17 C.F.R. Part 240. The CFR "
        "counterpart to `chapter`: pass a hit's `parent.part` back. Pair with "
        "`titleNumber`; an unpaired part is rejected."
    ),
    # Two paging contracts behind one parameter since 2026-10-23: a ranked
    # search stops at 70, a Boolean one pages to the end of the matches.
    ("search_us_statutes", "offset"): (
        "Results to skip. Pages never repeat or drop a result. Ranked modes stop at "
        "70. `boolean` pages to the end (up to 10,000): send the response's "
        "`nextOffset` until it is absent and `hasMore` is false; never compute it, "
        "as a page can hold fewer rows than `limit`. `totalMatches` counts every "
        "match across pages: exact when `totalMatchesExact` is true, an upper bound "
        "when false."
    ),
    ("get_session_law_body", "session_law_id"): (
        "A state session law id, e.g. `SSL_MN_2025R_G_Y2025_C1`, from "
        "list_session_laws or get_session_law. Pass the id, not a citation: "
        "resolve a citation with get_session_law first. Federal `SAL_` ids 404."
    ),
    ("get_session_law_body", "version"): (
        "Read this version of the text instead of the current one: a `version` "
        "from get_session_law_versions. Omit for the current version. A cursor "
        "belongs to its version (a 409 on another), an unlisted number is a "
        "refunded 404 and a value below 1 is a 422. A withheld law's older "
        "version needs `includeUnverified=true`, as its current text does."
    ),
    ("get_session_law_body", "includeUnverified"): (
        "Opt in to the text of a law we hold but do not serve (`textStatus: "
        "withheld`). Default `false`: it answers `available: false`. With `true` "
        "the text is returned when the reason is one we can label, and every page "
        "carries `textReliability`, `reasonCode` and a `notice` to show beside it: "
        "the text MAY show deleted or vetoed law as enacted. A law whose licence "
        "bars use, or whose text failed validation, is never served."
    ),
    ("search_session_laws", "includeUnverified"): (
        "Opt in to results for laws we hold but do not serve for their text "
        "(`textStatus: withheld`). Default `false` leaves them out. With `true` "
        "they are returned and each carries `textReliability`, `reasonCode` and a "
        "`notice`; the text MAY show deleted or vetoed law as enacted. A law "
        "whose licence bars use is never returned."
    ),
    ("list_statute_divisions", "chapter"): (
        "Chapter to drill into (USC, CFR and state codes), or the first level "
        "inside a court rule set (`kind: chapter`; needs `code`). On CFR it lists "
        "the chapter's parts and needs `titleNumber`; with `part` it is not needed."
    ),
    ("list_statute_divisions", "subpart"): (
        "Subpart to list (`kind: subpart`): a U.S. Code or CFR subpart (needs "
        "`part` and `titleNumber`), or a state regulation subpart such as "
        "Louisiana's or Mississippi's (needs `code` and the `part`). "
        "Case-insensitive."
    ),
    ("list_statute_divisions", "subjectGroup"): (
        "CFR only: the subject group to list (`kind: subjectGroup`), as the "
        "heading the listing returned or its eCFR id (`ECFR` and 15 hex digits), "
        "which needs no `subpart`. Needs `titleNumber` and `part`. "
        "Case-insensitive."
    ),
    ("list_statute_divisions", "agency"): (
        "State regulations only: the agency to list (`kind: agency`), as a listing "
        "returned it, e.g. Maine `144`. A chapter number repeats under different "
        "agencies, so name the agency to open the right chapter. Needs `code`."
    ),
    ("get_session_law_body", "cursor"): (
        "The previous page's nextCursor, unchanged; omit for the first page. "
        "Tied to the exact text: an unknown or expired cursor is a 422, one from "
        "before the text was re-collected is a 409 (start again). Never charged. "
        "Send cursor or startChar, not both."
    ),
    ("get_session_law_body", "startChar"): (
        "Start the page at this 0-based character offset (the scale of pageStart "
        "and totalChars) to jump to a known place without paging. Same page size "
        "and price as any page. Send startChar or cursor, not both. At or past "
        "the end of the text is a 422, refunded."
    ),
    ("get_session_law_body", "expectTextSha256"): (
        "The textSha256 you read under, lowercase hex, 16 to 64 characters. If "
        "the text has since been re-collected the answer is a 409 and nothing is "
        "charged. Use with startChar, which has no version binding of its own."
    ),
    ("list_session_laws", "jurisdiction"): (
        "REQUIRED. The two-letter code of the state to list, `dc` or `pr`, "
        "case-insensitive; one jurisdiction per call. `federal` or an unknown "
        "code is a 422. A state with no held session laws returns an empty page "
        "with a coverage note, not charged."
    ),
    ("list_session_laws", "session"): (
        "Only laws from this session, with the code exactly as session.code "
        "reports it (`2025R` regular, `2025S1` first special). Case-sensitive. A "
        "code that matches nothing returns an empty page, which is charged."
    ),
    ("list_session_laws", "series"): (
        "Only laws in these numbering series (OR), as a result's series reports "
        "it; `general` is most states' ordinary chapter sequence. Not every state "
        "uses every series. An unknown value is a 422; a valid one that matches "
        "nothing is an empty, charged page."
    ),
    ("list_session_laws", "instrumentType"): (
        "Only these kinds of measure (OR); `act` is an ordinary law. An unknown "
        "value is a 422; a valid kind that matches nothing is an empty, charged "
        "page."
    ),
    ("list_session_laws", "approvedFrom"): (
        "Only laws approved (signed) on or after this date, `YYYY-MM-DD`, "
        "inclusive. A law with no printed approval date, or a derived one "
        "(approvedDateDerived: true), never matches. Pair with approvedTo; an end "
        "before the start is a 422."
    ),
    ("list_session_laws", "effectiveFrom"): (
        "Only laws with an effective date on or after this date, `YYYY-MM-DD`, "
        "inclusive; a law matches when its effectiveFirst to effectiveLast span "
        "overlaps the window. A law with no held effective date never matches, "
        "though it may be in force. For one day, send it as both bounds."
    ),
    ("list_session_laws", "enactmentOutcome"): (
        "Only laws with one of these outcomes (OR), for example `vetoed` or "
        "`pocket_veto`, as enactmentOutcome reports it. An unknown value is a "
        "422; a valid outcome that matches nothing is an empty, charged page."
    ),
    ("list_session_laws", "hasText"): (
        "true: only laws whose text is served (textStatus held), the ones "
        "get_session_law_body returns. false: only laws without served text. "
        "Omit for both. Combines with textStatus by AND."
    ),
    ("list_session_laws", "textStatus"): (
        "Only laws with this text status: `held` (served), `withheld` (held but "
        "kept back for a measured defect), `not_held` (known, no text) or "
        "`pending` (collected, not yet verified). Omit for all."
    ),
    ("list_session_laws", "isLaw"): (
        "true: only measures that are law. false: only numbered measures that "
        "are not (a vetoed bill, a pocket veto). Omit for both. A measure whose "
        "outcome is unsettled matches neither; use enactmentOutcome for those."
    ),
    ("list_session_laws", "updatedSince"): (
        "Only laws whose record changed on or after this date (`YYYY-MM-DD`, "
        "midnight UTC, by updatedAt), for sync jobs. A day with no change returns "
        "an empty page, which is charged."
    ),
    ("list_session_laws", "q"): (
        "Only laws whose title or printed bill number contains this text, "
        "case-insensitive. A plain substring, with no stemming or ranking (use "
        "search_session_laws for that). Bill numbers match as printed "
        "(`S.F.No. 1552`). 3 to 100 characters."
    ),
    ("list_session_laws", "cursor"): (
        "The previous page's nextCursor, unchanged, sent with the same filters "
        "(limit may change). A cursor we did not issue, an expired one or one "
        "sent with different filters is a 422; restart without it. Omit for the "
        "first page."
    ),
    ("search_session_laws", "query"): (
        "Plain words, a quoted phrase (matched verbatim), a citation (`63-3004`), "
        "a code section or a bill number (`S.F.No. 1552`). Unquoted words are "
        "stemmed and matched as the legislature wrote them, so use the act's "
        "vocabulary. 2 to 300 characters."
    ),
    ("search_session_laws", "series"): (
        "Limit to these numbering series (OR), as a result's series reports it; "
        "`general` is most states' ordinary chapter sequence. An unknown value is "
        "a 422, never charged."
    ),
}

# Keyed by parameter name alone, applying wherever that name appears, in EVERY
# jurisdiction. Reserved for parameters that are genuinely THE SAME everywhere.
# A name that means one thing in the US and another in India (`act_id`,
# 2026-11-25) belongs in the tool-scoped table above, never here. A tool-scoped
# entry above wins.
# Empty since 2026-12-03: its one entry described `Idempotency-Key`, which
# `server._ALWAYS_HIDDEN_PARAMS` removes from every tool, so no model ever saw it.
PARAM_DESCRIPTIONS: dict[str, str] = {}


# ---------------------------------------------------------------------------
# Tool titles
# ---------------------------------------------------------------------------

# The DISPLAY name a client shows beside each tool. FastMCP derives one from the
# tool name when this is unset, which title-cases the underscores and produces
# "Get Us Statute Section Text": correct English, wrong acronym, and the word
# "Us" reads as the pronoun. The Anthropic connector directory also REQUIRES a
# title on every tool and syncs these into the submission, so they are
# user-facing copy rather than an internal label.
#
# Written as verb-free noun phrases where the tool reads and verb-first where it
# writes, so a reader scanning a list can tell the two apart without opening the
# description. A name absent from this map still gets FastMCP's derived title,
# so an unmapped new tool degrades rather than breaks; the guard in
# `test_annotations_and_order.py` fails on an acronym mangled that way.
TOOL_TITLES: dict[str, str] = {
    # --- US: retrieval -----------------------------------------------------
    "search": "Search US Law",
    "fetch": "Fetch Document",
    "search_us_statutes": "Search US Statutes",
    "get_us_statute_section": "Statute Section Metadata",
    "get_us_statute_section_text": "Statute Section Text",
    "get_sections_batch": "Statute Sections (Batch)",
    "list_statute_divisions": "Browse Code Structure",
    "list_statutes_coverage": "Corpus Coverage",
    # --- US: citation and context ------------------------------------------
    "resolve_statute_citation": "Resolve Citation",
    "resolve_statute_citations_batch": "Resolve Citations (Batch)",
    "get_section_cited_by": "Sections Citing This One",
    "get_section_cross_state": "Same Rule in Other States",
    "get_section_definitions": "Defined Terms in Section",
    "get_section_neighbors": "Adjacent Sections",
    "get_section_changes": "Section Change History",
    # --- US: state session laws ---------------------------------------------
    "list_session_laws": "State Session Laws",
    "get_session_law": "State Session Law Record",
    "get_session_law_body": "State Session Law Text",
    "get_session_laws_batch": "State Session Laws (Batch)",
    "search_session_laws": "Search State Session Laws",
    "get_session_law_changes": "Session Law Change Feed",
    "get_session_law_versions": "State Session Law Versions",
    # --- US: case law ---------------------------------------------------------
    "search_us_cases": "Search US Case Law",
    "get_us_case": "US Case Record",
    "get_us_opinion": "US Opinion Text",
    "resolve_case_citations": "Resolve Case Citations",
    "get_us_cases_batch": "US Cases (Batch)",
    "get_case_citations": "Case Citation Graph",
    "get_opinion_citations": "Opinion Citation Graph",
    "get_case_parentheticals": "How Later Cases Describe a Case",
    "list_us_cases": "US Cases by Filter",
    "get_us_opinions_batch": "US Opinions (Batch)",
    "list_us_judges": "US Judges",
    "list_us_courts": "US Courts",
    "get_us_judge": "US Judge Profile",
    # Unpublished while the route is off. Restore when it is served.
    # "get_case_treatment": "Case Citator Status",
    "get_case_statutes": "Statutes Cited by a Case",
    # Unpublished while the route is off. Restore when it is served.
    # "get_statute_cases": "Cases Citing a Statute",
    "list_us_dockets": "US Dockets",
    "get_us_docket": "US Docket Record",
    "get_section_rulemaking": "Federal Register Documents for a CFR Section",
    "get_part_rulemaking": "Federal Register Documents for a CFR Part",
    "get_rulemaking_docket": "Regulations.gov Docket",
    "list_rulemaking_dockets": "Regulations.gov Dockets",
    "list_docket_documents": "Documents in a Docket",
    "list_rulemaking_committee_records": "Rules Committee Records",
    "get_rulemaking_committee_record": "Rules Committee Record",
    "get_rulemaking_rin": "Rulemaking by RIN",
    "list_rin_agenda": "Unified Agenda History of a RIN",
    "get_rulemaking_coverage": "Rulemaking Coverage",
    "get_section_enactments": "Session Laws Affecting a Section",
    "extract_statute_citations": "Extract Citations from Text",
    # --- US: sizing and account ---------------------------------------------
    "count_statute_sections": "Count Sections in a Scope",
    "get_credit_balance": "Credit Balance",
    # --- Shared -------------------------------------------------------------
    "get_pricing": "Credit Pricing",
    # --- India --------------------------------------------------------------
    # `search` and `fetch` are registered once per jurisdiction under the SAME
    # tool name, so the map is keyed by a suffixed alias here and each India
    # registration asks for its own. Two servers, two catalogues, never both in
    # one client.
    "search_in": "Search Indian Legislation",
    "fetch_in": "Fetch Indian Enactment",
    "search_acts": "Search Indian Acts",
    "get_corresponding_provisions": "IPC/CrPC to BNS/BNSS Mapping",
    "get_coverage": "India Corpus Coverage",
    "get_india_credit_balance": "Credit Balance",
    "get_act_structure": "Act Table of Contents",
    "get_act_section": "Act Section",
    "india_act_record": "Act Record and Status",
    "india_act_cited_by": "Acts Citing This One",
    "india_act_definitions": "Defined Terms in an Act",
    "india_act_subordinate": "Rules Made Under an Act",
    "get_changes": "Act Change Feed",
    "search_india_cases": "Search Indian Case Law",
    "get_india_case": "Judgment Record and Text",
    "get_india_similar_cases": "Similar Judgments",
    "list_india_courts": "Indian Courts",
    "list_india_tribunal_forums": "Tribunal Forums",
    "list_india_tribunal_matters": "Browse and Search Tribunal Matters",
    "get_india_tribunal_matter": "Tribunal Matter Record",
    # --- India: regulatory publications (regulatory.py) ----------------------
    # Titled here like the aliases, DESCRIBED in regulatory.py, because these
    # five are declared rather than derived from an OpenAPI document and
    # `test_derived_catalogue` rightly refuses a TOOL_DESCRIPTIONS entry that no
    # document produces.
    "search_regulatory_documents": "Search Indian Regulatory Documents",
    "get_regulatory_document": "Regulatory Document",
    "list_regulatory_changes": "Regulatory Change Feed",
    "get_regulatory_coverage": "Regulatory Coverage",
}


# ---------------------------------------------------------------------------
# The 35-tool US catalogue (2026-12-07): curated text for every tool generated from the US
# allow-list (`server.US_TOOL_ROUTES`). One purpose sentence, when to use it against its
# siblings, and the arguments that matter; never API documentation. These entries win over
# any older entry of the same name above.
# ---------------------------------------------------------------------------

US_CATALOGUE_DESCRIPTIONS: dict[str, str] = {
    "count_statute_sections": (
        "Exact section count for a scope (jurisdiction, corpus, code, title, chapter, "
        "part) or for a Boolean expression (matchType `boolean`). isExact false means "
        "an upper bound. Use it to size a scope; to read sections use"
        " search_us_statutes."
    ),
    "list_statute_divisions": (
        "Walk a code's hierarchy one level at a time. Pass each node's identifier back"
        " as the parameter named by its kind until isLeaf is true and actId is set."
        " Then read it with get_us_statute_section_text."
    ),
    "list_session_laws": (
        "List one state's session laws (acts as enacted) by session, approval date or effective "
        "date. jurisdiction is required. hasText=true keeps laws whose text we serve."
        " Open one with get_session_law; for a word or phrase use search_session_laws."
    ),
    "search_session_laws": (
        "Keyword search (not semantic) over the enacted text of state session laws, with the "
        "matching passage. Use the act's own words, a quoted phrase, a citation or a bill number."
        " Read a hit with get_session_law_body."
    ),
    "get_session_law_body": (
        "The text of one session law as printed, about 30,000 characters a page; follow "
        "nextCursor while hasMore. available: false (with a reason) is not charged."
    ),
    "get_section_changes": (
        "Changes our refreshes observed on one section (added, amended, removed), newest first. "
        "Our capture history: an empty list does not mean the section was never amended."
        " The acts that amended it: get_section_dossier (enactments)."
    ),
    "get_case_parentheticals": (
        "How later decisions describe a case in parentheticals ('holding that ...'), best first, "
        "with the citing decision. Page with limit and offset while hasMore."
        " Use it to learn what a case stands for; every citing case: get_case_citations"
        " (direction 'cited_by')."
    ),
    "get_case_statutes": (
        "The statutes, regulations and rules a case cites, with mention counts, pinpoints and an "
        "actId where it resolved to one section. Page with limit and offset while hasMore."
        " Read a section with get_us_statute_section_text."
    ),
    "list_us_courts": (
        "US courts with their courtId (for search_us_cases), level, system and state; q matches "
        "the name. include=coverage adds what we hold per court, include=coverage.years per year."
    ),
    "search_us_statutes": (
        "Search US statutes, regulations, constitutions, court rules and agency "
        "guidance. Ranks by meaning; matchType 'boolean' takes terms and connectors. "
        "For a known citation use resolve_citations. 422: change the request, never "
        "resend it unchanged; 503: retry with backoff."
    ),
    "get_us_statute_section_text": (
        "The text of one US law section by actId. format 'markdown' gives one copy "
        "with tables and image links. A section printed only as images answers "
        "bodyUnavailable: true, not charged. Get the actId from search_us_statutes or"
        " resolve_citations."
    ),
    "search_us_cases": (
        "Full-text search over US court opinions, one result per case with a snippet. "
        "Common words alone match too much (a 422): add courtIds, state, courtLevel or "
        "dateFrom with dateTo. Run case searches one at a time, never in parallel. Court ids: "
        "list_us_courts; a known citation: resolve_citations."
    ),
    "extract_citations": (
        "Find and resolve every statute, regulation, rule and constitution citation in"
        " a passage of text. The text is not stored. For a list of citations use "
        "resolve_citations."
    ),
    "list_law_sources": (
        "What this server holds: each corpusType and its document count per "
        "jurisdiction. Read before saying a source is missing."
        " Its corpusType values filter search_us_statutes."
    ),
    "get_section_dossier": (
        "Everything about one law section in one call: text, defined terms, changes, "
        "citing sections and cases, rulemaking, enactments and register notices."
        " Prefer it to several single-purpose calls when the question is about one section."
    ),
    "search_state_registers": (
        "Search state administrative register notices (proposed, adopted, emergency "
        "rules, hearings, comment periods). Needs `state` or `query`. A comment deadline "
        "printed before its own issue date (Oregon misprint) is not in `commentDeadline`; "
        "it appears as `details.commentDeadlinePrinted`. Open one, or up to 20 by a list "
        "of ids, with get_rulemaking_record; look up a printed citation with "
        "resolve_citations."
    ),
    "search_us_bills": (
        "Keyword search over federal and state bills, one result per bill. Read with "
        "get_us_bills. A bill is not law: for enacted acts use search_session_laws."
    ),
    "search_local_law": (
        "Keyword or Boolean search over municipal and county codes, charters and "
        "zoning ordinances, by state and place. Read sections with "
        "get_local_law_sections."
    ),
    "get_local_law_sections": (
        "Up to 20 local law sections by id, with text (capped per section, the response says "
        "when it is cut), outline, change dates, the state and federal law each cites and the "
        "terms it defines. Get ids from search_local_law."
    ),
    "search_legislative_history": (
        "Search congressional floor debate, committee reports, CRS reports and the other "
        "sources the API serves (leave `sources` empty to search them all), or list documents "
        "citing a bill, public law, USC section or CFR part (references). Rows are long: keep "
        "`limit` at 10 or less."
    ),
    "get_legislative_history_document": (
        "One legislative history document by source and id: metadata, links and its passages in "
        "order, paged by passageCursor. fields 'metadata' skips the text and costs less. Set "
        "passageLimit to 10 for a first look: the default 50 can pass 150 KB."
    ),
    "get_section_cross_state": (
        "Provisions in other states on the same subject as one state statute section, "
        "ranked by similarity. For fifty-state surveys; read each hit with"
        " get_us_statute_section_text."
    ),
}

US_CATALOGUE_TITLES: dict[str, str] = {
    "extract_citations": "Extract Citations from Text",
    "list_law_sources": "Law Sources and Coverage",
    "get_section_dossier": "Section Dossier",
    "search_state_registers": "Search State Registers",
    "search_us_bills": "Search US Bills",
    "search_local_law": "Search Local Law",
    "get_local_law_sections": "Local Law Sections",
    "search_legislative_history": "Search Legislative History",
    "get_legislative_history_document": "Legislative History Document",
}

TOOL_DESCRIPTIONS.update(US_CATALOGUE_DESCRIPTIONS)
TOOL_TITLES.update(US_CATALOGUE_TITLES)

# ---------------------------------------------------------------------------
# The India catalogue (0.10.0): the same rule as the US catalogue above. One purpose
# sentence, when to use it against its siblings, and the caveat that changes an answer;
# never API documentation. These entries win over any older entry of the same name.
# ---------------------------------------------------------------------------

IN_CATALOGUE_DESCRIPTIONS: dict[str, str] = {
    "search_acts": (
        "Search Central and State Acts and the rules and regulations made under them "
        "(including SEBI and RBI regulations) down to the section. With no query, browses "
        "acts by the filters. Ranked results stop at 100: narrow with filters. For a "
        "citation use resolve_india_citations."
    ),
    "get_act_section": (
        "One section of an act. include=body adds its text, as published: amendments are not "
        "applied, so read history before calling it current law. version (from "
        "include=versions) reads an earlier stored state; its dates are not legal effective "
        "dates."
    ),
    "india_act_record": (
        "One act: title, links to its text and PDF, counts. publisherStatus, servedStatus "
        "and repealClaim are separate statements on whether it is law. include=versions adds "
        "stored text states, include=amendments the recorded amendments (empty means none "
        "recorded, not none made)."
    ),
    "get_act_structure": "An act's table of contents: chapters and parts where published, with its sections.",
    "india_act_cited_by": "Sections elsewhere in the corpus that cite this act, matched by its title.",
    "india_act_definitions": (
        "Terms an act defines, with the defining section. Covers a minority of acts: "
        "empty does not mean the act defines nothing."
    ),
    "india_act_subordinate": "Rules, regulations, notifications and orders made under this act.",
    "resolve_india_citations": (
        "Turn up to 50 Indian statute citations (s.302 IPC, O. 39 R. 1 CPC, Art. 21) into "
        "the sections they name, in one call. Pass asAtDate so an IPC or CrPC number "
        "resolves to the right side of the 2023 codes."
    ),
    "get_corresponding_provisions": (
        "Map IPC to BNS, CrPC to BNSS and the Evidence Act to BSA, section by section (in "
        "force from 1 July 2024): section for the old number, newSection for the new. Use "
        "whenever an old criminal section number appears."
    ),
    "get_changes": (
        "Acts loaded, changed or re-recorded by the nightly sync since a date, oldest first. "
        "actId narrows to one act (its stored states: india_act_record include=versions). "
        "Dates are when the sync saw the change, not legal effective dates."
    ),
    "get_coverage": (
        "What the acts corpus holds by jurisdiction, regulator and status. Check it before "
        "reading an empty search as absence of law; include filters lists the values "
        "search_acts accepts."
    ),
    "search_india_cases": (
        "Search Supreme Court and High Court judgments by meaning and words, by court and "
        "date. With no q, browses by decision date. Read a result with get_india_case."
    ),
    "get_india_case": (
        "One judgment: court, date, case number, citations, bench, parties. include=body "
        "adds the full text; check complete before quoting."
    ),
    "get_india_similar_cases": (
        "Judgments closest in meaning to one judgment. Similar is not binding: read each "
        "before relying on it."
    ),
    "resolve_india_cases": (
        "Find judgments for up to 100 case ids, neutral citations (2020 INSC 548), SCR, AIR, "
        "SCC, SCC OnLine, SCALE, JT, Cri LJ, MANU or High Court neutral citations, or case "
        "numbers within a court. Exact matches only; for a citation that is not_found, search "
        "by party names."
    ),
    "list_india_courts": "The Supreme Court and High Courts with their courtId. Free. Call before filtering by court.",
    "list_india_tribunal_forums": (
        "The tribunals, regulators and boards whose matters are held (NCLT, ITAT, CAT, DRT, "
        "APTEL and others), with the code the other tribunal tools take. Free."
    ),
    "list_india_tribunal_matters": (
        "Browse or search matters before one tribunal, regulator or board: by bench, year, "
        "judge, party or case number, or with q (scope metadata or text)."
    ),
    "get_india_tribunal_matter": (
        "One tribunal matter by tribunal and matterId, as a list returned them: parties, "
        "bench, dates and its orders with document links."
    ),
    "get_india_credit_balance": (
        "Credit balance of the account, shared with the US API. Free. usageDays adds "
        "spend by day."
    ),
}

IN_CATALOGUE_TITLES: dict[str, str] = {
    "resolve_india_citations": "Resolve Indian Citations",
    "resolve_india_cases": "Resolve Indian Case Citations",
}

TOOL_DESCRIPTIONS.update(IN_CATALOGUE_DESCRIPTIONS)
TOOL_TITLES.update(IN_CATALOGUE_TITLES)

# ---------------------------------------------------------------------------
# The GCC catalogue (2026-12-15): one server over the Gulf Data API (`gcc.GCC_TOOL_ROUTES`), one
# document with a `country` filter. Same rule as the two catalogues above. Every text says which
# language is binding only where the publisher says so (`official`); never claim it otherwise.
# Never claim emirate law (Dubai, DIFC, ADGM) or case law: what is served is what
# gcc_get_coverage lists.
# ---------------------------------------------------------------------------

GCC_CATALOGUE_DESCRIPTIONS: dict[str, str] = {
    "gcc_search": (
        "Search the article text of Gulf (GCC) instruments with a question in plain words, in "
        "Arabic or English, ranked by meaning and words. Set filters.country when the user "
        "names a country. Use matchType `all` for an exact term, a count (limit 0) or a date "
        "sort. Each hit is one article's excerpt and whether that text is binding. "
        "noGoodMatch true: nothing answers it, so say so instead of answering from the hits. "
        "rankingDegraded true: simpler order, free call. For a citation use "
        "gcc_resolve_citations."
    ),
    "gcc_list_instruments": (
        "Browse Gulf (GCC) instruments (laws, decree-laws, decisions, regulations, guidance), "
        "newest first, with an exact total. country takes a comma list of codes (`ae`, `sa`, "
        "`qa`, `om`, `bh`, `kw`); filter also by docType, status, taxTopic, year, number or "
        "hasText. q matches titles in Arabic or English and number forms such as `8/2017`. "
        "A citation q (`FDL 47/2022`) lists that instrument first. "
        "hasText false lists instruments published as files only."
    ),
    "gcc_get_instrument": (
        "One instrument by instrumentId: country, names in Arabic and English, type, number, "
        "year, status, gazette issue and date, dates of issue and effect, the text languages "
        "served with a link to each text, and the publisher's page and files. expand=outline "
        "adds the chapter and section outline. For its articles use gcc_list_provisions."
    ),
    "gcc_list_provisions": (
        "The articles of one instrument in order, with the chapter and section of each. "
        "view=basic is the table of contents; view=full adds the text and is priced per "
        "article, so keep limit small. number picks one article by its printed number "
        "(`14 bis`). Read one article with gcc_get_provision."
    ),
    "gcc_get_provision": (
        "One article by provisionId, with its text in Arabic, English or both, and the chapter "
        "and section it sits under. Each text says whether it is the official text; English is "
        "often the publisher's translation. expand=history adds the earlier wordings the "
        "publisher prints for an amended article. Quote the official text when wording matters."
    ),
    "gcc_list_relations": (
        "Instruments the publisher links to one instrument and those linking to it: amending "
        "instruments, executive regulations and decisions issued under it, newest first, each "
        "saying whether it is in this corpus. Use it to find a law's executive regulation or "
        "what amended it."
    ),
    "gcc_resolve_citations": (
        "Resolve up to 50 citations to Gulf (GCC) instruments, in Arabic or English, such as "
        "`Federal Decree-Law No. (8) of 2017` or `Article 14 of Federal Decree-Law No. 8 of "
        "2017`. Each answer is resolved (instrumentId, plus provisionId when an article is "
        "named), ambiguous (with candidates), not_found or unparsed; alsoIn lists the same "
        "instrument from another publisher. country reads every citation as one "
        "country's law. Unparsed citations are free. Start here when the user names an "
        "instrument."
    ),
    "gcc_list_changes": (
        "What the publishers changed in Gulf (GCC) law, oldest first: instruments added, and "
        "texts, statuses, titles and files changed. The feed starts in December 2026. Start with "
        "sinceId 0, then pass the last cursor as sinceId; an empty page means nothing new, so "
        "keep the cursor. Filter by country, kind or taxTopic. An added instrument can be an "
        "older law listed only now, so read its year. detectedAt is when the change was first "
        "read, never the date the law took effect."
    ),
    "gcc_get_coverage": (
        "What the GCC corpus holds: each country with its status (served or not_started), "
        "sources, document types with counts (in force, with Arabic text, with English text, "
        "files only), years covered and the values every filter "
        "accepts. Free. Check it before telling the user something is not in the corpus."
    ),
    "get_credit_balance": (
        "Credits the account can spend now, split by funding source, with the next expiry. "
        "One balance shared by every Vaquill API and country. Free."
    ),
}

GCC_CATALOGUE_TITLES: dict[str, str] = {
    "search_gcc": "Search GCC Legislation",
    "fetch_gcc": "Fetch GCC Article",
    "gcc_search": "Search GCC Article Text",
    "gcc_list_instruments": "Browse GCC Instruments",
    "gcc_get_instrument": "GCC Instrument Record",
    "gcc_list_provisions": "Articles of a GCC Instrument",
    "gcc_get_provision": "GCC Article",
    "gcc_list_relations": "Related GCC Instruments",
    "gcc_resolve_citations": "Resolve GCC Citations",
    "gcc_list_changes": "Changes to GCC Law",
    "gcc_get_coverage": "GCC Corpus Coverage",
    "get_credit_balance": "Credit Balance",
}

TOOL_DESCRIPTIONS.update(GCC_CATALOGUE_DESCRIPTIONS)
TOOL_TITLES.update(GCC_CATALOGUE_TITLES)
