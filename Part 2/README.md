# QuickShelf: collection, storage and checks

The crawler and quality checks are implemented and exercised against the supplied QuickShelf mock. The dashboard is available locally. The AI ask-box remains an experimental prototype; live model checks have exposed interpretation errors. See [the submission map](SUBMISSION.md) for outstanding evidence and submission limitations.

## Architecture and how it works

```mermaid
flowchart LR
    M[QuickShelf mock API] --> C[Crawler: metadata and page tasks]
    C -->|validated page, rows, status and continuation| D[(SQLite)]
    D --> Q[Quality checks and coverage]
    D --> A[Shared analytics]
    Q --> A
    A --> S[Local dashboard server]
    S --> U[Browser: dashboard and ask-box]
    U --> I[Question interpretation and scope checks]
    I -->|supported scope| A
    I -. optional interpretation .-> P[Configured model provider]
    A -->|calculated figures and evidence| U
```

The crawler discovers store and keyword metadata, schedules the requested days, and saves each validated page and its continuation atomically. On restart it skips accepted pages and retries failed tasks. The checker reconciles saved responses and rows and separates valid empty searches from failed or missing data. Shared analytics applies the quality rules to dashboard and ask-box calculations. The model can propose a question's interpretation, but application code validates scope and calculates figures; inspect the displayed interpretation and evidence because the model can misunderstand a question. `app/storage.py` describes a proposed run-scoped schema and is not the crawler's active storage path.

## Quick start

1. From `Part 2/`, start `python3 quickshelf_mock.py` in one terminal.
2. In a second terminal, run `python3 -m app.crawl --days 2026-11-14`, then `python3 -m app.quality --summary`. Run `python3 -m app.crawl` to collect the full window; rerun the same command to resume.
3. In another terminal, run `python3 -m app.server` and open [http://127.0.0.1:8000](http://127.0.0.1:8000). Choose a date, city and keyword, then inspect coverage and the evidence before interpreting a metric. Try “How did we do on protein bar this week?” in the ask-box.
4. For model-interpreted questions, configure and select a provider as described below. Some supported questions work with **No model** selected. Run `python3 -m unittest discover -s tests -v` to check the implementation.

The full crawl and quality checker can exit nonzero because the supplied mock persistently fails some later pages. Check the report rather than treating those searches as empty; first-screen metrics can still use validated first pages.

## Run the pipeline

Requires Python 3.10+ on macOS or Linux, with SQLite JSON functions available, and a modern browser. The mock, crawler, checker, and dashboard use the Python standard library. Node.js is optional for the HTML-escaping test; without it that test is skipped. The integration tests need permission to bind a local port.

All commands below run from this `Part 2/` directory. A fresh checkout has no database. Allow roughly 10–15 minutes for a full 14-day crawl on a local machine; retries, throttling, and machine speed can extend it. Progress counts page tasks, not searches. Continuation pages are discovered during collection, so the final page count is not known at startup. For a quick smoke test, use the one-day command below, then run the full crawl for all 14 days.

Start the mock in one terminal:

```sh
python3 quickshelf_mock.py
```

In another terminal, run the 14-day crawl and inspect its checks:

```sh
python3 -m app.crawl
python3 -m app.quality --full-window --summary
python3 -m app.quality --full-window
```

Run each command separately even if an earlier command exits 1. The mock intentionally keeps some later pages unavailable. A nonzero crawl or quality status indicates incomplete data and does not prevent the dashboard from opening. After the quality summary, use the dashboard command below in another terminal.

For a quicker initial check, replace the crawl with `python3 -m app.crawl --days 2026-11-14` and use `python3 -m app.quality --summary` without `--full-window`. To collect the remaining days later, run the full crawl command above. If port 8765 is occupied, start the mock with `python3 quickshelf_mock.py --port 8766`, then add `--base http://127.0.0.1:8766` to each crawler invocation.

The mock occasionally sleeps for 8 seconds while the crawler times out after 3 seconds. If the client closes the connection before the response arrives, the mock can log a BrokenPipeError or ConnectionResetError. Interrupted crawls can also close in-flight connections. These server log messages do not by themselves establish whether a page was ultimately collected; use the crawler status and quality report to check.

The detailed quality output lists every incomplete search and its reason. The crawler and checker exit with status 1 when pages remain incomplete. Run the crawler again to retry failed work; successful pages are skipped. A run can be stopped and restarted with the same command. For a smaller run, pass `--days 2026-11-14`; a subsequent full run adds the other days. `--workers` controls concurrent requests, and `--base` sets the mock URL. Run `python3 -m unittest discover -s tests -v` for the tests.

Use `--full-window` for the default November 1–14 collection. It counts an entirely absent day as unmeasured. For an intentional partial run, omit the flag to check the dates present in the database. The automated restart check launches the crawler CLI against a local HTTP fixture and needs permission to bind a loopback port.

The database is `data/quickshelf.sqlite3`. To start a wholly fresh collection, move it and its `-wal` and `-shm` companions while no process is using it, or use a separate copy of this folder. Do not remove an active database. The lock file prevents two crawlers in this folder using the same database simultaneously. Metadata changes stop a resumed crawl; a fresh database avoids mixing scopes.

## Open the dashboard

After collecting data, run `python3 -m app.server` in another terminal and open [http://127.0.0.1:8000](http://127.0.0.1:8000). The mock does not need to be running for the dashboard; it reads the saved SQLite database. Use the date, city and keyword selectors to change the view. First-screen shares use validated first pages and are weighted by monthly keyword search volume. Day-over-day changes use only searches measured on both days, while the selected-day headline uses all measured searches. The seven-day trend uses the same validated store–keyword searches across all seven dates and the selected day's keyword weights; it is unavailable if a date is missing. The search lens compares validated first screens and shows organic slot losses first, followed by ranking-only drops. Competitor gains are descriptive, not proof of causation. Stock issues group observed first-screen listings by product ID and store, ordered by the highest observed keyword volume; they are not a full inventory count. The ask-box inherits the dashboard date, city and keyword unless the question explicitly overrides them. Relative dates use the selected dashboard date; “this week” is Monday through that date. The model interprets questions into validated analytical operations; dashboard and assistant share deterministic calculations and evidence. Choose a model provider in the ask-box and configure its credentials and model ID in the server environment as described below. The answer and measurement description use deterministic templates; check the displayed interpretation, scope and evidence. A live Nova Micro check exposed interpretation errors; see the live-check note below.

If port 8000 is in use, run `python3 -m app.server --port 8001` and open http://127.0.0.1:8001/. Stop only a process you own. Restart the dashboard after changing Python files or environment variables. The saved data is local; the mock can be stopped after collection.

For a step-by-step walkthrough, see [BROWSER_TESTING.md](BROWSER_TESTING.md).

## Design and trust checks

### Main choices and why

- **A local modular monolith and SQLite:** the mock runs on one machine, so a standard-library service and transactional database keep setup small and allow page data and progress to be committed together. This choice does not provide distributed coordination or repeated-run history.
- **Page-level checkpoints and bounded retries:** the crawler can resume without repeating accepted pages and can leave persistently failing continuations visible. A process-wide cooldown coordinates local workers after a 429; it does not coordinate separate machines.
- **Quality-gated first-screen metrics:** first pages can answer first-screen questions even when later pages fail. Coverage and complete-chain counts are shown separately, and missing or invalid searches are not silently counted as zero. The checks establish internal consistency, not upstream truth.
- **Shared deterministic analytics for the dashboard and ask-box:** application code calculates metrics from eligible observations; model interpretation is validated and shown for review. This limits invented figures but cannot guarantee that the model understood the question.

### AI-code disagreements and chat logs

The brief asks for specific disagreements with AI-generated code and the AI chat logs. [AI_CHAT_LOGS.md](AI_CHAT_LOGS.md) indexes the supplied shared links; completeness, access and privacy review remain unverified. A reviewed, evidence-backed account of specific disagreements has not yet been included. The limitations and proposed changes below are technical assessments, not a substitute for a verified account of who disagreed with what.

The crawler builds a store × keyword × day manifest from the metadata endpoints and schedules page 1. It validates response identity, required fields, row types, position sequence, page length, total and continuation flag. A page's response, extracted rows, status and next-page task are committed together in SQLite. A successful page is never re-requested on resume; a failure is retained and retried on the next invocation. Each request has at most three attempts per invocation, including retries for invalid responses; transient failures use bounded exponential backoff with jitter. A 429 extends a process-wide cooldown using the mock's numeric Retry-After seconds, and waiting workers recheck that cooldown before starting. Requests already in flight can still receive 429s. This is a local client-side throttle, not a guarantee against rate limits or coordination with other processes.

The checker independently revalidates saved JSON against normalized rows, checks page-chain completeness and detects inconsistent totals and repeated product IDs across pages. Its expected search count is the cross product of stored metadata and scheduled days. The existing report rechecks first-page data before including it. A valid empty search is measured; an error, absent first page or failed check is not. A valid first page can support a first-screen metric even when later pages failed, but it does not imply that the full search was collected.

Metadata validation cannot prove the upstream API returned every store or keyword. Checks reconcile data received and stored; they cannot establish real-world truth or detect all upstream errors. Invalid response bodies are not retained for later diagnosis. The SQLite design is suitable for this local exercise, not a distributed crawler; the rate limiter and lock are local to one process/database, and metadata is not independently versioned per run.

## Observed verification

In the local run, the API supplied 12 stores and 12 keywords over 14 days: 2,016 scheduled searches. All 2,016 first pages were validated, including 70 valid empty searches. Of these, 1,961 searches had complete page chains; 55 had failed page 2 responses. The 55 failures affect five stores on 2026-11-09, with 11 searches per store. The supplied mock deliberately returns a persistent HTTP 502 for later pages in that scope. Leave those chains incomplete. The crawler and checker may exit with status 1 even though the collected first screens are usable. Run the dashboard in a separate command after checking the summary. The saved run measured 2,016/2,016 first screens and completed 1,961/2,016 full searches. Results that require all pages are unavailable for the affected chains. A new run can also encounter transient failures, so check the counts on that run.

All 5,602 accepted pages matched the mock's deterministic generated search results in an independent local comparison (`python3 tests/verify_mock_data.py`). SQLite's integrity check passed. In a separate small live test, the crawler was forcibly killed after committing one page; a restart preserved that page and completed all three pages with no duplicate positions. The automated suite covers validation, reconciliation, analytics, retries, restart and report gating. These checks do not prove arbitrary failures are handled correctly in every environment.

## Scaling and remaining work

At 40 stores × 150 keywords × four collections daily, schedule 24,000 searches per day plus continuation requests. Use immutable run IDs and metadata/configuration snapshots, durable page tasks with leases, bounded retries and a shared rate-limit gate. Atomically persist each accepted raw response, normalized rows and continuation; use idempotent keys and retain attempt history. A scheduler should distinguish an incomplete run from a closed one, alert on freshness and coverage, and publish only quality-qualified metrics. Move beyond SQLite and the process-local lock to shared transactional storage and a coordinated queue when multiple workers are needed. Size concurrency from observed latency and quotas, not the search count alone; monitor backlog, failures and provider limits. These are proposed changes, not implemented capabilities.

The active schema cannot preserve multiple runs of the same day; `app/storage.py` is only a proposed schema. Complete run identity, immutable snapshots and distributed coordination remain unimplemented. The linked chat index still needs review, and a verified account of actual disagreements has not been assembled; see the submission map. Do not infer that tests demonstrate reliable answers to arbitrary questions.

## First-screen metrics and tracked products

The headline is overall first-screen slot share, including organic and sponsored
listings. The two breakdowns use organic and sponsored slots respectively as
their denominators. Each share is `sum(keyword volume × Peakfuel slots) /
sum(keyword volume × all slots)` in the applicable category. Keyword volume is
a source-provided proxy, applied to each store; it is not measured local traffic,
impressions or clicks. Results are partial if any intended search is unmeasured.
The business question is: what fraction of the observed first-screen slot
opportunities belongs to Peakfuel when each search is weighted by its keyword's
monthly volume? We weight individual listing slots, not each search's percentage:
a search with more returned slots contributes more weighted slot opportunities.
A weighted average of search-level shares would instead describe the share on a
typical weighted search, and can differ when searches return different numbers
of slots. Neither figure is a direct measurement of impressions or shopper
traffic. Keyword-level volume is applied to each store because store-level
traffic is unavailable; this assumes the same relative keyword mix across stores.
A valid empty search counts as measured coverage but contributes no slots to a
share; a failed or invalid search is unmeasured, not zero. Organic and sponsored
shares use only their own placement types. A search with no eligible slots for a
metric contributes nothing to that metric's denominator.

Zero slot denominators are unavailable. Best position and top-three presence use
positions 1–8 and include both organic and sponsored listings. Valid empty
searches count toward coverage and top-three absence, but provide no slots.
Comparisons use matched searches and apply the selected day's keyword weights
to both days; this isolates the change from weight changes.

Configure tracked products in `config/tracked_products.json`. The default list
is empty: no product mappings are invented. For example (replace the placeholders
with verified QuickShelf IDs and relevant keywords):

```json
{"products": [{"product_id": "REPLACE_WITH_ID", "name": "Product name",
               "keywords": ["protein bar"], "active": true}]}
```

Each applicable measured first page yields observed available, observed out of
stock, or not found on the first screen. Failed or unmeasured first pages yield
an unknown state. This is current configuration, not a historical snapshot: a
later configuration edit can change historical tracked-product reports. Product
absence from the first screen is not a full-search absence or an inventory claim.

**Manifest limitation:** The existing database still uses its legacy
store/keyword/day keys and cannot distinguish repeated runs. The dashboard still
derives dates from saved pages. The quality check can detect an entirely missing
date in the default window when run with `--full-window`.
`app/storage.py` is a proposed run-scoped schema, not the active crawler path.
Do not interpret current coverage as a verified frozen run manifest. Integrating
it and snapshots of tracked-product configuration requires further work.

## Ask-box

Choose the dashboard date, city and keyword, then ask a question. Simple supported questions such as `How did we do on protein bar this week?` run without a model. Results show the interpreted scope, measurement coverage and expandable evidence.

For other questions, select a configured model. The model proposes an operation and scope. Review them and click **Answer for this scope** to calculate the figures from the saved data. Model output can be invalid or interpret the question incorrectly. Unsupported or ambiguous requests need clarification, and figures come from the analytical service. After the scope is resolved, a configured model receives the calculated scope and a list of verified analytical statements in its system prompt. It selects which statements to show. The application renders their text, includes required figures and partial coverage, and falls back to its deterministic answer if the model fails or returns an invalid selection. The question and these aggregate results are sent to the selected provider. Individual listing titles and credentials are not included in that prompt.

## Model providers

The app defaults to **No model**. To try your own API key, export the key and the model ID in the same terminal before starting the dashboard, then select that provider in the ask-box. For example, for an OpenAI API key:

```sh
export OPENAI_API_KEY='your-key-here'
export OPENAI_MODEL='your-accessible-model-id'
python3 -m app.server
```

Use your own values and an API-accessible Responses-compatible model. Do not commit the key. An API key alone does not select a model. Bedrock additionally requires a region and model access. Provider calls require internet access and may incur charges. Questions handled locally can be answered even if a provider is unavailable; a calculated answer alone does not verify the key. If a model summary fails after a calculation, the dashboard labels the deterministic fallback. For a model-interpreted question, provider errors appear in the answer area.


Select the provider in the ask-box; each provider uses the same validated analytical service. Configure only the provider you need in the shell running the dashboard. Alternatively, copy `Part 2/.env.example` to `.env` at the repository root and configure it there. The server loads nonempty settings from that root `.env` at startup without overriding values already in the environment. Do not commit credentials. Model IDs must be supported by the chosen provider and enabled for your account.

| Provider | Server environment configuration |
| --- | --- |
| OpenAI / Codex | `OPENAI_API_KEY`, `OPENAI_MODEL` (an API-accessible Responses-compatible model ID) |
| OpenRouter | `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` (a model supporting JSON mode) |
| Claude | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` |
| AWS Bedrock | `BEDROCK_MODEL_ID`, `AWS_REGION` or `AWS_DEFAULT_REGION`, plus `AWS_BEARER_TOKEN_BEDROCK` for a Bedrock API key, or AWS credentials through boto3's usual credential chain |

The OpenAI option uses an API key, not Codex CLI login. Bedrock uses the Converse API and requires model access in the selected region. For AWS IAM credentials rather than a Bedrock API key, install the optional dependency with `python3 -m pip install boto3`. Invalid model interpretations cannot produce a model-interpreted answer. If answer summarization fails after a valid calculation, the app displays its deterministic fallback. A live Nova Micro call has been exercised; other providers and models remain unverified.

### Live Bedrock check

On 2026-12-10, an initial five-question Nova Micro check found several interpretation failures. After the deterministic-response changes, a small live check with dashboard date 2026-11-14, Bengaluru and protein bar returned 17.9% for selected-day visibility; refused sales and a mixed visibility/revenue question; and asked for clarification for an unknown city. For “How did we do on protein bar this week?” it selected the last seven days, 2026-11-08–14, instead of the agreed Monday-to-date period, 2026-11-09–14. Another run produced a valid `this_week` plan for that same question. These are small, non-repeatable samples of model behavior, not accuracy estimates. Inspect the scope: this model is not yet reliable enough to assume it answered the intended question.

`tests/test_assistant_evaluation.py` checks supported, unsupported, ambiguous, mixed, invalid-scope and missing-data paths using controlled model plans. It checks that explicit sales requests stop before the provider and that recognizable date and filter language constrains the model plan. These tests verify application behavior for those plans; they do not test whether a live model selects the right plan. Run the full suite from `Part 2` with `python3 -m unittest discover -s tests -v`.

### Date interpretation prompt comparison

On 2026-12-10, the configured Bedrock Nova Micro model was evaluated on eight fixed synthetic date questions, twice per prompt, with dashboard city Bengaluru and keyword protein bar. The score requires the operation, resolved dates, city and keyword all to match hand-specified expectations. The baseline got **10/16** fully correct; the prompt with date examples got **13/16**. The model selected the `this_week` period in all four attempts with examples, versus none in the baseline; however, one of those four failed validation because its metric was missing, and two used all keywords instead of the inherited protein bar filter. Both previous-day comparison attempts failed validation in the baseline and passed with examples. There were no provider errors during these runs.

The [baseline results](evaluations/date-baseline.json), [results with examples](evaluations/date-with-examples.json), and their corresponding saved prompts include individual plans, expected and actual scopes, and prompt hashes. To rerun with the current prompt, use `python3 -m app.evaluate_dates --output evaluations/date-rerun.json`. Add `--instruction-file evaluations/date-baseline-prompt.txt` to rerun the saved baseline prompt, or use `evaluations/date-with-examples-prompt.txt` for the saved revised prompt. The evaluator sends the listed synthetic questions, dashboard context, and available filter names and dates to the configured provider; live calls may incur provider charges. It requires a collected database. Use a new output path to preserve the saved results.

These small samples include cases similar to the added prompt examples; they are not held-out accuracy estimates. Model behavior can vary between calls or change over time. An improved date label does not establish correct filters, semantic understanding, or reliable refusal of unsupported questions.

After adding application scope checks, the same fixed suite scored **16/16** with Bedrock Nova Micro. All 16 produced calculated answers. In a separate live smoke check, the explicit Pune and peanut butter override returned 32.5% from 923,000 / 2,840,000 weighted slots and five measured first screens. A request for November 20 reported unavailable data, and a request naming two keywords asked for clarification. A shorter rephrasing of the Pune question returned unusable model output and produced no figure. The mixed visibility-and-revenue request was rejected locally, before Bedrock. See the [saved date results](evaluations/date-with-scope-checks.json).

### Independent analytical ground truth

`tests/test_analytics_ground_truth.py` creates a temporary database containing
saved page responses and listing rows and compares analytical service, dashboard,
and assistant results separately against hand-calculated expected values. It
uses unequal keyword weights and different numbers of returned organic and
sponsored slots. For every metric, the expected weighted slot share differs from
both the unweighted slot share and the weighted average of per-search shares.
The tests also check matched comparison inputs, fixed-intersection trends,
coverage, stock and selected evidence. The assistant tests use controlled model
interpretations; they do not establish that a live model understands questions
or safely refuses unsupported requests.

### Held-out Bedrock acceptance check

With Bedrock configured, run `PYTHONPATH=. python3 tests/bedrock_acceptance.py --output /tmp/bedrock-acceptance-rerun.json` from this folder. The runner creates a temporary synthetic database and sends six new questions to the provider. It checks the interpretation, answer, weighted inputs and underlying search evidence against hand-calculated expectations. It also checks unavailable data, clarification and refusal. Provider errors are reported separately, and any failed case returns exit status 1. This opt-in check can incur provider charges.

The [recorded Bedrock run](evaluations/bedrock-held-out-acceptance.json) passed 2 of 6 cases. It correctly handled the unavailable date and the mixed checkout question. It answered the paid-placement question with overall share, turned a single-day question into a comparison, asked for clarification on the explicit Pune override, and gave a generic refusal for the unknown city instead of asking which city to use. This check is separate from the fixed date suite.

After updating the scope rules, the same six questions and scorer passed [6 of 6 in a live Bedrock rerun](evaluations/bedrock-held-out-after-fixes.json). The rerun resolved paid placements as sponsored, unpaid slots as organic, the previous date as a single-day request, the explicit city and keyword override, and the unknown city as a clarification. The two unavailable or unsupported requests still produced no figure. The questions have now informed the fix, so this rerun verifies those cases and does not estimate accuracy on new questions.

The scope guard maps recognized placement wording to the metric named in the question. An exact supported search term takes precedence over the dashboard keyword. Recognizable unknown or ambiguous scope asks for clarification before contacting the model. The [fresh scope check](evaluations/bedrock-scope-preflight-holdout.json) passed 14 of 16 attempts across eight questions. Eight ambiguous or unknown scopes stopped locally and asked for clarification. Bedrock answered six of the eight remaining attempts correctly and refused a supported filter override twice. This run did not produce a figure under a substituted metric or keyword. More open-ended language can still be misinterpreted.
