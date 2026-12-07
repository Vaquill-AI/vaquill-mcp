---
name: verify-citations
description: Verify every legal citation in a file, selection, or pasted text against the official source text. Subject: [file path, or paste the text].
---

Verify the citations in whichever subject the conversation is about. If it is not clear from the conversation, ask for it before calling anything.

If no argument was given, use the current selection or ask which file to check.

Procedure:

1. Extract every statute, regulation, court-rule and case citation from the text. For running text, `extract_citations` finds and resolves them for you.
2. Resolve the list in one call with `resolve_citations` (up to 50 per call) rather than one at a time.
3. For each statute or regulation that resolved, fetch the section record with `get_us_statute_section` (several act_ids per call) and check `goodLawStatus`. For a case, `get_us_case` gives the decision and `get_case_citations` the later decisions that cite it.
4. For any citation whose quoted language matters to the argument, fetch the body and compare the quotation against the official text verbatim.

Report as a table: citation as written, what it resolved to, whether it is still good law, and whether any quoted language matches.

Flag these separately and prominently:

- Citations that did not resolve. Say "did not resolve" rather than "does not exist"; an unresolved citation may be a formatting variant.
- Citations pointing at repealed or superseded provisions.
- Quotations that differ from the official text, with both versions shown.

Do not silently correct a citation. Show what was written and what the source says, and let the user decide.
