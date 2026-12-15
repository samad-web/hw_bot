# F20 — phonectl + pay guard

## Purpose
The agent (D23) needs hands on the phone, and the one tap that spends money must be checked by code, not by a prompt (D24).

## Architecture
- `phone/phonectl.py` (stdlib + repo `state.py`, `config.load_env_file`), run inside HomeDroid Alpine. Agent-facing CLI:
  - `screen` -> numbered visible elements `[i] text | desc *clickable`, saved to `screen.json` so `tap i` hits what the agent saw.
  - `tap <i|regex>`, `tapxy x y`, `type "<text>"`, `open <url>`, `launch <pkg>`, `back`, `home`, `scroll up|down`, `wake`.
  - `pay <car_id> [--dry-run]` -> the guard, then the only pay tap.
  - `done <car_id> <order_id> <amount>` -> `state.record_order` (clears the lock).
  - `notify "<text>"` -> Evolution GO `POST /send/text`.
- Plain `tap`/`tapxy` **refuse** any element matching the store's `pay_button` or the global pay words (pay now / place order / confirm order / pay ₹ / slide to pay).
- Guard order: store calibrated (`pay_button`, `cod_marker` set) -> `config.live` true -> `state.can_order` (uncertain lock, per-car `max_orders`, `max_orders_total`, total spend) -> largest ₹ on screen <= car `max_price` -> address token on screen -> COD marker on screen -> exactly one pay button -> write `payment_attempt_started` (fsync) -> tap.
- Files on the phone (`/root/hw/phone/`): `config.json` (gitignored: address tokens), `state.json`, `.env` (600, Evolution keys). `config.example.json` is committed.

## Impact map
- `state.py`: reused unchanged; car ids are `store:id` strings in `orders`. Old VPS state is not on the phone (fresh state).
- `config.py`: only `load_env_file` imported (needs `py3-yaml` on Alpine because of its module import).
- Evolution instance shared with nothing else now (VPS stopped).
- F21 watcher / agent prompt depend on this CLI's output format.

## Edge cases
- adb "device not found" (new Alpine shell) -> `adb connect` once, retry. Every adb call times out (15 s).
- `uiautomator dump` "could not get idle state" -> retry once after 1 s.
- No ₹ amount on screen, two pay buttons, address/COD missing -> refuse, exit 2, reason printed.
- Uncertain lock (pay tapped, `done` never called) -> every later `pay` refuses until a human checks order history.
- `config.live` false (default) -> `pay` behaves as `--dry-run`.
- Largest ₹ on screen is a conservative upper bound of the total: a banner amount can cause a false refusal, never a false pass.
- shortcut: the agent could bypass `phonectl` with raw `adb`; closed in F21 by agy's tool allow-list.

## Acceptance criteria
1. `screen` lists labelled elements with centres; `tap i` taps that centre.
2. `tap`/`tapxy` on a pay-word element refuse and do not tap.
3. `pay` refuses on each guard failure above, with the reason, and never taps.
4. On success, `payment_attempt_started` is on disk before the tap.
5. `--dry-run` / `live:false` never taps and never locks.
6. `done` needs a matching in-flight car; it records the order and clears the lock.
7. `notify` posts `{number, text}` with the `apikey` header; returns non-zero on failure.
8. Real phone: `screen` on Blinkit home shows the address; `pay --dry-run` on a non-checkout screen refuses.

## Update 2026-12-15 — Blinkit calibrated, guard tightened
- Calibrated from a real checkout (no order): selecting "Pay on Delivery" (payment list, row with ›) only returns to checkout; bottom bar then reads `PAY USING` / `Pay on Delivery` / `₹N` / `TOTAL` / `Place Order`. Blinkit may add a FREE Zomato voucher ("Yay! Free gift added" -> "Great, Thanks!").
- Store keys: `pay_button` `^Place Order$`, `cod_marker` `PAY USING\nPay on Delivery`, `total_pattern` `₹N\nTOTAL` (exactly one), `cod_select_safe` true (COD row tappable only in that store's package).
- Guard: every tap re-dumps the screen and is refused inside a pay button's **clickable zone** (nearest clickable ancestor, capped at 40% of the screen), so text like "₹193" inside the Place Order button is covered; stale `tap <n>` is checked against the live screen. `pay` also requires the car's exact name on the checkout screen.
- Total from `total_pattern`, not the largest ₹ on screen (recommendations at ₹399 would falsely exceed a ₹350 cap).
