"""Friends' site (F25): each friend logs in with a personal link, sets a location and cars, and gets a
WhatsApp message from the owner's number when one is in stock there. Alert only: nothing here can order.

Runs as its own process on 127.0.0.1:8098; a Cloudflare tunnel (started here) is the only way in.
friends.json (who may log in) is written only by the owner's control page; scout/<id>.json (a friend's
location and cars) only by this process, so the two never overwrite each other.
"""
from __future__ import annotations

import glob
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phonectl as pc  # noqa: E402
import state  # noqa: E402
import stock  # noqa: E402
import watchlist_web as web  # noqa: E402

PORT = 8098
MAX_FRIENDS, MAX_CARS = 10, 5
CYCLE_S = 180  # every friend's car is looked at about this often
GAP_S = 3  # never ask Blinkit faster than this, whoever is asking
REMIND_S = 6 * 3600  # a car that flickers in and out of stock alerts at most this often
TOKEN = re.compile(r"[\w-]{43}")
_lock = threading.Lock()  # guards scout files
_fetch_lock = threading.Lock()
_last_fetch = 0.0
_blocked_until = 0.0
_block_s = 900


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def friends() -> list[dict]:
    return _read(pc.HOME / "friends.json", {}).get("friends", [])


def scout_path(fid: str) -> Path:
    return pc.HOME / "scout" / f"{fid}.json"


def scout(fid: str) -> dict:
    return {"place": "", "lat": None, "lon": None, "alerts": True, "cars": [], **_read(scout_path(fid), {})}


def save_scout(fid: str, data: dict) -> None:
    scout_path(fid).parent.mkdir(exist_ok=True)
    state.save(data, scout_path(fid))


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def friend_for(token: str) -> dict | None:
    if not TOKEN.fullmatch(token or ""):
        return None
    return next((f for f in friends() if not f.get("blocked") and hmac.compare_digest(f["token"], digest(token))), None)


def look(prid: str, lat: float, lon: float) -> dict:
    """One polite stock read: spaced out, and silent for a while after Blinkit refuses."""
    global _last_fetch, _blocked_until, _block_s
    with _fetch_lock:
        if time.time() < _blocked_until:
            raise stock.Unreadable("Blinkit is not answering right now; try again later")
        time.sleep(max(0.0, _last_fetch + GAP_S - time.time()))
        _last_fetch = time.time()
        try:
            got = stock.fetch(prid, lat, lon)
        except stock.Unreadable as exc:
            if re.search(r"\b(403|429)\b", str(exc)):
                _blocked_until, _block_s = time.time() + _block_s, min(_block_s * 2, 7200)
                print(f"Blinkit refused ({exc}); pausing", flush=True)
            raise
        _block_s = 900
        return got


def scout_once() -> None:
    """Look at every friend's cars; message a friend when a car comes into stock at their place."""
    seen: dict[tuple, dict | None] = {}
    for friend in friends():
        mine = scout(friend["id"])
        if friend.get("blocked") or mine["lat"] is None or not mine["alerts"]:
            continue
        for car in mine["cars"]:
            key = (car["prid"], mine["lat"], mine["lon"])
            if key not in seen:
                try:
                    seen[key] = look(*key)
                except stock.Unreadable as exc:
                    print(f"look {car['prid']}: {exc}", flush=True)
                    seen[key] = None
            got = seen[key]
            if got is None:
                continue
            was, last = car.get("in_stock", False), car.get("told", 0)
            told = last
            if got["in_stock"] and not was and time.time() - last > REMIND_S:
                try:
                    pc.whatsapp([friend["number"]], (
                        f"Hi {friend['name']}, {got['name']} is in stock on Blinkit near {mine['place']}: "
                        f"{got['left']} left at Rs {got['price']:.0f}.\nhttps://blinkit.com/prn/x/prid/{car['prid']}"))
                    told = time.time()
                except (RuntimeError, OSError) as exc:
                    print(f"alert to {friend['id']} failed: {exc}", flush=True)
                    continue  # not marked as seen, so the next round tries again
            with _lock:  # the friend may have edited the list meanwhile: touch only this car
                now = scout(friend["id"])
                for c in now["cars"]:
                    if c["prid"] == car["prid"] and (now["lat"], now["lon"]) == (mine["lat"], mine["lon"]):
                        c.update(in_stock=got["in_stock"], left=got["left"], price=got["price"], state=got["state"],
                                 seen=int(time.time()), told=told)
                        save_scout(friend["id"], now)


def parse_place(text: str) -> tuple[float, float]:
    """'12.95, 80.14' or a Google Maps link holding it. About 100 m is enough to find the right store."""
    m = re.search(r"(-?\d{1,2}\.\d{2,})\s*(?:,|%2C|!4d)\s*(-?\d{1,3}\.\d{2,})", text)
    if not m:
        raise ValueError("Location not understood. Tap 'Use my location', or paste it as 12.9516, 80.1462")
    lat, lon = round(float(m[1]), 3), round(float(m[2]), 3)
    if not (6 <= lat <= 38 and 68 <= lon <= 98):
        raise ValueError("That location is outside India")
    return lat, lon


CSS = """
:root{color-scheme:light dark;--line:#8885;--go:#0a7d3c}
*{box-sizing:border-box}body{font:16px/1.5 system-ui,sans-serif;margin:0 auto;max-width:600px;padding:20px 16px 48px}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.15rem;margin:32px 0 8px}p{margin:6px 0}
ul{list-style:none;margin:0;padding:0}li{border-top:1px solid var(--line);padding:12px 0;display:flex;gap:12px;align-items:center}
li div{flex:1;min-width:0;overflow-wrap:anywhere}small{opacity:.75}
label{display:block;margin:10px 0}input{display:block;width:100%;padding:12px;font:inherit;margin-top:4px}
button,.btn{font:inherit;font-weight:600;padding:12px 18px;min-height:46px;cursor:pointer}
.main{width:100%;background:var(--go);color:#fff;border:0;border-radius:8px}
.btn{display:block;text-align:center;text-decoration:none}
.in{color:var(--go);font-weight:700}@media(prefers-color-scheme:dark){.in{color:#4fd18b}}
.err{border-left:4px solid #d33;padding-left:10px}.ok{border-left:4px solid var(--go);padding-left:10px}
"""
JS = """
const b=document.getElementById('gps'),m=document.getElementById('gpsmsg');
if(b)b.onclick=()=>{if(!navigator.geolocation){m.textContent='This browser cannot share a location. Paste it below.';return}
m.textContent='Finding you...';navigator.geolocation.getCurrentPosition(p=>{
document.getElementById('where').value=p.coords.latitude.toFixed(4)+', '+p.coords.longitude.toFixed(4);
m.textContent='Found. Now tap Save location.'},()=>{m.textContent='Location was not allowed. Paste it below.'},{timeout:15000})};
"""


def shell(body: str, nonce: str = "") -> str:
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,"
            f"initial-scale=1'><meta name=robots content=noindex><title>Car scout</title><style>{CSS}</style></head>"
            f"<body>{body}<script nonce='{nonce}'>{JS}</script></body></html>")


def page(friend: dict, mine: dict, settings: dict, msg: str = "", bad: bool = False, nonce: str = "") -> str:
    e = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    note = f"<p class={'err' if bad else 'ok'} role={'alert' if bad else 'status'}>{e(msg)}</p>" if msg else ""
    rows = ""
    for c in mine["cars"]:
        if not c.get("seen"):
            now = "Not checked yet"
        elif c.get("in_stock"):
            now = f"<span class=in>In stock: {e(c['left'])} left, Rs {c['price']:.0f}</span>"
        else:
            now = "Coming soon" if c.get("state") == "coming_soon" else "Out of stock"
        rows += (f"<li><div>{e(c['name'])}<br><small>{now}</small></div><form method=post action=/remove>"
                 f"<button name=prid value={e(c['prid'])} aria-label='Remove {e(c['name'])}'>Remove</button></form></li>")
    has_place = mine["lat"] is not None
    cars = f"<ul>{rows}</ul>" if rows else "<p>No cars yet.</p>"
    if not has_place:
        add = "<p>Set your location first, then add cars.</p>"
    elif len(mine["cars"]) >= MAX_CARS:
        add = f"<p>You have {MAX_CARS} cars, which is the most. Remove one to add another.</p>"
    else:
        add = ("<form method=post action=/add><label>Blinkit link: open the car in Blinkit, tap Share, and paste it here"
               "<input name=link required maxlength=500 placeholder='https://blinkit.com/prn/...'></label>"
               "<button class=main>Add car</button></form>")
    donate = ""
    if settings.get("upi"):
        link = f"upi://pay?pa={quote(settings['upi'])}&pn={quote(settings.get('upi_name') or 'Car scout')}&cu=INR"
        donate = (f"<h2>Say thanks</h2><p>This is free. If it found you a car, you can chip in by UPI. Donating is "
                  f"optional and changes nothing about your alerts.</p><a class=btn href='{e(link)}'>Donate by UPI</a>"
                  f"<p>UPI ID: {e(settings['upi'])}</p>")
    where = (f"<p>Watching near <b>{e(mine['place'])}</b> ({mine['lat']}, {mine['lon']}).</p>" if has_place else
             "<p>Stock differs from store to store, so this decides what gets checked.</p>")
    flip = ("off", "Stop alerts") if mine["alerts"] else ("on", "Start alerts")
    number = "..." + friend["number"][-4:]
    status = (f"Alerts go to your WhatsApp number ending {e(number[-4:])}." if mine["alerts"] else
              "Alerts are stopped. Nothing is being checked for you.")
    return shell(f"""<h1>Hi {e(friend['name'])}</h1><p>{status}</p>{note}
<h2>Your cars</h2>{cars}{add}
<h2>Your location</h2>{where}<form method=post action=/place>
<button type=button id=gps>Use my location</button> <span id=gpsmsg role=status></span>
<label>Location, or a Google Maps link<input name=where id=where required maxlength=500 placeholder='12.9516, 80.1462'></label>
<label>Name for this place<input name=place required maxlength=40 value='{e(mine['place'])}' placeholder='Anna Nagar'></label>
<button class=main>Save location</button></form>
{donate}
<h2>Settings</h2><form method=post action=/alerts><button name=to value={flip[0]}>{flip[1]}</button></form>
<p><small>You buy the car yourself in your own Blinkit app; this page never orders or takes payment for cars. It keeps your
name, number, approximate location (about 100 m) and cars. Your link is your login, so keep it private.</small></p>
<form method=post action=/delete><button>Delete my location and cars</button></form>""", nonce)


class Handler(web.Handler):
    timeout = 20  # a stalled visitor must not hold a thread for ever

    def log_message(self, *a) -> None:
        pass  # request lines hold login links

    def _reply(self, code: int, text: str = "", location: str = "", cookie: str = "", nonce: str = "") -> None:
        data = text.encode("utf-8")
        self.send_response(code)
        for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(data))),
                     ("Cache-Control", "no-store"), ("Referrer-Policy", "same-origin"), ("X-Content-Type-Options", "nosniff"),
                     ("Content-Security-Policy", f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce or 'x'}'; "
                                                 "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")):
            self.send_header(k, v)
        if location:
            self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(data)

    def _friend(self) -> dict | None:
        # Not SimpleCookie: it drops everything when any other cookie on the host is malformed.
        m = re.search(r"(?:^|;\s*)login=([\w-]{43})(?:;|$)", self.headers.get("Cookie") or "")
        return friend_for(m[1]) if m else None

    def _page(self, friend: dict, msg: str = "", bad: bool = False) -> None:
        nonce = secrets.token_urlsafe(12)
        settings = _read(pc.HOME / "friends.json", {})
        self._reply(400 if bad else 200, page(friend, scout(friend["id"]), settings, msg, bad, nonce), nonce=nonce)

    def _login_needed(self) -> None:
        self._reply(401, shell("<h1>Car scout</h1><p>Open the personal link you were sent on WhatsApp to log in. "
                               "If it no longer works, ask for a new one.</p>"))

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path.startswith("/i/"):
            token = url.path[3:]
            if not friend_for(token):
                return self._login_needed()
            return self._reply(303, location="/", cookie=f"login={token}; Path=/; Max-Age=15552000; HttpOnly; Secure; SameSite=Lax")
        if url.path != "/":
            return self._reply(404, shell("<h1>Page not found</h1><p><a href='/'>Go to your cars</a></p>"))
        friend = self._friend()
        if not friend:
            return self._login_needed()
        said = {"added": "Car added.", "removed": "Car removed.", "place": "Location saved.", "deleted": "Your location and cars are deleted.",
                "on": "Alerts are on.", "off": "Alerts are stopped."}
        self._page(friend, said.get(url.query, ""))

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > 5000:
            return self._reply(413, shell("<h1>Too large</h1>"))
        form = parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace"))
        friend = self._friend()
        if not friend:
            return self._login_needed()
        if not web.same_origin(self.headers):
            return self._reply(403, shell("<h1>Not allowed</h1>"))
        get = lambda k: " ".join((form.get(k) or [""])[0].split())  # noqa: E731
        fid, path = friend["id"], self.path
        try:
            if path == "/place":
                lat, lon = parse_place(get("where"))
                place = get("place")[:40]
                if not place:
                    raise ValueError("Give the place a name")
                with _lock:
                    mine = scout(fid)
                    cars = [{"prid": c["prid"], "name": c["name"]} for c in mine["cars"]]  # other place, other stock
                    save_scout(fid, {**mine, "place": place, "lat": lat, "lon": lon, "cars": cars})
                done = "place"
            elif path == "/add":
                mine, m = scout(fid), stock.PRID.search(get("link"))
                if not m:
                    raise ValueError("That is not a Blinkit product link. In Blinkit, open the car and tap Share")
                if mine["lat"] is None:
                    raise ValueError("Set your location first")
                if len(mine["cars"]) < MAX_CARS and m[1] not in [c["prid"] for c in mine["cars"]]:
                    got = look(m[1], mine["lat"], mine["lon"])
                    with _lock:
                        mine = scout(fid)
                        if len(mine["cars"]) < MAX_CARS and m[1] not in [c["prid"] for c in mine["cars"]]:
                            # in_stock stays False, so a car that is in stock right now is still messaged
                            mine["cars"].append({"prid": m[1], "name": got["name"]})
                            save_scout(fid, mine)
                done = "added"
            elif path == "/remove":
                with _lock:
                    mine = scout(fid)
                    save_scout(fid, {**mine, "cars": [c for c in mine["cars"] if c["prid"] != get("prid")]})
                done = "removed"
            elif path == "/alerts" and get("to") in ("on", "off"):
                with _lock:
                    save_scout(fid, {**scout(fid), "alerts": get("to") == "on"})
                done = get("to")
            elif path == "/delete":
                with _lock:
                    scout_path(fid).unlink(missing_ok=True)
                done = "deleted"
            else:
                return self._reply(404, shell("<h1>Page not found</h1>"))
        except ValueError as exc:
            return self._page(friend, f"{exc}.", bad=True)
        except stock.Unreadable:
            return self._page(friend, "Blinkit did not answer for that car. Check the link and try again in a few minutes.", bad=True)
        self._reply(303, location=f"/?{done}")


def run_tunnel() -> None:
    """Keep a Cloudflare quick tunnel up and write its public address to site_url for the control page."""
    while True:
        found = sorted(glob.glob("/data/app/*/dev.homedroid*/lib/arm64/libcloudflared.so"))
        if not found:
            print("no cloudflared on this phone: the site is not public", flush=True)
            return
        proc = subprocess.Popen([found[-1], "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        (pc.HOME / "tunnel.pid").write_text(str(proc.pid))
        for line in proc.stderr:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and "api.trycloudflare" not in m[0]:
                (pc.HOME / "site_url").write_text(m[0])
                print(f"public at {m[0]}", flush=True)
        (pc.HOME / "site_url").unlink(missing_ok=True)
        print("tunnel ended; starting it again", flush=True)
        time.sleep(20)


def main() -> None:
    (pc.HOME / "friends.pid").write_text(str(os.getpid()))
    (pc.HOME / "site_url").unlink(missing_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=run_tunnel, daemon=True).start()
    while True:
        started = time.time()
        try:
            scout_once()
        except Exception as exc:  # one bad record must not end the scouting
            print(f"scout round failed: {exc!r}", flush=True)
        time.sleep(max(5.0, CYCLE_S - (time.time() - started)))


if __name__ == "__main__":
    main()
