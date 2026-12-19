# CHANGELOG

## 2026-11-14 — feat(watchlist-web): edit the car list from a tailnet-only page
- `watchlist_web.py` + `hw_watchlist_web` container; `data/watchlist.json`; bot reloads it between cycles.
- `store` field (blinkit/zepto/instamart/firstcry), link-host validation, ids derived from links. Non-Blinkit cars saved, not yet watched.
- `max_orders_total` is a backstop cap, no longer an equality.

## 2026-11-14 — fix(alerts): outages log-only; tests never pop up on the laptop
- Relay outage (5+ min) is logged, not sent (user choice). "Connection back after N min" still sent.
- `tests/conftest.py` autouse fixture stubs `notifier.notify_local`; test runs had been opening "ALERT CHANNELS DOWN" message boxes on the laptop.
- Stale laptop Docker container `blinkit_hotwheels_bot` removed.

## 2026-11-14 — fix(alerts): stop WhatsApp spam
- VPS logs (24h): 45 one-minute relay blips each sent RELAY OFFLINE + "back" (90 msgs), and 72 isolated `unknown_layout` reads each sent "Bot warning" (~160 msgs/day total).
- RELAY OFFLINE now only after 5 min continuous outage (`RELAY_ALERT_AFTER_S`); recovery message only if the outage was announced, with its duration.
- Page-error warning only after 5 consecutive failed reads (`ERROR_ALERT_AFTER`), once per streak; login/blocked still alert at once, once.

## [Unreleased] - 2026-11-07

### Added
- **Core State & Lock (`state.py`)**: Atomic file writes with `os.fsync`, single-order lock, quarantine of corrupt state files, uncertain-state detector (`needs_manual_check`).
- **Configuration & Validation (`config.py`)**: Strong YAML + `.env` validation, fail-fast price ceilings in Mode C, 20s polling interval clamp.
- **Watcher (`checker.py`)**: Stock verification, delivery location assertion, product identity assertion, login wall & block detection.
- **Notifier (`notifier.py`)**: Telegram outbound alerts & remote commands (`/status`, `/pause`, `/resume`, `/mode`, `/otp`, `/stop`). WhatsApp outbound alerts via Evolution GO (`/send/text`) and Evolution Node API.
- **Cart & Checkout Automation (`executor.py`)**: Mode B add-to-cart, strict pre-checkout checks (item name, quantity, unit price, total payable, delivery address), atomic lock write *before* pay click, wallet balance check, dry-run safety.
- **Hardening (`hardening.py`, `logger.py`)**: Escalating backoff (60, 120, 300, 900s), jitter floor (>=20s), failure dumps (`logs/capture/` max 20 dirs), rotating file logs (5 MB x 3).
- **CLI & Scheduler (`main.py`)**: Command line flags (`--config`, `--env`, `--state`, `--mode`, `--dry-run`, `--login`, `--capture`), scheduler loop, graceful shutdown on SIGINT/SIGTERM.
- **Deployment (`Dockerfile`, `docker-compose.yml`, `README.md`)**: Container setup with volume mounts for persistent profile, state, and logs.
- **Test Suite (`tests/`)**: 36 comprehensive pytest unit tests covering all features and edge cases.

## 2026-11-07 — fix(build-review)
- Loop now re-fetches the product page every iteration (was reading a stale DOM; the bot could never detect a restock).
- `--state` is threaded through every write; Docker mounts `./data` as a directory because `os.replace` cannot replace a bind-mounted file.
- Pay-button selector validated before the single-order lock is written.
- Config refuses placeholder product name, placeholder pincode and unfilled selectors in modes B/C, and refuses Mode C without checkout selectors. These placeholders previously disabled the identity gate at runtime.
- State re-read from disk after checkout so a failed payment cannot be blindly retried.
- At least one notification channel is now mandatory.
- `/otp` no longer writes the code to disk; the card relay is declared unimplemented.
- Added browser-context recycling, blindness detection, healthcheck ping, persistent Mode A mute, Telegram Markdown with plain-text fallback.
- Tests 36 → 47.

### Known gaps
- Order-history check before a payment retry (F6 AC6/7) — not implemented; the lock fails safe by refusing all retries and alerting.
- Card OTP relay (spec req 13) — not implemented; wallet is the configured method.
- All selectors still empty: they require a real logged-in capture.

## 2026-11-07 — feat(watcher): real selectors + hydration wait
- Filled `selectors.product_title`, `header_address`, `out_of_stock` from live Blinkit HTML; each verified unique in the DOM.
- Blinkit's out-of-stock marker is `div.tw-text-yellow-700` containing "Coming soon", inside a unique sticky bottom bar.
- Added an 8 s wait for the location bar to hydrate: Blinkit SSRs it as an empty shimmer, which the checker previously read as `""` and reported as false `location_drift` on every cycle.
- Remaining selectors cannot be derived anonymously: with no delivery address Blinkit reports every product "Coming soon", so in-stock markup never renders. They need `--capture` from a logged-in session.
- Tests 47 → 49.

## 2026-11-07 — feat(multi-product): watch several cars, buy each in turn
- `product:` → `products:` list, keyed by Blinkit prid. Configured with the two confirmed targets: K5 Blazer (prid 799027, cap Rs 659) and 23 Ram 1500 (prid 1416802, cap Rs 215).
- State holds a per-product `orders` map; `payment_attempt_started` now stores the prid in flight, so a crash names the car whose outcome is unknown.
- New `safety.max_total_spend_inr` (set to 800, the wallet balance) checked before any lock write.
- Loop iterates outstanding targets, breaks after a purchase so two checkouts can never overlap, and exits when all are bought.
- Polling floor scales: 20 s per request × number of targets.
- `max_orders_total` must equal the product count; duplicate prids rejected.
- `--capture` now captures every target page.
- Tests 49 → 59, plus a shared `tests/conftest.py`.

### Still outstanding
- `add_button` and all cart/checkout selectors: need a capture from a logged-in session with a delivery address.
- Delivery label and pincode are still placeholders, so modes B and C refuse to start.
- Order-history check before retry, and the card OTP relay, remain unimplemented.

## 2026-11-07 — feat(watcher): live-verified selectors and overlay handling
- `add_button` set to the sticky-bar "Add to cart" control, scoped so recommendation-card "ADD" buttons cannot match.
- New `dismiss_modal` selector; the Blinkit app-download interstitial is closed at the top of every check and before every cart click.
- New `bar_price` selector for a pre-cart price sanity check.
- Added a wait for the action bar, which hydrates after the location bar and caused intermittent `unknown_layout` errors.
- `--capture` now waits for networkidle plus real text, captures every target, and prints what each selector actually matches.
- Fixed `--login` crashing with TargetClosedError when the browser window is closed instead of pressing Enter.
- `delivery.label` set to "Doddakannelli": Blinkit shows no pincode, so the label must appear in the rendered address string.

Live verification: four consecutive cycles, both cars correctly OUT_OF_STOCK, no errors. WhatsApp alerting confirmed working end to end.

## 2026-11-07 — fix(deploy): run locally in Docker after the VPS was Cloudflare-blocked
- Session import now triggers when the profile holds no Blinkit cookies, instead of only when the profile directory is empty. The old check silently skipped import for a profile that exists but cannot be read — exactly a Windows profile mounted into a Linux container — leaving the bot logged out.
- Container gets its own `profile-docker/` volume. Mounting the host's Windows `profile/` both failed to decrypt and risked corrupting the profile `--login`/`--capture` rely on.
- Verified locally: session imported (19 cookies, 1 origin), both cars OUT_OF_STOCK across repeated cycles, no Cloudflare challenge on a residential IP.
- Verified `restart: unless-stopped` fires on a real crash (control container restarted twice). Note `docker kill` never triggers it — Docker treats a manual kill as user-initiated, so it is not a valid crash test.

## 2026-11-11 — feat(home-relay) a215321, fix 4d1bcd5
- VPS runs the bot; Blinkit traffic goes through the user's old Android phone (Tailscale exit node, userspace SOCKS5 sidecar). Headful Chromium under Xvfb (`init: true`, else xvfb-run hangs as PID 1).
- A failed page load no longer checks the stale DOM; one RELAY OFFLINE alert per outage + recovery alert; 60s retry while down.

## 2026-11-12 — feat(web-cod-checkout) 9809ae1, 6818599, + repeat orders
- Web checkout with Cash on Delivery: Add -> /cart (foreign lines removed, 1 unit) -> Proceed To Pay -> payment iframe -> address re-verified -> COD -> lock -> Pay Now (visible, enabled).
- Repeat orders: `max_orders` per product (Supra 3, Ram 3); the next order is placed once the previous is confirmed and the car is still in stock. `orders[prid]` is now a list (old single records migrate).
- `--practice PRID`: full dry run, stops before Pay Now, empties the cart.

## 2026-12-15 — feat(phonectl): agent hands on the phone + guarded pay tap
- `phone/phonectl.py`: screen/tap/type/open/launch/scroll for the agent; plain taps refuse pay buttons.
- `pay <car>`: calibration, live flag, `state.can_order` (uncertain lock, per-car and total caps, spend), ₹ cap, address token, COD marker, single pay button; lock fsync'd before the tap. `done` records the order. `notify` -> Evolution GO.
- `phone/config.example.json`; real `phone/config.json`, state, `.env` gitignored and kept on the phone only.
- VPS bot stopped (restart=no); MEMORY no longer carries the Evolution key or street address.

## 2026-12-15 — feat(phone-watcher): watch the car list on the phone, alert, hand restocks to the agent
- `phone/watch.py`: plain-code stock check per car (exact title + store words), RESTOCK WhatsApp first, then `agy -p order_prompt.md`; status.json for the supervisor; `phone/paused` file pauses it.
- Cars (Blinkit): 1995 Mazda RX-7 1373839, F&F Toyota Supra 1454828, '67 Pontiac Firebird 400 1494279, BMW M4 GT3 1494286. Ram 1500 dropped.
- `phone/deploy.sh` + `phone/run.sh`: copy, wireless adb, stay awake, crash-restart loop. `phone/agy-settings.json`: agent may only run phonectl.
- Guard: "Pay/Cash on delivery" options are pay buttons; the agent never picks a payment option. Blinkit stays uncalibrated, so the agent stops at checkout and asks for a hand payment.

## 2026-12-15 — feat(phonectl): calibrated Blinkit COD checkout, guarded pay zones, live
- Blinkit pay_button/cod_marker/total_pattern calibrated; COD row selectable only where calibrated; taps refused inside any pay button's zone; agent prompt now selects Pay on Delivery and calls the guarded `pay`. Dry run passed; phone config switched live.

## 2026-12-16 — feat(max-orders): repeat orders at max quantity, fast code checkout, night mode, brother alert
- Code fast path for Blinkit checkout (agent is fallback), priority order, immediate re-check after an order, COD night window handling, unconfirmed tap counts as ordered, BLIND alert, adaptive page read, ORDERED copied to EVOLUTION_ORDER_CC.

## 2026-12-19 — feat(control-page), feat(friends-site)
- Control page on the phone: on/off switch, car list, home location, friends. Screen-off stock checks from the web. Keep-alive through Home Assistant. One alert when ordering is impossible.
- Friends' site: personal login links, own location and cars, WhatsApp alerts, optional UPI donation.
- Fixed: checkout tapped the "Pay On Delivery" heading instead of the row, so a cold checkout never finished in code; product links were ignored after a cold app start.
