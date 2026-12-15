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
import phonectl as pc  # noqa: E402
import state  # noqa: E402

AGY = os.environ.get("AGY", "/root/.local/bin/agy")
AGENT_TIMEOUT_S = 600
MIN_ROUND_S = 20  # project floor: never hit a store more often than once per 20 s per car


def classify(store: dict, car: dict, els: list[dict]) -> str:
    """IN_STOCK / OUT_OF_STOCK only on the car's own page (exact title); anything else is UNKNOWN."""
    # Blinkit puts the title and stock line in content-desc, not text: read both.
    texts = [e["text"] for e in els] + [e["desc"] for e in els]
    if car["name"] not in texts:
        return "UNKNOWN"
    if any(re.fullmatch(store["out_of_stock"], t, re.I) for t in texts):
        return "OUT_OF_STOCK"
    if any(re.fullmatch(store["in_stock"], t, re.I) for t in texts):
        return "IN_STOCK"
    return "UNKNOWN"


def check(cfg: dict, car: dict) -> str:
    store = cfg["stores"][car["store"]]
    pc.adb("shell", "input", "keyevent", "WAKEUP")
    pc.adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", car["url"], store["package"])
    time.sleep(store.get("settle_s", 6))
    return classify(store, car, pc.parse(pc.dump()))


def run_agent(car: dict) -> int:
    prompt = (pc.HOME / "order_prompt.md").read_text(encoding="utf-8").format(**car)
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
    st = state.load(pc.paths()["state"])
    for car in cfg["cars"]:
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
        if result == "IN_STOCK":
            safe_notify(f"RESTOCK: {car['name']} is in stock on {car['store']}. Agent is ordering now.")
            rc = run_agent(car)
            if rc != 0:
                safe_notify(f"AGENT FAILED (rc {rc}) for {car['name']} on {car['store']}: order it by hand NOW.")
            st = state.load(pc.paths()["state"])
            if state.needs_manual_check(st):
                safe_notify("ORDERING STOPPED: a pay tap was never confirmed. Check order history, then clear "
                            "payment_attempt_started in /root/hw/phone/state.json.")
    status["round_ts"] = int(time.time())
    (pc.HOME / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    return status


def main() -> None:
    status: dict = {}
    safe_notify("hw-bot watcher started on the phone.")
    while True:
        started = time.time()
        if (pc.HOME / "paused").exists():  # touch phone/paused to use the phone by hand; delete to resume
            time.sleep(10)
            continue
        cfg = pc.load_config()  # re-read every round: car list edits apply without a restart
        status = one_round(cfg, status)
        time.sleep(max(0.0, max(MIN_ROUND_S, cfg.get("round_s", 30)) - (time.time() - started)))


if __name__ == "__main__":
    main()
