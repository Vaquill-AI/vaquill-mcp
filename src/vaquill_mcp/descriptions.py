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
        "Metadata for one provision: citation, position in the act, "
        "structural features and references, but no text (use "
        "get_act_section_body). Pass include (history, references) to add "
        "section.history, the first 100 amendment events, and "
        "section.references at no extra charge; not with version. Pass "
        "version (a versionId from get_act_versions) for an earlier corpus "
        "state; version dates are when the corpus observed the text, not "
        "legal effective dates. wordCount covers all passages. "
    ),
    "get_act_section_body": (
        "The publisher's full text for one provision, taken directly from the "
        "act document without synthesized search headers. Use when reading, "
        "quoting or citing the provision's wording rather than its metadata. "
        "Amendments are not applied to this text: check get_act_section with "
        "include history for recorded changes before treating the wording as "
        "current law. For "
        "earlier wording pass version (a versionId from get_act_versions); its "
        "dates are corpus observation dates, not legal effective dates. "
    ),
    "india_act_record": (
        "One act's record: title, standing, links to its text, PDF and HTML, "
        "and counts. Use to assess whether an act remains law. "
        "publisherStatus (India Code's label), servedStatus (API "
        "availability) and repealClaim (the publisher's sourced repeal "
        "record) are separate statements, not one verdict; repealClaim does "
        "not verify the repealing instrument was brought into force. counts "
        "holds sectionCount, passageCount and subordinateCount (null when "
        "uncounted, never 0). A retired act: links and counts null. "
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
        "search_acts and list_acts accept. "
    ),
    "get_credit_balance": (
        "The credits this API key can spend now, calculated from live credit "
        "buckets under the same expiry rules used for billing. Use for "
        "pre-flight checks or low-balance alerts. creditsRemaining is a "
        "spendable balance, not a cached estimate. Any valid API key works "
        "without a particular scope, and normal rate limits still apply. "
    ),
    "get_india_credit_balance": (
        "The account-wide spendable credit balance shared by the India and "
        "United States APIs. Use for pre-flight checks or low-balance alerts "
        "from an India workflow. This returns the same balance as "
        "get_credit_balance, not a separate India allowance. Check bySource "
        "before assuming credits will last. Subscription credits expire at "
        "the period end. "
    ),
    "get_pricing_in": (
        "Credit-to-price conversion and per-endpoint costs for the India API "
        "(acts, case law and tribunals), billed in US dollars. Use when "
        "estimating a workflow or comparing endpoint charges. Both the India "
        "and US APIs use the same API key and account-wide credit balance. No "
        "authentication is required. "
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
        "extracted terms. terms is paged, but definitionSections is not. "
    ),
    "india_act_subordinate": (
        "Paged rules, regulations, notifications and orders the publisher "
        "records as made under an act. Use when looking beyond the parent "
        "statute to its subordinate instruments. Matching uses the parent's "
        "title, not parent_act_id, which is an India Code identifier that "
        "does not address this corpus. Check matchBasis. total counts "
        "distinct instruments across all pages, while returned counts rows on "
        "this page. "
    ),
    "resolve_india_citation": (
        "The provision named by an Indian legal citation, accepting common "
        "abbreviations and flexible element order. Use when a user provides a "
        "citation rather than a research topic, such as s.302 IPC, O. 39 R. 1 "
        "CPC or Art. 21 of the Constitution. Pass asAtDate (YYYY-MM-DD, when "
        "the conduct occurred) to pick a side of the 2023 recodification: "
        "without it a criminal section number resolves to both the old code and "
        "its replacement. Malformed citations are rejected. "
    ),
    "resolve_india_citations_batch": (
        "Provision resolutions for a list of Indian legal citations, using "
        "the same resolver as resolve_india_citation. Use when several "
        "citations need resolving without individual calls. Accepts up to 50 "
        "distinct citations and 500 entries before deduplication. One "
        "citation failing does not invalidate the others. Unknown request "
        "fields are rejected rather than ignored. "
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
    "get_us_statute_section": (
        "Metadata for one US statute, regulation or rule section by act_id: citation, title "
        "hierarchy, breadcrumb, amendment history, and links to HTML, PDF and XML. Does NOT "
        "include the section text -- use get_us_statute_section_text for that. Good for "
        "confirming you have the right section before paying for its full body."
    ),
    "get_us_statute_section_text": (
        "The full text of a US statute, regulation or rule section by act_id. Returns styled "
        "HTML (with cross-references and paragraph numbering as officially published) and "
        "plain text. Use when you need the actual statutory language to quote, draft against, "
        "or analyze rather than just cite. A section the publisher prints as images answers "
        "`bodyUnavailable: true` with `image_only_source` and no text, and is not charged."
    ),
    "get_sections_batch": (
        "Metadata for up to 50 sections in one call, by a list of act_ids. Same fields as "
        "get_us_statute_section. Use instead of looping that tool when you already hold "
        "several act_ids, for example every result of one search. Sections that are not found "
        "are skipped and not charged."
    ),
    "get_section_neighbors": (
        "The sections immediately before and after a given section within its own chapter or "
        "code, in statutory order. Use to read a provision in context, to find a definitions "
        "or penalties sibling, or to check whether the operative language continues into the "
        "next section."
    ),
    "get_section_cited_by": (
        "The USC and CFR sections whose text cross-references a given section: the inverse of "
        "the crossReferences already returned on a section lookup. Use to find where a "
        "definition or requirement is actually invoked, or to gauge how load-bearing a "
        "provision is across the code."
    ),
    "get_section_definitions": (
        "The term definitions that govern a section, parsed from its chapter's definitions "
        "section. Use whenever a provision turns on a term of art ('covered entity', "
        "'security', 'employer') and you need the statute's own definition rather than the "
        "ordinary meaning."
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
    "resolve_statute_citation": (
        "Resolve a Bluebook citation string ('42 U.S.C. 1983', '16 C.F.R. 444.1', "
        "'Cal. Code Regs. tit. 22, 76227') to the exact section, confirmed, with an official "
        "source link and the act_id. Use this whenever the user gives you a citation rather "
        "than a question -- it is far more reliable than searching for the citation text. "
        "Case cites: resolve_case_citations. "
        "`matchLevel` means `section` is NOT the exact unit cited. A shared acronym "
        "(`G.S. 52-577`) is resolved: false until you pass `state`."
    ),
    "list_statute_divisions": (
        "Walk the statutory hierarchy: list the level directly below what you pass, in "
        "statutory order. Which level that is depends on the code, so read `level` and each "
        "node's `kind` and pass its `identifier` back as the filter that kind names, until "
        "`isLeaf` is true and `actId` is set. One listing can mix kinds. `name` is null when "
        "the publisher prints no heading. A filter that does not fit the corpus is a 422 "
        "before any charge; an empty level is refunded; `nextCursor` means page on."
    ),
    "list_statutes_coverage": (
        "Coverage matrix: every corpusType we hold and its per-jurisdiction section "
        "counts, split by recorded status in `statusBreakdown`. Use before answering a "
        "jurisdiction question. A corpusType missing from `corpora` means no documents "
        "of that type are held for it yet; counts show what is held, not completeness. "
        "Pass state (a two-letter code, or federal) to read one jurisdiction; the full "
        "matrix is about a megabyte."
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
    "get_session_law": (
        "One US state session law's record: citation, session, approval and "
        "effective dates, code sections it affects, official sources and "
        "textStatus. v1 covers state acts; federal session laws are on the "
        "statute tools. Accepts a sessionLawId or a citation (adds the resolve "
        "price, kept even if it does not resolve). A withheld law is still "
        "returned, textStatus withheld with withheldReason: we hold its text "
        "but a measured defect keeps it from being served."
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
        "Keyword search (BM25, not semantic) over the ENACTED text of US state "
        "session laws, best first, each with the passage that matched and a "
        "snippet. Send plain words, a quoted phrase (verbatim), a citation, a "
        "code section or a bill number. Words must match the act's own "
        "vocabulary: `teeth cleaning` will not find `dental hygienist`. Struck "
        "language is never searched. There is no 'no good match' flag, so read "
        "the snippet. An empty result is still charged."
    ),
    "get_session_laws_batch": (
        "Read up to 50 US state session laws in one call, by sessionLawId or "
        "citation: the record get_session_law returns, for each. Every entry is "
        "answered: served laws in `laws`, each carrying the `input` it answers, "
        "and the rest in `notFound` with a status. Duplicates collapse first. "
        "includeBody adds the first page of each law's text at the body price. "
        "To identify citations use resolve_statute_citations_batch; use this to "
        "read the records."
    ),
    "get_session_law_changes": (
        "A sync feed of the US state session-law registry: every law that began "
        "to be served, gained text, was corrected, unserved, withdrawn or merged, "
        "oldest first. Start with sinceId=0, then pass the returned cursor while "
        "hasMore is true. detectedAt is when we recorded the change, never an "
        "effective date. State laws only. An empty page is still charged. Read a "
        "law from the feed with get_session_law or get_session_laws_batch."
    ),
    "get_session_law_versions": (
        "Every version of one STATE session law that we served or adopted, newest "
        "first, and which is current. A law's text can be corrected after it is "
        "first served, so the version read yesterday may not be the one a plain "
        "body call returns today. Lists when each was recorded, its length, hash "
        "and how the text was taken; carries no text. Read one version with "
        "get_session_law_body and its `version`. Takes an id, not a citation. "
        "Charged once per call; a law with a single version still answers."
    ),
    "get_section_rulemaking": (
        "The Federal Register documents behind one CFR section, from the section's "
        "printed source note and from eCFR amendment dates. `matchBasis` says which "
        "signal matched and `quality` is `verified` only when both agree; a "
        "`candidate` is a lead, not a finding. `noteIsStale` means eCFR records an "
        "amendment newer than the note prints. Read `coverage` before treating a "
        "missing document as absent. A document with one valid RIN carries "
        "`rulemakingUrl`, a pointer to get_rulemaking_rin. CFR sections only."
    ),
    "get_part_rulemaking": (
        "Every Federal Register rule, proposed rule and notice whose CFR references "
        "include one title and part, newest first. The window is bounded to the "
        "`years` most recent publication years (default 5, max 12), and `coverage` "
        "says when a year was truncated. Use get_section_rulemaking for one "
        "section, and get_rulemaking_rin for the whole rulemaking behind a RIN."
    ),
    "get_rulemaking_docket": (
        "One Regulations.gov docket, rulemaking or non-rulemaking: agency, type, "
        "title, abstract, the RIN when the agency entered one, when it was last "
        "modified, how many documents we hold and of which types, and the comment "
        "count when we measured it (null means not measured, never zero). Current "
        "state only; no comment text. Takes a docket_id such as EPA-HQ-OAR-2021-0208. "
        "An unknown docket is a 404 and is refunded. Read the "
        "documents with list_docket_documents."
    ),
    "list_rulemaking_dockets": (
        "List and filter Regulations.gov dockets, most recently modified first, by "
        "agencyId, docketType (Rulemaking or Nonrulemaking), rin, hasRin and a "
        "modifiedSince/modifiedUntil window. Charged per page; an empty page "
        "is still charged. nextCursor is bound to the filters that produced it, so "
        "pass it back with the same filters. Read one with get_rulemaking_docket."
    ),
    "list_docket_documents": (
        "The documents of one Regulations.gov docket, oldest first: the proposal, "
        "notices, final rule and supporting material, with comment periods and "
        "Federal Register document numbers. Metadata only, no document text and no "
        "comments. Filter by documentType, openForComment and a postedFrom/postedTo "
        "window. Charged per page; an unknown docket is a 404 and is refunded."
    ),
    "get_rulemaking_rin": (
        "Everything we hold for one Regulation Identifier Number (NNNN-AANN, such "
        "as 2060-AV16): the latest Unified Agenda entry, OIRA reviews, "
        "Regulations.gov dockets, Federal Register documents by role (proposed, "
        "final, correction), CFR parts, public laws and related RINs, each link "
        "with its basis and quality. An ambiguous link carries no pick. `coverage` "
        "lists what we do not hold. An unknown RIN is a 404 and is refunded. For "
        "edition history use list_rin_agenda."
    ),
    "list_rin_agenda": (
        "The Unified Agenda history of one RIN: one entry per edition that carried "
        "it (Fall 1995 onward), newest first, each with the stage, priority and "
        "timetable the agency printed in that edition. Narrow with from and to "
        "(edition ids YYYYMM, such as 202510). Charged per page; a RIN no "
        "edition carries is a 404 and is refunded. Use get_rulemaking_rin for the "
        "linked dockets and Federal Register documents."
    ),
    "list_rulemaking_committee_records": (
        "List Judicial Conference Rules Committee records (minutes, agenda books, "
        "reports, rules packages, comments), newest first. Filter by committee, "
        "docType, year, ruleSet, rule (needs ruleSet) and docketId. Drafting "
        "history, not law. Public comments and suggestions (textWithheld: true) "
        "withhold title, filename, sourceUrl, itemUrl and text: they name private "
        "people. Charged per page; an empty page is refunded. "
        "Read one with get_rulemaking_committee_record."
    ),
    "get_rulemaking_committee_record": (
        "One Rules Committee record by recordId (rcr_ plus 24 hex): its comment "
        "dockets, linked Federal Rules (method, confidence) and a window of page "
        "text (pageFrom, pageLimit; nextPage continues). Drafting history, not law. "
        "quality needs_ocr: no text yet; quality blank: really empty. Comments and "
        "suggestions (textWithheld: true) withhold title, filename, URLs and text. "
        "An unknown record is a refunded 404."
    ),
    "get_rulemaking_coverage": (
        "What the rulemaking store holds, per source: row counts, newest change, "
        "last successful refresh and a freshness verdict (ok, stale or unmeasured), "
        "the Unified Agenda editions held, and what is not included and why. "
        "Read it before treating a missing docket or RIN as absent."
    ),
    "get_section_enactments": (
        "The state session laws that a publisher's own 'sections affected' "
        "tables list against one code section: which act added, amended or "
        "repealed it, the act's effective dates, and a sessionLawId to read with "
        "get_session_law. Never a complete amendment history: only acts and "
        "sessions we hold. Only some states are supported; any other section "
        "answers supported: false and is not charged. Empty with supported: true "
        "means no held table lists it."
    ),
    # ------------------------------------------------------------------
    # Meta
    # ------------------------------------------------------------------
    "get_pricing": (
        "Current API credit pricing: per-endpoint credit costs and the credit-to-currency "
        "conversion rate (1 credit = $0.01 USD). Free, and no authentication required. Use to "
        "check what a call will cost before making it."
    ),
    # --- India: Acts & Legislation (VAQUILL_JURISDICTION=IN) -----------------
    # Published only by the India OpenAPI document, so a US deployment never
    # sees them. Kept in this shared file because descriptions.py is the
    # vocabulary BOTH jurisdictions key on, and splitting it per jurisdiction
    # would give the drift it exists to prevent somewhere new to hide.
    "search_acts": (
        "Search Indian legislation down to the individual section: Central and "
        "State Acts and the statutory instruments made under them, including "
        "those of regulators such as SEBI and RBI. Circulars, orders and press "
        "releases are a separate corpus and are not searched here. Supports "
        "boolean and phrase queries; filters by category, state, year and "
        "status. pageSize is at most 50 and page times pageSize at most 100: "
        "narrow with filters to go deeper. The returned actId feeds every acts "
        "tool. "
    ),
    "list_acts": (
        "Browse and filter enactments rather than searching their text: by jurisdiction "
        "(central or a state), issuing regulator, year and status. Use when the user "
        "wants to know WHAT exists in an area before asking what it says, or to confirm "
        "an Act's exact title before citing it."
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
    "get_act_amendments": (
        "The amendment history recorded against one enactment: substitutions, insertions "
        "and omissions, each with the amending Act and its effective date "
        "(e.g. 'Subs. by Act 22 of 2023, s. 44 (w.e.f. 13-11-2025)'). Use to check "
        "whether a provision still reads as enacted before relying on its text. An empty "
        "list means no amendment was recorded, NOT that the Act was never amended."
    ),
    # --- India: case law and tribunals; acts versions and feed ---------------
    "get_act_versions": (
        "Every recorded state of an act's text, oldest first, with the one "
        "served today marked isCurrent. Use for the wording as it stood "
        "earlier: pass a versionId as version to get_act_section or "
        "get_act_section_body. observedFrom and observedTo are when the "
        "weekly corpus sync observed the text, NOT legal effective dates; use "
        "get_act_amendments for those. For change events use get_changes with "
        "actId. An act with no recorded history returns one version with "
        "source initial. "
    ),
    "get_changes": (
        "The act-level change feed of the weekly corpus sync, oldest first: "
        "acts newly loaded, text replaced, or amendment record updated, each "
        "with its versionId after the change. Use to see what moved since a "
        "date (since, YYYY-MM-DD) or to keep a copy current: pass the last "
        "nextCursor back unchanged. Pass actId for one act's events (its "
        "stored versions are get_act_versions). Dates are when the sync "
        "observed the change, not legal effective dates. Acts only: no case "
        "law or tribunal changes. "
    ),
    "search_india_cases": (
        "Search Supreme Court and High Court judgments by meaning and by words. "
        "Use for a legal point, a statute or an issue, narrowed by court, "
        "courtType and decision dates; for a known citation use "
        "resolve_india_case instead. Each result is one judgment with its "
        "best-matching passage as snippet: read it with get_india_case_body. "
        "The query is matched as given, with no mapping between old and new "
        "statute names, so try both (IPC and BNS). One query pages to at most "
        "200 results. "
    ),
    "list_india_cases": (
        "Browse judgments by court and decision date with no query, newest "
        "first (order decided_asc for oldest first). Use to see what a court "
        "decided in a window, or to walk a court's judgments. Only judgments "
        "with full text and a known court and decision date are listed. Paged "
        "by cursor with no total: follow meta.nextCursor while meta.hasMore is "
        "true. For a topic use search_india_cases; for one known case use "
        "resolve_india_case. "
    ),
    "resolve_india_case": (
        "Turn a case id (2020_INSC_548), a Supreme Court neutral citation (2020 "
        "INSC 548), an SCR citation ([1982] 2 S.C.R. 186) or a case number "
        "within a court into the judgment it names. Exact matches only. SCC, "
        "AIR and SCC OnLine citations are refused, not searched: use "
        "search_india_cases for those. Give either citation or caseNumber with "
        "court. Read status before case: found, ambiguous (case numbers repeat "
        "across case types, so choose from candidates) or not_found. "
    ),
    "resolve_india_cases_batch": (
        "Resolve up to 100 distinct case citations or case numbers in one call, "
        "by the same rules as resolve_india_case. Use instead of looping. Each "
        "input is {citation} or {caseNumber, court}. An unsupported or invalid "
        "input is answered in its own slot without failing the others, and "
        "repeats are folded into one. Read each result's status: found, "
        "ambiguous or not_found. "
    ),
    "get_india_case_detail": (
        "The case-level record of one judgment: title, court, decision date, "
        "case number, reporter citations, bench, disposition and parties. Use "
        "after search_india_cases or resolve_india_case to confirm which "
        "judgment you hold before reading it with get_india_case_body. "
        "decisionDate is null when the stored date is missing or implausible: "
        "read dateQuality. reportedYear is the year of the reporter volume and "
        "can differ from the decision year. The archived source file is not "
        "served by this server. "
    ),
    "get_india_case_body": (
        "The judgment's full text, stitched from its stored passages with the "
        "overlap between passages shown once. Use when reading, quoting or "
        "analysing a judgment found through search_india_cases, "
        "list_india_cases or resolve_india_case. Check complete: when false the "
        "text is returned with missingChunkIndexes listing the gaps. "
        "include=segments adds the offset of each passage in text. Judgments "
        "can be very long. "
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
        "Browse tribunal, regulator and board matters by forum, bench, year, "
        "decision date or exact case number, newest decision first, with no "
        "search term. Use when you hold a case number or want one forum's "
        "matters; to find a matter by party or title use "
        "search_india_tribunal_matters. These are case records: the corpus "
        "holds no judgment text. Paged by cursor with no total. decisionDate "
        "can be withheld: read dateQuality. "
    ),
    "search_india_tribunal_matters": (
        "Find matters whose title, petitioner or respondent contains a term, "
        "with the same filters as list_india_tribunal_matters. This searches "
        "metadata, NOT judgment text: a miss does not show that a document is "
        "silent on your point, and searchScope and searchedFields in the "
        "response state what was matched. The case number is not searched: use "
        "list_india_tribunal_matters with caseNumber for an exact number. Paged "
        "by cursor. "
    ),
    "get_india_tribunal_matter": (
        "Everything held about one matter, identified by the pair (tribunal, "
        "caseId) exactly as a list or search returned them: title, parties, "
        "bench, members, case number, decision date and its quality, document "
        "availability and the order list where the forum has one. This is the "
        "authority on decisionDate, which can differ from a list row's: read "
        "dateQuality and dateBasis. A record of what a forum published, not a "
        "citator: it says nothing about whether the matter is still good law. "
    ),
    "list_india_tribunal_matter_orders": (
        "The individual orders a forum recorded against one matter, newest "
        "first. Only a few forums keep an order list (hasOrderList in "
        "list_india_tribunal_forums says which); for the rest status is "
        "not_applicable with an empty list, which is an answer, not an error. "
        "Read status before orders: listed (the list, possibly empty), "
        "not_applicable, or unjoinable (the key to find orders is missing, so "
        "whether orders exist is unknown, never none). "
    ),
    # --- US: batch citation resolution ---------------------------------------
    "resolve_statute_citations_batch": (
        "Resolve up to 50 Bluebook citations in one call, returning the same confirmed "
        "section, official source link and act_id as the single-citation tool. Use when "
        "a document or answer cites several provisions: one call instead of a loop. "
        "Priced per citation, the same as one at a time, so it buys latency, not a "
        "discount."
    ),
    "extract_statute_citations": (
        "Paste text (a brief, memo or answer) and get each distinct US statute, "
        "regulation, court rule and constitution citation, resolved to its "
        "section. Not case citations (resolve_case_citations); extraction can miss one. Extraction is "
        "free (resolve=false); each distinct citation resolved is charged. Rows "
        "carry charStart/charEnd, rangeRole/rangePartner (range ends are two "
        "charged rows; `interior` rows are never charged) and counts."
        "distinctSections. Up to 200,000 characters, never stored."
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
    "get_us_case": (
        "One US court decision by caseId (from a search or a citation resolve): "
        "court, dates, parties, publication status, reporter citations, "
        "citedByCount, the judges who sat and its opinions with their opinionIds. "
        "No opinion text: get_us_opinion. Several ids: get_us_cases_batch. "
        "An unknown id is a 404, not charged."
    ),
    "get_us_opinion": (
        "The text of one opinion by opinionId (listed on the case record), as "
        "`html` (default; a citation to a case we hold carries data-case-id, "
        "which get_us_case accepts) or plain `text`. A decision can have several "
        "opinions (majority, concurrence, dissent): read each by its own id. "
        "textFromOcr true means the text was recognised from a scan, so check a "
        "quotation before relying on it. An unknown id is a 404, not charged."
    ),
    "resolve_case_citations": (
        "Resolve reporter citations such as `410 U.S. 113` or `347 F.3d 1000, "
        "1004` to cases, up to 100 per call, one result per entry in the order "
        "sent (`index`). `status`: `resolved` (one case), `ambiguous` (every "
        "candidate listed, none picked), `not_found`, or `unparsed` (not a volume "
        "reporter page citation, not charged). Use first when given a case "
        "citation, then get_us_case. Statute citations such as `42 U.S.C. 1983` "
        "go to resolve_statute_citation."
    ),
    "get_us_cases_batch": (
        "Read up to 50 distinct US cases by caseIds in one call: the record "
        "get_us_case returns, for each, in the order sent. Use instead of a loop "
        "when you hold several ids, for example every hit of one search. "
        "Duplicates collapse (duplicatesCollapsed); an id that matches no case "
        "is listed in notFound and not charged. No opinion text: use "
        "get_us_opinion."
    ),
    "get_case_citations": (
        "The cases a decision cites (direction=cites) or the cases that cite it "
        "(direction=cited_by, the default), most-mentioned first, each with "
        "mentionCount. Use to follow the authority a court relied on or find later "
        "decisions applying it. Lists citations only. Page with limit and offset "
        "while hasMore; an empty page is charged. For a landmark case cited_by is "
        "heavy and may answer 503 (not charged): use a small limit or "
        "direction=cites, and wait before a retry. An unknown id is a 404."
    ),
    "get_opinion_citations": (
        "The opinions one opinion cites (direction=cites) or that cite it "
        "(direction=cited_by, the default), most-mentioned first, each with "
        "mentionCount. Use when one opinion of a decision matters, such as a "
        "dissent; for the whole decision use get_case_citations. Lists citations "
        "only. Page with limit and offset while hasMore; an empty page is charged. "
        "An unknown id is a 404, not charged."
    ),
    "get_case_parentheticals": (
        "How later decisions describe a case in a parenthetical, such as (holding "
        "that ...): the text and the decision and opinion that wrote it, best "
        "scored first. Use for a short account of what a case is cited for, then "
        "read the opinion before relying on it. Page with limit and offset while "
        "hasMore; an empty page is charged. An unknown id is a 404, not charged."
    ),
    "list_us_cases": (
        "Decisions by filter, with no text query, newest first: courtId, state, "
        "judgeId with judgeRole, dateFrom/dateTo and publicationStatus. Use to "
        "browse a court's or a judge's decisions. For words or a topic use "
        "search_us_cases. Page by passing nextCursor as cursor with the same "
        "filters until it is null; an empty page is charged."
    ),
    "get_us_opinions_batch": (
        "Read up to 20 opinions by opinionIds in one call, as html or text, in the "
        "order sent. An id that matches none is in notFound and one with no text "
        "is in bodyUnavailable; neither is charged. Opinions past the 2,000,000 "
        "character limit are listed in deferred, not charged: ask for those again."
    ),
    "list_us_judges": (
        "Judges by last name, narrowed by name words, courtId and active. Use to "
        "find the judgeId that get_us_judge, list_us_cases and search_us_cases "
        "take. Page with limit and offset while hasMore; an empty page is charged."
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
    "get_us_judge": (
        "One judge's profile by judgeId (from the panel on a case record): name, "
        "birth and death, positions held with court and dates, education and "
        "political affiliations. Use to learn who a judge is. To find a judge's "
        "decisions pass the id as judgeId to search_us_cases. An unknown id is a "
        "404, not charged."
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
    # Unpublished while the route is off. Restore when it is served.
    # "get_statute_cases": (
    #     "The cases that cite one statute section, newest decision first, with "
    #     "pinpoints and mentionCount. Takes the act_id a statute tool returned "
    #     "(resolve_statute_citation, search_us_statutes), never one you built. "
    #     "Narrow by courtId and dateFrom/dateTo. Use to see how courts have "
    #     "applied a provision. Page with limit and offset while hasMore; an "
    #     "empty page is charged."
    # ),
    "list_us_dockets": (
        "Court dockets, newest filing first, narrowed by courtId, an exact "
        "docketNumber, words of the case caption (name, 3 characters or more) "
        "and a dateFrom/dateTo filing window. Use to find a docket from a docket "
        "number or party names. Party names and docket text are served with "
        "personal identifiers masked. Read one with get_us_docket. Page with "
        "limit and offset while hasMore; an empty page is charged."
    ),
    "get_us_docket": (
        "One docket by docketId: court, docket number, caption, filing and "
        "termination dates, assigned judge, nature of suit, the decisions issued "
        "in it (caseIds, for get_us_case) and its oral argument ids. The docket "
        "sheet's entries and filed documents are not held, so never read this "
        "record as a complete account of what was filed. Personal identifiers "
        "are masked. An unknown id is a 404, not charged."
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
    "2023). Take it from search_acts, list_acts or resolve_india_citation. An act name or "
    "citation (`IPC`, `The Companies Act, 2013`) is not an id: it returns 404 with "
    "`suggestedRequest`, the call that finds the id."
)
US_ACT_ID_TOOLS: tuple[str, ...] = (
    "get_section_changes",
    "get_section_cited_by",
    "get_section_cross_state",
    "get_section_definitions",
    "get_section_enactments",
    "get_section_neighbors",
    "get_section_rulemaking",
    "get_us_statute_section",
    "get_us_statute_section_text",
)
IN_ACT_ID_TOOLS: tuple[str, ...] = (
    "get_act_amendments",
    "get_act_section",
    "get_act_section_body",
    "get_act_structure",
    "get_act_versions",
    "india_act_cited_by",
    "india_act_definitions",
    "india_act_record",
    "india_act_subordinate",
)

PARAM_DESCRIPTIONS_BY_TOOL: dict[tuple[str, str], str] = {
    **{(tool, "act_id"): _US_ACT_ID for tool in US_ACT_ID_TOOLS},
    **{(tool, "act_id"): _IN_ACT_ID for tool in IN_ACT_ID_TOOLS},
    # --- India case law and tribunals: parameter text in tool names, not REST routes ---
    **{
        (tool, "version"): (
            "A versionId from get_act_versions, to read this provision as it stood in that "
            "stored version. Omit for the current text. The response carries a `version` "
            "block whose dates are when the corpus sync observed the text, not legal "
            "effective dates."
        )
        for tool in ("get_act_section", "get_act_section_body")
    },
    **{
        (tool, "court"): (
            "Restrict to one or more courts by courtId, repeated as `court=a&court=b`, at "
            "most 10. Take ids from list_india_courts. An unknown id is refused with a 422 "
            "and is not charged."
        )
        for tool in ("list_india_cases", "search_india_cases", "get_india_similar_cases")
    },
    **{
        (tool, "caseId"): (
            "The judgment's corpus id, e.g. `2020_INSC_548`, as search_india_cases, "
            "list_india_cases or resolve_india_case returns it."
        )
        for tool in ("get_india_case_body", "get_india_case_detail", "get_india_similar_cases")
    },
    **{
        (tool, "tribunal"): "The forum's `code`, from list_india_tribunal_forums."
        for tool in ("get_india_tribunal_matter", "list_india_tribunal_matter_orders")
    },
    **{
        (tool, "caseId"): (
            "The matter's id within its forum, exactly as a list or search returned it, "
            "prefix included. The prefix is never parsed to infer the forum: pass "
            "`tribunal` separately."
        )
        for tool in ("get_india_tribunal_matter", "list_india_tribunal_matter_orders")
    },
    # `tribunal` became REQUIRED on search (and on list whenever caseNumber is sent) in the
    # 2026-11-27 audit: unscoped, both queries timed out or 503'd, so the backend refuses them
    # up front with a free 400. Say so here, or a model omits it and spends a turn on the 400.
    ("list_india_tribunal_matters", "tribunal"): (
        "Narrow to one forum by its `code` from list_india_tribunal_forums. Required "
        "whenever caseNumber is sent: an unscoped case-number lookup is refused, free. An "
        "unknown code is refused and is not charged."
    ),
    ("search_india_tribunal_matters", "tribunal"): (
        "REQUIRED. The forum to search, by its `code` from list_india_tribunal_forums: a "
        "search across every forum is refused, free. To cover several forums, search each. "
        "An unknown code is refused and is not charged."
    ),
    **{
        (tool, "year"): (
            "The decision year as stored. Some matters carry a year but no decisionDate "
            "(mostly APTEL and CAT), so a year filter can return rows with no date: read "
            "dateQuality on each matter."
        )
        for tool in ("list_india_tribunal_matters", "search_india_tribunal_matters")
    },
    **{
        (tool, "bench"): (
            "The bench or seat, matched exactly as the forum spells it, usually a slug such "
            "as `nclt_ahmedabad` or `cat_cis_guwahati` (DRT and DRAT use `DRAT Allahabad`). "
            "Copy the value from a matter's `bench`: there is no list of benches and a "
            "composed name matches nothing. On NCLT the stored bench often names a different "
            "city from the one in caseNumber: check caseNumber before relying on it."
        )
        for tool in ("list_india_tribunal_matters", "search_india_tribunal_matters")
    },
    **{
        (tool, "isJudgment"): (
            "Narrow to judgments (`true`) or to everything else (`false`). Read per forum: "
            "`false` is a case listing with no document in some forums and an order sheet "
            "in others (see `files` in list_india_tribunal_forums)."
        )
        for tool in ("list_india_tribunal_matters", "search_india_tribunal_matters")
    },
    ("list_india_tribunal_matters", "caseNumber"): (
        "The forum's own case number, matched exactly. Copy it from a matter rather than "
        "retyping: forums punctuate differently (`O.A./796/2024`, `C.P. (IB)/46/BEN/2019`, "
        "`ITA 1073/DEL/2014`). Not a text search: use search_india_tribunal_matters for words."
    ),
    ("search_india_tribunal_matters", "q"): (
        "The term to match against title, petitioner and respondent only. The corpus holds "
        "no judgment text, so a miss does not show that a document is silent on it."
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
    # Inputs the document publishes ahead of what is served (checked 2026-11-22). They are
    # HIDDEN from the published schema (`_HIDDEN_PARAMS` in server.py); these entries keep the
    # right text ready for the day the citator is switched on and the entry there is deleted.
    ("resolve_case_citations", "includeStatus"): (
        "Not served yet: leave false. `true` is refused with a 422, not charged."
    ),
    ("get_case_citations", "category"): (
        "Not served yet: leave it out. A value is refused with a 422, not charged."
    ),
    ("get_case_citations", "treatment"): (
        "Not served yet: leave it out. A value is refused with a 422, not charged."
    ),
    ("get_opinion_citations", "category"): (
        "Not served yet: leave it out. A value is refused with a 422, not charged."
    ),
    ("get_opinion_citations", "treatment"): (
        "Not served yet: leave it out. A value is refused with a 422, not charged."
    ),
    # --- Added 2026-09-19 -------------------------------------------------
    # Twelve parameters the API had been publishing with descriptions of 262
    # to 513 characters and no curated entry, riding in every agent's context on
    # every turn. Each keeps the one fact a CALLER cannot guess and drops the
    # background; the API reference is the right place for the long version.
    # Added 2026-11-03 when the fixtures were refreshed and the backend's `full`
    # switch (response bounds) appeared on the section metadata route.
    ("get_us_statute_section", "full"): (
        "Return every list entry and the whole `history` credit line. By default "
        "lists are capped at 50 items and `history` at 4,000 characters, and "
        "`responseBounds` reports each cut with its total. No extra charge."
    ),
    ("count_statute_sections", "excludeRepealed"): (
        "Only sections with an affirmatively dead status are excluded. "
        "Sections with no recorded status are kept. US Code uses a stored "
        "annual edition, so sections repealed after that edition closed are "
        "still counted."
    ),
    # Added 2026-10-16 with the backend's `state` filter: the full matrix is about a
    # megabyte, which a chat client cannot read, so a model asked about one place
    # must know to pass it.
    ("list_statutes_coverage", "state"): (
        "One jurisdiction: a two-letter state code or `federal`. Omit for every "
        "jurisdiction (about a megabyte)."
    ),
    # Added 2026-11-07 when the fixtures were refreshed: five backend descriptions
    # grew past the budget (pagination, refund and session-matching rules).
    ("extract_statute_citations", "includeUnresolved"): (
        "`false` drops rows that were sent to the resolver and did not resolve; rows "
        "with `skipped` set are always kept. `counts` and the charge are unchanged. "
        "Ignored when `resolve` is false."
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
    ("get_act_amendments", "type"): (
        "Action classes are returned in nominal form, but filters accept "
        "both nominal and stored verbal spellings. For example, "
        "`substitution` and `substituted` are both accepted."
    ),
    ("get_corresponding_provisions", "act_code"): (
        "`ipc` and `bns` return the same mapping, as do `crpc` and `bnss`. "
        "Case-insensitive. `iea` and `bsa` are accepted but return 404 "
        "until their mapping is available."
    ),
    ("get_pricing", "region"): (
        "Optional. This tool prices only the US surface's endpoints, so the "
        "only value it accepts is `US`. Leave it out."
    ),
    ("get_pricing_in", "region"): (
        "Optional. This tool prices only the India surface's endpoints, so "
        "the only value it accepts is `IN`. Leave it out."
    ),
    ("get_sections_batch", "includeBody"): (
        "Adds the ordinary body price for each row that returns text. "
        "Unresolved text returns `body: null` with no body charge. Use "
        "`creditsConsumed` for the total rather than calculating from the "
        "number of IDs."
    ),
    ("list_acts", "department"): (
        "Accepts both regulator slugs such as `sebi` and `rbi` and "
        "free-text state department names such as `Law Department`. Values "
        "are not limited to a fixed enum or a uniform slug format. "
        "get_coverage with include filters lists the values with the most data "
        "behind them."
    ),
    ("list_statute_divisions", "excludeRepealed"): (
        "Only sections with an affirmatively dead status, including "
        "repealed, superseded or renumbered, are excluded. Sections with no "
        "recorded status are kept, not treated as repealed."
    ),
    ("resolve_statute_citations_batch", "corpusType"): (
        "Restricts every citation to one corpus: `STATE`, `REGULATION`, "
        "`STATE_RULES`, `CONSTITUTION`, `STATE_CONSTITUTION`, `US_TREATY`, "
        "or `FEDERAL_BILL` (119th Congress, a proposal and not law). `STATE` "
        "covers federal and state statutes, and the two constitution values "
        "are synonyms here, with `state` distinguishing the jurisdiction."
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
        "One of `any`, `all`, `phrase`. Filters ranked candidates rather "
        "than re-querying the index, so `phrase` matches only within the "
        "top candidates and not every corpus match. Narrow with structured "
        "filters first when you need exhaustive phrase results. Defaults to "
        "`any`."
    ),
    # --- Added 2026-11-27, with the India act-record consolidation -------------
    # The backend folded five routes into the ones below (the old routes are
    # deprecated and are not tools), and rewrote several descriptions past the
    # 260-character budget. Tool names, never routes: a model calls tools.
    ("get_act_section", "include"): (
        "`history`, `references` or both, comma-separated. Adds "
        "`section.history` (the first 100 recorded amendment events, with an "
        "exact `total` and `hasMore`) and `section.references` (acts and "
        "sections cited), at no extra charge. Not allowed with `version`."
    ),
    ("get_changes", "actId"): (
        "Only this act's change events, from an id returned as `actId` on a "
        "row or by resolve_india_citation. Order and paging are unchanged and "
        "`withdrawnCandidates` is empty. An id with no row in the window gives "
        "an empty page and a `note`, not an error."
    ),
    ("get_coverage", "include"): (
        "`filters` adds `data.filters`: the category, state and department "
        "values (with counts) that search_acts and list_acts accept, with "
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
        for tool in ("list_acts", "search_acts")
    },
    ("list_acts", "sort"): (
        "`year_desc`, `year_asc`, `title_asc` or `title_desc`. `popular` is "
        "deprecated and behaves as `year_desc`. Acts whose publisher year is "
        "implausible (before 1700) sort last in either year order."
    ),
    **{
        (tool, "asAtDate"): (
            "YYYY-MM-DD the conduct or document belongs to; it picks a side of "
            "the 2023 recodification. Without it a criminal section number "
            "resolves to both the old code and its replacement. Before "
            "2024-07-01 the old code answers (IPC, CrPC, Evidence Act); from "
            "that date the new one (BNS, BNSS, BSA)."
        )
        for tool in ("resolve_india_citation", "resolve_india_citations_batch")
    },
    # Three parameters the API added in early September 2026 that had no curated
    # entry, found 2026-09-03 when the OpenAPI fixtures were regenerated: their
    # inherited prose was 865 + 656 + 1,147 = 2,668 characters riding in every
    # agent's context on every turn. The API reference is the right place for the
    # long version; each one below keeps the fact a CALLER cannot guess and drops
    # the rest.
    ("get_us_statute_section_text", "asOf"): (
        "Text as it stood on this date (`YYYY-MM-DD`), same cost. Read `asOf.engine` "
        "first. `observed_change` is a RECONSTRUCTION from observed changes, not an "
        "archive: `asOf.isBounded` true means no change affecting the date was observed, "
        "limited by when capture began, not by the law. `stored_edition` (U.S. Code, "
        "CFR_ANNUAL, Copyright Compendium, OFAC FAQs) is a held published edition, and "
        "there `isBounded` true means the date is inside one; the U.S. Code holds two "
        "dates, so most are out of coverage. A section we cannot rebuild, or a date no "
        'held edition governs, returns `source: "unavailable"` with no text and is refunded.'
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
        "the split text, about 1 KB instead of 30 KB on a long section, but ONLY "
        "United States Code sections can be split: elsewhere they return `plain` with a "
        "`note`, and `content` is null, so read `note` instead of assuming it is empty."
    ),
    ("search_us_statutes", "layout"): (
        "Line breaks in each inline `body`, read only with includeBody. `reflowed` "
        "(default) joins hard-wrapped lines, `source` keeps the publisher's. Same "
        "cost. `bodyLayout` on each row says which was served."
    ),
    ("get_sections_batch", "layout"): (
        "Line breaks in each inline `body`, read only with includeBody. `reflowed` "
        "(default) joins hard-wrapped lines, `source` keeps the publisher's. Same "
        "cost. `bodyLayout` on each row says which was served."
    ),
    ("get_part_rulemaking", "years"): (
        "Calendar years of Federal Register publications to read, counting the "
        "current year (default 5). Not a trailing window: in January, 1 covers only "
        "the days so far. Echoed in `years`."
    ),
    ("get_us_judge", "include"): (
        "`stats` adds case counts by year, court, role and outcome, at extra cost. "
        "That extra is refunded if the count times out and `stats` is null. Omit for "
        "the profile alone."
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
    ("resolve_statute_citations_batch", "state"): (
        "Optional jurisdiction to resolve every citation WITHIN: a 2-letter state code, "
        "or `federal` for USC, CFR, federal rules and the U.S. Constitution. A "
        "constraint, not a hint. Omit it for a batch that spans jurisdictions."
    ),
    ("get_act_section", "section_number"): _IN_SECTION_NUMBER,
    ("get_act_section_body", "section_number"): _IN_SECTION_NUMBER,
    ("search_us_statutes", "includeBody"): (
        "Return each hit's full text inline on `body`, instead of one "
        "`/section/{actId}/body` call per hit. Buys latency, not a discount: the "
        "4-credit search PLUS 6 credits for every row that returns text, so ten "
        "rows is 64. ⚠️ It multiplies with `limit`; 50 rows is 304 credits in one "
        "call. Rows with no text are not charged, so read `creditsConsumed`. "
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
    # --- batch inputs --------------------------------------------------------
    ("get_sections_batch", "actIds"): (
        "Section identifiers from a prior search, up to 50 per call. Duplicates are "
        "collapsed and order is preserved. DO NOT BUILD THESE FROM A CITATION: the "
        "chapter/article segments exist only in the data, so assembled ids miss. To "
        "start from a citation, use resolve_statute_citation."
    ),
    ("resolve_statute_citations_batch", "citations"): (
        "Bluebook citation strings, up to 50 per call. Duplicates are collapsed and "
        "order preserved, so `results` lines up with the de-duplicated input. Priced "
        "PER CITATION at the single-resolve rate: batching is a round-trip and "
        "latency win, not a discount."
    ),
    # --- resolve: constraints, not hints -------------------------------------
    ("resolve_statute_citation", "state"): (
        "Optional jurisdiction to resolve WITHIN: a 2-letter state code, e.g. `tx`, or "
        "`federal` for USC, CFR, federal rules and the U.S. Constitution. Some citation "
        "forms are shared: `8 CCR 1206-2` is Colorado and `22 CCR 76227` is "
        "California. A constraint, not a hint: a citation naming a different "
        "jurisdiction returns `resolved: false` rather than being forced into this one, "
        "so a federal citation (`42 U.S.C.`, `C.F.R.`, `Fed. R. Civ. P.`, `U.S. Const.`) "
        "under a state returns `resolved: false`. Leave it unset when the citation "
        "already names its jurisdiction, and never carry a state over from an earlier "
        "question. When the scope is why it missed, `citationOutsideFilters` names the "
        "section and the scope that excluded it."
    ),
    ("resolve_statute_citation", "corpusType"): (
        "Optional corpus to resolve WITHIN: `STATE`, `REGULATION`, `STATE_RULES`, "
        "`CONSTITUTION`, `STATE_CONSTITUTION`, `US_TREATY`, or `FEDERAL_BILL` (119th "
        "Congress, a proposal and not law). Narrows a citation whose form several "
        "corpora share; like `state`, a citation belonging to another corpus resolves "
        "to nothing instead."
    ),
    # --- US state session laws, added 2026-10-05 ----------------------------
    # The published description (746 chars) is shared by both routes, but only
    # the record route resolves a citation; the body route takes an id.
    ("get_session_law", "session_law_id"): (
        "A state session law id from list_session_laws, e.g. "
        "`SSL_MN_2025R_G_Y2025_C1`, or a citation such as `S.F.No. 1552` "
        "(resolved, at the extra resolve price). A citation naming several laws "
        "is a 404 listing candidates in `didYouMean`. Federal `SAL_` ids 404."
    ),
    ("get_session_law_body", "session_law_id"): (
        "A state session law id, e.g. `SSL_MN_2025R_G_Y2025_C1`, from "
        "list_session_laws or get_session_law. Pass the id, not a citation: "
        "resolve a citation with get_session_law first. Federal `SAL_` ids 404."
    ),
    ("get_session_law_versions", "session_law_id"): (
        "A state session law id, e.g. `SSL_MN_2025S1_G_Y2025_C1`, from "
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
    ("get_session_law", "jurisdiction"): (
        "Optional two-letter state code, `dc` or `pr`, used only when a citation "
        "is sent in place of the id: it supplies a state the citation omits and "
        "rejects one that conflicts (a 404, resolve fee kept). Ignored for an "
        "id. `federal` or an unknown code is a 422, never charged."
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
    ("get_session_law_changes", "jurisdiction"): (
        "Limit the feed to one two-letter state code, `dc` or `pr`; omit for all. "
        "`federal` or an unknown code is a 422, never charged. The cursor is a "
        "position in the whole feed, so a filtered page can skip ids."
    ),
    ("get_session_law_changes", "sinceId"): (
        "Return entries with an id greater than this. Send 0 (the default) to "
        "start, then the cursor of your last page; exact and immune to clock "
        "skew. A value past the newest id returns an empty page, which is charged."
    ),
    ("get_session_laws_batch", "ids"): (
        "Session law ids or citations (`Minn. Laws 2025, ch. 1`, `S.F.No. 1552`), "
        "at most 50 distinct entries after duplicates collapse (200 raw, 300 "
        "characters each). A citation also pays the resolve price. Federal `SAL_` "
        "ids are misses and are never charged."
    ),
    ("get_session_laws_batch", "includeBody"): (
        "true adds the first page (about 30,000 characters) of each served law's "
        "text as `body`, at the body price per law served. A withheld or not-held "
        "law gets body: null and is not charged for it. Continue a long act with "
        "get_session_law_body from bodyNextCursor."
    ),
    ("get_session_laws_batch", "jurisdiction"): (
        "Optional two-letter state code, `dc` or `pr`, applied to every citation "
        "in ids: it supplies a state a citation omits and rejects one that "
        "conflicts. Ignored for ids. `federal` or an unknown code is a 422, "
        "nothing charged."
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
    ("extract_statute_citations", "state"): (
        "The document's jurisdiction as a two-letter state code (the forum of a "
        "filing). It scopes a citation that names no jurisdiction, such as "
        "`Civil Rule 56.1`; a citation naming its own is always checked against "
        "that one."
    ),
}

# Keyed by parameter name alone, applying wherever that name appears, in EVERY
# jurisdiction. Reserved for parameters that are genuinely THE SAME everywhere,
# such as `Idempotency-Key`. A name that means one thing in the US and another in
# India (`act_id`, 2026-11-25) belongs in the tool-scoped table above, never
# here. A tool-scoped entry above wins.
PARAM_DESCRIPTIONS: dict[str, str] = {
    "Idempotency-Key": (
        "Optional, 16 to 255 visible ASCII characters (a UUIDv4 is ideal). A retry "
        "with the same key and request replays the original 2xx for 24 hours "
        "without charging again; the same key with a different request is rejected."
    ),
}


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
    "list_acts": "Browse Indian Acts",
    "get_act_amendments": "Act Amendment History",
    "get_corresponding_provisions": "IPC/CrPC to BNS/BNSS Mapping",
    "get_coverage": "India Corpus Coverage",
    "get_pricing_in": "India Credit Pricing",
    "get_india_credit_balance": "Credit Balance",
    "get_act_structure": "Act Table of Contents",
    "get_act_section": "Act Section Metadata",
    "get_act_section_body": "Act Section Text",
    "india_act_record": "Act Record and Status",
    "india_act_cited_by": "Acts Citing This One",
    "india_act_definitions": "Defined Terms in an Act",
    "india_act_subordinate": "Rules Made Under an Act",
    "resolve_india_citation": "Resolve Indian Citation",
    "resolve_india_citations_batch": "Resolve Indian Citations (Batch)",
    "get_act_versions": "Act Version History",
    "get_changes": "Act Change Feed",
    "search_india_cases": "Search Indian Case Law",
    "list_india_cases": "Browse Indian Judgments",
    "resolve_india_case": "Resolve Indian Case Citation",
    "resolve_india_cases_batch": "Resolve Indian Case Citations (Batch)",
    "get_india_case_detail": "Judgment Record",
    "get_india_case_body": "Judgment Text",
    "get_india_similar_cases": "Similar Judgments",
    "list_india_courts": "Indian Courts",
    "list_india_tribunal_forums": "Tribunal Forums",
    "list_india_tribunal_matters": "Browse Tribunal Matters",
    "search_india_tribunal_matters": "Search Tribunal Matters",
    "get_india_tribunal_matter": "Tribunal Matter Record",
    "list_india_tribunal_matter_orders": "Tribunal Matter Orders",
    # --- India: regulatory publications (regulatory.py) ----------------------
    # Titled here like the aliases, DESCRIBED in regulatory.py, because these
    # five are declared rather than derived from an OpenAPI document and
    # `test_derived_catalogue` rightly refuses a TOOL_DESCRIPTIONS entry that no
    # document produces.
    "search_regulatory_documents": "Search Indian Regulatory Documents",
    "get_regulatory_document": "Regulatory Document",
    "get_regulatory_document_file": "Regulatory Document File",
    "list_regulatory_changes": "Regulatory Change Feed",
    "get_regulatory_coverage": "Regulatory Coverage",
}
