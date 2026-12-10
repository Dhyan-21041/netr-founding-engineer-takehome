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

## Submitted data and collection method

The two submitted CSVs contain **placements**, not unique products. Both were collected using the logged-in v3 method described above. The first contains the ten exact keyword searches; the second contains separate brand-appended searches, filtered to rows whose response brand is Max Protein.

| Submitted file | Scope | Placements |
| --- | --- | ---: |
| `part1-search-results.csv` | Ten keywords across three location labels, all returned brands | 9,098 |
| `max-protein-focused-search-results.csv` | Separate Max Protein searches, filtered to the selected brand | 970 |

The keyword-only CSV has rows in all 30 location-and-keyword combinations. The filtered brand CSV has rows in 24 of its 30 combinations; the six absent combinations do not, by themselves, prove that the corresponding searches returned no Max Protein products. The files use different search queries, so their positions and counts should not be compared as if they were the same search.

The anonymous v1 collector was also explored, but its results are not the submitted 9,098-row keyword-only CSV. It uses a different endpoint and was run at a different time and session state; the collected counts do not establish a controlled comparison between logged-in and anonymous results. The selected address suggestions and store context were not independently verified as exact delivery points, and some store fingerprints changed between keyword runs. See [methodology.md](methodology.md) for the collection and evidence limitations.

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

## Reuse an existing v3 delivery context

If the private capture already contains the intended delivery context, the logged-in collector can be run without an address lookup. The locality is a label and does not itself set or verify the location:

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

In some collected searches, the extracted grid contained fewer placements than the response's reported product total. The meaning of that total and its relationship to ranked placements, duplicates and excluded widgets remain unverified. Do not equate the end flag with full catalogue coverage.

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

The submitted keyword-only CSV uses the requested location labels, but address suggestions and store IDs do not independently prove the exact delivery points. The separate anonymous v1 exploration included a Garudachar Playa point; its equivalence to ITPL Main Road, 560066 remains unverified, and those anonymous results are not the submitted keyword-only CSV. The collector preserves duplicate placements, records positions as returned, and excludes a separate out-of-stock widget pending validation. Sponsored tags, prices, stock and position should be checked against the site.

See [methodology](methodology.md) for collection and mapping details. The QuickShelf implementation and its run instructions are in [Part 2](../Part%202/README.md). The [AI chat index](../AI_CHAT_LOGS.md) covers both parts; see [the submission map](../Part%202/SUBMISSION.md) for deliverables and limitations.
