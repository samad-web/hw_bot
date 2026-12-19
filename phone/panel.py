"""Control page on the phone itself (F24): switch the watcher on/off, edit the car list, manage friends (F25).

Served on 127.0.0.1 only and started by watch.py as a daemon thread, so it lives and dies with the
watcher process. No login: only apps on this phone can reach it; Host + Origin checks keep websites out.
"""
from __future__ import annotations

import html
import json
import re
import secrets
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import friends as fr  # noqa: E402
import phonectl as pc  # noqa: E402
import state  # noqa: E402
import stock  # noqa: E402
import watchlist_web as web  # noqa: E402

PORT = 8099
HOLD_S = 60  # one ping from the open page keeps the watcher off the screen this long
PRID = stock.PRID
LIMITS = {"max_price": ("Max price per car, Rs", 1, 5000), "max_orders": ("Orders in total", 1, 20),
          "max_qty": ("Cars per order", 1, 10), "priority": ("Check order (1 = first)", 1, 99)}


_lock = threading.Lock()  # one change at a time: each is a read-edit-write of a file


def name_of(cfg: dict, prid: str) -> str:
    """The exact Blinkit name, so it never has to be typed."""
    home = cfg.get("home")
    if not home:
        raise ValueError("Save your home location first, or type the car's exact name")
    try:
        return stock.fetch(prid, home["lat"], home["lon"])["name"]
    except stock.Unreadable:
        raise ValueError("Blinkit did not answer for that link. Try again, or type the car's exact name") from None


def hold_active() -> bool:
    """True while someone is using the control page (the watcher would cover it with Blinkit)."""
    try:
        return time.time() - (pc.HOME / "hold").stat().st_mtime < HOLD_S
    except OSError:
        return False


def cars_from_form(form: dict[str, list[str]], old: list[dict], fetch_name) -> list[dict]:
    """The submitted cars, validated. Raises ValueError with a message for the user."""
    get = lambda k, i: " ".join((form.get(f"{k}_{i}") or [""])[0].split())  # noqa: E731
    idx = sorted(int(k[4:]) for k in form if re.fullmatch(r"url_\d{1,3}", k))
    by_prid = {m.group(1): c for c in old if (m := PRID.search(c["url"]))}
    cars, seen = [], set()
    for i in idx:
        name, link = get("name", i), get("url", i)
        if f"delete_{i}" in form or not (name or link):
            continue
        m = PRID.search(link)
        if not m:
            raise ValueError(f"'{name or link}' needs a Blinkit product link (Share button)")
        prid = m.group(1)
        name = name or fetch_name(prid)
        if prid in seen:
            raise ValueError(f"'{name}' has the same link as another car")
        seen.add(prid)
        nums = {}
        for key, (label, low, high) in LIMITS.items():
            raw = get(key, i)
            if not re.fullmatch(r"[0-9]{1,5}", raw) or not low <= int(raw) <= high:
                raise ValueError(f"'{name}': {label} must be a whole number from {low} to {high}")
            nums[key] = int(raw)
        # Keep the old entry's id: the order count hangs on it, and two listings may share one id.
        cars.append({"id": f"blinkit:{prid}", "store": "blinkit", **by_prid.get(prid, {}), "name": name,
                     "url": f"https://blinkit.com/prn/x/prid/{prid}", **nums, "enabled": f"enabled_{i}" in form})
    return cars


def number_from(text: str) -> str:
    """WhatsApp number with country code; ten digits are taken as Indian."""
    digits = re.sub(r"[\s()+-]", "", text)
    if re.fullmatch(r"[6-9][0-9]{9}", digits):
        digits = "91" + digits
    if not re.fullmatch(r"[1-9][0-9]{10,14}", digits):
        raise ValueError("Enter the WhatsApp number with country code, such as +91 98765 43210")
    return digits


def send_link(book: dict, friend: dict) -> str:
    """Give the friend a fresh login link (the old one stops working) and send it on WhatsApp."""
    try:
        site = (pc.HOME / "site_url").read_text().strip()
    except OSError:
        raise ValueError("The friends' site is not online yet. Try again in a minute") from None
    token = secrets.token_urlsafe(32)
    friend["token"] = fr.digest(token)
    state.save(book, pc.HOME / "friends.json")
    try:
        pc.whatsapp([friend["number"]], (
            f"Hi {friend['name']}, I set up a Hot Wheels stock scout for you. Open your personal link, set your location "
            f"and add the cars you want. You get a WhatsApp message here when one is in stock on Blinkit near you.\n"
            f"{site}/i/{token}\nThis link is your login, so please don't forward it."))
    except (RuntimeError, OSError) as exc:
        raise ValueError(f"{friend['name']} is saved, but WhatsApp did not send the link ({exc}). Use Send new link") from None
    return f"Login link sent to {friend['name']}"


def friend_action(path: str, get) -> str:
    """One owner action on friends.json. Returns what was done; ValueError carries a message for the owner."""
    book = {"friends": [], **fr._read(pc.HOME / "friends.json", {})}
    if path == "/friend/upi":
        upi = get("upi")
        if upi and not re.fullmatch(r"[\w.-]{2,60}@[A-Za-z][\w.-]{1,40}", upi, re.A):
            raise ValueError("That is not a UPI ID, such as name@bank")
        state.save(book, pc.HOME / "friends.json", upi=upi, upi_name=get("upi_name")[:40])
        return "Donation details saved" if upi else "Donation button removed"
    if path == "/friend/add":
        name, number = get("name")[:40], number_from(get("number"))
        if not name:
            raise ValueError("Enter your friend's name")
        if len(book["friends"]) >= fr.MAX_FRIENDS:
            raise ValueError(f"{fr.MAX_FRIENDS} friends is the most one phone can scout for")
        if any(f["number"] == number for f in book["friends"]):
            raise ValueError("That number is already on the list")
        friend = {"id": secrets.token_hex(8), "name": name, "number": number, "token": ""}
        book["friends"].append(friend)
        return send_link(book, friend)
    friend = next((f for f in book["friends"] if f["id"] == get("id")), None)
    if not friend:
        raise ValueError("That friend is no longer on the list")
    if path == "/friend/link":
        return send_link(book, friend)
    if path == "/friend/message":
        text = get("text")[:1000]
        if not text:
            raise ValueError("Write a message first")
        try:
            pc.whatsapp([friend["number"]], text)
        except (RuntimeError, OSError) as exc:
            raise ValueError(f"WhatsApp did not send the message ({exc})") from None
        return f"Message sent to {friend['name']}"
    if path == "/friend/remove":
        book["friends"].remove(friend)
        state.save(book, pc.HOME / "friends.json")
        fr.scout_path(friend["id"]).unlink(missing_ok=True)
        return f"{friend['name']} removed"
    raise ValueError("Unknown action")


def _friends_html() -> str:
    e = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    book = fr._read(pc.HOME / "friends.json", {})
    online = (pc.HOME / "site_url").exists()
    rows = ""
    for f in book.get("friends", []):
        mine = fr.scout(f["id"])
        cars = ", ".join(c["name"] + (" (in stock)" if c.get("in_stock") else "") for c in mine["cars"]) or "no cars yet"
        hid = f'<input type=hidden name=id value="{e(f["id"])}">'
        rows += f"""<fieldset><legend>{e(f['name'])}</legend>
<p class=note>+{e(f['number'])}. Place: {e(mine['place'] or 'not set yet')}. Cars: {e(cars)}.{'' if mine['alerts'] else ' Alerts stopped.'}</p>
<form method=post action=/friend/message>{hid}<label>Message from your WhatsApp<input name=text required maxlength=1000></label>
<button>Send message</button></form>
<div class=grid><form method=post action=/friend/link>{hid}<button>Send new link</button></form>
<form method=post action=/friend/remove>{hid}<button>Remove</button></form></div></fieldset>"""
    return f"""<h2>Friends</h2><p class=note>Friends get stock alerts for their own place and buy for themselves. The bot never
orders for them. Their site is {'online' if online else 'not online right now'}.</p>{rows}
<form method=post action=/friend/add><fieldset><legend>Add a friend</legend>
<label>Name<input name=name required maxlength=40></label>
<label>WhatsApp number<input name=number type=tel required placeholder="+91 98765 43210"></label>
<button>Add and send login link</button></fieldset></form>
<form method=post action=/friend/upi><fieldset><legend>Donations</legend>
<label>Your UPI ID (empty = no donate button)<input name=upi value="{e(book.get('upi', ''))}" placeholder="name@bank"></label>
<label>Name shown on the payment<input name=upi_name maxlength=40 value="{e(book.get('upi_name', ''))}"></label>
<button>Save donation details</button></fieldset></form>"""


def _status() -> dict:
    try:
        return json.loads((pc.HOME / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _car_html(i: int, car: dict, seen: dict, bought: int, new: bool) -> str:
    e = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    info = "" if new else (f"<p class=note>Last seen: {e(seen.get('status', 'not checked yet').replace('_', ' ').lower())}"
                           f". Orders placed: {bought}.</p>")
    nums = "".join(f'<label>{label}<input name="{k}_{i}" type=number inputmode=numeric min={low} max={high} '
                   f'value="{e(car.get(k, 1))}"></label>' for k, (label, low, high) in LIMITS.items())
    tick = " checked" if car.get("enabled", True) else ""
    remove = "" if new else f'<label class=tick><input type=checkbox name="delete_{i}"> Remove from the list</label>'
    return f"""<fieldset><legend>{'Add a car' if new else e(car.get('name', ''))}</legend>{info}
<label class=tick><input type=checkbox name="enabled_{i}"{tick}> Watch and buy this car</label>
<label>{'Name (leave empty to fill it from the link)' if new else 'Name, exactly as Blinkit shows it'}<input name="name_{i}" value="{e(car.get('name', ''))}"></label>
<label>Blinkit link (Share button)<input name="url_{i}" value="{e(car.get('url', ''))}"></label>
<div class=grid>{nums}</div>{remove}</fieldset>"""


def render(cfg: dict, cars: list[dict], error: str = "", done: str = "") -> str:
    off, st, seen = pc.is_off(), state.load(pc.paths()["state"]), _status()
    age = int(time.time() - seen.get("round_ts", 0))
    last = f"Last full check {age // 60} min ago." if age < 86400 else "No check finished in the last day."
    word, flip = ("OFF", "on") if off else ("ON", "off")
    msg = (f"<p class=err role=alert>Not saved: {html.escape(error)}. Go back to keep what you typed.</p>" if error else
           f"<p class=ok role=status>{html.escape(done)}.</p>" if done else "")
    home = cfg.get("home") or {}
    where = f"{home['lat']}, {home['lon']}" if home else ""
    lock = (f"<p class=err role=alert>The bot cannot order: {html.escape(seen['cannot_order'])}.</p>"
            if seen.get("cannot_order") else "")
    rows = [*cars, {"max_price": 350}]
    body = "".join(_car_html(i, c, seen.get(c.get("url"), {}), state.order_count(st, c.get("id", "")), i == len(cars))
                   for i, c in enumerate(rows))
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Car watcher</title><style>
:root{{color-scheme:light dark}} body{{font:16px/1.45 system-ui,sans-serif;margin:0 auto;max-width:640px;padding:16px}}
fieldset{{border:1px solid #8886;border-radius:8px;margin:0 0 14px;padding:8px 12px;min-width:0}} legend{{font-weight:600}}
label{{display:block;margin:8px 0}} input{{display:block;width:100%;box-sizing:border-box;padding:10px;font:inherit}}
.tick input{{display:inline-block;width:22px;height:22px;vertical-align:middle;margin-right:8px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:0 10px;align-items:end}} .note{{font-size:14px;opacity:.75}}
button{{font:inherit;font-weight:600;padding:14px 20px;width:100%;margin:4px 0}} .err{{color:#d33}} .ok{{color:#2a2}}
</style></head><body><h1>Watcher is {word}</h1>
<form method=post action=/switch><button name=to value={flip}>Switch {flip}</button></form>
<p class=note>{last} {'Nothing is checked or bought for you while it is off.' if off else ''}</p>
{lock}{msg}<h2>Cars</h2><form method=post action=/cars>{body}<button>Save cars</button></form>
<p class=note>Limits for everything together: {cfg.get('max_orders_total')} orders, Rs {cfg.get('max_total_spend_inr')}.</p>
<form method=post action=/home><fieldset><legend>Home store</legend>
<p class=note>Your cars are checked at the Blinkit store for this place. It should be the delivery address.</p>
<button type=button id=gps>Use this phone's location</button><span id=gpsmsg role=status></span>
<label>Location<input name=where id=where required value="{html.escape(where)}" placeholder="12.9516, 80.1462"></label>
<button>Save location</button></fieldset></form>
{_friends_html()}
<script>{fr.JS}
// Keep the watcher off the screen while this page is in use; give it back after 5 idle minutes.
let used = Date.now();
const ping = () => {{ if (!document.hidden && Date.now() - used < 300000) fetch('/hold', {{method: 'POST'}}).catch(() => {{}}); }};
for (const ev of ['pointerdown', 'input', 'scroll']) addEventListener(ev, () => {{
  const idle = Date.now() - used > 20000; used = Date.now(); if (idle) ping(); }}, {{passive: true}});
document.addEventListener('visibilitychange', () => {{ used = Date.now(); ping(); }});
ping(); setInterval(ping, 20000);
</script></body></html>"""


class Handler(web.Handler):
    def _local(self) -> bool:
        """Exact Host: a website whose DNS name is pointed at 127.0.0.1 must not reach this page."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self) -> None:
        if not self._local():
            return self._send(403, "Forbidden")
        if urlparse(self.path).path != "/":
            return self._send(404, "Not found")
        cfg = pc.load_config()
        done = (parse_qs(urlparse(self.path).query).get("done") or [""])[0]
        self._send(200, render(cfg, cfg["cars"], done=done[:120]))

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > web.MAX_BODY:
            return self._send(413, "Too large")
        body = self.rfile.read(int(length))  # read before refusing, or the browser sees a dropped connection
        if not self._local() or not web.same_origin(self.headers):
            return self._send(403, "Forbidden")
        form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
        if self.path == "/hold":
            (pc.HOME / "hold").touch()
            return self._send(200, "ok")
        if self.path == "/switch" and form.get("to") in (["on"], ["off"]):
            if form["to"] == ["off"]:
                (pc.HOME / "paused").touch()
            else:
                (pc.HOME / "paused").unlink(missing_ok=True)
            return self._send(303, "", location="/")
        cfg = pc.load_config()
        get = lambda k: " ".join((form.get(k) or [""])[0].split())  # noqa: E731
        try:
            with _lock:
                if self.path == "/cars":
                    cars = cars_from_form(form, cfg["cars"], lambda prid: name_of(cfg, prid))
                    state.save(cfg, pc.paths()["config"], cars=cars)  # atomic: the watcher never reads half a file
                    done = "Cars saved, used from the next check"
                elif self.path == "/home":
                    lat, lon = fr.parse_place(get("where"))
                    state.save(cfg, pc.paths()["config"], home={"lat": lat, "lon": lon})
                    done = "Home location saved"
                elif self.path.startswith("/friend/"):
                    done = friend_action(self.path, get)
                else:
                    return self._send(404, "Not found")
        except ValueError as exc:
            return self._send(400, render(cfg, cfg["cars"], error=str(exc)))
        self._send(303, "", location="/?" + urlencode({"done": done}))


def start(port: int = PORT) -> ThreadingHTTPServer | None:
    """Serve in the background. A page that cannot start must never stop the watching."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        print(f"control page not started: {exc}", flush=True)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
