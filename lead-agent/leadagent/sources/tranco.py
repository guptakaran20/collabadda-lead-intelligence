"""Tranco top-1M list (https://tranco-list.eu): download zip once to data/cache, filter by TLD."""
import csv
import io
import zipfile

import httpx


def download(url, dest):
    with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
        r.raise_for_status()
        with open(dest, "wb") as fh:
            for c in r.iter_bytes(1 << 20):
                fh.write(c)
    return dest.stat().st_size


def read_top(path, tlds=("in",), top=100000):
    """Yield-less: return [(domain, rank)] for domains ending in .<tld>."""
    out = []
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for row in csv.reader(io.TextIOWrapper(fh, "utf-8")):
                if len(row) >= 2 and row[0].isdigit() and row[1].rsplit(".", 1)[-1] in tlds:
                    out.append((row[1].lower(), int(row[0])))
                    if len(out) >= top:
                        break
    return out
