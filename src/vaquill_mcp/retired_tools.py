"""Old tool names a stale client may still call, and where each one went.

WHY THIS EXISTS
===============

Version 0.8.0 (2026-12-07) cut the US catalogue from 52 tools to 35 at the same
URL. A client caches the tool list it was given: a claude.ai conversation that
started before the redesign keeps offering the model the OLD names, and the
first call to one (2026-12-08, `resolve_statute_citation` from
Anthropic-ClaudeAI) ended in FastMCP's bare `NotFoundError("Unknown tool")` and
a Slack "MCP tool crashed" line.

MCP has no redirect status. The closest thing is the answer itself: a tool error
whose text names the replacement, which the model reads and acts on in its next
step. That is what `moved_message` builds. It does not forward the call, because
most renamed tools also changed their arguments (single to list, several tools
merged into one), and guessing an argument mapping could answer a different
question than the one asked. A retry against the new tool's own schema cannot.

Nothing here is listed in tools/list, so no reviewed catalogue (Harvey, Gemini,
the Claude and ChatGPT directories) changes.
"""

from __future__ import annotations

# Old name -> (replacement tool, a short hint for the model; may be empty).
# tests/test_retired_tools.py checks that against the published catalogue.
RETIRED_TOOLS: dict[str, tuple[str, str]] = {
    # Citations
    "resolve_statute_citation": ("resolve_citations", "Pass the citation in `citations` (a list)."),
    "resolve_statute_citations_batch": ("resolve_citations", "It takes several citations in one call."),
    "resolve_case_citations": ("resolve_citations", "It resolves case and statute citations."),
    "extract_statute_citations": ("extract_citations", ""),
    # Account
    "get_pricing": ("get_credit_usage", "It returns prices, balance and spend, and is free."),
    "get_credit_balance": ("get_credit_usage", "It returns prices, balance and spend, and is free."),
    # Coverage
    "list_statutes_coverage": ("list_law_sources", ""),
    "list_statutes_sources": ("list_law_sources", ""),
    # Statute sections
    "get_sections_batch": ("get_us_statute_section", "It now takes several act_ids."),
    "get_section_definitions": ("get_section_dossier", "Definitions are part of the dossier."),
    "get_section_cited_by": ("get_section_dossier", "Citing sections are part of the dossier."),
    "get_section_enactments": ("get_section_dossier", "Enactments are part of the dossier."),
    "get_section_neighbors": ("list_statute_divisions", "Browse the division that holds the section."),
    "get_section_rulemaking": ("search_federal_rulemaking", ""),
    # Session laws
    "get_session_laws_batch": ("get_session_law", "It now takes several ids."),
    "get_session_law_versions": ("get_session_law", ""),
    "get_session_law_changes": ("get_section_changes", "Ask from the side of the section that changed."),
    # Case law
    "get_us_cases_batch": ("get_us_case", ""),
    "get_us_opinions_batch": ("get_us_opinion", ""),
    "get_opinion_citations": ("get_case_citations", ""),
    "list_us_cases": ("search_us_cases", ""),
    "list_us_judges": ("search_us_cases", "Judge lookups were removed; filter case search instead."),
    "get_us_judge": ("search_us_cases", "Judge lookups were removed; filter case search instead."),
    "list_us_dockets": ("search_us_cases", "Docket tools were removed."),
    "get_us_docket": ("get_us_case", "Docket tools were removed."),
    "list_docket_documents": ("get_us_case", "Docket tools were removed."),
    # Federal rulemaking
    "get_part_rulemaking": ("search_federal_rulemaking", ""),
    "get_rulemaking_docket": ("get_rulemaking_record", ""),
    "get_rulemaking_rin": ("get_rulemaking_record", ""),
    "get_rulemaking_committee_record": ("get_rulemaking_record", ""),
    "list_rulemaking_committee_records": ("search_federal_rulemaking", ""),
    "list_rulemaking_dockets": ("search_federal_rulemaking", ""),
    "list_rin_agenda": ("search_federal_rulemaking", ""),
    "get_rulemaking_coverage": ("search_federal_rulemaking", ""),
    # Bills
    "search_bills": ("search_us_bills", ""),
    "list_bills": ("search_us_bills", ""),
    "get_bill": ("get_us_bills", ""),
    "get_bills_batch": ("get_us_bills", ""),
    "get_bill_body": ("get_us_bills", ""),
    "get_bill_changes": ("get_us_bills", ""),
    # State registers
    "search_registers": ("search_state_registers", ""),
    "get_register_item": ("search_state_registers", ""),
    "get_register_issues": ("search_state_registers", ""),
    "get_register_agencies": ("search_state_registers", ""),
    "get_registers_coverage": ("list_law_sources", ""),
    # Local law
    "list_local_law_places": ("search_local_law", ""),
}


#: The India legislation and case-law catalogue (in-mcp), cut to an allow-list
#: in 0.9.0 (2026-12-08) when the India API merged its per-facet routes into
#: `include` parameters on one record each.
IN_RETIRED_TOOLS: dict[str, tuple[str, str]] = {
    "resolve_india_citation": ("resolve_india_citations", "Send the citation in `citations`."),
    "resolve_india_citations_batch": ("resolve_india_citations", ""),
    "resolve_india_case": ("resolve_india_cases", "Send it as one item of `inputs`."),
    "resolve_india_cases_batch": ("resolve_india_cases", ""),
    "list_acts": ("search_acts", "Send no `query` to browse by the same filters."),
    "get_act_amendments": ("india_act_record", "Pass `include` set to `amendments`."),
    "get_act_versions": ("india_act_record", "Pass `include` set to `versions`."),
    "get_act_section_body": ("get_act_section", "Pass `include` set to `body`."),
    "list_india_cases": ("search_india_cases", "Send no `q` to browse by decision date."),
    "get_india_case_detail": ("get_india_case", ""),
    "get_india_case_body": ("get_india_case", "Pass `include` set to `body`."),
    "search_india_tribunal_matters": ("list_india_tribunal_matters", "Send the words as `q`."),
    "list_india_tribunal_matter_orders": (
        "get_india_tribunal_matter",
        "The matter record carries its `orders` list.",
    ),
    "get_pricing_in": ("get_india_credit_balance", "Costs appear on each tool's description."),
}

#: The India regulatory catalogue (reg-mcp), same release.
REG_RETIRED_TOOLS: dict[str, tuple[str, str]] = {
    "get_regulatory_document_file": (
        "get_regulatory_document",
        "Pass `include` set to `body` for the text; cite `sourceUrl` for the original.",
    ),
    "get_pricing_in": ("get_india_credit_balance", "Costs appear on each tool's description."),
}

#: Catalogue -> (the version that retired its names, the map).
CATALOGUES: dict[str, tuple[str, dict[str, tuple[str, str]]]] = {
    "US": ("0.8.0", RETIRED_TOOLS),
    "IN": ("0.10.0", IN_RETIRED_TOOLS),
    "REG": ("0.10.0", REG_RETIRED_TOOLS),
}


def moved_message(name: str, catalogue: str = "US") -> str | None:
    """The answer for a retired tool name in one catalogue, or None.

    Per catalogue because the servers share names (`get_pricing_in` was on both
    India servers) and one server's retired name may be another's live tool.
    An unknown catalogue answers None for every name.
    """
    version, retired = CATALOGUES.get(catalogue, ("", {}))
    entry = retired.get(name)
    if entry is None:
        return None
    replacement, hint = entry
    text = (
        f"The tool `{name}` was retired in version {version} of this server. "
        f"Call `{replacement}` instead."
    )
    if hint:
        text += f" {hint}"
    return text + " Your tool list is out of date; refresh it to see the current tools."
