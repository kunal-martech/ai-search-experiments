# ai-search-experiments

Run honest before/after experiments on AI-search visibility. Example: "add an FAQ section and an
llms.txt file to 5 pages, leave 5 similar pages alone, and see whether AI assistants mention or cite
the changed pages more after 4 weeks."

Python 3.9+, no dependencies. A command-line tool plus a self-contained HTML report.

> All numbers in `samples/` are **SYNTHETIC**: a made-up brand ("Brightwell Cycles") and made-up pages
> on example.com, produced by a seeded generator. They show how the report works. They say nothing about
> any real website or AI assistant. No real-world result is claimed anywhere in this repository.

## Why pre-register?

If you look at the data first and then decide what counts as success, you can almost always find
something that "worked": a different metric, a different date range, the five pages that happened to go up.
That is p-hacking, and it makes experiments useless.

Pre-registration fixes this. Before any data arrives you write down the hypothesis, the one metric that
decides, the pages in each group, the minimum run length and the decision rule. `exp lock` freezes that
with a SHA-256 fingerprint. If anyone edits those fields later, the report says **changed after lock**, and
the verdict still uses the rule as it was locked.

## Quick start (about one minute)

`exp` below means `python3 -m exp`, run from this folder.

```
python3 -m exp demo                 # writes two SYNTHETIC experiments to ./experiments
python3 -m exp list
python3 -m exp analyze demo-faq-llms-txt
```

Open `experiments/demo-faq-llms-txt/report.html` in a browser. The committed copies are in
[samples/experiments](samples/experiments) (Markdown and HTML), and
[docs/experiment-log.md](docs/experiment-log.md) is the generated learning log.

![Sample report: ship verdict with interval](docs/report.png)

*Sample report. All data shown is synthetic.*

| Demo (SYNTHETIC) | True effect put into the data | Lift (treatment minus control) | 95% interval | Verdict |
| --- | --- | --- | --- | --- |
| demo-faq-llms-txt (6 + 6 pages) | +12 points | +10.6 points | +5.5 to +15.6 | ship |
| demo-null-faq-llms-txt (6 + 6 pages) | 0 | -1.6 points | -7.1 to +3.8 | don't ship |

Both demos use the same size (6 + 6 pages) and the same random seed, **1**. No seed was picked or
searched; whatever verdict came out is shown. The null demo (true effect 0) says "don't ship" because the
top of its interval (+3.8) is below the 8-point threshold.

**False-positive rate.** About 2.5% by design (the interval's lower bound is above 0 one time in 40 when
nothing changed); measured 2.7% at 6 pages per arm with no threshold margin (threshold 0, 300 seeds; 3.0% at 4
and 2.3% at 10 pages per arm); 1 of 200 (0.5%) in the demo setup, because the 8-point threshold adds margin.
In the demo setup, the same 200 seeds (1 to 200) gave 159 "don't ship" and 40 "inconclusive". Tests require at
most 7% in the demo setup and at most 5% at threshold 0. The earlier bootstrap-only interval at 3 + 3 pages said "ship" on 3 of 30 seeds, which is
why it was replaced for small samples.

> **Choose the metric with care.** Brand-tracker metrics (`mention_rate`, `citation_rate`) measure the
> model's own knowledge, without web search. A page edit cannot move them within weeks, so for page changes
> prefer `ai_crawler_hits` or GA4 AI referrals (`clicks_from_ai_referrers`) as the primary metric.

## Plan a real experiment

1. **Pick candidate pages** that are similar in topic and traffic. Put them in a text file, one per line.
2. **Randomly split them** (recommended; see "Limits"):
   ```
   python3 -m exp assign --pages-file candidates.txt --seed 2027
   ```
   The same seed and pages always give the same split, so you can show your work.
3. **Write the pre-registration:**
   ```
   python3 -m exp new faq-test \
     --hypothesis "An FAQ section and llms.txt raise how often assistants mention us" \
     --metric mention_rate --change "Add 5-question FAQ + llms.txt to treatment pages" \
     --start 2027-02-01 --mde 0.10 --ship-threshold 0.08 --guardrail ai_crawler_hits \
     --treatment-file treatment.txt --control-file control.txt
   ```
   Or add `--slug faq-test` to the `assign` command to write the split straight into the file.
   Metrics: `mention_rate`, `citation_rate` (shares from 0 to 1, so 0.10 means 10 percentage points),
   `ai_crawler_hits` (hits per page per day) and `clicks_from_ai_referrers` (sessions per page per day).
   Minimum run length defaults to 28 days (`--min-run-days`).
4. **Lock it** before the change goes live: `python3 -m exp lock faq-test`. Record the printed hash
   somewhere outside the repo (a commit, an email). The lock detects edits to `experiment.json` only.
5. **Collect data** from at least 28 days before the start date to the end of the run (next section).
6. **Analyze:** `python3 -m exp analyze faq-test` writes `report.md`, `report.html` and `per_page.csv`.
   `python3 -m exp list` shows every experiment and its status (draft, locked, running, complete,
   changed after lock). `python3 -m exp log` rebuilds `docs/experiment-log.md`.

The decision rule written by `exp new` reads: "Ship if the treatment's lift beats control's by at least X
and the lower end of the 95% interval is above 0 (the whole interval need not clear X). Don't ship if the interval's upper end is below X. Otherwise
inconclusive."

## Feeding it data

Every observation is one row: **date, page, metric, value, n**. `n` is the number of answers behind a
rate and is optional (rates then count as n = 1). Import with
`python3 -m exp import <slug> <kind> FILE...`. Rows for pages that are not in the experiment are ignored
and counted. Re-importing the same date, page and metric replaces the earlier row. Within one import, variants of the same page (`/a`, `/a/`, `/a?utm_source=x`) and repeated rows across files are added together, not overwritten.

Not sure which metric fits your change? See [Choosing a metric](docs/choosing-a-metric.md).

**Plain file** (`observations`): CSV or JSONL (`.jsonl`).
```
date,page,metric,value,n
2027-02-03,https://example.com/guides/bike-size-chart,mention_rate,0.25,8
```

**ai-brand-tracker** (`brand-tracker`): run JSON files from
[ai-brand-tracker](https://github.com/kunal-martech/ai-brand-tracker) (`history/*.json`). The tracker asks
questions, not pages, so you give a map (`--map`) from each question to the page it is about:
```
question,page
best gift hamper brands in Mumbai,/guides/hampers
```
Per run date and page, `mention_rate` = answers naming your brand / usable answers, `citation_rate` the
same for answers citing your domain, and `n` = usable answers. Mock runs are refused unless
`--allow-mock`; low-quality runs unless `--allow-low-quality`. Run the tracker on the same schedule for
treatment and control questions. One question maps to one page.

**ai-crawler-log-analyzer** (`crawler`): the analyzer's `daily.csv` is per bot per day with no page, so it
cannot be used (the importer says so). Its `top_pages.csv` (`bot,path,hits`) has pages but no date. So either
analyse one day of logs at a time with a large `--top` and import each result with `--date`:
```
python3 -m exp import faq-test crawler top_pages.csv --date 2027-02-03
```
or provide your own CSV with `date,page,hits[,bot]`. By default only AI bots are counted
(GPTBot, OAI-SearchBot, ChatGPT-User, ClaudeBot, Claude-SearchBot, Claude-User, PerplexityBot,
Perplexity-User, Google-Extended, Meta-ExternalAgent, Meta-ExternalFetcher, CCBot, Bytespider); change with
`--bots GPTBot,ClaudeBot` or `--bots all`. Absent days count as zero hits (`--no-zero-fill` turns that off).
These importers were written to the column layouts documented in the sibling READMEs and their sample
outputs; they have not been run on real logs.

**GA4 referrals** (`ga4`): a CSV with `date,page,source,sessions`. In GA4, open Explore, make a free-form
table with Rows: Date, Landing page, Session source; Values: Sessions; filter source to your AI referrers;
export as CSV and rename the headers to `date,page,source,sessions` (GA4 menus change, so check its
current help). Sources containing chatgpt, openai, perplexity, gemini, copilot or claude are summed per day
and page into `clicks_from_ai_referrers`; other sources are ignored. Absent days count as zero.

## How to read the verdict

**The lift** is (treatment after minus before) minus (control after minus before): a
difference-in-differences. Using control pages removes changes that hit everything at once (a model update,
a seasonal swing). Rates are n-weighted within each page; each page then counts once.

**The 95% interval** is computed on per-page changes (each page's after minus before):
- Fewer than 10 pages in an arm: a Welch t-interval for the difference of the two arms' mean changes. The t
  quantile comes from a standard-library lookup table, interpolated in 1/df (df=4 gives 2.776, df=10 gives 2.228).
- 10 or more pages per arm: the wider of a bootstrap over pages (2000 resamples, fixed seed, so the same data
  always gives the same interval) and the Welch interval.

**Minimum pages.** "ship" is refused when either arm has fewer than 4 pages with usable data; the verdict
becomes "inconclusive (too few pages)", with a warning. Fewer than 3 pages is a blocker.

**The verdict** follows only the locked rule:

| Verdict | When |
| --- | --- |
| ship | lift is at least X and the interval's lower bound is above 0 (this does not mean the whole interval is above X) |
| don't ship | the top of the interval is below X |
| inconclusive | anything else, or a blocker below |

**Blockers** force "inconclusive": fewer than 3 pages per arm, a run shorter than the pre-registered
minimum, no data before or after the start date.

**Warnings** (listed in every report, they do not change the rule's outcome unless they are blockers):
too few pages; run too short; pre-period trends differ (the parallel-trends check compares each group's
slope before the change; it fires roughly 1 time in 20 even when trends match, and needs 3+ pre days);
sample ratio shifted or pages with data on under 80% of days (missing data); arms very unequal in size;
guardrail got worse; not locked; locked after the start date; changed after lock.

## Limits

- **Small samples.** A handful of pages gives a wide interval. Three per arm is the floor for any result and
  4 for "ship"; use 6 or more.
- **AI answers vary.** The same question gives different answers on different days. More answers per
  page per day (`n`) narrows the noise.
- **Other changes happen at the same time.** A control group removes shared shocks, not changes that hit
  only treatment pages (a new backlink, a rewrite). Write down anything else you change.
- **Observational unless randomised.** If you choose which pages get the change, you will tend to choose
  your best ones, and the result is biased. Use `exp assign` to split candidate pages at random with a
  seed. Even then 3 to 6 pages per arm is a small randomised trial.
- Mention and citation rates from the brand tracker use API model answers, a proxy for consumer
  assistants (see that tool's README).
- No multiple-testing correction across guardrails. One primary metric decides.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | OK. `analyze` also exits 0 for "don't ship" and "inconclusive" |
| 1 | `analyze --fail-on-no-ship` and the verdict is not "ship" |
| 2 | Bad input: unknown experiment, bad file, bad date, locked experiment edited, and so on |

## Tests

```
python3 -m unittest discover -s tests -t .
```

312 tests, offline, all passing on Python 3.14.2 (6.3s) and on the system Python 3.9.6 (7.5s), measured 2026-12-25. They cover the difference-in-differences maths on hand-computed examples, bootstrap and Welch interval maths, the null false-positive rate, the minimum-pages rule, lock hashing and change detection, every importer including bad input, every warning, the verdict rule, HTML/Markdown escaping and CSV injection, `exp assign` determinism, exit codes, and that the committed samples match what `exp demo` generates.

## Files

`exp/` code, `tests/`, `samples/experiments/` committed SYNTHETIC reports, `docs/experiment-log.md`,
[docs/product-notes.md](docs/product-notes.md), [docs/decisions.md](docs/decisions.md). Your own experiments go in `./experiments/` (git-ignored).

MIT License, Copyright (c) 2026 Kunal Yadav.
