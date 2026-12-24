# Product notes

## Problem

Marketers are being asked to "do AI search" and report results. The usual evidence is a before/after
screenshot or a rise in a dashboard after a change. Nothing rules out that the number would have moved
anyway, and the success metric is often chosen after the fact. Teams cannot tell which tactics (an FAQ
block, an llms.txt file, schema, rewritten intros) change how AI assistants treat a page, so they copy
tactics from blog posts.

## User

A marketer or content lead at a small team or agency who can change 10 to 20 pages, can export a few
files (GA4, server logs, tracker output), and is not a statistician. They need an answer they can defend to
a client or manager: "we planned this, here is the rule, here is what happened."

## What the product does

1. Forces the plan (hypothesis, metric, pages, rule) to be written before the data.
2. Compares changed pages with unchanged pages over the same dates.
3. Gives one verdict from the rule that was locked, with a plain-English reason and the warnings that
   weaken it.
4. Keeps a public-style log so lessons accumulate.

## Metrics (all proposed, none measured)

These are suggestions for judging whether the tool works for its users. No data has been collected.

| Proposed metric | Why |
| --- | --- |
| Share of started experiments that reach a locked pre-registration | Shows the discipline is usable, not skipped |
| Share of locked experiments that reach the minimum run length | Shows people wait for the result |
| Share of verdicts with zero blocker warnings | Shows designs are sound |
| Share of experiments with random assignment | Shows the recommended path is followed |
| Time from first install to first imported real data | Shows the importers are easy enough |

## Decisions and trade-offs

- A verdict of "inconclusive" is a normal, expected outcome, so the report explains it instead of hiding it.
- The report is a static file with no script, so it can be emailed and opened anywhere.
- Locked values are used for the verdict even if the file is edited later; the edit is shown, not obeyed.
- The bootstrap is over pages, not over answers, because pages are the unit that gets the change.

## Out of scope

- Hosting, accounts, dashboards or scheduling.
- Collecting data itself (querying assistants, reading logs); sibling tools do that.
- Causal claims beyond what the design supports; multi-metric tests with corrections; sequential testing
  or early stopping; Bayesian analysis.
- Power calculation and sample-size planning (a good next step, not built).
- Anything that implies results for a particular real assistant or website.

## Open questions

- Is "at least X with the interval's lower end above 0" the rule people want, or do they want a cost-benefit rule?
- Do users have 6+ comparable pages, or is page-level design too demanding for small sites?
- Would a per-question design (instead of per-page) fit the brand tracker better?
