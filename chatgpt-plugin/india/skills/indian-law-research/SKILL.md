---
name: indian-law-research
description: Research what Indian law says on a point, from Central and State Acts and the rules made under them through to the judgments that apply them. Subject: [the legal question].
---

Research the question in the conversation. If it is not clear which point of law is meant, ask before calling anything.

Procedure:

1. Find the governing provision. Use `search_acts` for Acts and the rules and regulations made under them; filter by `state` when the question is about one State. Use `resolve_india_citations` when the user already names a section.
2. Read the section with `get_act_section` and `include=body`. The text is as published: amendments are not applied to it, so check `india_act_record` with `include=amendments` before saying what the section says today.
3. If the question turns on a defined term, read `india_act_definitions` for the act.
4. Find judgments that apply the provision with `search_india_cases`, filtered by court and date where the question needs it. Read each judgment you rely on with `get_india_case` and `include=body`; never describe a holding from its title alone.
5. If the subject is regulated, `india_act_subordinate` lists the rules, regulations and notifications made under the act.

Answer with the provision quoted from the returned text, its citation and source link, the judgments relied on with court, date and citation, and a plain statement of anything the corpus could not show. An empty search is not proof that no law exists: check `get_coverage` before saying so.
