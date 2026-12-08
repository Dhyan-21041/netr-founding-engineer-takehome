# Part 1: Zepto groundwork

## Rate-limit diagnosis and recovery

The energy-drink runs reached 6 and 11 successful pages respectively before the reported 429s. In the latest run, successful page timestamps span about 38 seconds. Neither run saved the failing response headers or an explicit quota scope. The available evidence cannot attribute the limit to IP, account, or session. A later success after waiting would establish recovery, but would still leave the quota scope unknown. A provider-reported quota scope or server-side rate-limit logs would resolve the attribution more directly.

The collector now saves resumable checkpoints and observes a persisted cooldown on 429. The latest legacy energy-drink page points to zero-based page 11, after 320 saved placements. The historical notes below describe the earlier collector.

## Status

Latest collection update: a fresh energy-drink run reached 320 placements in 11 pages before another HTTP 429, even with three seconds between pages. Collection stopped on that response; the run is incomplete. The user accepted using the broader Koramangala context, but 5th Block and postcode 560095 remain unverified and the output explicitly says so. The four previously completed runs and the new partial run are preserved under `data/zepto_private/current/`; `data/zepto_part1_partial.csv` combines their 1,300 grid placements. It is not a submission-ready data set and includes the incomplete energy-drink run. JSON response redaction is based on key names only and must be reviewed before any sharing.

On 8 December 2026 a fresh user-provided logged-in session successfully replayed the platform's POST `/user-search-service/api/v3/search`. An experimental collector fetched `protein bar` through the end flag in 11 pages, producing 292 search-grid placements in a temporary CSV and redacted response files. The Zepto page displayed Koramangala, but the exact block and postcode are not independently verified; this is one keyword, not a complete locality or Part 1. Do not submit synthetic QuickShelf data as Zepto data.

The response exposes product name, brand, zero-based position, selling price in paise, stock status, quantity, store ID and an explicit `SPONSORED` card tag. The collected grid contained 77 tagged sponsored placements, four store IDs and 75 repeated variant-ID occurrences. Positions ranged from 0 to 315 with gaps. These are API observations; position and sponsorship still need comparison with the visible page, and the quantity field's meaning needs validation. A separate out-of-stock widget contained products with positions that did not correspond to the current page; the experimental collector preserves it in raw responses but excludes it from the ranked CSV. All 292 grid rows showed in stock, which does not imply that the overall search has no out-of-stock items.

Prototype command: `python3 -m app.zepto --capture /path/to/private-request.txt --locality 'Koramangala (exact address unverified)' --keyword 'protein bar' --out /private/tmp/zepto-run`. The request capture contains credentials and must remain private. `--out` must not already exist. JSON field-name redaction reduces exposure but is not a guarantee that all sensitive values have been removed: review responses before sharing. This prototype is sequential, not resumable, and has no retry/backoff handling. It uses an inferred minimal POST body that worked for this search; the browser request body was not supplied. It only reports complete after `hasReachedEnd`; errors or a page limit leave the status incomplete.

Additional sequential crawls reached the end flag for peanut butter (179 placements, 7 pages), greek yogurt (161, 6 pages) and cold coffee (348, 13 pages). Energy drink returned HTTP 429 after 171 placements across 6 pages; its output is explicitly incomplete. The batch stopped at the 429. Dark chocolate, muesli, ice cream, chips and paneer were not attempted. Temporary output lives under `/private/tmp/netr-zepto-<keyword>-20261208`, with the completed protein-bar run in `/private/tmp/netr-zepto-protein-bar-final-20261208`. These files are not a complete assignment submission, may be removed by the system, and require a privacy review before sharing.

An earlier replay of the v1 endpoint returned 27, 21 and 24 products on pages 0, 1 and 2, with continuation indicated on each page and five repeated variant IDs. The current v3 collector preserves repeated placements pending comparison with the website.

## User-provided search request, 8 December 2026

The user captured an HTTP 200 response for `GET https://bff-gateway.zepto.com/search-federator-service/api/v1/search?query=Protein+bar&mode=SHOW_ALL_RESULTS&pageNumber=0`. A later independent replay returned products; the correct locality has not been established.

The captured request includes `store_id`, `storeid`, `store_ids`, and `store_etas`, suggesting location context is supplied in request headers. Two store IDs were present. Their connection to the three required localities and their precise role remain unverified. It also contains `marketplace_type: SUPER_SAVER`, client capability flags, duplicate legacy-style identifiers, session and security fields, and `request-signature`; their necessity and whether any signature depends on the query, page, time or context remain untested. Compare fresh requests and authorized replays instead of assuming hard-coded security values will work. Do not save or publish cookies, signatures, CSRF/XSRF tokens, session/device IDs or other sensitive headers.

The earlier v1 capture did not establish its final pagination behavior. The later v3 collector followed `nextPageParams.pageNumber` to `hasReachedEnd` on four searches. Results, sponsorship, displayed positions, store selection and the other localities still require comparison with the site.

The subsequently captured `POST https://bff-gateway.zepto.com/user-search-service/api/v3/search` was independently replayed and is the endpoint used by `app/zepto.py`. An inferred body with query, pageNumber and mode worked for the tested searches; the exact browser body and full authorization requirements were not established.

## Practical investigation

1. Open Zepto normally and set one of the exact requested delivery addresses. Inspect Network in browser developer tools while searching `protein bar`. Record the search request URL, method, pagination, body, response structure and the minimal location/store/session headers. Check how a delivery address resolves to a dark store. Avoid including cookies, tokens, phone numbers or private address details in shared logs.
2. Replay that request directly from your own script using an authorized session. Repeat for all 3 delivery localities and all 10 specified keywords. Refresh location-specific session context between localities. Follow pagination while preserving screen order, including sponsored placements.
3. Save sanitized raw responses and a CSV with the exact requested columns. Keep unknown stock quantities blank, not 0; do not infer sponsorship from position. Choose and state one brand, but first clarify through the brief whether to retain the full SERP for competitive context (recommended) and identify the selected brand in the explanation.
4. Compare several results, prices, stock labels and ad badges with the actual website at the same address and time. Document mismatches, pagination termination, failed requests, location resolution, retries, rate limits and limitations. Never claim a field was measured if it was absent.
5. Write the requested half-page from actual observations, with the crawl timestamp and the exact collection and checking method.

## Required input matrix

Addresses: Koramangala 5th Block 560095; Whitefield (ITPL Main Road) 560066; Yelahanka New Town 560064. Keywords: protein bar; peanut butter; greek yogurt; cold coffee; energy drink; dark chocolate; muesli; ice cream; chips; paneer. That is 30 locality-keyword combinations before pagination.

Required CSV header: `locality,keyword,position,product,brand,sponsored,price,in stock,units available,store_id,crawled_at`.
