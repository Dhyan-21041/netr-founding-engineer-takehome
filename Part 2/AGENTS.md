# Part 2: architecture and system invariants

Use these agreed requirements when designing, implementing, reviewing, and evaluating the QuickShelf and Peakfuel system. They describe the intended behavior; do not assume the current implementation satisfies them without verification. Preserve existing work, and discuss requirement decisions with the user before implementing changes.

The working architecture is a modular monolith: keep collection, storage, quality, reporting, dashboard, and question answering clearly separated, with shared metric and quality rules. Part 1's Zepto data is separate from Part 2's QuickShelf data.

## Collection and storage

1. **Observation identity.** Associate each accepted page with its run, store, keyword, day, and page, and validate response identity against the request. Preserving multiple collections of the same day requires a run or observation ID; the current storage key does not provide this.
2. **Atomic page acceptance.** Commit the validated response, extracted listings, page status, and any continuation task together. A restart must not expose a partially committed page or lose its continuation.
3. **Idempotent retries.** Repeating a page request within a run must not create duplicate stored listings or count a search twice. The same product in different stores, searches, positions, or runs may represent distinct observations.
4. **Resume from durable work.** Preserve successfully committed pages across restarts; retry work interrupted before commitment, and keep failed pages identifiable and eligible for retry. Requests may occur more than once, but their stored effect must remain consistent.
5. **Complete page chains.** Mark a search complete only when its entire required page chain has been validated. A valid first page with an outstanding continuation is not a complete search.

## Crawler decisions and evaluation

- Use an individual paginated request as the durable work unit: run, store, keyword, day, and page. Collect pages in a search's continuation order; independent searches can run concurrently.
- One logical collection keeps the same run ID across restarts. A deliberately fresh collection gets a new run ID. A completed, closed run must not change; an incomplete run may be explicitly closed as incomplete. Execution finishing, data completeness, and run closure are distinct concepts. The current schema has no run ID or closed-run state; deciding whether to implement these for the submission remains open.
- Use at-least-once attempts with idempotent stored effects. Fetch outside the database transaction; commit the selected response, listings, success state, and next-page task together. A page task is unique within its search, while each retained response has its own attempt identity and listing positions are unique within that response. Do not silently overwrite a selected response; preserve deliberately retained conflicting evidence and make the selection rule auditable. These are target guarantees, not a claim that the current write path enforces them.
- Compare the requested and returned QuickShelf store IDs; a mismatch or missing ID is unverified, not an empty result. Store names, cities, and coordinates provide location context, but a matching ID does not independently prove geographic correctness. Do not assume Zepto offers the same response confirmation; describe its selected delivery context and evidence separately.
- Validate the supplied QuickShelf contract, including response identity, required fields, page positions, totals, continuation and cross-page consistency. A valid empty response is distinct from a soft failure missing required fields. Do not silently attribute a mismatched store's products to the requested store.
- Preserve accepted raw page responses and observed positions. Flag incomplete or inconsistent page chains rather than representing them as complete; valid first pages may still support eligible first-screen metrics. Pagination checks can detect some drift but cannot prove no product was missed or that the source provided an atomic snapshot. Do not extrapolate Zepto's live behavior to the QuickShelf mock or build speculative general-purpose marketplace infrastructure.
- Test the guarantees, not just successful calls: force failures before and after transaction commit, restart against the same saved work, retry failed pages, repeat an accepted page with identical and conflicting responses, reject store mismatches, and verify persistent page-two failure leaves page one intact and the search incomplete. Direct constraint tests should check that invalid database states are rejected where constraints are intended to enforce them.
- Assumptions to revisit during evaluation: the supplied metadata defines the scope; the response store identity is truthful; the documented page size and result limit remain valid; totals and products are consistent across pages; and the upstream source can recover from failures. Metadata alone cannot reveal a plausible store or keyword omission on the first run, and consistency checks cannot establish source truth. Test detectable failures and state the limits of what cannot be independently verified.

## Source pagination and ranking conventions

- Preserve upstream page numbers and positions as received; validate source-specific conventions instead of assuming one indexing base for every provider. A cross-source page-number constraint must allow zero; QuickShelf's own contract restricts pages to 1–3.
- QuickShelf's documented positions are one-based absolute screen slots. Its mock uses eight results per page, and the current crawler validates positions using that fixed page size. This is a mock-specific assumption, not a general rule for other sources.
- In the three retained Zepto first-page samples, `currentPage` is 0 and item positions are 0–29; `nextPageParams.pageNumber` is 1. The Part 1 collector copies `item.position` and the current CSV preserves zero-based values. These samples alone do not establish position semantics on every later page.
- Keep a source position distinct from any one-based business rank. Derive a normalized rank only when its source semantics and conversion are supported; do not infer absolute rank from page number times a fixed size without evidence. If using cumulative observed item counts as a derived traversal rank, label the method and do not claim an absolute rank when preceding pages are missing or a stable cross-page snapshot is unverified.
- The decision to convert the Part 1 CSV to one-based business ranks is open. Do not change historical records or their labels without an explicit decision; retain source values and their provenance.

## Quality and metrics

- A number they can't trust is worse than no number. If something wasn't measured, say so. Never show it as zero.

6. **Distinct measurement states.** A validated empty response is a measured search. Missing, failed, or invalid data is not a measurement and must not silently become zero.
7. **Metric-specific requirements.** An answer may use data only when the data it requires passes the relevant checks. Full-search answers require a complete page chain; a first-screen metric can use a validated first page when that page contains all required positions, even if later pages fail.
8. **Visible scope and coverage.** Do not present partial aggregates as complete. Report the relevant run, date range, store and keyword scope, coverage, and limitations. Disclose the comparable observations used for day-over-day comparisons.
9. **Undefined is not zero.** If a metric has no valid denominator, represent it as unavailable rather than 0%. Decide the treatment of valid empty searches separately for each metric.
10. **Consistent definitions.** The dashboard and ask-box must use the same metric definitions and quality rules for the same scope.

## Ask-box and AI

11. **Application-controlled answers.** The model may propose an interpretation, but application code must validate the requested scope and calculate figures through the shared reporting layer. The model must not invent figures or bypass quality rules.
12. **Visible interpretation.** Show the interpreted dates, filters, metric, and coverage. Ask for clarification or state that the request is unsupported when its meaning or scope cannot be resolved reliably. A syntactically valid interpretation can still answer the wrong question.
13. **Traceable evidence.** A reported figure should be reproducible from the same stored observation, metric definition, and scope. Reproducible arithmetic does not by itself prove that the question was interpreted correctly.

## Decisions and limitations

- The threshold for showing a labelled partial aggregate versus withholding it remains open and may vary by metric and use case. Do not silently decide it for all metrics.
- Completeness and internal consistency cannot prove that the upstream source reflects real-world truth. Observations collected over time are not automatically an atomic snapshot.
- Evaluate these invariants with appropriate failure, restart, retry, quality, metric, and interpretation checks; state what was verified and what remains unverified.
