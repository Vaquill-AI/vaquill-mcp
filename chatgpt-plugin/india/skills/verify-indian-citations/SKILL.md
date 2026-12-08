---
name: verify-indian-citations
description: Verify every Indian statute and case citation in a pasted text, draft or selection against the stored source. Subject: [paste the text].
---

Verify the citations in the text the conversation is about. If no text was given, ask for it before calling anything.

Procedure:

1. List every statute citation (for example s.302 IPC, O. 39 R. 1 CPC, Art. 21) and every case citation (neutral citations such as 2020 INSC 548, SCR citations, case numbers).
2. Resolve the statute citations in one call with `resolve_india_citations` (up to 50) and the case citations in one call with `resolve_india_cases` (up to 100), rather than one at a time.
3. For each resolved section whose wording matters, read it with `get_act_section` and `include=body` and compare any quotation word for word.
4. For each resolved judgment that is relied on, read it with `get_india_case` and `include=body` and check that it says what the text claims.
5. Where the text cites the Indian Penal Code, the Code of Criminal Procedure or the Indian Evidence Act for conduct after 1 July 2024, find the replacing section with `get_corresponding_provisions`.

Report as a table: citation as written, what it resolved to, and whether any quotation or description matches the source.
Say "did not resolve" rather than "does not exist": an unresolved citation may be a formatting variant. Do not silently correct a citation; show what was written and what the source says.
