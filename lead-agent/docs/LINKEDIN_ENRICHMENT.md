# LinkedIn URL -> full person details: feasibility report (Dec 2026)

Client ask: "We have LinkedIn profile URLs. Get each person's past experience, contact details and other info."

## Short answer
Yes, it is possible, but **not from LinkedIn itself**. It is done through paid third-party data providers.
- Work history, education, skills, current role: **~80-95% of public profiles**, cheap (fractions of a rupee to a few rupees per profile).
- Work email: **~40-70% hit rate**, ~1 credit each.
- Personal mobile number: **~20-50% hit rate in India**, the most expensive field (5-10x an email).
- Anything the person hid (private profile, contact info visible only to connections): **not reliably available anywhere**.

## Path 1 - Official LinkedIn API: NO
- LinkedIn has no public API that takes someone else's profile URL and returns their data.
- "Sign In with LinkedIn" returns only the logged-in user's own name/email/photo.
- Partner APIs (Sales Navigator SNAP, Talent, Marketing) are invite-only, enterprise, and still don't give bulk profile export or contact info.
- Sales Navigator (~$100/month/seat) lets a human *view* profiles and filter, not export.

## Path 2 - Scrape linkedin.com ourselves: DON'T
- Logged-in scraping breaks LinkedIn's User Agreement; accounts get restricted fast, and LinkedIn sues.
- Proxycurl (the most popular "LinkedIn URL -> JSON" API) was sued by LinkedIn in Jan 2025 and shut down on 4 July 2025.
- Contact info (email/phone) isn't on the public profile anyway, so scraping doesn't solve the main ask.

## Path 3 - Data providers (the realistic route)
| Need | Providers | Notes |
|---|---|---|
| Profile: experience, education, skills | Bright Data LinkedIn Scraper API / datasets, People Data Labs, Coresignal, Apify actors, Edges, Crustdata | Bright Data: URL in -> 50+ fields JSON, ~$0.75-1.50 per 1,000 records; returns public fields only, no email |
| Work email | Apollo, Lusha, ContactOut, Hunter, FullEnrich, Kaspr, Wiza | Lusha: 1 credit/email, 5/phone; FullEnrich: 1/email, 10/mobile |
| Mobile number | Lusha, Kaspr, ContactOut, FullEnrich (waterfall), Apollo | Expensive, lower coverage in India |
| Free/zero-cost fallback | What we already have: company website crawl + email pattern guess + SMTP verify (Reacher) | Works for work emails only, no LinkedIn needed |

Recommended combo for this project:
1. **Bright Data LinkedIn Profile API** (Bright Data plugin is already installed here) -> experience, education, current company.
2. Feed name + company domain into our existing `emailfinder` + `smtpverify` -> free work email.
3. Only for high-value leads, call **one** paid contact provider (Lusha / Kaspr / FullEnrich) for mobile + backup email.

Rough cost for 1,000 profiles: profile data ~$1-2, emails via own finder ~free, phones via paid provider ~$50-200 depending on plan.

## Legal / risk notes (tell the client)
- Third-party providers still source a lot of data by scraping; the ToS/lawsuit risk sits with them, but choose ones with a compliance page (GDPR/DPDP) and opt-out process.
- India DPDP Act 2023 (Rules notified 13 Nov 2025): data the person themselves made public is largely exempt, but contact details bought from a provider are not "made public by the person" - use them only for relevant B2B outreach, keep an opt-out / DNC list (we already have one), and delete on request.
- WhatsApp outreach to numbers obtained this way must still follow WhatsApp Business policy (opt-in for business-initiated messages), or the number gets banned.
- Don't promise 100% coverage: private profiles and hidden contacts can't be filled.

## Next step if client approves
Add an opt-in `linkedin-enrich` command: input CSV of LinkedIn URLs -> Bright Data profile fetch -> our email finder -> optional paid phone lookup with a daily cap, same pattern as `people-search`.

## Sources
- Proxycurl shutdown: https://linkedapi.io/guides/proxycurl-alternatives , https://www.cleanlist.ai/alternatives/proxycurl
- Bright Data LinkedIn API: https://docs.brightdata.com/datasets/scrapers/linkedin/introduction , https://apiserpent.com/blog/brightdata-linkedin-pricing-explained
- Enrichment pricing: https://bitscale.ai/blogs/data-enrichment-api , https://reply.io/blog/best-contact-enrichment-apis/ , https://www.kaspr.io/pricing
- DPDP Rules 2025: https://pib.gov.in/PressReleasePage.aspx?PRID=2190655 , https://theleaflet.in/explainer/indias-new-digital-personal-data-protection-rules-2025-a-detailed-reading
