# Browser walkthrough

Start the mock, collect data and launch the dashboard as described in [README.md](README.md). The steps below work without a model. Results depend on the collected data; check coverage before interpreting figures.

1. Open the dashboard URL printed by the server. Select November 14, 2026, Pune, and peanut butter.
2. Check that the date and filters appear above the dashboard and that first-screen coverage is visible. With the supplied deterministic mock and complete first pages, the expected overall share is 32.5% and sponsored share is 10.0%.
3. Set the provider to **No model** and ask `Show sponsored visibility today`. Check the answer, date, city, keyword and coverage. Expand **How this was calculated and underlying searches** to inspect the inputs.
4. Change the city. The previous answer and evidence should clear. Ask again and check the new scope. Repeat with the date and keyword selectors.
5. Ask `Show visibility for unknown cereal today`. The application should ask for clarification rather than substituting the selected keyword.
6. For a live model check, export credentials and a model ID as described in README, restart the dashboard, and select that provider. Ask a less structured question such as `Compare our sponsored visibility with yesterday`. If the app proposes a scope, verify both dates and filters before clicking **Answer for this scope**. Provider requests send the question and scope to the provider and may incur charges.
7. On a full crawl, select November 9, Bengaluru and peanut butter. Expand **Coverage and metric details**. The previous run had 7/7 first screens and 2/7 complete full searches. Persistent mock failures affect later pages.

These checks do not replace a fresh crawl or the automated restart test. Run `python3 -m unittest discover -s tests -v` for the suite.
