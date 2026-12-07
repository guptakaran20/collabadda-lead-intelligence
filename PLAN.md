# CollabAdda Lead Automation — Master Plan

Internal tool for **CollabAdda** (influencer marketing & creative production agency, India).
Goal: find brands that could buy influencer marketing, collect their public contact data and decision makers, keep it clean in one dashboard — later add messaging & follow-ups.

**Target leads:** D2C brands, beauty / skincare / personal care, fashion / apparel, food & beverage, consumer electronics, fintech. India first, other countries later.
**Target size:** 50,000 leads.
**Repo:** https://github.com/guptakaran20/collabadda-lead-intelligence (public; data and keys are never committed)

---

## Where we are (2026-12-06)

| Phase | What | Status |
|---|---|---|
| 1 | Data collection agent + dashboard | ✅ Done (Instagram waits on Meta token) |
| 2 | More / better data, automation | 🟡 Mostly done — scaling runs left |
| 3 | Apollo-style company + people intelligence | ✅ Done (paid credits skipped on purpose) |
| — | Repo, CI, Docker | ✅ Done |
| 4 | Team logins, lead status, notes | ⏸ Waiting |
| 5 | Messaging & follow-ups | ⏸ Waiting |
| 6 | Cloud deploy & scale to 50k | ⏸ Waiting (Docker part done) |

**Current data:** 219 leads · 69% email · 65% phone · 75% Instagram link · 54% LinkedIn link · 85% sites read OK · 133 decision makers at 82 brands · company profile on 188 leads · Common Crawl queue ~104k candidates (322 checked, 15 qualified).

**Needs us (not code):**
- [ ] Meta token for Instagram (IG_USER_ID + IG_ACCESS_TOKEN)
- [ ] Replace the temporary Gemini test key with our own
- [ ] Decide when to switch on email verification (Agents page toggle; uses port 25 from our IP, 500/day cap)
- [ ] Docker Desktop not starting on this PC (Docker setup itself is verified on GitHub CI)

---

## How to run

Full steps (Docker, Windows, macOS) are in `README.md`. Short version:

- **Docker:** `docker compose up -d --build` → http://localhost:3000
- **Windows, no Docker:** backend `lead-agent\.venv\Scripts\python.exe -m leadagent serve`, dashboard `npm.cmd run dev` in `dashboard\`
- **Daily use:** dashboard → **Agents → Run pipeline** (pick preset or steps) · **Schedules** for automatic runs

Command line (from `lead-agent\`):
```powershell
.\.venv\Scripts\python.exe -m leadagent pipeline --help      # one command, picked steps run in order
.\.venv\Scripts\python.exe -m leadagent stats
.\.venv\Scripts\python.exe -m leadagent.discovery status     # Common Crawl / Tranco queue
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## The agents
| Agent | What it does | Status |
|---|---|---|
| Pipeline | Runs any picked steps in fixed order, one click or on a schedule | Working |
| Discovery | Wikidata, brands CSV, OpenStreetMap (off), Common Crawl + Tranco qualifier | Working |
| AI brand check | Gemini decides unsure Common Crawl sites | Working |
| Website reader | Emails, phones, socials, address, JSON-LD; builtin or Scrapy engine | Working |
| Retry failed | Headless Chromium for JS-heavy / blocked sites | Working |
| Company profile | Founded, employees, HQ, platform, tech stack | Working |
| Decision makers | Founders / marketing heads from brand sites + Wikidata, email pattern guess | Working |
| Scoring | Free rule score always; Gemini / Anthropic / Ollama fit score + summary + pitch | Working |
| Email verification | Built-in SMTP RCPT or Reacher — OFF by default | Built, never run live |
| Instagram | Official Meta Business Discovery API | Built, needs token |
| Re-check old leads | Recrawls stale leads | Working |
| Scheduler | Hourly / daily / weekly pipeline runs while backend is up | Working |

---

## Ground rules (never break)
- No bans: no login-based scraping of Instagram / LinkedIn, no LinkedIn automation, no proxy rotation, no CAPTCHA bypass.
- Use official APIs (Meta Graph API, WhatsApp Business Platform) and free, legal public data only.
- Respect robots.txt and rate limits on every website.
- Every contact saved with its **source link** (where we found it).
- Cost as close to zero as possible. Free + open-source tools. No paid data providers (Apollo, Hunter, Snov…).
- Email verification stays OFF until we decide; never sends email (RCPT only).
- Keys only in `.env`, lead data only in `lead-agent/data/` — both git-ignored, never published.
- App is localhost-only (no login yet) — never expose ports 3000 / 8000 to the internet.
- Dashboard: Dribbble "Lumora" dark style with subtle animations, light theme toggle, no AI-slop styling.
- Work style: thinking/planning on strong model, building via cheaper subagents.

---

## Phase 1 — Data collection agent ✅
- [x] Sources: Wikidata, OpenStreetMap (off by default), CSV lists
- [x] Website reader: homepage + up to 7 pages; emails, Indian phones, address, socials, JSON-LD; robots.txt, per-site rate limit, SSRF protection
- [x] Clean-up: one record per website (tldextract), similar-name flags (rapidfuzz), email format + MX check
- [x] Scoring: free rules + AI score/summary/pitch (Gemini free tier)
- [x] Dashboard: Overview, Leads, Lead detail, Instagram, Socials, Geography, Pipeline, Quality, Duplicates, People, Lists, LinkedIn queue, Do-not-contact, Agents; CSV export
- [x] Email ranking: partnerships@ / marketing@ / collab@ first, careers@ / grievance@ last
- [x] Playwright fallback for JS-heavy sites
- [ ] Instagram: code done — **needs Meta token** to test live

## Phase 2 — More data, better data 🟡
- [x] Common Crawl source (~104k candidate domains queued) + Tranco list
- [x] Qualifier: India + store signals, unsure sites → Gemini
- [x] Scrapy engine (2.5× faster than builtin; builtin stays default because of Chromium fallback)
- [x] Crawl concurrency 10 → 30
- [x] Re-check old leads (recrawl)
- [x] One-click pipeline with presets (Full, Quick refresh, Discovery only, Custom)
- [x] Scheduler (hourly / daily / weekly) from the dashboard
- [x] Email-verify on/off switch from the dashboard (built-in or Reacher)
- [x] Qualifier: brands with no own store count when they link to marketplaces (Amazon/Nykaa/Myntra…) or Instagram + India signals
- [x] Browser retry for 403 / timeout sites (no bot-wall bypass — hard Cloudflare walls stay blocked)
- [x] `discovery recheck [--reason blocked|nostore|notindian] [--dry-run]` + full reject-bucket breakdown in `discovery status`
- [ ] Finish the Common Crawl queue (last run: 25,961 of 48,528 checked, 771 qualified ≈ 3%)
- [ ] Run the Gemini pass on `needs_ai` candidates regularly (pipeline step exists)
- [x] Brand-name lists → official website finder: Shark Tank India (Wikipedia /wiki/ pages, ~860 pitches) + Purplle brand sitemap (500); `brands fetch|resolve|status`, pipeline step "Brand lists". Live dry run: 36/60 names found (60%)
- [x] Checked & ruled out (robots/bot walls): Nykaa, Ajio, Meesho, Blinkit, Tira; Myntra disallows /brand/; Tata CLiQ / FirstCry have no brand list
- [ ] More brand-name lists (HealthKart top brands, Inc42 / YourStory D2C lists via `brands fetch --file`)
- [ ] Targeted search mode ("skincare brands in Mumbai")
- [ ] Re-score leads with the tuned AI prompt (fit scores clustered at 95 before)
- [ ] **Scale to 5,000 → 10,000 leads** (scheduled daily runs)

## Phase 3 — Apollo-style company + people intelligence ✅
- [x] Decision makers per brand (founder, CEO, CMO, marketing / brand / growth / partnerships heads)
- [x] Email finder: company email pattern, guess + confidence, MX check
- [x] Best-contact ranking
- [x] Company profile: founded, employees, HQ, platform, tech stack (Shopify, Meta Pixel, Razorpay, Klaviyo, WhatsApp widgets…)
- [x] People search with filters + saved lists + export
- [x] SMTP / Reacher mailbox verification (built, OFF)
- [x] LinkedIn: store links found on brand sites + human-assisted outreach queue (daily cap, no bots)
- [x] Do-not-contact list + `forget` command
- [~] Hunter / Snov free credits — skipped (paid route, our rule is free-only)
- [ ] Turn on email verification → move guessed people emails (123) to verified

## Engineering ✅
- [x] Public GitHub repo, commits in logical parts
- [x] `.env.example` with every setting explained
- [x] README: Docker, Windows, macOS run steps
- [x] Docker: backend + dashboard + optional Reacher (`docker compose up -d --build`), data in a volume, ports on 127.0.0.1
- [x] GitHub Actions CI: backend tests, dashboard typecheck + build, Docker build + smoke test, gitleaks secret scan
- [x] Dependabot: grouped minor/patch updates only
- [ ] Pin Python dependency versions
- [ ] Major upgrades later, by hand: TypeScript 7, react-table 9

## Phase 3b — Influencer-manager targeting ✅
- [x] "influencer" department (influencer / creator / collab / ambassador / affiliate / community / social media) + `persona_score` on people; people lists sorted by it
- [x] Email roles: collab 96 > partnerships 95 > marketing 92; outside PR/agency addresses tagged `agency` (50)
- [x] Hot lead: brand already runs influencer tooling (Shopify Collabs, Wishlink, Hypd, Winkl, Plixxo, Grin, Upfluence…) or has /collab /ambassador /affiliate pages → `hot_lead`, +15 rule score, `hot=1` filter
- [x] Opt-in people lookup via official search APIs (Google Programmable Search / Brave, free tiers) — reads search JSON only, never opens LinkedIn; pipeline step "Influencer managers (search API)"
- [ ] Get a search API key and run it on hot leads first

## Phase 4 — Team & CRM ⏸ (next after Phase 2 scaling)
- [ ] Employee logins (needed before any non-localhost use)
- [ ] Assign leads to employees
- [ ] Lead status (new / contacted / interested / converted / not interested)
- [ ] Notes per lead

## Phase 5 — Messaging & follow-ups ⏸
- [ ] WhatsApp: check Meta "coexistence" for the shared number, else a separate number
- [ ] WhatsApp Business Platform: approved templates, opt-out handling (Meta charges per marketing message)
- [ ] Instagram DMs via official API where allowed
- [ ] AI-written personalized messages, approved by an employee before sending
- [ ] Auto follow-ups, stop on reply or "stop"
- [x] Do-not-contact list (built in Phase 3)
- [ ] Small batches, grow slowly (bulk cold messaging = ban risk)

## Phase 6 — Scale & deploy ⏸
- [x] Docker images (built + smoke-tested in CI)
- [ ] Cheap cloud server (4 vCPU / 8 GB) running 24/7, behind login / VPN
- [ ] SQLite → PostgreSQL when needed
- [ ] Monitoring + auto-restart + backups
- [ ] Fix DNS-rebinding low-severity issue (see SECURITY.md) before going online
- [ ] Reach 50,000+ leads

---

## Tech stack
| Part | Tool |
|---|---|
| Backend | Python 3.14, FastAPI, SQLite (WAL) |
| Fetching | httpx async + robots.txt, Scrapy engine, Playwright Chromium fallback |
| Parsing | selectolax, extruct (JSON-LD) |
| Phones / emails | phonenumbers, email-validator + dnspython, SMTP RCPT / Reacher (off) |
| Duplicates | tldextract, rapidfuzz |
| Discovery | Wikidata SPARQL, Common Crawl web graph, Tranco, CSV |
| AI | Gemini free tier (default), Anthropic, Ollama (local) |
| Instagram | Meta Graph API — Business Discovery |
| Dashboard | Next.js 16, React 19, Tailwind 4, motion, TanStack Table, lucide |
| Ops | Docker Compose, GitHub Actions, Dependabot, gitleaks |
