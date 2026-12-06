"""Classify an email by its local part into a role + 0-100 outreach priority (Apollo-style "best contact")."""
import re

ROLES = ["partnerships", "marketing", "collab", "pr", "press", "sales", "hello", "info", "contact", "support",
         "care", "careers", "hr", "grievance", "legal", "privacy", "personal", "other"]

PRIORITY = {"partnerships": 95, "collab": 94, "marketing": 92, "pr": 90, "press": 85, "personal": 85, "sales": 70,
            "hello": 60, "contact": 58, "info": 55, "other": 40, "support": 35, "care": 32, "careers": 10,
            "hr": 10, "legal": 8, "privacy": 8, "grievance": 5}

# token -> role. Checked in this order (most specific / lowest value first so "hr.careers" is not "marketing").
_WORDS = [
    ("grievance", {"grievance", "grievances", "nodal", "nodalofficer", "complaint", "complaints", "redressal",
                   "grievanceofficer", "dpo"}),
    ("privacy", {"privacy", "dataprotection", "gdpr"}),
    ("legal", {"legal", "compliance", "law", "dmca", "copyright", "abuse"}),
    ("careers", {"career", "careers", "jobs", "job", "recruit", "recruitment", "recruiting", "hiring", "talent",
                 "internship", "internships", "apply"}),
    ("hr", {"hr", "humanresources", "people", "peopleops"}),
    ("partnerships", {"partner", "partners", "partnership", "partnerships", "alliances", "bd", "bizdev",
                      "businessdevelopment", "business", "affiliate", "affiliates", "brands", "brand"}),
    ("collab", {"collab", "collabs", "collaboration", "collaborations", "collaborate", "influencer", "influencers",
                "creator", "creators", "ugc", "ambassador", "ambassadors", "community"}),
    ("marketing", {"marketing", "growth", "digital", "social", "media", "campaigns", "advertising", "ads",
                   "promotions", "promo", "content", "seo"}),
    ("press", {"press", "pressroom", "newsroom", "journalist", "journalists", "editorial"}),
    ("pr", {"pr", "publicrelations", "communications", "comms", "corpcomm"}),
    ("sales", {"sales", "wholesale", "b2b", "bulk", "dealer", "dealers", "distributor", "distributors", "franchise",
               "corporate", "gifting", "export", "exports", "enquiry", "enquiries", "inquiry", "inquiries",
               "orders", "order", "retail", "trade", "reseller", "resellers", "procurement", "buy"}),
    ("care", {"care", "customercare", "wecare", "caring", "carecentre", "carecenter", "cc"}),
    ("support", {"support", "help", "helpdesk", "service", "services", "customer", "customers", "cs", "feedback",
                 "returns", "refund", "refunds", "tracking", "shipping", "ask", "queries", "query", "assist",
                 "customersupport", "customerservice", "cx", "complaints"}),
    ("hello", {"hello", "hi", "hey", "namaste", "hola", "team", "welcome", "greetings", "yo", "howdy"}),
    ("contact", {"contact", "contactus", "connect", "reach", "reachus", "getintouch", "talk", "write", "mail", "email"}),
    ("info", {"info", "information", "admin", "office", "enquire", "general", "mailbox", "webmaster", "postmaster",
              "hostmaster", "reception", "desk", "main", "email"}),
]
_OTHER = {"shop", "store", "billing", "accounts", "account", "finance", "payments", "payment", "invoice", "invoices",
          "tech", "dev", "it", "web", "website", "design", "ops", "operations", "logistics", "warehouse",
          "newsletter", "news", "updates", "notifications", "notify", "security", "investor", "investors", "ir",
          "founder", "founders", "ceo", "cto", "cmo", "coo", "cfo", "md", "director", "owner", "manager", "events",
          "event", "sample", "samples", "test", "demo", "store", "ecommerce", "online"}


def _tokens(local):
    return [t for t in re.split(r"[._\-+]+", local.lower()) if t]


def _role_of_word(w):
    for role, words in _WORDS:
        if w in words:
            return role
    return None


def classify_role(local, domain=None):
    """-> (role, priority). `local` may be a full address."""
    if "@" in local:
        local, domain = local.rsplit("@", 1)
    local = local.lower().strip()
    toks = _tokens(local)
    joined = "".join(toks)
    if not toks:
        return "other", PRIORITY["other"]
    # whole-local match first (e.g. "customercare", "contactus"), then any token, ordered by _WORDS specificity
    r = _role_of_word(joined)
    if r is None:
        hits = {x for x in (_role_of_word(t) for t in toks) if x}
        for role, _ in _WORDS:
            if role in hits:
                r = role
                break
    if r is None and any(t in _OTHER for t in toks) or joined in _OTHER:
        return "other", PRIORITY["other"]
    if r:
        return r, PRIORITY[r]
    if looks_personal(local, domain):
        return "personal", PRIORITY["personal"]
    return "other", PRIORITY["other"]


def _brandish(tok, domain):
    if not domain:
        return False
    label = domain.split(".")[0].lower()
    return tok == label or (len(tok) >= 4 and (label.startswith(tok) or tok.startswith(label)))


def looks_personal(local, domain=None):
    toks = _tokens(local)
    if re.search(r"\d{3,}", local) or not toks or len(toks) > 3:
        return False
    if not all(re.fullmatch(r"[a-z]+", t) for t in toks):
        return False
    if len(toks) == 1:
        t = toks[0]
        return 3 <= len(t) <= 14 and not _brandish(t, domain) and t not in _OTHER and _role_of_word(t) is None
    if any(_role_of_word(t) or t in _OTHER for t in toks):
        return False
    if any(_brandish(t, domain) for t in toks):
        return False
    # first.last / f.last / first_last (last >=2 letters; first may be an initial)
    return len(toks) == 2 and len(toks[1]) >= 2 and (len(toks[0]) >= 2 or len(toks[0]) == 1)


def best_contacts(conn, lead_id, limit=None):
    """Emails for a lead, best outreach target first. Drops syntactically invalid / SMTP-invalid addresses;
    addresses with no MX or catch-all/unknown SMTP result sort after verified ones within the same priority."""
    rows = conn.execute(
        "SELECT id, value, role, priority, valid, mx_ok, smtp_status, source, source_url FROM contacts "
        "WHERE lead_id=? AND type='email' AND COALESCE(valid,1)=1 AND COALESCE(smtp_status,'')!='invalid'",
        (lead_id,)).fetchall()

    def key(r):
        pen = (0 if r["smtp_status"] == "valid" else 0) + (-30 if r["mx_ok"] == 0 else 0)
        bonus = 5 if r["smtp_status"] == "valid" else 0
        return -((r["priority"] if r["priority"] is not None else 40) + pen + bonus)

    out = [dict(r) for r in sorted(rows, key=key)]
    return out[:limit] if limit else out
