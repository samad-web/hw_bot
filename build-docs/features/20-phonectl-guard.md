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
