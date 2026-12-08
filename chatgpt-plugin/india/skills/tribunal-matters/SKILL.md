---
name: tribunal-matters
description: Find and read matters before Indian tribunals, regulators and boards such as NCLT, ITAT, CAT, DRT and APTEL. Subject: [party, case number or subject, and the tribunal if known].
---

Find the matters the conversation is about. If the tribunal is not clear, ask, or list the options first.

Procedure:

1. Call `list_india_tribunal_forums` first. It returns each forum's code, which every other call takes, and the span of dates held.
2. Browse or search one forum with `list_india_tribunal_matters`: by party, case number, bench, judge or date. `scope=text` searches the text of the orders rather than the case details.
3. Read one matter with `get_india_tribunal_matter`, using the tribunal and matterId a list returned. It carries the parties, bench, dates and each order with its link.

Report each matter with its tribunal, case number, parties, decision date and a link to the order relied on. Describe an order only from what was returned; if the order text was not read, say so.
