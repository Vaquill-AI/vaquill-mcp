---
name: regulatory-search
description: Find and read what an Indian regulator has published on a subject: circulars, orders, notices and press releases. Subject: [the subject, and the regulator if known].
---

Search for the publications the conversation is about. If the subject is not clear, ask before calling anything.

Procedure:

1. Search with `search_regulatory_documents`. The query also matches reference numbers. Page with `nextCursor` while `hasMore` is true when the user wants everything.
2. Read a document with `get_regulatory_document`, using the id a search returned, never a guessed one. Ask for the body to read its text; long bodies come in parts, so keep calling with `bodyOffset` while `bodyNextOffset` is set.
3. Before saying a regulator published nothing on a subject, check `get_regulatory_coverage`: a source that is stale or failing means our collection is behind, not that the regulator was silent.

Report each document with its regulator, title, publication date, reference number and source link, and credit the publisher. Summarize only from the returned text. This is a record of publications, not a view of what is in force: say so when the user asks what applies today.
