"""Email syntax (email-validator, no deliverability) + async MX lookup cached per domain. Never SMTP."""
import asyncio

import dns.asyncresolver
import dns.exception
import dns.resolver
from email_validator import EmailNotValidError, validate_email

from . import db


def syntax_ok(addr):
    try:
        validate_email(addr, check_deliverability=False)
        return True
    except EmailNotValidError:
        return False


async def _mx(resolver, domain, cache, sem):
    if domain in cache:
        return cache[domain]
    async with sem:
        try:
            ans = await resolver.resolve(domain, "MX")
            res = 1 if len(ans) else 0
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
            # RFC 5321: no MX -> falls back to A record; accept if domain resolves
            try:
                await resolver.resolve(domain, "A")
                res = 1
            except dns.exception.DNSException:
                res = 0
        except dns.exception.DNSException:
            res = None  # timeout/transient: leave unknown
    cache[domain] = res
    return res


async def _run(rows):
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 6
    cache, sem = {}, asyncio.Semaphore(20)
    domains = {r["value"].rsplit("@", 1)[-1] for r in rows if syntax_ok(r["value"])}
    await asyncio.gather(*(_mx(resolver, d, cache, sem) for d in domains))
    return cache


def run(conn):
    rows = db.emails_unchecked(conn)
    if not rows:
        return 0
    cache = asyncio.run(_run(rows))
    for r in rows:
        ok = syntax_ok(r["value"])
        mx = cache.get(r["value"].rsplit("@", 1)[-1]) if ok else 0
        db.set_email_check(conn, r["id"], 1 if ok else 0, mx)
    conn.commit()
    print(f"emailcheck: {len(rows)} emails checked ({len(cache)} domains)")
    return len(rows)
