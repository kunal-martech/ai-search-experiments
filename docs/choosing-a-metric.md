# Choosing a metric

This tool compares pages you changed with pages you left alone. You pick one metric to decide the result. This guide helps you pick it.

## The three data sources

### 1. GA4 AI referrals (`clicks_from_ai_referrers`)

**What it measures:** visits (sessions) that arrive from AI assistants, such as ChatGPT, Perplexity, Gemini, Copilot or Claude. The importer sums them per day and page.

**Speed:** fast. A real visit can show up the same day. But it only moves if the assistant already sends people to the page.

**Pitfalls:**
- Counts are often zero before a change. You cannot see lift from zero on most pages.
- Numbers are small, so one visit changes the result.
- Some AI apps strip the referrer. Those visits show up as direct traffic and are missed.
- Only sources containing chatgpt, openai, perplexity, gemini, copilot or claude are counted. Others are ignored.

### 2. AI crawler hits (`ai_crawler_hits`)

**What it measures:** how often AI bots fetch each page, from your server logs (via ai-crawler-log-analyzer).

**Speed:** fast. Bots can return within days. But a fetch is not a mention or a visit. It shows interest from the bot, not that people see you.

**Pitfalls:**
- The bot name in a log line can be faked. Rows in `top_pages.csv` are not filtered for spoofed or unverified bots, so fake visits can be counted.
- `top_pages.csv` has no date. Analyse one day of logs at a time and import each file with `--date`.
- `--top` cuts each bot's list to its top pages (default 10). A page that falls off the list looks like zero hits, which is a false zero. Use a large `--top`.
- `daily.csv` has no page column, so it cannot be used.
- The importer has not been run on real logs.

### 3. Brand-tracker rates (`mention_rate`, `citation_rate`)

**What it measures:** how often AI answers name your brand (`mention_rate`) or contain your domain (`citation_rate`).

**Speed:** slow. The tracker asks the model API without web search. So it measures what the model already knows, not what it finds on your page today. A page edit cannot move it within weeks.

**Pitfalls:**
- `citation_rate` means "your domain appears in the answer". It does not mean this page was used.
- Answers differ from day to day, and repeat answers to one question are correlated. Intervals are optimistic.
- It is a proxy for consumer assistants, which add web search.

**Use it only for long-horizon, brand-level questions. Do not use it for page-level A/B tests.**

## Decision table

| Change type | Primary metric | Secondary metric |
| --- | --- | --- |
| On-page content edit (FAQ, rewrite) | `ai_crawler_hits` (bots re-fetch the page) | `clicks_from_ai_referrers` |
| `llms.txt` or `robots.txt` change | `ai_crawler_hits` | `clicks_from_ai_referrers` |
| Structured data | `ai_crawler_hits` | `clicks_from_ai_referrers` |
| Brand PR (press, mentions elsewhere) | `mention_rate` (long horizon) | `citation_rate` |

Notes:
- A crawler hit shows that bots noticed the change. It does not prove you are mentioned more.
- If a page gets AI referrals already, you can use `clicks_from_ai_referrers` as primary. Check the pre-period first. If it is mostly zeros, do not.
- `llms.txt` and `robots.txt` are site-wide files. See "What this tool can't tell you".
- Brand PR works on the model's knowledge over months, not weeks. It also lands on the brand, not on a single page.
- Set the other metric as the guardrail (`--guardrail`).

## Sample size

- Use at least 6 pages per arm.
- The tool refuses "ship" below 4 pages per arm. Below 3 it forces "inconclusive".
- Small numbers give wide intervals. A wide interval means "we can't tell", not "no effect".
- Rule of thumb for the pre-period: collect at least 28 days before the start, and make it about as long as the after-period. If you plan 4 weeks after, collect 4 weeks before. The tool needs 3 or more pre-days to check trends.
- False-positive rate: about 2.5% by design (the interval's lower bound); measured 2.7% at 6 pages per arm with no threshold margin; 1 of 200 (0.5%) in the demo setup, because the 8-point threshold adds margin

## What this tool can't tell you

- **Cause, unless you randomise.** If you choose which pages get the change, you tend to pick your best ones, and the result is biased. Split pages at random with `exp assign` and a seed.
- **Seasonality that hits only some pages.** Control pages remove shocks that hit all pages together, such as a model update. A shock that hits only your treatment pages stays in the result.
- **Other changes you made.** A new backlink or rewrite on treatment pages looks like an effect. Write down every change.
- **Site-wide changes.** If you change something for every page, there is no control group, and the comparison falls apart. `llms.txt` and `robots.txt` apply to the whole site. Treat them as a before/after of the whole site, not a clean test.
