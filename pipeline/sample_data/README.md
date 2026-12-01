# Sample data (synthetic)

Used by the tests and by the demo run (`INGEST_MODE=eml`, `JOB_PAGES_SOURCE=local`).
**Nothing here is real.** Companies are fictional names, job ids are made up
(`4000000001`–`4000000009`), addresses use the reserved `example.invalid` domain, and the
pages only copy the HTML class names the parser looks for (the same selectors as v1).
They were written to exercise the v1 bugs, not copied from real LinkedIn emails or pages.

| Job id | In alert | What it tests | Expected status |
|---|---|---|---|
| 4000000001 | A and B | Same job id in two emails (v1 bug 1) | QUEUED |
| 4000000002 | A | Title rule ("Senior") | DISCARDED |
| 4000000003 | A | Internship, passes | QUEUED |
| 4000000004 | A | Page with title but no description (v1 bug 2) | ERROR `missing_description` |
| 4000000005 | B | Same role as 0001 under another id: "(m/f/d)", "Lda." | DUPLICATE (email) |
| 4000000006 | B | "3+ years" | DISCARDED |
| 4000000007 | B | "No longer accepting applications" | DISCARDED `closed` |
| 4000000008 | B | Seniority level "Mid-Senior level" | DISCARDED |
| 4000000009 | B | Email card with no text; the page is the same role as 0003 | DUPLICATE (page) |

No page file exists for 0005: it is removed as a duplicate before any page is fetched.
