# CollabAdda Lead Automation — Master Plan

Internal tool for **CollabAdda** (influencer marketing & creative production agency, India).
Goal: find brands that could buy influencer marketing, collect their public contact data, keep it clean in one dashboard — later add messaging & follow-ups.

**Target leads:** D2C brands, beauty / skincare / personal care, fashion / apparel, food & beverage, consumer electronics, fintech. India first, other countries later.
**Target size:** 50,000 leads.

---

## How to run (local)

Open two PowerShell windows.

1. Backend (data + agents), from `lead-agent\`:
   ```powershell
   .\.venv\Scripts\python.exe -m leadagent serve
   ```
2. Dashboard, from `dashboard\`:
   ```powershell
   npm.cmd run dev
   ```
3. Open http://localhost:3000 → **Agents** tab to run agents, other tabs to see data.

Command-line (same agents, from `lead-agent\`):
```powershell
.\.venv\Scripts\python.exe -m leadagent run --limit 300      # full pipeline: discover -> crawl -> score
.\.venv\Scripts\python.exe -m leadagent discover --source wikidata --limit 300
.\.venv\Scripts\python.exe -m leadagent discover --source csv  # reads data\seeds\*.csv
.\.venv\Scripts\python.exe -m leadagent crawl --limit 300
.\.venv\Scripts\python.exe -m leadagent enrich
.\.venv\Scripts\python.exe -m leadagent instagram --limit 50  # needs IG token
.\.venv\Scripts\python.exe -m leadagent stats
```

## The agents
| # | Agent | What it does | Status |
|---|---|---|---|
| 1 | Discovery | Finds brands from Wikidata, CSV lists, OpenStreetMap | Working |
| 2 | Website reader | Visits each brand site, pulls emails, phones, socials, address | Working |
| 3 | Scoring | Free rule-based score; AI score + summary if Anthropic key set | Rule-based working, AI untested |
| 4 | Instagram | Official Meta API lookup of business profiles, bio + link-in-bio contacts | Built, needs Meta token |
| — | Pipeline | Runs 1 → 2 → 3 (→ 4) in order | Working |

---

## Ground rules (never break)
- No bans: no login-based scraping of Instagram / LinkedIn, no proxy rotation, no CAPTCHA bypass.
- Use official APIs (Meta Graph API, WhatsApp Business Platform) and free, legal public data only.
- Respect robots.txt and rate limits on every website.
- Every contact saved with its **source link** (where we found it).
- Cost as close to zero as possible. Free + open-source tools.
- Build simple first, test with a small batch, then scale.
- Dashboard: light, clean, editorial (CollabAdda brand). No animations, no AI-slop styling.
- Work style: thinking/planning on strong model, building via cheaper subagents.

---

## Phase 1 — Data collection agent ✅ mostly done
Folder: `lead-agent/` (backend) + `dashboard/` (frontend)

- [x] **Sources**
  - [x] Wikidata (brand name, website, Instagram, LinkedIn, Facebook, YouTube) — ~200 Indian consumer brands
  - [x] OpenStreetMap (off by default)
  - [x] CSV / text lists we paste in
- [x] **Website reader** — homepage + up to 7 pages
  - [x] Emails, phone numbers (Indian format), address
  - [x] Instagram / LinkedIn / Facebook / YouTube / X / WhatsApp links
  - [x] Hidden company data in page code (JSON-LD via extruct)
  - [x] robots.txt, per-site rate limit, SSRF protection
- [ ] **Instagram (official Meta API — Business Discovery)**
  - [x] Code: profile lookup, bio contacts, link-in-bio pages, website crawl
  - [ ] Meta token set up and tested live
- [x] **Clean-up**
  - [x] One record per brand website (tldextract)
  - [x] Flag similar names in same city for review (rapidfuzz)
  - [x] Email check: valid format + domain can receive mail
- [x] **Scoring**
  - [x] Free rule-based score
  - [x] AI score + summary + pitch (Gemini free tier)
- [x] **Dashboard** — Overview, Leads, Lead detail, Instagram, LinkedIn & Socials, Industries & Geography, Sources & Pipeline, Data quality, Duplicates, CSV export
- [x] **Agents page** — run / stop agents, live logs, upload seed lists
- [x] **Test** — 204 leads: 66% email, 61% phone, 75% Instagram, 54% LinkedIn, 87% sites read OK

### Next small improvements
- [x] Rank emails: partnerships@ / marketing@ / collab@ first, careers@ / grievance@ last
- [x] JS-heavy sites fallback (Playwright) — 3 of 26 recovered, rest dead/blocked

### Setup needed from us
- [ ] Instagram: CollabAdda IG → Professional account + linked Facebook Page
- [ ] Free app on developers.facebook.com → IG_USER_ID + IG_ACCESS_TOKEN
- [x] Gemini key for AI scoring (temporary test key — replace later)

---

## Phase 2 — More data, better data
- [x] Common Crawl as a source (free monthly copy of the internet → thousands of Indian D2C / Shopify brand sites)
- [ ] More public directories / startup lists (only legal, ToS-safe ones)
- [ ] Targeted search mode ("skincare brands in Mumbai") + random discovery mode
- [x] JS-heavy websites fallback (Playwright)
- [x] Re-check old leads (recrawl command + agent; auto-schedule later)
- [ ] Scale to 5,000 → 10,000 leads

## Phase 3 — Apollo-style company + people intelligence (MUST finish before Phase 4)
- [x] Decision makers per brand (founder, CEO, CMO, marketing/brand/growth/partnerships heads) from brand websites + Wikidata
- [x] Email finder: learn each company's email pattern, guess + confidence, MX check (no SMTP probing)
- [x] Best-contact ranking (partnerships@/marketing@ first, careers@/grievance@ last)
- [x] Company profile: founded year, employees, HQ, platform (Shopify etc.), tech stack (Meta Pixel, GA, Razorpay, Klaviyo, WhatsApp widgets…)
- [x] People search page with filters (title, seniority, department, industry, city, tech, has email) + saved lists + export
- [ ] Optional free credits: Hunter / Snov (50/month each) only for top leads
- [x] LinkedIn: store company + people LinkedIn links found on brand sites; human-assisted outreach queue (no bots — LinkedIn bans automation)

## Phase 4 — Dashboard upgrades
- [ ] Employee logins + assign leads to employees
- [ ] Lead status (new / contacted / interested / converted / not interested)
- [ ] Notes per lead

## Phase 5 — Messaging & follow-ups
- [ ] WhatsApp: check if shared number can use Meta's official "coexistence" setup. Otherwise separate number.
- [ ] WhatsApp Business Platform: approved templates, opt-out handling (Meta charges per marketing message)
- [ ] Instagram DMs via official API where allowed
- [ ] AI-written personalized messages, approved by employee before sending
- [ ] Auto follow-ups, stop on reply or "stop"
- [ ] Do-not-contact list
- [ ] Small batches, grow slowly (bulk cold messaging = ban risk)

## Phase 6 — Scale & deploy
- [ ] Cheap cloud server (4 vCPU / 8 GB) with Docker, runs 24/7
- [ ] SQLite → PostgreSQL when needed
- [ ] Monitoring + auto-restart
- [ ] Reach 50,000+ leads

---

## Tech stack
| Part | Tool |
|---|---|
| Backend | Python 3.14, FastAPI |
| Fetching websites | httpx (async) + robots.txt |
| Reading pages | selectolax, extruct (JSON-LD) |
| Phones / emails | phonenumbers, email-validator + dnspython |
| Duplicates | tldextract, rapidfuzz |
| Database | SQLite now → PostgreSQL later |
| Dashboard | Next.js 16, Tailwind 4, Recharts, TanStack Table |
| AI | Claude Haiku (batch API), optional |
| Instagram | Meta Graph API — Business Discovery |
| Later | Playwright, Common Crawl, Docker |

---

## Status snapshot (2026-12-05)
- Also built: SMTP email verification (built, OFF, never run live), do-not-contact list, `forget` command, saved lists, safety review (see SECURITY.md).
- Phase 2 discovery: ~75% precision, 1–2% qualify rate, ~250 sites/min; unsure sites go to Gemini.
- Waiting on us: Meta token (Instagram), decide when to switch on email verification.
- Next: scale runs toward 5k–10k leads, then Phase 4 (team), 5 (messaging), 6 (cloud).
