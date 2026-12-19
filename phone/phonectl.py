"""Phone control for the on-phone agent: read the screen, tap, type, and the guarded pay tap.

Runs inside HomeDroid's Alpine (python3 + adb to 127.0.0.1:5555). The money tap exists only
as `pay`, which checks the order lock, caps, address and COD in code before it taps (F20).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import state  # noqa: E402  (repo module: atomic state + single-order lock)
from config import load_env_file  # noqa: E402

HOME = Path(os.environ.get("HW_HOME", Path(__file__).resolve().parent))
SERIAL = os.environ.get("ADB_SERIAL", "127.0.0.1:5555")
ADB_TIMEOUT = 15
# Final "spend money" buttons across apps. Plain taps on these are refused; only `pay` may press one.
PAY_WORDS = re.compile(r"^\s*(pay now|pay\s*₹|place order|confirm order|slide to pay|swipe to pay)", re.I)
# Selecting COD may itself place the order in some apps: blocked unless the store is calibrated `cod_select_safe`.
COD_WORDS = re.compile(r"^\s*(pay|cash) on delivery", re.I)
MAX_ZONE_SHARE = 0.4  # a "clickable ancestor" bigger than this share of the screen is a container, not a button
BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
RUPEES = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)")


class Refused(Exception):
    """A guard said no. The message is the reason shown to the agent."""


def paths() -> dict[str, Path]:
    return {"config": HOME / "config.json", "state": HOME / "state.json",
            "screen": HOME / "screen.json", "env": HOME / ".env"}


def adb(*args: str, timeout: int = ADB_TIMEOUT) -> str:
    """Run adb against the phone itself; reconnect once if this shell's adb server is fresh."""
    for attempt in range(2):
        r = subprocess.run(["adb", "-s", SERIAL, *args], capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0:
            return r.stdout
        err = (r.stderr or r.stdout).strip()
        if attempt == 0 and ("not found" in err or "offline" in err):
            subprocess.run(["adb", "connect", SERIAL], capture_output=True, text=True, timeout=timeout)
            continue
        raise RuntimeError(f"adb {' '.join(args)} failed: {err}")
    raise RuntimeError("unreachable")


def dump() -> str:
    """Current screen as uiautomator XML. Retries once: dumps fail mid-animation."""
    for attempt in range(2):
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/hw.xml")
            return adb("exec-out", "cat", "/sdcard/hw.xml")
        except RuntimeError:
            if attempt:
                raise
            time.sleep(1)
    raise RuntimeError("unreachable")


def parse(xml: str) -> list[dict]:
    """Visible labelled elements with tap centre, app package, and `zone`: the clickable area a tap
    on them actually presses (nearest clickable ancestor), so text inside a pay button is guarded too."""
    els: list[dict] = []
    root = ET.fromstring(xml)
    screen = [0, 0, 1, 1]
    for n in root.iter("node"):
        m = BOUNDS.fullmatch(n.get("bounds") or "")
        if m:
            b = list(map(int, m.groups()))
            screen = [0, 0, max(screen[2], b[2]), max(screen[3], b[3])]
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])

    def walk(n: ET.Element, zone: list[int] | None) -> None:
        m = BOUNDS.fullmatch(n.get("bounds") or "")
        box = list(map(int, m.groups())) if m else None
        if box and n.get("clickable") == "true" and area(box) <= MAX_ZONE_SHARE * area(screen):
            zone = box
        text, desc = (n.get("text") or "").strip(), (n.get("content-desc") or "").strip()
        if (text or desc) and box and box[2] > box[0] and box[3] > box[1]:
            els.append({"i": len(els), "text": text, "desc": desc, "click": n.get("clickable") == "true",
                        "box": box, "zone": zone or box, "pkg": n.get("package") or "",
                        "x": (box[0] + box[2]) // 2, "y": (box[1] + box[3]) // 2})
        for c in n:
            walk(c, zone)

    walk(root, None)
    return els


def label(e: dict) -> str:
    return " | ".join(p for p in (e["text"], e["desc"]) if p)


def screen_text(els: list[dict]) -> str:
    return "\n".join(label(e) for e in els)


def load_config() -> dict:
    return json.loads(paths()["config"].read_text(encoding="utf-8"))


def is_off() -> bool:
    """The user's off switch (control page, or `touch paused`): no checking and no paying."""
    return (HOME / "paused").exists()


def is_pay_button(e: dict, cfg: dict | None = None) -> bool:
    lab = label(e)
    stores = (cfg or {}).get("stores", {}).values()
    if PAY_WORDS.search(e["text"]) or PAY_WORDS.search(e["desc"]):
        return True
    if COD_WORDS.search(e["text"]) or COD_WORDS.search(e["desc"]):
        safe = any(st.get("cod_select_safe") and st.get("package") == e.get("pkg") for st in stores)
        if not safe:
            return True
    return any(st.get("pay_button") and re.search(st["pay_button"], lab, re.I) for st in stores)


def _config_or_none() -> dict | None:
    try:
        return load_config()
    except (OSError, ValueError):
        return None


def guarded_tap(x: int, y: int, els: list[dict] | None = None) -> None:
    """Tap unless the point is inside a pay button's clickable area on the screen as it is NOW.
    `els` lets the fast path pass the dump it made a moment ago; the agent's taps always re-dump."""
    cfg = _config_or_none()
    for e in (els if els is not None else parse(dump())):
        z = e["zone"]
        if is_pay_button(e, cfg) and z[0] <= x <= z[2] and z[1] <= y <= z[3]:
            raise Refused(f"that point is on the pay button '{label(e)}': only `phonectl pay <car_id>` may press it")
    adb("shell", "input", "tap", str(x), str(y))


def cmd_screen() -> list[dict]:
    els = parse(dump())
    paths()["screen"].write_text(json.dumps(els), encoding="utf-8")
    for e in els:
        print(f"[{e['i']}] {label(e)}{' *' if e['click'] else ''}")
    return els


def cmd_tap(target: str) -> None:
    if target.isdigit():
        els = json.loads(paths()["screen"].read_text(encoding="utf-8"))
        if int(target) >= len(els):
            raise Refused(f"no element {target} on the last screen; run `screen` again")
        guarded_tap(els[int(target)]["x"], els[int(target)]["y"])
        return
    els = parse(dump())
    hits = [e for e in els if re.search(target, label(e))] or [e for e in els if re.search(target, label(e), re.I)]
    if not hits:
        raise Refused(f"nothing on screen matches {target!r}")
    guarded_tap(hits[0]["x"], hits[0]["y"])


def cmd_tapxy(x: int, y: int) -> None:
    guarded_tap(x, y)


def cmd_type(text: str) -> None:
    # `input text` treats space as an argument break; %s is its escape for a space.
    adb("shell", "input", "text", re.sub(r"([\\'\"`$&|;<>()])", r"\\\1", text).replace(" ", "%s"))


def find_car(cfg: dict, car_id: str) -> dict:
    for car in cfg.get("cars", []):
        if car["id"] == car_id:
            return car
    raise Refused(f"unknown car {car_id!r}; it must be in config.json")


def check_pay(cfg: dict, car_id: str, els: list[dict]) -> dict:
    """Every condition for the money tap. Returns the one pay button, or raises Refused."""
    if is_off():
        raise Refused("the watcher is switched off")
    car = find_car(cfg, car_id)
    store_name = car["store"]
    store = cfg.get("stores", {}).get(store_name) or {}
    if not store.get("pay_button") or not store.get("cod_marker"):
        raise Refused(f"store {store_name} is not calibrated (pay_button / cod_marker empty)")
    txt = screen_text(els)
    if not any(car["name"] in (e["text"], e["desc"]) for e in els):
        raise Refused(f"'{car['name']}' is not on the checkout screen")
    if store.get("total_pattern"):
        found = re.findall(store["total_pattern"], txt)
        if len(found) != 1:
            raise Refused(f"expected one order total on screen, found {len(found)}")
        total = float(found[0].replace(",", ""))
    else:
        amounts = [float(a.replace(",", "")) for a in RUPEES.findall(txt)]
        if not amounts:
            raise Refused("no ₹ amount on screen: this is not a checkout screen")
        # Largest ₹ on screen bounds the total from above: a banner can cause a refusal, never a pass.
        total = max(amounts)
    # max_price is per car; an order may hold up to max_qty of it, so the order total cap scales with it.
    cap = float(car["max_price"]) * int(car.get("max_qty", 1))
    if total > cap:
        raise Refused(f"amount on screen ₹{total:.0f} is above this order's cap ₹{cap:.0f}")
    st = state.load(paths()["state"])
    ok, why = state.can_order(st, car_id, int(cfg["max_orders_total"]), float(cfg["max_total_spend_inr"]),
                              total, int(car.get("max_orders", 1)))
    if not ok:
        raise Refused(why)
    token = (cfg.get("addresses") or {}).get(store_name, "")
    if not token or token.lower() not in txt.lower():
        raise Refused(f"delivery address token for {store_name} is not on screen")
    if not re.search(store["cod_marker"], txt, re.I):
        raise Refused("Cash on Delivery is not shown as the payment method")
    buttons = [e for e in els if re.search(store["pay_button"], label(e), re.I)]
    if len(buttons) != 1:
        raise Refused(f"expected exactly one pay button, found {len(buttons)}")
    return {"button": buttons[0], "total": total, "state": st}


def cmd_pay(car_id: str, dry_run: bool, cfg: dict | None = None) -> float | None:
    """Tap the pay button if every check passes. Returns the order total once tapped, None on a dry run."""
    cfg = cfg or load_config()
    checked = check_pay(cfg, car_id, parse(dump()))
    if dry_run or not cfg.get("live", False):
        print(f"DRY RUN: all checks passed for {car_id} at ₹{checked['total']:.0f}; not tapping")
        return None
    # Lock on disk (fsync) BEFORE the tap: a crash after this blocks every order until a human checks.
    state.save(checked["state"], paths()["state"], payment_attempt_started=car_id)
    b = checked["button"]
    adb("shell", "input", "tap", str(b["x"]), str(b["y"]))
    print(f"PAY TAPPED for {car_id} at ₹{checked['total']:.0f}. Confirm the order screen, then run "
          f"`phonectl done {car_id} <order_id> <amount>`.")
    return checked["total"]


def cmd_done(car_id: str, order_id: str, amount: float) -> None:
    st = state.load(paths()["state"])
    if st.get("payment_attempt_started") != car_id:
        raise Refused(f"no payment in flight for {car_id} (in flight: {st.get('payment_attempt_started')})")
    state.record_order(st, car_id, order_id, amount, paths()["state"])
    print(f"recorded order {order_id} for {car_id}")
    name = next((c["name"] for c in load_config().get("cars", []) if c["id"] == car_id), car_id)
    try:
        notify(f"ORDERED {name} for Rs {amount:.0f}, order {order_id} (cash on delivery)", cc=True)
    except (RuntimeError, OSError) as e:  # the order is recorded; a failed alert must not undo that
        print(f"notify failed: {e}")


def notify(text: str, cc: bool = False) -> None:
    """WhatsApp via Evolution to EVOLUTION_TO_NUMBER; with cc, also to every number in EVOLUTION_ORDER_CC."""
    env = {**load_env_file(paths()["env"]), **os.environ}
    numbers = [env.get("EVOLUTION_TO_NUMBER", "")] + (env.get("EVOLUTION_ORDER_CC", "").split(",") if cc else [])
    whatsapp([n for n in (re.sub(r"\D", "", n) for n in numbers) if n], text)


def whatsapp(numbers: list[str], text: str) -> None:
    """Send from the user's WhatsApp (Evolution instance) to each number; digits with country code."""
    env = {**load_env_file(paths()["env"]), **os.environ}
    base, key = env.get("EVOLUTION_BASE_URL", ""), env.get("EVOLUTION_APIKEY", "")
    if not (base and key and numbers):
        raise RuntimeError("Evolution settings missing in .env")
    errors = []
    for number in numbers:
        body = json.dumps({"number": number, "text": text}).encode()
        req = urllib.request.Request(base.rstrip("/") + "/send/text", data=body, method="POST",
                                     headers={"apikey": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status not in (200, 201):
                    errors.append(f"HTTP {r.status}")
        except OSError as e:  # one bad recipient must not stop the others
            errors.append(str(e))
    if errors:
        raise RuntimeError(f"Evolution send failed: {'; '.join(errors)}")


# ---- Fast path: the calibrated Blinkit checkout driven in code (seconds, not the agent's minutes) ----
QTY = re.compile(r"^quantity (\d+)$")
COD_OFF = re.compile(r"cash on delivery is not available", re.I)
ORDER_DONE = re.compile(r"order (placed|confirmed|received|is on the way)|arriving in|preparing your order|order id", re.I)
ORDER_ID = re.compile(r"order\s*(?:id)?\s*[:#]?\s*(ORD[\w-]+|\d{6,})", re.I)


class Handoff(Exception):
    """The fast path met a screen it does not know: the agent takes over from here."""


class CodOff(Exception):
    """The store says cash on delivery is not available right now."""


def find(els: list[dict], pattern: str) -> dict | None:
    return next((e for e in els if re.search(pattern, label(e))), None)


def wait_for(pattern: str, timeout: float = 10.0) -> list[dict]:
    """Dump until an element matches `pattern`; Handoff if it never does."""
    end = time.time() + timeout
    while True:
        try:
            els = parse(dump())
            if find(els, pattern):
                return els
        except (RuntimeError, ET.ParseError):
            pass
        if time.time() >= end:
            raise Handoff(f"waited {timeout:.0f}s for {pattern!r}")
        time.sleep(0.7)


def tap_on(els: list[dict], pattern: str) -> None:
    e = find(els, pattern)
    if e is None:
        raise Handoff(f"no {pattern!r} on screen")
    guarded_tap(e["x"], e["y"], els)


def qty_of(els: list[dict]) -> int | None:
    for e in els:
        m = QTY.match(e["desc"]) or QTY.match(e["text"])
        if m:
            return int(m.group(1))
    return None


def set_qty(want: int, els: list[dict]) -> tuple[int, list[dict]]:
    """On the product page: tap + until `want` or until the app stops it (stock / per-order limit)."""
    n = qty_of(els)
    while n is not None and n != want:
        tap_on(els, "^Increase quantity$" if n < want else "^Decrease quantity$")
        time.sleep(1.0)
        els = parse(dump())
        m = qty_of(els)
        if m is None or m == n:  # the app refused another one: that is the most we can have
            break
        n = m
    if n is None:
        raise Handoff("no quantity stepper after Add to cart")
    return n, els


def open_product(store: dict, url: str) -> None:
    """Open a product page in the app. The slug changes every time: Blinkit ignores a link identical to
    the one that started it, and stays on its home page."""
    url = re.sub(r"/prn/[^/]+/", f"/prn/x{time.time_ns()}/", url)
    adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", url, store["package"])


def fast_order(cfg: dict, car: dict, cart_only: bool = False) -> str:
    """Product page -> max quantity -> cart -> Home address -> Pay on Delivery -> guarded pay -> record.
    Returns 'CART <n>', 'DRY RUN', or 'ORDERED ...'. Raises Handoff, CodOff or Refused."""
    store = cfg["stores"][car["store"]]
    adb("shell", "input", "keyevent", "WAKEUP")
    for attempt in range(5):  # a freshly started app shows its home page and drops links until it has loaded
        open_product(store, car["url"])
        try:
            els = wait_for(r"^(Add to cart|Increase quantity)$", 7)
            break
        except Handoff:
            if attempt == 4:
                raise
    if not any(car["name"] in (e["text"], e["desc"]) for e in els):
        raise Handoff("not on this car's product page")
    if not find(els, "^Increase quantity$"):
        tap_on(els, "^Add to cart$")
        els = wait_for("^Increase quantity$", 6)
    n, els = set_qty(int(car.get("max_qty", 1)), els)
    if cart_only:
        return f"CART {n}"
    cart_bar = find(els, "^View cart$") or {"x": 540, "y": 2235}  # the bar is sometimes missing from dumps
    guarded_tap(cart_bar["x"], cart_bar["y"], els)
    els = wait_for(r"^(Select Payment Method|Choose address at next step|Place Order)$", 10)
    if sum(1 for e in els if label(e) == "Decrease quantity") != 1:
        raise Handoff("the cart holds other items")
    token = (cfg.get("addresses") or {}).get(car["store"], "")
    if not token:
        raise Handoff(f"no address token for {car['store']} in config")
    if find(els, "^Choose address at next step$"):
        tap_on(els, "^Choose address at next step$")
        tap_on(wait_for(re.escape(token), 8), re.escape(token))
        els = wait_for(r"^(Select Payment Method|Place Order)$", 8)
    if not re.search(store["cod_marker"], screen_text(els), re.I):
        tap_on(els, "^Select Payment Method$")
        els = wait_for("Bill total", 8)
        for _ in range(4):
            if COD_OFF.search(screen_text(els)):
                raise CodOff("cash on delivery is not available right now")
            if find(els, "^Pay on Delivery$"):  # the row; "Pay On Delivery" is its dead heading
                break
            adb("shell", "input", "swipe", "540", "1700", "540", "700", "300")
            time.sleep(0.8)
            els = parse(dump())
        if COD_OFF.search(screen_text(els)):
            raise CodOff("cash on delivery is not available right now")
        tap_on(els, "^Pay on Delivery$")
        els = wait_for(r"^(Great, Thanks!|Place Order)$", 8)
        if find(els, "^Great, Thanks!$"):
            tap_on(els, "^Great, Thanks!$")
            wait_for("^Place Order$", 6)
    total = cmd_pay(car["id"], False, cfg)
    if total is None:
        return "DRY RUN"
    return confirm_and_record(cfg, car, total, n)


def confirm_and_record(cfg: dict, car: dict, total: float, n: int) -> str:
    """After the pay tap: look for the confirmation, then record the order either way.
    An unconfirmed tap still counts as ordered, so it can never be bought twice by mistake."""
    pay_re = cfg["stores"][car["store"]]["pay_button"]
    order_id, end = None, time.time() + 25
    while order_id is None and time.time() < end:
        time.sleep(2)
        try:
            els = parse(dump())
        except (RuntimeError, ET.ParseError):
            continue
        txt = screen_text(els)
        if ORDER_DONE.search(txt) and not find(els, pay_re):
            m = ORDER_ID.search(txt)
            order_id = m.group(1) if m else "app"
    st = state.load(paths()["state"])
    state.record_order(st, car["id"], order_id or "unconfirmed", total, paths()["state"])
    if order_id:
        text = f"ORDERED {n} x {car['name']} for Rs {total:.0f} (cash on delivery), order {order_id}"
    else:
        text = (f"CHECK BLINKIT ORDERS: Place Order was tapped for {n} x {car['name']} (Rs {total:.0f}) but no "
                f"confirmation was seen. Counted as ordered.")
    try:
        notify(text, cc=True)
    except (RuntimeError, OSError) as e:
        print(f"notify failed: {e}")
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="phonectl", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("screen")
    sub.add_parser("tap").add_argument("target", help="element number from `screen`, or a regex")
    p = sub.add_parser("tapxy"); p.add_argument("x", type=int); p.add_argument("y", type=int)
    sub.add_parser("type").add_argument("text")
    sub.add_parser("open").add_argument("url")
    sub.add_parser("launch").add_argument("package")
    for k in ("back", "home", "wake"):
        sub.add_parser(k)
    sub.add_parser("scroll").add_argument("direction", choices=["up", "down"])
    p = sub.add_parser("pay"); p.add_argument("car_id"); p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("order"); p.add_argument("car_id"); p.add_argument("--cart-only", action="store_true")
    p = sub.add_parser("done"); p.add_argument("car_id"); p.add_argument("order_id"); p.add_argument("amount", type=float)
    sub.add_parser("notify").add_argument("text")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "screen": cmd_screen()
        elif a.cmd == "tap": cmd_tap(a.target)
        elif a.cmd == "tapxy": cmd_tapxy(a.x, a.y)
        elif a.cmd == "type": cmd_type(a.text)
        elif a.cmd == "open": adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", a.url)
        elif a.cmd == "launch": adb("shell", "monkey", "-p", a.package, "-c", "android.intent.category.LAUNCHER", "1")
        elif a.cmd == "back": adb("shell", "input", "keyevent", "BACK")
        elif a.cmd == "home": adb("shell", "input", "keyevent", "HOME")
        elif a.cmd == "wake": adb("shell", "input", "keyevent", "WAKEUP")
        elif a.cmd == "scroll":
            y1, y2 = ("1700", "700") if a.direction == "down" else ("700", "1700")
            adb("shell", "input", "swipe", "540", y1, "540", y2, "300")
        elif a.cmd == "pay": cmd_pay(a.car_id, a.dry_run)
        elif a.cmd == "done": cmd_done(a.car_id, a.order_id, a.amount)
        elif a.cmd == "order":
            cfg = load_config()
            print(fast_order(cfg, find_car(cfg, a.car_id), a.cart_only))
        elif a.cmd == "notify": notify(a.text)
    except Refused as e:
        print(f"REFUSED: {e}")
        return 2
    except (Handoff, CodOff) as e:
        print(f"STOPPED: {e}")
        return 3
    except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError, KeyError) as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
