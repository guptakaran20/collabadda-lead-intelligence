"""Common Crawl domain-level web-graph ranks: stream the gzip, keep wanted TLDs, stop early.
File is sorted by harmonic-centrality rank, so the first N matching rows are the top-N domains."""
import time
import zlib

import httpx

BASE = "https://data.commoncrawl.org/projects/hyperlinkgraph"


def ranks_url(release):
    return f"{BASE}/{release}/domain/{release}-domain-ranks.txt.gz"


def rev_to_domain(host_rev):
    return ".".join(reversed(host_rev.strip().split(".")))


def stream_top(release, tlds=("in",), top=50000, max_mb=1500, log=print):
    """Return ([(domain, rank)], stats). Stops when `top` rows kept or max_mb downloaded."""
    url = ranks_url(release)
    prefixes = tuple(t + "." for t in tlds)
    out, rows, got = [], 0, 0
    t0, last = time.time(), 0.0
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    tail = ""
    with httpx.stream("GET", url, timeout=60, follow_redirects=True) as r:
        r.raise_for_status()
        for chunk in r.iter_raw(1 << 20):
            got += len(chunk)
            lines = (tail + dec.decompress(chunk).decode("utf-8", "replace")).split("\n")
            tail = lines.pop()
            for ln in lines:
                if not ln or ln[0] == "#":
                    continue
                p = ln.split("\t")
                if len(p) < 5:
                    continue
                rows += 1
                if p[4].startswith(prefixes):
                    out.append((rev_to_domain(p[4]), int(p[0])))
            if len(out) >= top or got > max_mb * 1e6:
                break
            if time.time() - last > 10:
                last = time.time()
                log(f"  ... {got/1e6:.0f} MB, {rows:,} rows scanned, {len(out):,} kept")
    return out[:top], {"bytes": got, "rows_scanned": rows, "seconds": round(time.time() - t0, 1), "url": url}
