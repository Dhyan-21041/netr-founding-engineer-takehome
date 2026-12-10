# Netr founding engineer take-home

This repository contains two separate parts: a **Zepto collector using real search responses** and a **QuickShelf analytics application using a supplied synthetic platform**. Their data and results should not be combined.

| | Part 1: Zepto | Part 2: QuickShelf |
| --- | --- | --- |
| Goal | Collect search placements for a selected brand and requested locations | Build a resumable collection and analytics pipeline for a brand manager |
| Data | Real Zepto search responses | Synthetic QuickShelf responses |
| Start here | [Part 1 README](Part%201/README.md) and [methodology](Part%201/methodology.md) | [Part 2 README](Part%202/README.md) and [submission map](Part%202/SUBMISSION.md) |

## Part 1: Zepto search collection

The selected brand is **Max Protein**. The submitted CSVs represent product **placements**, so a product appearing in several searches or positions can appear more than once.

| Deliverable | Result |
| --- | --- |
| [Keyword search CSV](Part%201/part1-search-results.csv) | 9,098 placements across all 30 requested location-and-keyword combinations, including all returned brands |
| [Max Protein CSV](Part%201/max-protein-focused-search-results.csv) | 970 Max Protein placements from separate brand-appended searches; rows appear in 24 of 30 location-and-query combinations |
| [Methodology](Part%201/methodology.md) | Collection approach, recovery, field mapping and limitations |
| [Collector code](Part%201/app/) and [sanitized examples](Part%201/raw-samples/) | Logged-in and anonymous collection paths, with example responses |

The two CSVs come from **different queries**: the Max Protein CSV is not a filtered subset of the keyword-only CSV. An absent combination in the filtered brand CSV does not by itself establish a valid empty result. Address suggestions and store identifiers do not independently prove the precise delivery point, and the endpoint's end flag does not establish that the full catalogue was exposed. Stock quantity and sponsored tags also have interpretation limits; see the [methodology](Part%201/methodology.md).

To run a new Zepto search, follow the [Part 1 setup](Part%201/README.md#requirements). The logged-in collector needs a private, working session capture; the anonymous path needs Playwright and a browser. Neither a fresh live crawl nor exact delivery-point verification is established by the supplied CSVs alone.

## Part 2: QuickShelf analytics application

The application collects paginated search observations into SQLite, checks coverage and saved responses, and serves a dashboard and an Ask-box. The dashboard and assistant share deterministic analytics; the Ask-box displays its interpreted scope and evidence. [Architecture, setup and usage](Part%202/README.md) are documented in the Part 2 README.

### Recorded collection results

In the previously saved 14-day mock run:

- **2,016 / 2,016 first pages** were validated, including **70 valid empty searches**.
- **1,961 / 2,016 full search chains** were complete. The remaining **55** had later pages affected by persistent mock HTTP 502 responses and remain incomplete.
- An independent comparison checked **5,602 accepted pages** against the mock's generated data with no mismatches; SQLite's integrity check passed.

These are results from a prior local database, which is not included in Git. A new crawl can have different transient failures; inspect its quality report. Valid first pages can support first-screen metrics when later pages fail, but they do not make a full search complete.

### Findings and limitations

- The headline measures **keyword-volume-weighted first-screen slot share**, not sales, impressions or measured store traffic. The dashboard separates visibility changes from observed stock issues and does not attribute competitor changes as a cause.
- Hand-calculated fixtures verify selected calculations and evidence. A live model can still misunderstand a question or choose the wrong scope; the Ask-box remains experimental. See the [evaluation results and limitations](Part%202/README.md#live-bedrock-check).
- The active schema cannot preserve four independent collections of the same day. Run IDs, frozen scope and configuration snapshots, coordinated workers and other changes for **40 stores × 150 keywords × four collections per day** are proposed in the [scaling section](Part%202/README.md#scaling-and-remaining-work); the proposed storage schema is not connected to the crawler.

For a quick local run, use separate terminals from `Part 2/`:

```sh
# Terminal 1: start the synthetic API
python3 quickshelf_mock.py

# Terminal 2: collect one day and check coverage
python3 -m app.crawl --days 2026-11-14
python3 -m app.quality --summary

# Terminal 3: open http://127.0.0.1:8000
python3 -m app.server
```

The mock can fail requests, so a crawl or quality check can exit nonzero when data remains incomplete. The [full instructions](Part%202/README.md#run-the-pipeline) cover retries, the 14-day run and model configuration.

## Verification and supporting material

- The most recent recorded automated runs passed **40 Part 1 tests** and **84 Part 2 tests** on Python 3.15.2. The Part 2 suite includes a local process-stop and restart test. See the [submission map](Part%202/SUBMISSION.md) for verification scope; the full crawl and live model evaluations were not rerun after the latest fixes.
- [AI chat log index](AI_CHAT_LOGS.md) covers both parts. Linked conversations still require privacy review and independent recipient-access verification.
- [Engineering decisions and challenges to AI suggestions](Part%202/README.md#engineering-decisions-and-challenges-to-ai-suggestions) documents the reasoning, changes and remaining limitations.
- The original [assignment brief](Part%202/Founding%20Engineer%20take-home%20%E2%80%94%20brief.docx) and [deliverable map](Part%202/SUBMISSION.md) are included.
