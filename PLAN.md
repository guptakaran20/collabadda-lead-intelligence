# CollabAdda Lead Automation — Master Plan

Internal tool for **CollabAdda** (influencer marketing & creative production agency, India).
Goal: one agency OS — find brands that could buy influencer marketing, run them through a deal pipeline, keep a creator database, run campaigns end to end, and message brands and creators (human-approved) from one dashboard.

**Target leads:** D2C brands, beauty / skincare / personal care, fashion / apparel, food & beverage, consumer electronics, fintech. India first, other countries later.
**Target size:** 50,000 leads.
**Repo:** https://github.com/guptakaran20/collabadda-lead-intelligence (public; data and keys are never committed)

---

## Where we are (2026-12-09)

| Phase | What | Status |
|---|---|---|
| 1 | Data collection agent + dashboard | ✅ Done (Instagram waits on Meta token) |
| 2 | More / better data, automation | 🟡 Mostly done — scaling runs left |
| 3 | Apollo-style company + people intelligence | ✅ Done (paid credits skipped on purpose) |
| — | Repo, CI, Docker | ✅ Done |
| 4 | Team logins, brand deal pipeline, notes | ✅ Built |
| 4b | Creators database + campaigns (agency core) | ✅ Built |
| 5 | WhatsApp / email messaging, approvals, follow-ups | ✅ Built — live sending needs Meta / SMTP keys |
| 6 | Backups, health, auth hardening | ✅ Built — cloud deploy + Postgres left |

**Current data:** 219 leads · 69% email · 65% phone · 75% Instagram link · 54% LinkedIn link · 85% sites read OK · 133 decision makers at 82 brands · company profile on 188 leads · Common Crawl queue ~104k candidates (322 checked, 15 qualified).

**Needs us (not code):**
- [ ] Meta token for Instagram (IG_USER_ID + IG_ACCESS_TOKEN)
- [ ] Replace the temporary Gemini test key with our own
- [ ] Decide when to switch on email verification (Agents page toggle; uses port 25 from our IP, 500/day cap)
- [ ] Docker Desktop not starting on this PC (Docker setup itself is verified on GitHub CI)
- [ ] Create the first admin login (dashboard → Team) — until then the app stays in open localhost mode
- [ ] WhatsApp: Meta app + number + approved templates (steps below), then `.env` WA_* keys
- [ ] Email: SMTP account for the sending domain (SPF / DKIM / DMARC set up), then `.env` SMTP_* keys
- [ ] YouTube Data API key for creator stats (free)
- [ ] A public HTTPS address for the WhatsApp webhook (Cloudflare Tunnel / cloud server) — needed for replies to arrive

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
- No bans: no login-based scraping of Instagram, no proxy rotation, no CAPTCHA bypass, no fake accounts, no account rotation, no stealth.
- One exception, approved by us on purpose: the opt-in **LinkedIn profile reader** for profile URLs we already have — ONE real account we choose, capped (50/day default, 150 max, ~20 s apart), stops on any block. Against LinkedIn's terms; that account can be restricted.
- Messaging: nothing is sent without a person approving it; daily caps; do-not-contact + opt-out (STOP) always win; tests never send.
- Use official APIs (Meta Graph API, WhatsApp Business Platform) and free, legal public data only.
- Respect robots.txt and rate limits on every website.
- Every contact saved with its **source link** (where we found it).
- Cost as close to zero as possible. Free + open-source tools. No paid data providers (Apollo, Hunter, Snov…).
- Email verification stays OFF until we decide; never sends email (RCPT only).
- Keys only in `.env`, lead data only in `lead-agent/data/` — both git-ignored, never published.
- App is localhost-only — never expose ports 3000 / 8000 directly. Team logins exist now, but going online still needs HTTPS + a tunnel/VPN. Only `/api/webhooks/*` may be public, and it checks Meta's signature.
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
- [x] Pin Python dependency versions (`requirements.lock`)
- [ ] Major upgrades later, by hand: TypeScript 7, react-table 9

## Phase 3b — Influencer-manager targeting ✅
- [x] "influencer" department (influencer / creator / collab / ambassador / affiliate / community / social media) + `persona_score` on people; people lists sorted by it
- [x] Email roles: collab 96 > partnerships 95 > marketing 92; outside PR/agency addresses tagged `agency` (50)
- [x] Hot lead: brand already runs influencer tooling (Shopify Collabs, Wishlink, Hypd, Winkl, Plixxo, Grin, Upfluence…) or has /collab /ambassador /affiliate pages → `hot_lead`, +15 rule score, `hot=1` filter
- [x] Opt-in people lookup via official search APIs (Google Programmable Search / Brave, free tiers) — reads search JSON only, never opens LinkedIn; pipeline step "Influencer managers (search API)"
- [ ] Get a search API key and run it on hot leads first

## Phase 4 — Team & CRM ✅
- [x] Team logins (scrypt-hashed passwords, HttpOnly session cookie, login throttling); admin / member roles; first admin created from the dashboard
- [x] Brand deal pipeline (Kanban): new → contacted → replied → meeting → proposal sent → negotiation → won / lost
- [x] Owner per brand, deal value (₹), next action + date (overdue shows on Today), lost reason
- [x] Notes + activity timeline per brand
- [x] "Today" home: what needs you, pipeline value, won this month, campaigns in flight, hot brands
- [x] Ctrl+K global search across brands, people, creators, campaigns

## Phase 4b — Creators & campaigns ✅ (agency core)
- [x] Creator database: Instagram / YouTube handles, followers, ER, niche, tier (nano → mega), city, language, rates, contact, flags (low ER, fake-follower signals)
- [x] CSV import / export, filters, saved by hand or bulk
- [x] Stats refresh via official APIs only: YouTube Data API v3 (free quota, capped) and Instagram Business Discovery
- [x] Campaigns: brand, objective, budget, dates, target niches / tiers, brief, default deliverables; edit form
- [x] Creator pipeline per campaign (drag-and-drop board): shortlisted → contacted → negotiating → confirmed → content submitted → approved → live → paid (or dropped)
- [x] Fees, deliverables, content due dates, post links + metrics → campaign report (views, ER, CPV, CPE), CSV export
- [x] AI: suggest matching creators, draft brand proposal, draft creator outreach — all drafts, queue for approval
- [x] Discover creators: YouTube Data API search by niche / language / min subscribers (101 units a search, same daily cap), review and add
- [x] Content calendar: content due dates (overdue flagged), campaign start / end, brand follow-ups
- [x] Creator payouts: fees due / paid, invoice no / date / payment ref, mark paid, CSV (no tax maths)
- [x] Printable brand report per campaign (Save as PDF)
- [ ] Instagram creator discovery via official hashtag search (needs Meta token)
- [ ] Contracts per creator

## Phase 5 — Messaging & follow-ups ✅ (live sending waits on keys)
- [x] WhatsApp Cloud API channel: templates (synced from Meta), free text inside the 24 h window, delivery / read status
- [x] Email channel over SMTP with List-Unsubscribe header
- [x] Approve & send queue: drafts → approve (one or bulk) → send in small batches under daily caps (WA 50, email 100)
- [x] Inbox: conversations with brands / people / creators, unread + needs-reply filters, "Message" buttons on brand pages
- [x] Webhook `/api/webhooks/whatsapp`: verify challenge + X-Hub-Signature-256 HMAC; replies + status updates
- [x] Opt-out: STOP / unsubscribe → do-not-contact; suppressed contacts can't even get a draft
- [x] Follow-up sequences: steps with delays, stop on reply / opt-out, each step becomes a draft for approval
- [x] AI-written drafts (Gemini / Anthropic / Ollama), never auto-sent
- [ ] WhatsApp: check Meta "coexistence" for the shared number, else a separate number
- [ ] Instagram DMs via official API where allowed

### Meta / WhatsApp setup (one time, by us)
1. developers.facebook.com → Create app → type **Business** → add **WhatsApp**.
2. Business Manager → verify the business; add a phone number (not one already on the WhatsApp app, unless using coexistence).
3. Create a **System user** with a permanent token (`whatsapp_business_messaging`, `whatsapp_business_management`) → `WA_ACCESS_TOKEN`.
4. Copy the phone number id → `WA_PHONE_NUMBER_ID`, the WhatsApp Business Account id → `WA_WABA_ID`, app secret → `WA_APP_SECRET`.
5. Create message templates in WhatsApp Manager (marketing: intro + follow-up; utility: meeting reminder) and wait for approval → dashboard **Approve & send → Sync templates**.
6. Webhook: public HTTPS URL `https://<host>/api/webhooks/whatsapp`, verify token = `WA_VERIFY_TOKEN`, subscribe to `messages`.
7. Start at ≤ 50/day; Meta raises the limit as quality stays high.

## Phase 6 — Scale & deploy 🟡
- [x] Docker images (built + smoke-tested in CI), container HEALTHCHECK on `/api/health`
- [x] Health endpoint + `leadagent health` (DB, disk, last backup)
- [x] Backups: SQLite online backup, integrity-checked, daily automatic, keep 14 (`leadagent backup`, dashboard)
- [x] Team logins + session guard (DNS-rebinding host check + CSRF header stay on)
- [ ] Cheap cloud server (4 vCPU / 8 GB) running 24/7 behind HTTPS (Caddy) + Cloudflare Tunnel / VPN
- [ ] Off-site copy of backups (e.g. rclone to Google Drive / R2)
- [ ] Fix the low-severity crawler DNS-rebinding issue (SECURITY.md 4d) before going online
- [ ] SQLite → PostgreSQL when several people use it at once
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
| Dashboard | Next.js 16 (Turbopack), React 19 view transitions, Tailwind 4, motion, TanStack Table, recharts, lucide |
| Messaging | WhatsApp Cloud API (Graph v23), SMTP |
| Creators | YouTube Data API v3, Instagram Business Discovery |
| Auth | scrypt password hashes, HttpOnly session cookie |
| Ops | Docker Compose, GitHub Actions, Dependabot, gitleaks |
