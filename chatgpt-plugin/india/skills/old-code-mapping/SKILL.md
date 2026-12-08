---
name: old-code-mapping
description: Map an Indian Penal Code, Code of Criminal Procedure or Indian Evidence Act section to the 2023 code that replaced it, and back. Subject: [the section, for example IPC 420].
---

Map the section the conversation is about. If no section was named, ask for it.

Procedure:

1. Call `get_corresponding_provisions` with the section. It maps the Indian Penal Code to the Bharatiya Nyaya Sanhita, the Code of Criminal Procedure to the Bharatiya Nagarik Suraksha Sanhita and the Indian Evidence Act to the Bharatiya Sakshya Adhiniyam, in either direction.
2. Read both sections with `resolve_india_citations` and then `get_act_section` with `include=body`, so the user sees the old and new wording side by side.
3. State what changed between them from the two texts, not from memory.

The 2023 codes came into force on 1 July 2024. Say which code applies by the date of the conduct, and that the old code still governs earlier conduct and pending proceedings where the law says so. One old section can map to several new ones, or to none: report every row the mapping returns.
