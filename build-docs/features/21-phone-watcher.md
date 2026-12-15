# F21 — Phone watcher + agent ordering (Blinkit app first)

## Purpose
Watch the user's cars in the store apps on the phone and order one the moment it is in stock (D22, D23), without missing a restock.

## Architecture
- `phone/watch.py` (stdlib): each round, for every car not yet at `max_orders`: wake screen -> `am start` the product link in the store's app -> wait `settle_s` -> `uiautomator dump` -> `classify`.
- `classify`: the car's exact title must be a text node (the '67 / 67 Firebird listings differ by one character), then store regexes: `out_of_stock` (Out of stock / Coming soon / Notify me / In-stock tomorrow) wins over `in_stock` ("Add to cart", exact; recommendation cards say "ADD"). Anything else = UNKNOWN.
- IN_STOCK -> WhatsApp "RESTOCK" first (code, instant) -> `agy -p order_prompt.md` (10 min cap, log in `logs/agent-*.log`). rc != 0 -> "AGENT FAILED, order by hand". Unconfirmed pay -> "ORDERING STOPPED".
- `status.json` per car {status, ts, bad_streak} + `last_good_ts`, `round_ts` for the F22 supervisor.
- Round >= 20 s (project floor); config re-read every round, so car-list edits need no restart.
- Agent permissions: `phone/agy-settings.json` -> `~/.gemini/antigravity-cli/settings.json`: allow only `python3 /root/hw/phone/phonectl.py`, deny file writes/URLs/MCP; any other command is auto-denied in `-p` mode (verified 2026-12-15).
- `phone/deploy.sh` (laptop, USB): copy code + settings, `adb tcpip 5555`, stay-awake-while-charging, restart watcher in a detached proot crash-restart loop.

## Impact map
- `phone/phonectl.py` (F20): reused for adb, dump, parse, notify, config, state paths.
- `state.py`: `is_bought`, `needs_manual_check` read; agent writes via `phonectl pay/done`.
- Evolution instance: restock/failure/stop messages.
- `phone/config.json`: new per-store keys `in_stock`, `out_of_stock`, `settle_s`; top-level `round_s`.

## Edge cases
- Deep link lands elsewhere / page not rendered -> title missing -> UNKNOWN (never OUT_OF_STOCK).
- adb error / timeout -> status ERROR, round continues.
- Notify failure -> logged; agent still runs.
- Agent hangs -> killed at 11 min, rc 124 -> "AGENT FAILED".
- Phone reboot -> wireless adb gone; watcher loop keeps retrying (ERROR); supervisor (F22) reports; human runs `deploy.sh`.
- Two cars in stock in one round -> agents run one after another (one screen).

## Acceptance criteria
1. Classification: all four unavailable labels -> OUT; exact "Add to cart" + title -> IN; recommendation ADD / other listing's title -> UNKNOWN.
2. IN_STOCK -> RESTOCK alert, then the agent; OUT -> no agent, no alert.
3. Agent failure -> "AGENT FAILED"; unconfirmed pay -> "ORDERING STOPPED".
4. Cars at `max_orders` are not checked.
5. `status.json` tracks streaks and last good check; check errors recorded, not raised.
6. A failed alert never stops the round.
7. `order_prompt.md` formats for every car.
8. Real phone: watcher runs for 3 rounds with every car OUT_OF_STOCK, no UNKNOWN; agent dry run on an in-stock item reaches `pay` and gets `DRY RUN` or a REFUSED with a clear reason, never taps pay.
