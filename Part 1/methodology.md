# How I collected and checked the data

Collector paths below are relative to the repository root; run its commands and tests from there.

## Scope and CSV files

I chose **Max Protein** and searched ten keywords for each of three Bengaluru addresses: Koramangala 5th Block, ITPL Main Road in Whitefield, and Yelahanka New Town. A row represents one product placement in one search; the same product can appear more than once.

- `max-protein-focused-search-results.csv` contains 970 Max Protein placements from searches such as **“protein bar Max Protein”**: 238 in Koramangala, 373 in Whitefield and 359 in Yelahanka. It has rows for 24 of the 30 location/query combinations; a missing combination in this filtered file does not establish an empty upstream search.
- `part1-search-results.csv` contains all 9,098 placements from the earlier keyword-only searches, such as **“protein bar”**, including other brands.

Zepto returned other brands and sometimes products outside the searched category even for brand-focused queries. I therefore filtered the focused CSV to rows whose response brand is Max Protein. Positions are the original positions in each search, not new ranks after filtering.

## Method 1: Logged-in requests

`app/zepto.py` uses headers captured from a successful logged-in browser request. It does not log in itself. I stored the capture privately and refreshed it manually when the session expired.

To choose a delivery location, `app/zepto_location.py` requests suggestions from `/api/v1/maps/place/autocomplete/`, looks up the selected suggestion through `/api/v1/maps/place/details/`, and uses its coordinates with `/lms/api/v2/get_page` to obtain serving-store information. These paths are on `https://bff-gateway.zepto.com`. The collector replaces the captured store headers with the resulting store context before searching.

For each keyword, the collector sends a JSON body containing `query`, `pageNumber` and `mode: SHOW_ALL_RESULTS` to `POST https://bff-gateway.zepto.com/user-search-service/api/v3/search`. It reads the next page number from the response and continues until `hasReachedEnd` is true. The focused Max Protein dataset uses this method.

## Method 2: Playwright and anonymous requests

For the anonymous keyword-only comparison, `app/zepto_browser_v1.py` opens a **visible, logged-out Playwright browser**, selects the address and searches the keyword. It captures the successful page 0 response and its request details from `GET https://bff-gateway.zepto.com/search-federator-service/api/v1/search`, then closes the browser. The submitted 9,098-row keyword-only CSV has the counts documented for the logged-in v3 run, not the anonymous comparison.

The script fetches later pages directly with `curl`, reusing the captured URL and headers. It applies each response's `nextPageParams`, including `pageNumber`, to the next URL and stops at `hasReachedEnd`. For example, the saved Koramangala protein-bar search went from page 0 to page 1, then page 2, and reported the end on page 6. **Later requests did not run inside the browser.**

## Extraction and verification

For each page, the collector reads product cards from the `SEARCHED_PRODUCTS_*` grid and checks the number extracted against `pageProductCount`. It maps response fields into the requested CSV columns, converts prices from paise to rupees, and keeps each page's crawl time. Saved response samples have sensitive and unrelated fields removed.

I checked the 60 original page chains and 30 focused page chains against their extracted rows and CSVs. The logged-in and anonymous methods shared product variant IDs in all 30 original address-and-keyword searches. The focused and keyword-only searches also shared products, but they were different queries run at different times, so their rankings and inventories need not match.

I also manually checked browser Network responses against the collected data. For example, the response and saved data contained the same Max Protein Choco Berry variant ID, name and brand; the saved price of 7,800 paise appears as ₹78 in the CSV.

## Running regularly and recovering from failures

After every accepted page, the collectors save the response, rows, next page and status. Restarting with `--resume` continues from the checkpoint; the code also checks location and store context to avoid mixing pages from different contexts. The collectors use directory locks and atomic file writes to protect progress. A page fetched just before an interruption may be requested again if its checkpoint was not saved.

Requests are spaced by a randomized 10–15 seconds by default. This is a precaution, not a known Zepto limit. When the logged-in method receives HTTP 429, it uses `Retry-After` when available or a backoff, and retries up to two times per page by default. The anonymous method records a cooldown and stops for a later resume. An expired session returned HTTP 401 and required a manual login refresh and new capture. A headless browser encountered a bot check and HTTP 429; a visible browser worked for the collected run. An HTTP 299 stopped another request, and a fresh browser allowed a resume; its cause was not established.

For a daily production run, I would add a scheduler and alerts for failed searches or an expired session, keep the private capture in a secret store, and review differences between runs. Those operational additions are recommendations, not features demonstrated here; login refresh remains manual.

## Limits and likely explanations

- **Completeness:** Some reported product totals exceeded the extracted grid rows. The total may include duplicates, other widgets or inventory outside the ranked grid, but its meaning is unconfirmed. The end flag proves the returned page chain ended; it does not prove the full catalogue was collected.
- **Out-of-stock products:** A separate out-of-stock widget was excluded because its position relative to the ranked grid was unclear. Including it with invented positions would make the CSV misleading.
- **Location:** Address suggestions and store IDs come from Zepto's location responses. A suggestion can represent a nearby map point rather than the exact intended delivery address; the exact delivery point was not independently confirmed or mentioned in brief.
- **Stock and sponsorship:** `units available` comes from `availableQuantity`, and the sponsored value comes from product-card tags. The quantity might be a purchase limit rather than physical stock, and tag-to-visible-badge behavior may differ; neither interpretation was independently confirmed.
