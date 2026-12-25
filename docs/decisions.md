# Decision log: ai-search-experiments

Seven product and technical decisions behind this tool. Each one lists the problem, the options, the choice and the cost. Metrics are proposed. None has been measured, because no one outside the author has used the tool yet. All demo numbers are SYNTHETIC.

## 1. Pre-register, lock with a hash, and keep an append-only lock log

- **Context:** If the metric and the success rule are picked after the data arrives, almost any experiment can be made to look like a win.
- **Options considered:** (a) trust the user to plan first; (b) write the plan to a file and check it; (c) freeze the plan with a hash and keep a log outside the experiment folder.
- **Chosen:** `exp lock` hashes ten locked fields (hypothesis, primary metric, guardrails, treatment and control pages, change description, start date, minimum run days, MDE, decision rule) with SHA-256 and stores a snapshot. The verdict uses the snapshot, not the edited file. Each lock is also appended to `lock-log.jsonl`. A deleted `lock.json` is detected, and re-locking needs `--force` and is recorded as a relock.
- **Why:** Edits stay visible and cannot change the rule. Fields outside the locked set (notes, for example) can change without a warning.
- **Trade-off accepted:** The lock detects edits to `experiment.json` only. Someone who edits the data, or both the lock file and the log, is not caught. The README tells users to record the hash outside the repo.
- **How we'd measure it (proposed):** Share of started experiments that reach a lock. Share of reports with "changed after lock".
- **Evidence:** README "Why pre-register?" and "Plan a real experiment". `docs/product-notes.md` ("Decisions and trade-offs"). `LOCKED_FIELDS` and `lock_experiment` in `exp/store.py`. Tests `test_each_locked_field_changes_hash`, `test_tampered_lock_file_detected` and `test_relock_refused` in `tests/test_store.py`. Git commit `22b9847`.

## 2. Difference-in-differences with control pages, not a simple before/after

- **Context:** A before/after rise cannot rule out that the number would have moved anyway, for example after a model update or a seasonal swing.
- **Options considered:** (a) treatment pages before versus after; (b) treatment versus control after the change only; (c) difference-in-differences: treatment change minus control change.
- **Chosen:** Lift is (treatment after minus before) minus (control after minus before). Rates are n-weighted within a page, then each page counts once. A pre-period trend check warns when the groups' slopes differ.
- **Why:** Control pages remove shocks that hit all pages together. Option (b) is biased by any gap that existed before the change.
- **Trade-off accepted:** The user must supply comparable control pages and at least 28 days of pre-period data. A shock that hits only treatment pages stays in the result. Site-wide changes such as `llms.txt` have no control group. The trend check fires about 1 time in 20 even when trends match.
- **How we'd measure it (proposed):** Share of experiments with random assignment. Share of reports with a parallel-trends warning.
- **Evidence:** README "How to read the verdict" and "Limits". `docs/choosing-a-metric.md` ("What this tool can't tell you"). Tests `test_did_hand_computed` and `test_did_zero_when_parallel` in `tests/test_stats.py`.

## 3. Welch t-interval below 10 pages per arm, bootstrap from 10

- **Context:** Real experiments have 3 to 6 pages per arm. A bootstrap over so few pages resamples almost the same few values, so the interval comes out too narrow.
- **Options considered:** (a) bootstrap at every size; (b) Welch t-interval at every size; (c) Welch t below 10 pages per arm, and from 10 the wider of bootstrap and Welch.
- **Chosen:** Option (c). The t quantile comes from a standard-library lookup table, interpolated in 1/df (df=4 gives 2.776, df=10 gives 2.228; half-integer df below 10 are tabulated, so df=1.5 gives 6.017, not the 7.10 that integer-only interpolation gave). The bootstrap uses 2,000 resamples over pages and a fixed seed.
- **Why:** In the QA simulation with a true effect of 0, the bootstrap said "ship" in 6.2% of runs at 3 pages per arm and 3.6% at 6. Its interval was about half the t-interval's width at 3 pages. The first version's bootstrap said "ship" on 3 of 30 seeds at 3 + 3 pages. With the Welch interval the false "ship" rate is about 2.5% by design (the interval's lower bound); measured 2.7% at 6 pages per arm with no threshold margin (threshold 0, 300 seeds; 3.0% at 4 and 2.3% at 10); lower in the demo setup (1 "ship" in 200 seeds), because the 8-point threshold adds margin. Tests allow at most 7% (demo setup) and 5% (threshold 0).
- **Trade-off accepted:** Wider intervals, so more "inconclusive" verdicts at small sizes. In the same 200 seeds: 159 "don't ship" and 40 "inconclusive". No power calculation exists yet.
- **How we'd measure it (proposed):** False "ship" rate on simulated null experiments at 3, 4, 6 and 10 pages per arm.
- **Evidence:** README "False-positive rate" and "How to read the verdict". `BOOTSTRAP_MIN_PAGES` in `exp/stats.py`. Tests `test_welch_hand_computed` and `test_small_arms_use_welch_only` in `tests/test_stats.py`, and `test_null_false_positive_rate_at_6_pages` in `tests/test_samples.py`. Git commit `3da3287`.

## 4. Refuse "ship" below 4 pages per arm

- **Context:** With 3 pages per arm the t-interval is very wide, and one odd page can move the result. A "ship" there is a weak basis for a client decision.
- **Options considered:** (a) allow any verdict from 3 pages; (b) raise the floor to 4 for every verdict; (c) keep 3 as the floor for any result and refuse only "ship" below 4.
- **Chosen:** Option (c). Fewer than 3 pages per arm is a blocker that forces "inconclusive". With 3 pages, "ship" becomes "inconclusive (too few pages)" with a warning. "Don't ship" is still possible.
- **Why:** Asking for more evidence before recommending a change is safer than asking for it before ruling one out.
- **Trade-off accepted:** An experiment with 3 + 3 pages and a clear gain cannot say "ship". The user must add pages. The docs recommend 6 or more.
- **How we'd measure it (proposed):** Share of experiments that end as "too few pages". Pages per arm at lock time.
- **Evidence:** README "Minimum pages" and "Limits". `MIN_PAGES` and `MIN_PAGES_SHIP` in `exp/analysis.py`. `docs/choosing-a-metric.md` ("Sample size"). Git commit `3da3287`.

## 5. Three verdicts from a locked rule, not a p-value

- **Context:** The user is a marketer, not a statistician, and must defend the answer to a client: "we planned this, here is the rule, here is what happened."
- **Options considered:** (a) report a p-value; (b) report a lift and interval and let the reader decide; (c) one verdict from a rule written before the data.
- **Chosen:** Ship if the lift is at least X and the interval's lower end is above 0. Don't ship if the interval's upper end is below X. Otherwise inconclusive. Blockers force "inconclusive". Warnings are listed in every report.
- **Why:** "Inconclusive" is a normal outcome, so the report explains it instead of hiding it. The rule is checked against the locked snapshot.
- **Trade-off accepted:** The "ship" rule does not require the whole interval to clear X, and the report says so. A cost-benefit rule may fit some teams better. This is an open question in the product notes. There is no multiple-testing correction across guardrails. One primary metric decides.
- **How we'd measure it (proposed):** Share of verdicts with zero blocker warnings. Share of locked experiments that reach the minimum run length.
- **Evidence:** README "How to read the verdict". `docs/product-notes.md` ("Decisions and trade-offs" and "Open questions"). Tests `test_lower_exactly_zero_is_not_ship`, `test_ship_at_exact_threshold` and `test_dont_ship_when_upper_below_threshold` in `tests/test_stats.py`. Git commit `22b9847` (rule wording matches the code).

## 6. Warn that brand-tracker metrics cannot judge a page edit

- **Context:** The brand tracker asks a model API without web search. `mention_rate` and `citation_rate` measure what the model already knows, not what it finds on a page today.
- **Options considered:** (a) accept any metric silently; (b) block the brand-tracker metrics; (c) allow them, with a prominent caveat and a decision table.
- **Chosen:** Option (c). The README warns that a page edit cannot move these rates within weeks. `docs/choosing-a-metric.md` sets `ai_crawler_hits` as primary for on-page edits, `llms.txt`, `robots.txt` and structured data. It keeps the brand-tracker rates for long-horizon brand-level work such as PR.
- **Why:** An experiment on the wrong metric will return "inconclusive" however good the change is. Blocking would stop valid brand-level tests.
- **Trade-off accepted:** The crawler metric shows that bots noticed a change, not that you are mentioned more. The crawler importer has not been run on real logs. Intervals on tracker rates are optimistic, because repeat answers to one question are correlated.
- **How we'd measure it (proposed):** Share of experiments that use a brand-tracker metric as primary on page-level changes.
- **Evidence:** README "Choose the metric with care" and "Limits". `docs/choosing-a-metric.md` ("Brand-tracker rates" and "Decision table"). Git commit `22b9847`.

## 7. Use the Python standard library only

- **Context:** The users are marketers and agencies who can export GA4, log and tracker files but may not manage a Python environment. The report is emailed to clients.
- **Options considered:** (a) NumPy and SciPy for the statistics; (b) a hosted dashboard; (c) standard library only, with a static report.
- **Chosen:** Python 3.9 or newer, no dependencies. The t quantile is a lookup table. The report is one HTML file with no script.
- **Why:** The user runs `python3 -m exp demo` with nothing to install. The report opens anywhere.
- **Trade-off accepted:** The t quantiles are interpolated from a table, not computed exactly. The maths is hand-written, so tests check it against hand-computed examples. There are no hosting, accounts, dashboards or scheduling.
- **How we'd measure it (proposed):** Time from install to first imported real data. Count of issues about install or Python version.
- **Evidence:** README line 6 ("Python 3.9+, no dependencies") and "Quick start". `docs/product-notes.md` ("Out of scope"). Tests `test_welch_hand_computed` and `test_did_hand_computed` in `tests/test_stats.py`. The README reports 312 tests passing on Python 3.14.2 and 3.9.6.
