# Submission map and audit notes

The original assignment is in `Part 2/Founding Engineer take-home — brief.docx`. Paths in this map are relative to the repository root. This map describes the files in this checkout and the known gaps; it does not assert that the submission is complete.

| Requested item | Location and qualification |
| --- | --- |
| Part 1 CSV, all ten requested keywords at three locations | `Part 1/part1-search-results.csv`: 9,098 placements, 30 location/keyword combinations, all brands. This corresponds to the logged-in keyword-only collection by its counts. |
| One selected brand | `Part 1/max-protein-focused-search-results.csv`: 970 Max Protein placements from brand-appended queries, with rows in 24 combinations. These are different searches from the ten exact keywords; do not treat the six absent combinations as validated empty results from this CSV alone. |
| Part 1 code, raw examples, collection and checks | `Part 1/app/`, `Part 1/tests/`, `Part 1/raw-samples/`, and `Part 1/methodology.md`. The methodology documents the privacy, location, stock and completeness limitations. |
| Part 2 crawler, storage, checks, dashboard and ask-box | `Part 2/`, especially `Part 2/README.md`, `app/`, and `tests/`. The database is intentionally excluded; run the mock and crawler as instructed. Persistent mock failures leave 55 page chains incomplete in the saved local run. |
| Setup, choices, omissions and 40-store scaling | `Part 2/README.md`, including its scaling and remaining-work section. |
| Evidence of answers | `Part 2/tests/test_analytics_ground_truth.py` and `Part 2/evaluations/`, explained in `Part 2/README.md`. Controlled tests are not proof of reliable interpretation by a live model. |
| Where I disagreed with AI code | `Part 2/README.md`, under **Engineering decisions and challenges to AI suggestions**, with the related conversations indexed in `AI_CHAT_LOGS.md`. |
| AI chat logs | `AI_CHAT_LOGS.md` at the repository root indexes shared conversations for both parts. Completeness, access, and privacy review remain unverified. |

## Audit performed 10 December 2026

- On this machine, Part 1's 40 tests passed with Python 3.15.2. Python 3.10 failed to import `typing.NotRequired`; the Part 1 setup now says Python 3.11 or newer. A fresh Zepto session and live crawl were not tested.
- Part 2's 79 tests passed with Python 3.10. The local saved database quality summary reported 2,016 valid first pages, including 70 valid empty searches, and 1,961 complete of 2,016 page chains. The quality command exited 1 because 55 chains were incomplete. The independent mock-data comparison checked 5,602 accepted pages with zero mismatches and SQLite integrity `ok`.
- After the recovery and connection fixes, Part 1's 40 tests and Part 2's 84 tests passed with Python 3.15.2. The Part 2 run included the local HTTP restart fixture; no new full crawl or live model evaluation was performed.
- These checks used an existing local database, which is not included in Git. This audit did not perform a new full crawl or a new live model evaluation. The documented prior model evaluations found failures and are not an accuracy guarantee.
- The active crawler lacks run-scoped identity and cannot retain four independent observations for the same day. The dashboard uses eligible first pages, and the checks cannot prove that the upstream source omitted no data. Location suggestions are not independent proof of exact delivery points.
- Private GitHub access must be granted to the recipient or a reviewed zip shared as instructed in the brief. This map is included in the repository; verify the recipient can access the final revision.

## Before sending

Review the linked AI chat logs for private data and verify recipient access to the logs and final revision. The email draft is retained locally outside the tracked submission and has not been sent.
