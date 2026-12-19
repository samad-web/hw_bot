# F23 — Max orders, priority, fast checkout, night mode

## Purpose
User (2026-12-16): buy as many Supra / RX-7 / M4 as possible, one order after another; Supra and RX-7 first, then M4; Firebird only one, ever. Brother gets the ORDERED message. Do not depend on the user. The agent path took 168 s per order: too slow to buy several units before a restock sells out.

## Architecture
- `phonectl.fast_order(cfg, car, cart_only=False)`: code drives the calibrated Blinkit flow:
  1. product page; "Add to cart";
  2. "Increase quantity" until `max_qty`, or until the app stops it (stock "N left" or a per-order limit);
  3. "View cart"; exactly one stepper in the cart, else hand off;
  4. Home address (address token) if asked; "Select Payment Method" → scroll → the "Pay on Delivery" row (not its "Pay On Delivery" heading) → "Great, Thanks!";
  5. guarded `cmd_pay`, then `confirm_and_record`.
  - Unknown screen → `Handoff` → the agent (old path) takes over. COD unavailable → `CodOff`.
- Every pay check still runs in `check_pay`. Order total cap = `max_price × max_qty` (per-car price, per-order quantity).
- `confirm_and_record`: looks for confirmation text for 25 s. Records the order either way: an unconfirmed tap counts as ordered (never bought twice, never blocks).
- `notify(text, cc=True)`: also sends to `EVOLUTION_ORDER_CC` (comma-separated, phone `.env`). Used only for ORDERED / CHECK ORDERS.
- `watch.one_round`:
  - cars sorted by `priority`;
  - after an order, the round ends and `main` skips the sleep, so the next round starts from the top priority (repeat orders until `max_orders`);
  - `resolve_lock` replaces the manual "ORDERING STOPPED" state.
- Night: Blinkit says "Cash on delivery is not available between 12:00 AM and 6:00 AM". `cod_hours_ist` [6, 24]: at night an in-stock car is put in the cart at max quantity (`cart_only`) and the user is alerted (at most every 30 min per car). The order is placed at 06:00 if the car is still in stock.
- `check()`: reads as soon as the page shows (up to `settle_s` 10 s) instead of a fixed 6 s wait (fixes the UNKNOWN blips). "In-stock from 12 AM" counts as out of stock.
- BLIND alert once when a car is unreadable for 15 rounds in a row.

## Config (phone)
| Car | priority | max_orders | max_qty | max_price |
|---|---|---|---|---|
| F&F Supra 1454828 | 1 | 10 | 5 | 750 |
| RX-7 1373839 | 3 | 1 | 1 | 750 |
| BMW M4 GT3 1494286 | 2 | 10 | 5 | 350 |
| '67 Firebird 1494279 | 3 | 1 | 1 | 350 |

Global caps: 31 orders, ₹20,000. 2026-12-16 user: Supra + M4 maximum; RX-7 and Firebird one car each.

## Impact map
- `phonectl.py`: cmd_pay returns the total; check_pay cap; notify cc; cmd_done sends ORDERED; new `order` subcommand.
- `watch.py`: one_round / main / check.
- `order_prompt.md`: quantity, done sends the message.
- `config.example.json`, phone `config.json`, `state.py` (unchanged; `needs_manual_check` no longer blocks the phone flow).
- Risk: fast-path label regexes depend on Blinkit's UI. A change makes it hand off to the agent, never pay unchecked.

## Edge cases
- Leftover items in the cart → hand off to the agent, which removes them.
- Car already in the cart → no second add; quantity is adjusted.
- COD off (text or clock) → no order, alert.
- Pay tapped, app shows nothing known → counted as ordered + CHECK alert.
- Crash between lock and record → resolved at the next round start the same way.
- Firebird STH cannot be verified from a listing (stock photos; STH ships under the same SKU): one order, quantity 1.

## Acceptance criteria (tests: tests/test_fast_order.py, tests/test_watch.py `test_f23_*`)
- Full checkout orders max quantity and records the order id; brother copied.
- Quantity capped by config; address step picks Home; cart_only stops before checkout.
- Other items / wrong page → Handoff; COD off → CodOff; dry run never taps; total over cap refused.
- Unconfirmed tap counts as ordered.
- Watcher: priority order; fast path skips agent; repeat until max_orders; Firebird once; night cart + one alert; IST hours; Refused/CodOff alerts; crash lock resolved; BLIND once; no sleep after an order; adaptive check; "In-stock from 12 AM" = out of stock.
