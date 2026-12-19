"""Watch the car list on the phone; the moment a car is in stock, alert and hand it to the agent (F21).

Plain code reads each product page (no LLM per check). Only an in-stock car wakes the agent,
whose sole tool is phonectl, whose only pay tap is the guarded `pay`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import panel  # noqa: E402
import phonectl as pc  # noqa: E402
import state  # noqa: E402
import stock  # noqa: E402

AGY = os.environ.get("AGY", "/root/.local/bin/agy")
AGENT_TIMEOUT_S = 600
MIN_ROUND_S = 20  # project floor: never hit a store more often than once per 20 s per car
BLIND_ALERT_ROUNDS = 15  # a car unreadable this many rounds in a row gets one alert
WEB_RETRY_S = 600  # after a refused page request, read from the app this long before trying the web again
RETRY_ORDER_S = 300  # after a failed attempt, leave that car alone this long (no alert or agent loop)
NIGHT_NOTE_S = 1800  # at night, repeat the "in stock, COD off" alert for a car at most every 30 min
IST = 5 * 3600 + 1800
_night_notes: dict[str, float] = {}
_failed: dict[str, float] = {}
_web_retry_at = 0.0


def classify(store: dict, car: dict, els: list[dict]) -> str:
    """IN_STOCK / OUT_OF_STOCK only on the car's own page (exact title); anything else is UNKNOWN."""
    # Blinkit puts the title and stock line in content-desc, not text: read both.
    texts = [e["text"] for e in els] + [e["desc"] for e in els]
    if car["name"] not in texts:
        return "LOCKED" if "Lock screen" in texts else "UNKNOWN"
    if any(re.fullmatch(store["out_of_stock"], t, re.I) for t in texts):
        return "OUT_OF_STOCK"
    if any(re.fullmatch(store["in_stock"], t, re.I) for t in texts):
        return "IN_STOCK"
    return "UNKNOWN"


def check(cfg: dict, car: dict) -> str:
    """Stock at home from the product page (no screen needed); from the app if the web refuses."""
    global _web_retry_at
    home, prid = cfg.get("home"), stock.PRID.search(car["url"])
    if home and prid and time.time() >= _web_retry_at:
        try:
            return "IN_STOCK" if stock.fetch(prid.group(1), home["lat"], home["lon"])["in_stock"] else "OUT_OF_STOCK"
        except stock.Unreadable as exc:
            _web_retry_at = time.time() + WEB_RETRY_S
            print(f"web check {car['id']} failed: {exc}; reading from the app", flush=True)
    if panel.hold_active():
        raise RuntimeError("control page in use, screen left alone")
    return app_check(cfg, car)


def app_check(cfg: dict, car: dict) -> str:
    store = cfg["stores"][car["store"]]
    pc.adb("shell", "input", "keyevent", "WAKEUP")
    pc.adb("shell", "wm", "dismiss-keyguard")  # clears a swipe lock; a PIN or fingerprint lock stays
    for _ in range(3):  # a freshly started app drops the link until it has loaded: send it again
        pc.open_product(store, car["url"])
        # Read as soon as the page is there; settle_s is the most we wait per try.
        end = time.time() + store.get("settle_s", 10)
        time.sleep(1.5)
        while True:
            result = classify(store, car, pc.parse(pc.dump()))
            if result in ("IN_STOCK", "OUT_OF_STOCK", "LOCKED"):
                return result
            if time.time() >= end:
                break
            time.sleep(1)
    return result


def cod_open(cfg: dict, now: float | None = None) -> bool:
    """Blinkit refuses cash on delivery 00:00-06:00 IST; cod_hours_ist says when it is offered."""
    start, end = cfg.get("cod_hours_ist", [6, 24])
    return start <= time.gmtime((now or time.time()) + IST).tm_hour < end


def resolve_lock(cfg: dict, why: str) -> None:
    """A pay tap that was never confirmed counts as ordered: never bought twice, and ordering goes on."""
    path = pc.paths()["state"]
    st = state.load(path)
    if not state.needs_manual_check(st):
        return
    car_id = st["payment_attempt_started"]
    car = next((c for c in cfg.get("cars", []) if c["id"] == car_id), {})
    state.record_order(st, car_id, "unconfirmed", float(car.get("max_price", 0)), path)
    safe_notify(f"CHECK BLINKIT ORDERS NOW: Place Order was tapped for {car.get('name', car_id)} ({why}) but never "
                f"confirmed. Counted as ordered, so it is not bought twice.")


def cannot_order() -> str:
    """Why the app cannot be driven right now, or '' when it can. Stock checks go on either way."""
    try:
        policy = pc.adb("shell", "dumpsys", "window", "policy")
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        return "the phone was restarted or lost its control link; connect it to the laptop and run phone/deploy.sh"
    return "the phone has a screen lock (PIN or fingerprint); set Screen lock to None" if "secure=true" in policy else ""


def buy(cfg: dict, car: dict) -> bool:
    """Confirm in the app what the web said, then order. A failed try is not repeated for 5 minutes."""
    if time.time() - _failed.get(car["id"], 0) < RETRY_ORDER_S:
        return False
    if cfg.get("home"):
        try:
            seen = app_check(cfg, car)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
            seen = f"ERROR {exc}"
        print(f"{car['id']}: web says in stock, app says {seen}", flush=True)
        if seen == "LOCKED":
            safe_notify(f"IN STOCK: {car['name']}, but the phone is LOCKED so the bot cannot order. Order by hand NOW.")
        if seen in ("LOCKED", "OUT_OF_STOCK"):
            _failed[car["id"]] = time.time()
            return False
    done = order(cfg, car)
    if not done:
        _failed[car["id"]] = time.time()
    return done


def order(cfg: dict, car: dict) -> bool:
    """Buy this in-stock car now. True when an order was placed (or counted as placed)."""
    if not cod_open(cfg):
        try:
            got = pc.fast_order(cfg, car, cart_only=True)
        except (pc.Handoff, pc.Refused, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            got = f"could not add to cart ({e})"
        if time.time() - _night_notes.get(car["id"], 0) > NIGHT_NOTE_S:
            _night_notes[car["id"]] = time.time()
            safe_notify(f"IN STOCK: {car['name']} on {car['store']}, but cash on delivery is off until 6 AM. "
                        f"{got} - pay by UPI in the app NOW if you are awake. The bot orders it at 6 AM if still there.")
        return False
    safe_notify(f"RESTOCK: {car['name']} is in stock on {car['store']}. Ordering now.")
    before = state.order_count(state.load(pc.paths()["state"]), car["id"])
    try:
        print(pc.fast_order(cfg, car), flush=True)
    except pc.CodOff as e:
        safe_notify(f"IN STOCK: {car['name']} but {e}. Pay by UPI in the app NOW if you can.")
    except pc.Refused as e:
        safe_notify(f"{car['name']} IS IN YOUR CART AT CHECKOUT - pay by hand now. (bot stopped: {e})")
    except (pc.Handoff, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"fast path stopped for {car['id']}: {e}; handing to the agent", flush=True)
        rc = run_agent(car)
        if rc != 0:
            safe_notify(f"AGENT FAILED (rc {rc}) for {car['name']} on {car['store']}: order it by hand NOW.")
    resolve_lock(cfg, "after the order attempt")
    return state.order_count(state.load(pc.paths()["state"]), car["id"]) > before


def run_agent(car: dict) -> int:
    prompt = (pc.HOME / "order_prompt.md").read_text(encoding="utf-8").format(**{"max_qty": 1, **car})
    logs = pc.HOME / "logs"
    logs.mkdir(exist_ok=True)
    with open(logs / f"agent-{int(time.time())}-{car['id'].replace(':', '_')}.log", "w", encoding="utf-8") as fh:
        try:
            return subprocess.run([AGY, "-p", prompt, "--print-timeout", f"{AGENT_TIMEOUT_S}s"], cwd=pc.HOME,
                                  stdout=fh, stderr=subprocess.STDOUT, timeout=AGENT_TIMEOUT_S + 60).returncode
        except subprocess.TimeoutExpired:
            return 124


def safe_notify(text: str) -> None:
    try:
        pc.notify(text)
    except Exception as exc:  # an alert failure must never stop the watching
        print(f"notify failed: {exc}", flush=True)


def one_round(cfg: dict, status: dict) -> dict:
    """Check cars in priority order. After an order the round ends at once (status['ordered']),
    so the next round starts again from the top priority without sleeping."""
    resolve_lock(cfg, "found at the start of a round")
    status["ordered"] = False
    for car in sorted(cfg["cars"], key=lambda c: c.get("priority", 99)):
        if pc.is_off():
            break
        if not car.get("enabled", True):
            continue
        st = state.load(pc.paths()["state"])
        if state.is_bought(st, car["id"], int(car.get("max_orders", 1))):
            continue
        try:
            result = check(cfg, car)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
            result = "ERROR"
            print(f"check {car['id']} failed: {exc}", flush=True)
        # Keyed by link: one car id may have two store listings (same car listed twice).
        prev = status.get(car["url"], {})
        status[car["url"]] = {"car": car["id"], "status": result, "ts": int(time.time()),
                             "bad_streak": 0 if result in ("IN_STOCK", "OUT_OF_STOCK") else prev.get("bad_streak", 0) + 1}
        if result in ("IN_STOCK", "OUT_OF_STOCK"):
            status["last_good_ts"] = int(time.time())
        if status[car["url"]]["bad_streak"] == BLIND_ALERT_ROUNDS:
            safe_notify(f"BLIND: {car['name']} could not be read for {BLIND_ALERT_ROUNDS} rounds ({result}). "
                        f"The listing may have changed.")
        if result == "IN_STOCK" and buy(cfg, car):
            status["ordered"] = True
            break
    status["round_ts"] = int(time.time())
    (pc.HOME / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    return status


def main() -> None:
    status: dict = {}
    blocked = ""
    safe_notify("hw-bot watcher started on the phone.")
    while True:
        started = time.time()
        if pc.is_off():
            time.sleep(10)
            continue
        was_blocked, blocked = blocked, cannot_order()
        if blocked and blocked != was_blocked:
            safe_notify(f"Stock is still watched, but the bot cannot order: {blocked}.")
        cfg = pc.load_config()  # re-read every round: car list edits apply without a restart
        status["cannot_order"] = blocked
        status = one_round(cfg, status)
        if status.get("ordered"):
            continue  # bought one: look again right away, top priority first
        time.sleep(max(0.0, max(MIN_ROUND_S, cfg.get("round_s", 30)) - (time.time() - started)))


if __name__ == "__main__":
    panel.start()
    main()
