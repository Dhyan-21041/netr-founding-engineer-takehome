# Netr take-home: Zepto collector

An experimental direct API collector for Part 1 of the Netr founding engineer take-home. It fetches Zepto search-result pages for a supplied keyword and location-specific session, then writes product placements to CSV. The assignment brief requests three Bengaluru locations and ten keywords; the current data collection is incomplete.

## Requirements

Python 3.10+ and `curl` on macOS or Linux (the run lock uses POSIX file locking). A privately stored, user-supplied Zepto request capture is required. Session credentials, local crawl data and raw responses are excluded from Git.

## Run a search

Capture a successful request to Zepto's `POST /user-search-service/api/v3/search`. Use the private `data/zepto_private/request-capture.txt` template and copy values from DevTools Request Headers. Blank fields are omitted, and additional headers can be added as `Header-Name: value`. The original alternating header-name and value capture format remains supported. Keep it private and outside the repository. The script does not log in itself. Without `--address`, the capture must already use the intended delivery context.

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

See [PART1_RESEARCH.md](PART1_RESEARCH.md) and the accompanying end-to-end guide for observations and mapping details. The removed QuickShelf Part 2 prototype is stored locally in an ignored archive and is not included in this repository; Part 2 remains a requirement of the original brief.
