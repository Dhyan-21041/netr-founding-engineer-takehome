# Netr take-home: Zepto collector

An experimental direct API collector for Part 1 of the Netr founding engineer take-home. It fetches Zepto search-result pages for a supplied keyword and location-specific session, then writes product placements to CSV. The assignment brief requests three Bengaluru locations and ten keywords; the current data collection is incomplete.

## Requirements

Python 3.10+ and `curl`. A privately stored, user-supplied Zepto request capture is required. Session credentials, local crawl data and raw responses are excluded from Git.

## Run a search

Capture a successful request to Zepto's `POST /user-search-service/api/v3/search` with the intended delivery location selected. The capture format expected by the script is the alternating header-name and header-value text copied from DevTools. Keep it private and outside the repository. The script uses the captured headers for the direct request; it does not log in or set a location itself.

```bash
python3 -m app.zepto --capture /path/to/private-request.txt \
  --locality 'Koramangala (exact address unverified)' \
  --keyword 'protein bar' --out /tmp/zepto-protein-bar
```

Use a fresh output directory per run. `--delay` controls seconds between page requests (minimum 1, default 3); `--max-pages` bounds a run. Outputs are `results.csv`, `status.json`, and one partially redacted JSON response per successful page. `status.json` reports whether the endpoint's end flag was reached. A failed or capped crawl is incomplete, not an empty result. The local label does not verify the actual location.

Response redaction matches known sensitive field names; it is not a guarantee. Review all raw responses before sharing. Never commit cookies, session IDs, request signatures or captured headers.

## Run tests

```bash
python3 -m unittest discover -s tests -v
```

## Current limits

Four keyword runs reached the end under a Koramangala context; the exact block and postcode have not been verified. An energy-drink run was interrupted by HTTP 429, and five keywords remain uncollected. Whitefield and Yelahanka have not been collected. The collector stops on errors and currently has no retry or resume mechanism. It preserves duplicate placements, records API positions as returned, and excludes a separate out-of-stock widget from ranked rows pending validation. Sponsored tags, prices, stock and position should be checked against the site.

See [PART1_RESEARCH.md](PART1_RESEARCH.md) and the accompanying end-to-end guide for observations and mapping details. The removed QuickShelf Part 2 prototype is stored locally in an ignored archive and is not included in this repository; Part 2 remains a requirement of the original brief.
