---
name: us-law-research
description: Research US law with the Vaquill AI tools - find the controlling statute or regulation, resolve a citation to an exact provision, read a section as it stood on a past date, find the court decisions that interpret it, trace it to the bill and session law that changed it, and report currency honestly. Use whenever a question turns on what US law says or how courts have read it, or when a citation needs checking against the official text.
---

# Researching US law with Vaquill AI

Every answer must rest on text a tool returned.
A plausible fabricated citation is the worst output this tool set can produce, and the easiest to produce by accident: a search for something the corpus does not hold still returns rows.
Read this before the first call.

## 1. Pick the right tool for what you have

| You have | Call |
| --- | --- |
| A question about what the law says | `search_us_statutes`, scoped with `corpusType` and `state` |
| One or more citations (statute, regulation, case) | `resolve_citations`, up to 50 per call |
| A passage of text full of citations | `extract_citations` |
| An `act_id` and you need the text | `get_us_statute_section_text` |
| An `act_id` and you need status, dates, source link | `get_us_statute_section` (several ids per call) |
| Everything about one section at once | `get_section_dossier` (text, definitions, changes, citing sections and cases, rulemaking, enactments) |
| A place in a code's hierarchy | `list_statute_divisions` |
| How courts read a provision | `search_us_cases`, then `get_us_case` and `get_us_opinion` |
| Which later decisions cite a case | `get_case_citations`, `get_case_parentheticals` |
| Which statutes a case cites | `get_case_statutes` |
| The bill or act that changed a section | `get_section_dossier` (enactments), `search_session_laws`, `get_session_law` |
| A pending or past bill | `search_us_bills`, `get_us_bills` |
| What Congress said about a law | `search_legislative_history`, `get_legislative_history_document` |
| Federal rulemaking or a state register notice | `search_federal_rulemaking`, `search_state_registers`, `get_rulemaking_record` |
| A city or county ordinance | `search_local_law`, `get_local_law_sections` |
| What the corpus holds | `list_law_sources` |
| Prices, balance and spend | `get_credit_usage` (free) |

## 2. Never build an `act_id` by hand

`USC_T42_C21_S1983` is 42 U.S.C. 1983, and `STATE_TX_Cpr_C93_S93.005` is Tex. Property Code 93.005.
The title and section come from the citation; the chapter and code segments do not.
Hand-built ids fail in a way that looks like missing coverage.
Get every id from `resolve_citations`, a search result or `list_statute_divisions`.

## 3. Coverage before absence

`list_law_sources` lists each `corpusType` and its count per jurisdiction.
Coverage is per jurisdiction and corpus: a state can be complete in statutes and thin in regulations.
An empty search in a corpus we hold suggests the provision is not there.
An empty search in a corpus we do not hold says nothing about the law, and must never be reported as "no such provision".

## 4. Search

- Scope it. A state corpus without `state` searches every jurisdiction. `state` takes a list: `["ca","ny","tx"]` is one call.
- Set `excludeRepealed: true` unless the user asks what was repealed.
- Read `noGoodMatch` before citing anything. `true` means nothing on point: say so and do not answer from the rows. `null` means the ranking was degraded: retry.
- Read `matchQuality` on row 1. On `moderate` or `weak`, read the top few rows and say which one you relied on.
- A high score never proves the row is the right section. A same-topic section from the wrong jurisdiction or the wrong layer (a state statute for a federal question, a regulation for a statute) scores as high. Check the citation and jurisdiction of every row you use.
- Never quote `excerpt`. It is a ranking preview that can start mid-section and drop a subsection marker. Fetch the body.
- `matchType: "boolean"` takes terms and connectors when the user wants exact words.
- A 422 names what was wrong. Change the request; never resend it unchanged.

## 5. Reading a section

- On the US Code, most of a body is notes and amendment history. Use `format: "content"` (or `"operative"`) to get the operative text with the source credit split out.
- `pinpoint` returns one subsection beside the whole body.
- `bodyUnavailable: true` means the publisher printed the section only as images. It is not charged; send the user to the source link.
- Cite `sourceUrl` or `externalUrl`, the government's own address. A null source link is often deliberate: some publishers license the text but not the link.

## 6. Currency: three fields that look alike

- `actStatus` is the publisher's own word (`in_force`, `repealed`, ...).
- `goodLawStatus` is our verdict. `good_law` means checked. `not_good_law` means checked and dead. `not_operative` means it exists but has no force now. `unknown` means no currency verdict is asserted: unverified, never "current".
- `amendmentHistory` is the publisher's record of amendments.

Lead with `goodLawStatus` when it is not `good_law`. A correct quotation of dead law is still a wrong answer.
`excludeRepealed` removes what we know is dead; it does not verify the rest.

## 7. Change history and past dates

- `get_section_changes` lists what our refreshes OBSERVED. `detectedAt` is when we saw a change, an upper bound on when it took effect, never the effective date.
- An empty change list means no captured change, never "not amended". Capture began after the corpus did and events are swept at 24 months.
- `get_us_statute_section_text` with `asOf: "YYYY-MM-DD"` rebuilds the text as it stood. When `isBounded` is true, say what we can attest to, and show the `coverage` prose; never say "this is what the law said on that date" without that qualifier.

## 8. Case law

- `search_us_cases` matches full text. Common words alone are refused with a 422: add `courtIds`, `state`, `courtLevel` or a date range. Run case searches one at a time.
- Court ids come from `list_us_courts`. A known case citation goes to `resolve_citations`.
- A case record lists its opinions; read the majority, concurrence or dissent with `get_us_opinion`.
- Citing decisions and parentheticals are evidence of how a case was received, not proof it is still good law.

## 9. Citations

- Report an unresolved citation as "did not resolve", never "does not exist". Only the first is something you observed.
- Ambiguous acronyms (`MCA`, `G.S.`, bare `R.S.`) correctly do not resolve.
- `state` is a constraint, not a hint: a citation naming another state does not resolve under the one you passed. For a mixed list, omit `state`.
- A non-null `subsection` means `section` is the containing document, not the exact unit cited. Do not quote a whole part as the cited subsection.

## 10. Reporting

- Quote the body, never the excerpt.
- Give each citation exactly as reported, with its official source link.
- Separate "the corpus has nothing on this" from "the law says nothing on this".
- If nothing solid came back, say so. Never fill the gap from memory.
- Read `creditsConsumed` rather than computing a cost; prices are in `get_credit_usage`.
