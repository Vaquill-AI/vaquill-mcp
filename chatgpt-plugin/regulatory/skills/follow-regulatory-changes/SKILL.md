---
name: follow-regulatory-changes
description: List Indian regulatory publications that are new, changed or retracted since a date, and show how a document changed. Subject: [the start date, or the document].
---

Follow the changes the conversation asks about. If no start date was given, ask for one.

Procedure:

1. Call `list_regulatory_changes` with `since` and `direction` set to forward. Items come in the order we captured them, not by publication date, so do not re-sort them. Keep the cursor of the last item handled to continue later; an empty page means nothing new yet.
2. To see how one document changed, call `get_regulatory_document` with the diff included. It returns the lines added and removed between the two most recent captures and whether the title changed. Include versions to list every capture.

Report new, changed and retracted documents separately, each with regulator, title, date and link. For a change, quote the added and removed lines as returned, and say when no change was recorded.
