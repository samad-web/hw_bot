"""Read one product's stock at one location from Blinkit's public product page (F24/F25).

A plain page request: no login, no screen. If Blinkit refuses (403/429/challenge) we raise Unreadable and
the caller backs off; nothing here tries to get around a block.
"""
from __future__ import annotations

import gzip
import json
import re
import urllib.error
import urllib.request

PRID = re.compile(r"blinkit\.com/\S*?prid/(\d{1,12})", re.I)
AGENT = "Mozilla/5.0 (Linux; Android 16) hw-watch"
MAX_PAGE = 5_000_000


class Unreadable(Exception):
    """Blinkit refused, was unreachable, or the page did not hold this product."""


def read_page(page: str, prid: str, lat: float, lon: float) -> dict:
    """The product's own entry only: the page also lists dozens of recommended products."""
    where = re.search(r'"coords":\{[^{}]*?"lat":(-?[\d.]+),"lon":(-?[\d.]+)', page)
    if not where or abs(float(where[1]) - lat) > 0.001 or abs(float(where[2]) - lon) > 0.001:
        raise Unreadable("the page is not for the requested location")
    item = re.search(r'"inventory":(\d+),[^{}]*?"price":([\d.]+),"product_id":"%s"[^{}]*?"state":"(\w+)"' % prid, page)
    name = re.search(r'/prid/%s","name":("(?:[^"\\]|\\.)*")' % prid, page)
    if not item or not name:
        raise Unreadable("no stock data for this product on the page")
    left = int(item[1])
    return {"name": json.loads(name[1]), "price": float(item[2]), "left": left, "state": item[3],
            "in_stock": item[3] == "available" and left > 0}


def fetch(prid: str, lat: float, lon: float) -> dict:
    req = urllib.request.Request(f"https://blinkit.com/prn/x/prid/{int(prid)}", headers={
        "User-Agent": AGENT, "Accept-Encoding": "gzip", "Cookie": f"gr_1_lat={lat}; gr_1_lon={lon}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(MAX_PAGE)
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
    except (OSError, EOFError) as exc:  # HTTPError and URLError are OSErrors
        raise Unreadable(str(exc)) from exc
    return read_page(body.decode("utf-8", "replace"), str(int(prid)), lat, lon)
