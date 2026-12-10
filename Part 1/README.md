# Netr take-home: Zepto collector

Part 1 has two primary collector entry points for the same three-location, ten-keyword matrix:

- **Logged-in capture:** `app/zepto.py` uses private headers captured from an existing authenticated browser session and calls the v3 search API. It does not perform login itself.
- **Anonymous browser:** `app/zepto_browser_v1.py` opens a visible, logged-out Playwright browser to select a location and capture the initial v1 response, then requests subsequent pages directly.

The modules `app/zepto_location.py`, `app/zepto_recovery.py`, and the optional `app/zepto_capsolver.py` support those two entry points. Run the commands below from the `Part 1/` directory. Keep outputs and private request captures separate.

## Architecture and data flow

```mermaid
flowchart LR
    A[Private session headers] --> B[Location resolver]
    B --> C[v3 direct search via curl]
    D[Visible browser: location and first v1 response] --> E[v1 continuation via curl]
    C --> F[Validate and extract ranked product cards]
    E --> F
    F --> G[Page JSON and checkpoint]
    G --> H[results.csv and status.json]
    G -. resume next page .-> C
    G -. resume next page .-> E
```

The v3 path resolves the selected location and supplies store context to direct requests. The v1 path uses a browser only to bootstrap location and capture page zero; subsequent pages are direct requests. Both use the extraction and recovery modules to validate pages, preserve positions, and checkpoint progress. The returned end flag marks the end of the endpoint's page chain, not proof that the full catalogue was exposed.

For the submitted results, open `part1-search-results.csv` for the ten exact keyword searches and `max-protein-focused-search-results.csv` for the separate brand-appended searches. See [methodology.md](methodology.md) for collection details and caveats. Each collector invocation handles one location and keyword; repeating the matrix and combining results is a separate operation, not an included batch command.

## Requirements

Python 3.11+ and `curl` on macOS or Linux (the run lock uses POSIX file locking). The v3 method requires a privately stored, user-supplied Zepto request capture. The v1 method additionally requires Playwright and a supported browser. Session credentials and private local crawl data are excluded from Git; sanitized samples are included in `raw-samples/`.

## Run a search

Capture a successful request to Zepto's `POST /user-search-service/api/v3/search`. Create a private text file with DevTools request headers as `Header-Name: value` lines, including the required session cookies. The original alternating header-name and value capture format is also supported. The earlier private capture is not included in the repository. Keep the file private and outside the repository. The script does not log in itself. Without `--address`, the capture must already use the intended delivery context.

To inspect address suggestions directly, run:

```sh
python3 -m app.zepto_location --capture /path/to/private-request.txt \
  --address 'Koramangala 5th Block, 560095'
```

This returns candidate descriptions and place IDs. To resolve a location and crawl directly:

```sh
python3 -m app.zepto --capture /path/to/private-request.txt \
  --address 'Koramangala 5th Block, 560095' --keyword 'protein bar' \
  --out data/zepto_private/koramangala-protein-bar
```

The collector selects the shortest suggested address containing every input term, resolves its coordinates, requests serving-store information, and constructs the search store headers. It stops if it cannot resolve a match or serviceable store. It records the chosen point in `location.json` and checks its identity and store context on resume; repeat the same `--address` when resuming. An area is not a unique delivery point: inspect the chosen description, and use a more specific address when necessary. Autocomplete, place details, and store lookup require a working session and make separate requests outside the search-page pacing mechanism.

## Logged-in method used for the 9 December comparison

This run reused an existing authenticated browser session. The collector did **not** open a browser, enter a username or password, perform login, or use Playwright. The user supplied a private text file containing copied browser `curl` commands; session cookies and request headers in that file are credentials and must remain private.

1. **Prepare the captured request.** The supplied `data/zepto_private/request-capture.txt` contained several copied `curl` commands, which `app.zepto` cannot read directly as its header-template format. For this run, a one-off local Python script parsed those commands as text using `shlex` without executing them. It selected the last captured POST to `/user-search-service/api/v3/search` with a request body and cookie option, extracted its `-H` headers and `-b` cookie, omitted `Host` and `Content-Length`, rejected duplicate or malformed header names, and wrote `Header-Name: value` lines plus a `Cookie` line to `data/zepto_private/comparison-v3-capture.txt` with owner-only file permissions. The original capture was left intact. This extraction was a one-off preparation step, not functionality built into the collector. Do not put either file, their contents, or unreviewed responses in Git or a submission. An older capture had returned HTTP 401; the newly supplied capture worked initially.
2. **Resolve the delivery point.** For each keyword, `--address` caused `app/zepto_location.py` to call autocomplete, choose the shortest suggestion containing every address term, look up its coordinates, and request serviceable stores. It replaced stale store-related headers with the returned store IDs, ETAs, and serviceability data. The selected suggestion and coordinates were written to the run's private `location.json`. Search and location lookup both reused the captured session; these location requests are outside search-page pacing. Suggestions identify points chosen by the code, not independently verified delivery addresses.
3. **Request and process search pages.** `app/zepto.py` called `curl` with the session and resolved store headers, sending a POST with the keyword, page number, and `SHOW_ALL_RESULTS` mode to the v3 search endpoint. It followed `nextPageParams.pageNumber` until `hasReachedEnd`, checked the extracted product-card count against `pageProductCount`, and saved each accepted page's placements in the requested CSV schema. It preserved repeated placements, source positions and UTC page-processing timestamps. The collector used its default 10–15 second randomized spacing between search requests; this is not a verified Zepto rate limit.
4. **Run sequentially.** A temporary operator script at `/private/tmp/netr_logged_batch.py` invoked `python3 -m app.zepto` once per keyword, one search at a time, in this order: Koramangala 5th Block, ITPL Main Road Whitefield, and Yelahanka New Town; within each location it used protein bar, peanut butter, greek yogurt, cold coffee, energy drink, dark chocolate, muesli, ice cream, chips, and paneer. Each output was stored under `data/zepto_private/comparison-20261209/logged-in/<location>/<keyword>/`. The script skipped completed searches, resumed existing incomplete directories, waited for the shared location-parent pacing state, and stopped on a collector error. This temporary script is an operational aid, not one of the two main code files or a committed batch feature.
5. **Check context and recover.** The collector saved redacted page JSON, `results.csv`, `status.json`, and `checkpoint.json` after each accepted page. Its locks and atomic writes protect the saved state. It checks the resolved location identity and a hash of relevant store headers on resume. After each completed keyword, the operator script also compared its location and store fingerprints to that location's first keyword. During Koramangala, the selected address stayed the same but the store fingerprint changed before ice cream; that and later differing runs were retained and flagged. These checks do not prove that results across keywords share an identical store context or snapshot.

A representative single-keyword command, run from `Part 1/`, is:

```sh
python3 -m app.zepto \
  --capture data/zepto_private/comparison-v3-capture.txt \
  --address 'Koramangala 5th Block, 560095' \
  --keyword 'protein bar' \
  --out data/zepto_private/comparison-20261209/logged-in/koramangala/protein-bar
```

Use a new output directory for a new run; add `--resume` only when continuing the same existing search with the same address, keyword, and output path. The initial proof-of-access used `--max-pages 1 --retry-429 0` and was then resumed without the page cap. Normal batch runs used the defaults: up to two automatic retries after a search-page 429, honoring a usable `Retry-After` or a randomized fallback. The batch did not enable the optional paid CapSolver integration. A 401 during address lookup stops the run; it is not automatically renewed. Refresh the browser session and provide a new private capture before resuming, while preserving the prior location and store-context checks.

**Observed status:** The first session completed 22 searches before a Yelahanka lookup returned HTTP 401. After the user refreshed the capture, the remaining eight completed. The logged-in pass covers ten searches each in Koramangala (102 pages, 2,835 placements), the resolved ITPL Main Road suggestion (114 pages, 3,180 placements), and Yelahanka (110 pages, 3,083 placements). The subsequent anonymous v1 pass also completed 30 searches: 68 pages and 1,486 placements in Koramangala, 68 and 1,613 at ITPL Main Road, and 68 and 1,609 in Yelahanka. Counts describe collected placements, not unique products or a controlled comparison; the endpoints, session state, timing and some store contexts differ. See the local Part 1 comparison findings and per-keyword counts for the full verification and limitations.

## Browser bootstrap and direct v1 search

The separate `app.zepto_browser_v1` collector opens a fresh, visible, logged-out Playwright browser, selects a matching address, and captures the first v1 search response and its request context in memory. It closes the browser and fetches later pages directly with `curl`. This method requires Playwright and an installed Chromium-compatible browser; the direct v3 collector above does not. For example, after installing Playwright in your Python environment, use:

```sh
python3 -m pip install playwright
python3 -m playwright install chromium
python3 -m app.zepto_browser_v1 \
  --address 'Koramangala 5th Block, 560095' --keyword 'protein bar' \
  --out data/zepto_private/browser-v1/protein-bar
```

To use an existing Edge executable instead, pass `--browser-executable '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'` and omit the Chromium installation. The selected suggestion is recorded in `location.json`; it identifies an area, not a verified delivery address. Output includes `results.csv`, checkpoints, status, and partially redacted raw page responses. Keep them private and inspect before sharing. `--max-pages` bounds total pages; repeat the same arguments with `--resume` to continue, using a higher limit if necessary. Resume starts a fresh browser and refuses to continue if the selected suggestion or store headers change. To use the same context across keywords, pass `--reference-checkpoint` pointing to the first keyword's checkpoint. The browser step makes its own requests outside the collector's page pacing and can fail on challenges or rate limits; no automatic session renewal is implemented. Search placements and stock can change between pages or while a run is paused.

```bash
python3 -m app.zepto --capture /path/to/private-request.txt \
  --locality 'Koramangala (exact address unverified)' \
  --keyword 'protein bar' --out /tmp/zepto-protein-bar
```

Use a fresh output directory for each new run. To continue one, repeat the command with the same keyword, locality and output path and add `--resume`. Supply a capture for the same delivery context. `--delay` sets the minimum spacing between requests (minimum 1, default 10 seconds); the actual spacing is randomly selected between that value and 1.5 times it; `--max-pages` bounds a run (default 1,000 total pages). Outputs are `results.csv`, `status.json`, and one partially redacted JSON response per successful page. `status.json` reports whether the endpoint's end flag was reached. A failed or capped crawl is incomplete, not an empty result. The local label does not verify the actual location.

Response redaction matches known sensitive field names; it is not a guarantee. Review all raw responses before sharing. Never commit cookies, session IDs, request signatures or captured headers.

The request spacing is a conservative starting point, not a verified Zepto limit. A 429 may still occur.

## Completeness and stopping a run

The collectors follow every continuation until the endpoint sets `hasReachedEnd`; `status.json` reports `complete: true` only after that flag is accepted. This confirms the **endpoint page chain**, not that Zepto exposed every product in its catalogue. The CSV contains only ranked `SEARCHED_PRODUCTS_*` cards; separate out-of-stock widgets are excluded because their rank is unclear. Product order and availability can also change between requests or while a crawl is paused.

On 9 December, 27 of 30 anonymous searches ended after seven pages. For anonymous Koramangala protein bar, the first and last saved pages reported `totalProductCount: 200` while the extracted grid contained 132 placements. A single paced follow-up request for page 7 returned zero products and `hasReachedEnd: true`; that one probe does not establish what `totalProductCount` means, nor prove that the site exposed all products. In the saved comparison, grid rows were below the first response's reported total in 26 of 30 anonymous and 29 of 30 logged-in searches. Totals can change and their relationship to ranked placements, duplicates, excluded widgets, and other inventory remains unverified. Do not equate the end flag with full catalogue coverage.

To stop and continue a search, interrupt the process and rerun the same collector with the same keyword, location and output directory plus `--resume`. For the v3 collector supply a working private capture; for v1 the visible browser is reopened if pages remain. The collector rebuilds the published CSV and status from the last checkpoint and continues at its saved next page. The previously committed pages are not added twice; a page fetched before its checkpoint was written may be requested again. A changed resolved address or store context is rejected to avoid mixing pages from different contexts. A stale session, browser challenge, 429 cooldown, or changed store can prevent immediate resumption; preserve the checkpoint and resolve that condition rather than silently starting over. `--max-pages` is a total limit across invocations, so raise it when resuming a capped run.

## Recovery and rate-limit evidence

A 429 defers the current page and retries automatically up to twice after the cooldown. Set `--retry-429 0` to stop immediately, or choose another bounded retry count. After retries are exhausted, resume the run using `--resume`. Check `status.json` for the attempted page, the time of the response, the parsed `Retry-After` delay and the earliest resume time (Unix seconds). An early resume exits before sending a request. Without a usable delay, the collector starts with a 60–75 second cooldown and increases it for consecutive 429s on the same page. Runs with the same output parent directory share request spacing and 429 cooldown through a private `.zepto-rate-state.json` file, and a lock serializes them. Place all related runs under one parent directory. Different parents or machines do not share this limit. The latest 429 remains in `last_429` after a successful resume. Scope is recorded only if the server supplies a recognized explicit scope header. Timing alone cannot distinguish IP, account or session limits.

Each successful page updates a private `checkpoint.json` containing the accepted rows and next page. On resume the collector rebuilds the CSV and status from that checkpoint. A crash before a page is checkpointed can cause that page to be fetched again. The output includes each committed page once and preserves repeated placements within the source data. `--max-pages` limits total pages across invocations.

An experimental, opt-in CapSolver integration can request one paid AWS WAF token after a search request returns HTTP 401. Set `CAPSOLVER_API_KEY` in the environment, run the collector as `python3 -m app.zepto`, and add `--refresh-waf`. It sends the Zepto homepage URL to CapSolver and replaces only the `aws-waf-token` cookie in memory, then retries the same page once using the existing request pacing. At most one task is created per collector invocation; errors or a second 401 stop with the checkpoint intact. The option does not act on 429, startup/location lookup failures, or automatically refresh account credentials. Provider-issued tokens may be rejected due to browser or network context; this integration has only been tested with mocked responses and is not verified against Zepto. Consult CapSolver pricing before enabling it.

The older energy-drink run can be resumed with this command after confirming the original delivery context. The first resume checks the old CSV against the saved page chain. Older runs have no capture fingerprint to compare on that first resume. Subsequent resumes check the captured store header values. Rankings and stock can change during a long pause, so retain the per-page timestamps when interpreting a resumed run.

```bash
python3 -m app.zepto --resume --capture /path/to/private-request.txt \
  --locality 'Koramangala (block and postcode unverified)' \
  --keyword 'energy drink' --out data/zepto_private/current/energy-drink
```

## Run tests

```bash
python3 -m unittest discover -s tests -v
```

## Current limits

All ten keywords were collected for the resolved Koramangala 5th Block and Yelahanka New Town points, and for a Garudachar Playa point accepted as a Whitefield-area context. Garudachar Playa's equivalence to ITPL Main Road, 560066 remains unverified. The Yelahanka v1 run returned 1,470 placements over 68 pages and used the same selected address and store-header fingerprint across keywords. Autocomplete-only responses and a differently selected location were preserved separately and excluded. Some requests returned HTTP 299 and were resumed after a fresh session; their meaning remains unverified. One empty v1 continuation page had a null layout, zero products, a matching current-page number, and a next page; it was saved as an empty page rather than an end flag. The collector preserves duplicate placements, records positions as returned, and excludes a separate out-of-stock widget pending validation. Sponsored tags, prices, stock and position should be checked against the site.

See [methodology](methodology.md) for collection and mapping details. The QuickShelf implementation and its run instructions are in [Part 2](../Part%202/README.md). The [AI chat index](../AI_CHAT_LOGS.md) covers both parts; see [the submission map](../Part%202/SUBMISSION.md) for deliverables and limitations.
