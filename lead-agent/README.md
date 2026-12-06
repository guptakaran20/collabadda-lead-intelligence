# Lead data agent (CollabAdda)

Collects public brand data (websites, emails, phones, social links) and shows it in a simple dashboard.
No messaging. No scraping of Instagram/LinkedIn/Facebook pages - social links are only recorded when found on
brand websites, Wikidata, CSVs, or (Instagram) via the official Graph API.

## Setup (Windows PowerShell)
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

## Commands (run from this folder)
    .\.venv\Scripts\python.exe -m leadagent discover --limit 50     # Wikidata (+ CSVs in data\seeds\, OSM if enabled)
    .\.venv\Scripts\python.exe -m leadagent crawl --limit 50        # websites -> emails/phones/socials
    .\.venv\Scripts\python.exe -m leadagent enrich                  # rule score; AI too if ANTHROPIC_API_KEY set
    .\.venv\Scripts\python.exe -m leadagent run --limit 30          # discover + crawl + enrich
    .\.venv\Scripts\python.exe -m leadagent instagram --file data\seeds\instagram.txt --limit 20
    .\.venv\Scripts\python.exe -m leadagent stats
    .\.venv\Scripts\python.exe -m leadagent serve                   # http://127.0.0.1:8000
    .\.venv\Scripts\python.exe -m unittest discover -s tests        # extraction tests

Edit `config.yaml` for countries, industries (Wikidata QIDs), OSM cities, limits, phone region.
Seed CSV: put `*.csv` in `data\seeds\` with any of: name, website, instagram, linkedin, facebook, twitter, youtube,
email, phone, country, city, industry.

## Company + people intelligence (Apollo-style, free/legal sources only)
Extra setup: `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` then
`.\.venv\Scripts\python.exe -m playwright install chromium` (headless browser fallback; if it is missing the crawler just skips the fallback).

    crawl --retry-failed             # re-run failed leads through headless Chromium     (~3-5 s/lead, 2 browsers)
    recrawl --older-than-days 30 --limit N   # refresh stale leads (full crawl)           (~1-2 s/lead @10 parallel)
    enrich-company --limit 50        # Wikidata firmographics + tech stack from homepage   (~0.5 s/lead + 2 s per 40 Wikidata items)
    people --limit 100               # decision makers + email finder                      (~1 s/lead, 4 pages each)
    run --limit 30 --company --people   # discover + crawl + firmographics + people + enrich
    verify-emails --limit 100 [--guesses] --yes   # SMTP RCPT-only check (OFF by default, see below)
    stats                            # now also: people, emails by role/SMTP status, top tech, platforms

What each does
- Email ranking: every email gets `contacts.role` (partnerships, marketing, collab, pr, press, sales, hello, info, contact,
  support, care, careers, hr, grievance, legal, privacy, personal, other) and `contacts.priority` 0-100 from its local part
  (partnerships/collab/marketing/pr highest, personal-name next, generic mid, support/care low, careers/hr/legal/grievance lowest).
  `db.best_contacts(conn, lead_id)` returns a lead's emails best-first. Existing rows are backfilled on connect.
- JS/blocked fallback: if a plain fetch gets 401/403/429/503, or the homepage is an empty JS shell (<250 chars of text or <3 links),
  the lead is retried in headless Chromium with the same honest UA, robots.txt, SSRF checks and per-host rate limit (no stealth).
- Firmographics: `leads.founded_year, employees, hq_city, linkedin_company_url, tech (JSON list), has_ecommerce, platform,
  last_enriched_at`. Wikidata (P571, P1128, P159, P112, P169, P4264) via cheap POST `VALUES` batches of 40 QIDs, 2 s apart; tech and
  platform from HTML + response headers during every crawl (Shopify, WooCommerce, Magento, GA4, GTM, Meta Pixel, Razorpay, Shiprocket,
  Klaviyo, WhatsApp widgets, Judge.me, CleverTap, ...). Wikidata only covers leads that came from Wikidata.
- People: table `people` (name, title, seniority, department, linkedin_url, email, email_status, email_confidence, source, source_url).
  Sources: Wikidata founder/CEO, JSON-LD Person/founder on the brand's own pages, conservative name+title heuristics on about/team/press
  pages. Names must be 2-4 capitalised tokens, not stopwords, not the brand. LinkedIn `/in/` URLs are stored only when linked from the
  brand's own site (or Wikidata) and never fetched.
- Email finder: learns the domain pattern (first, first.last, firstlast, f.last, flast, first_last, last) from personal-looking emails on
  that domain; with a pattern the guess gets confidence 70-90, otherwise a blind `first@domain` gets 35. Needs domain MX. Statuses:
  `found` (an email on the site matches the person), `pattern_guess`, `verified`, `catch_all_guess`, `none`.
- SMTP verification (`leadagent/smtpverify.py`, disabled by default; `smtp_verify.enabled` in config.yaml or `--yes`): MX lookup, connect
  to the lowest-preference MX on port 25, `EHLO`, `MAIL FROM:<>`, `RCPT TO`, then `QUIT`. DATA is never sent. A random address probes for
  catch-all domains first. Limits: 1 connection per domain pass, 5 RCPTs per connection, 2 s between connections, 3 workers, stop on
  421/blocks, 500 checks/day, results cached 30 days (`smtp_status`, `smtp_code`, `smtp_checked_at` on `contacts` and `people`).
  Many providers block/greylist port 25 probes from residential IPs; those come back `unknown`.

Tests: `.\.venv\Scripts\python.exe -m unittest tests.test_intel tests.test_extract tests.test_instagram` (SMTP tests use a local stub server only).

## Instagram setup (optional)
Uses the official Graph API Business Discovery endpoint. You need:
1. An Instagram **Business or Creator** account connected to a Facebook Page (this is the *querying* account).
2. A Meta developer app (developers.facebook.com) with the Instagram Graph API; permissions `instagram_basic`,
   `pages_show_list`, `pages_read_engagement` (Advanced Access via App Review if the app is used beyond its own roles).
3. A long-lived access token (Graph API Explorer -> exchange for long-lived) and that account's Instagram user id.
4. Set env vars: `$env:IG_USER_ID="..."; $env:IG_ACCESS_TOKEN="..."`.
Only Business/Creator target accounts can be looked up; others are marked `not_business`. Without the vars the
command prints a skip message and does nothing. Calls are spaced ~20s and back off at >80% API usage.
Usernames come from `--file` (one username or profile URL per line) plus every Instagram handle already in the DB.

## Optional AI
Set `ANTHROPIC_API_KEY` to have `enrich` classify brands with Claude Haiku (`claude-haiku-5-5`). Only leads that
pass the free rule-based filter (score >= 30) are sent; 20+ leads go through the Message Batches API (async, cheaper),
fewer use plain synchronous calls.

## Other checks (run inside `enrich`)
- Emails: syntax check + cached MX lookup per domain (DNS only, never SMTP) -> `valid` / `mx_ok` columns.
- Possible duplicates (similar name + same city, rapidfuzz >= 92) land in `possible_duplicates`, shown at
  `/duplicates` for review. Leads are never merged on name.
- Structured data (JSON-LD/microdata via extruct) contacts/socials are stored with source `jsonld`.

## Notes
Crawler: robots.txt respected, >=1s per domain, UA `LeadAgentBot/0.1`, private/loopback/reserved IPs rejected
(checked on every redirect, max 5). All SQL is in `leadagent/db.py` (swap there for Postgres).

## Reacher email verifier (optional, self-hosted)
[Reacher](https://github.com/reacherhq/check-if-email-exists) (`reacherhq/backend`, MIT license at the time of writing; re-check the
repo's LICENSE before commercial use) is an open-source SMTP mailbox checker. Start it bound to localhost only:
`docker compose -f docker/reacher/docker-compose.yml up -d` (stop: `... down`). Then in `config.yaml`:
```yaml
email_verify: {backend: reacher, reacher_url: http://127.0.0.1:8080}   # default backend: builtin
smtp_verify: {enabled: true}                                           # still required (off by default)
```
`verify-emails` then calls `POST /v0/check_email` per address (`leadagent/reacher.py`). Mapping: `safe`->`valid`, `invalid`->`invalid`,
`risky`+catch-all->`catch_all`, `risky`->`risky`, else `unknown`; stored in the same `smtp_status/smtp_code/smtp_checked_at` columns plus
`verify_source` (`reacher` or `builtin`). Same daily cap, same 30-day cache, same off-by-default gate. **Caution:** Reacher still opens
port-25 connections to recipients' mail servers from this machine (RCPT only, no mail sent), so the same caution applies: residential
IPs get blocked/greylisted, and a bad sender reputation hurts. Reacher is unreachable -> results are `unknown` (the Agents page shows
the backend and whether Reacher is reachable).

## Scrapy crawl engine (optional)
`crawl --engine scrapy` (default `builtin`; also an Engine option on the Website reader agent) runs the same crawl on Scrapy
(`leadagent/scrapy_engine/`), reusing the crawler's page selection and `extract.py`/db writers. Same rules: `ROBOTSTXT_OBEY`, AutoThrottle,
`DOWNLOAD_DELAY = min_delay_seconds`, 1 request per domain at a time, `limits.concurrency` overall, honest UA, `net.check_url`
SSRF/never-fetch checks on every request and redirect (downloader middleware), size/timeout limits, 1 retry, no proxies. Differences:
no headless-Chromium fallback (blocked/JS-only sites just fail; use the builtin or `--retry-failed`), oversized pages are skipped
instead of truncated. `crawl --recrawl --limit N` re-crawls already-crawled leads (contacts/people are de-duplicated by the DB).
Benchmark (40 leads, recrawl, same machine): builtin 27 leads/min, ~129 pages/min; scrapy 69 leads/min, ~319 pages/min; same contacts.

## One-click pipeline, presets and scheduler
`python -m leadagent pipeline --steps a,b,c [options]` runs the chosen steps **always in this fixed order**, each as its own phase with a
log header (`=== [3/9] crawl (Read websites) OK 12.3s | +5 crawled ===`), per-step timing and a before/after stats delta. A failing step is
recorded and the run continues unless `--stop-on-error` (exit code 1 if any step failed). Steps (`leadagent/pipeline.py`):
`discover_wikidata, discover_csv, discover_commoncrawl, ai_brand_check, crawl, retry_failed, company, people, ai_score, verify_emails,
instagram, recrawl_old`. Options: `--engine scrapy|builtin`, `--cc-candidates N`, `--tld in,com|in|com`, `--ai-limit N`,
`--crawl-limit N` (leads per crawl/retry/company/people/recrawl step), `--verify-limit N`, `--no-guesses`, `--verify-backend builtin|reacher`,
`--recrawl-days N`. `instagram` is skipped (with a note) when `IG_USER_ID`/`IG_ACCESS_TOKEN` are missing; `verify_emails` is skipped
when email verification is off.

Presets (Agents page -> Run pipeline): **Full (recommended)** = discover_wikidata, discover_csv, discover_commoncrawl(500), ai_brand_check,
crawl(scrapy), retry_failed, company, people, ai_score(100); **Quick refresh** = crawl, company, people, ai_score; **Discovery only**;
**Custom**. Email verification and Instagram are off by default. The same page runs it as the `pipeline` job (strict whitelist of steps
and bounded options, one pipeline at a time, Stop kills the whole process tree, live per-step progress).

**Email verification toggle.** Stored in the DB (`settings` table: `email_verify_enabled`, `email_verify_backend` = builtin|reacher),
defaulting to `smtp_verify.enabled` / `email_verify.backend` in config.yaml. Every gate (`verify-emails`, the `verify_emails` agent,
the pipeline step) reads this setting. API: `GET/PUT /api/settings`. Turning it on in the UI asks for confirmation (port 25 from your
connection, 500/day cap, never from your outreach sending IP) and shows whether Reacher is reachable.

**Scheduler.** The Schedules card creates `hourly` / `daily` / `weekly` runs (local time; hourly uses the minutes of the time, weekly a
weekday) of any step selection. A background thread in the web server checks every 30 s and starts due schedules through the same job
runner; if a pipeline is already running the run is skipped and recorded. A DB lock row (heartbeat, 90 s expiry) lets only one server
instance tick, and each run is claimed with a compare-and-set on `next_run_at`, so nothing fires twice. Schedules only run while the
backend is running (a missed run fires once on the next start). API: `GET/POST /api/schedules`, `PATCH/DELETE /api/schedules/{id}`,
`POST /api/schedules/{id}/run-now`. Set `LEADAGENT_NO_SCHEDULER=1` to disable the thread. Tests: `python -m unittest tests.test_pipeline`.
