# Phase 2: bulk brand discovery

    python -m leadagent.discovery commoncrawl --top 50000 --qualify 2000   # --random to sample instead of by rank
    python -m leadagent.discovery tranco --qualify 2000
    python -m leadagent.discovery qualify commoncrawl 5000 [--random]       # resume: only unchecked candidates
    python -m leadagent.discovery status

Settings: `discovery.yaml` (CC release folder, download cap, concurrency, per-domain delay).

## Pipeline
1. **Candidates.** Common Crawl *domain-level* web-graph ranks (`projects/hyperlinkgraph/<release>/domain/<release>-domain-ranks.txt.gz`,
   2.7 GB in full). The file is sorted by harmonic-centrality rank, so it is streamed and cut off once `--top` `.in` domains are
   kept (top 50k `.in` = ~180 MB, ~26 s). Gov/edu suffixes and known marketplaces/media are dropped at insert.
   Tranco: `top-1m.csv.zip` (~20 MB), `.in` only (~11k domains). Candidate lists are in `data/cache/` and the table
   `discovery_candidates(domain, source, rank, checked_at, qualified, platform, category, reason, lead_id)`.
2. **Qualification.** Homepage only via `net.Fetcher` (robots.txt, SSRF guard, redirects checked, 1 s per-domain delay, 20 domains in flight).
   `discovery.classify()` is a pure function: platform markers (Shopify/Woo/Magento/BigCommerce/Wix), ecommerce signals
   (add-to-cart, buy now, Rs/INR prices, Product JSON-LD, cart links), consumer keywords in title/meta/h1, and exclusions
   (gov/edu suffixes, marketplaces, news, banks, jobs, hosting/SaaS/B2B, gambling/adult). Redirects to a different domain are rejected.
   Qualified ones go through `dedupe.add_lead()` (status `new`, source `commoncrawl`/`tranco`, industry = category guess).
3. Resumable: every checked candidate is stamped, reruns only take `checked_at IS NULL`.

## Known limits
- Precision is moderate (~50% eyeballed): many small WooCommerce/Shopify sites are not consumer brands
  (`ecommerce/general` = platform signal but no consumer keyword). The existing crawler + AI categoriser should filter further.
- No `/products.json` probe (would double requests); `cdn.shopify.com` marker is used instead.
- Roughly half of top-ranked `.in` domains fail to fetch (dead DNS, 403, robots).
- `.com` Indian brands are not found (no country signal in rank files); only `.in` is filtered. Add TLDs in `discovery.yaml`
  (`commoncrawl.tlds`) at your own volume risk.

## Skipped: Common Crawl columnar index + DuckDB
Not implemented/tested. The cc-index parquet table is ~300 shards per crawl (hundreds of GB total); finding `/products.json`
or `cdn.shopify.com` also needs the WARC/page content, not just the URL index, so a small subset would give an unrepresentative
sample at substantial complexity. Revisit with `duckdb` httpfs filtering on `url_host_tld='in'` if needed.

## Update: stricter rules and .com support
- Qualified = consumer category keyword (title/meta/H1/nav/JSON-LD category) AND a store signal (Shopify/Woo/Magento/BigCommerce/Wix
  marker, Product JSON-LD, rupee price, add-to-cart). No more `ecommerce/general` class. Services/education/news/legal/coaching/
  apk/web-dev/SEO/agency/consultancy/real-estate/travel/hospital/clinic/spa words reject outright.
- Borderline (store without category, or 2+ category hits without store) is stored as `qualified=0, reason='needs_ai'`, not added as a lead.
  List them: `SELECT domain,platform,category FROM discovery_candidates WHERE reason='needs_ai'`.
- `--tld in,com`: non-.in domains also need Indian signals on the homepage (rupee/INR price, +91 phone, PIN code + Indian city/state,
  India in JSON-LD address, Razorpay/Cashfree/PayU/Shiprocket/GoKwik/PhonePe/Paytm). Top-ranked `.com` domains are mostly global sites, so
  yield is low; use `--random` and a large `--top` (e.g. `commoncrawl --tld com --top 60000`).

## Update: marketplace-only brands, browser fallback, recheck
- New relaxed rule (in addition to category + own store): category AND (outbound product/brand link on amazon.in, flipkart, nykaa, myntra,
  ajio, meesho, firstcry, tatacliq, blinkit, zepto, bigbasket, jiomart, instamart, purplle, amzn.to, OR an Instagram profile link
  AND (Indian payment/shipping signal OR `.in` domain)). Reason `brand (no own store): <cat> + marketplace|instagram`, platform
  `marketplace-only` / `brand-site`. Non-.in domains still need India signals; a lone category hit with no store/marketplace/instagram is rejected.
- `--browser` (qualify, commoncrawl; always on for recheck unless `--no-browser`): homepages that fail with http 403/429/503, timeout or
  ConnectError get one retry in headless Chromium (`browser.BrowserFetcher`: honest UA, robots.txt, rate limit, 3 pages at once).
  DNS and robots failures are never retried. Needs `playwright install chromium`, otherwise silently skipped.
- Re-evaluate old rejects (refetches; HTML isn't stored):

      python -m leadagent.discovery recheck --reason blocked|nostore|notindian|all --n 200 --random --dry-run
      python -m leadagent.discovery recheck --reason all --n 5000        # writes candidates + leads

  `--dry-run` writes nothing; it prints checked / newly qualified / by type / still-rejected-by-reason, so measure on ~200 first.
- `status` now prints reject buckets (dns dead, blocked, robots, no store, not indian, excluded keyword, needs_ai, other) and unchecked count.

## Brand-name lists (Shark Tank India, Purplle, file)
Common Crawl's generic domain list is only ~3% brands, so this source starts from lists of brand NAMES and finds each official site.
- **Sources**: Shark Tank India seasons 1-5 (Wikipedia `/wiki/Shark_Tank_India_season_N` HTML tables; name, product description, city; non-D2C
  pitches like apps/software/platforms are stored as `skipped`), Purplle brand sitemap (`/sitemap/products/product-brands.xml`, ~500 slugs,
  category beauty/skincare; brand pages themselves are never fetched), or `--file` (.txt one name per line, or .csv with `name` and optional
  `website,category,city,description`; a given website is verified instead of guessed).
- **robots notes**: Nykaa, Ajio, Meesho, Blinkit and Tira block bots and Myntra disallows `/brand/`, so they are not used. Wikipedia disallows
  `/w/` and `/api/`, so only normal `/wiki/` pages are read. All fetches go through `net.Fetcher` (robots.txt, per-host delay, honest UA).
- **Resolve**: guesses `name.in/.com/.co.in`, hyphenated, `<name>india.com`, `get/try<name>.com` (max 8), fetches homepages, and only creates a
  lead when the page is not parked, shows the brand name (title / og:site_name / h1 / description), has an India signal (`.in`, or Shark Tank
  source) and does not match the exclude words. Leads keep source `sharktank` / `purplle` / `brandfile` and the list page as source link.
- **Commands**:

      python -m leadagent brands fetch [sharktank|purplle|all] [--file names.csv]
      python -m leadagent brands resolve [--limit 200] [--search N] [--dry-run]
      python -m leadagent brands status

  Pipeline step `discover_brandlists` (option "Brand names", default 200) re-fetches the lists at most every 7 days, then resolves.
- **Tavily budget**: `--search N` runs ONE `"<name>" official website India` query per unresolved name (default 0 = off). It has its own counter
  (`brand_search_used:<date>`, cap `BRAND_SEARCH_DAILY_CAP`, default 10) but Tavily's free 1000 credits/month are shared with people-search
  (30/day), so keep it small.
