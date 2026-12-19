# PLAN — Blinkit Hot Wheels Restock Bot

Source of truth: `../blinkit-hotwheels-bot.md` (Sections 1–16). This plan refines it; where they differ, this file wins and the reason is in `MEMORY.md`.

## 1. Goal and scope

**Goal.** Watch one out-of-stock Hot Wheels product on Blinkit at one fixed delivery location, 24/7. The moment it flips to "Add", alert instantly and place the order unattended, paying from a pre-loaded Blinkit Money wallet. Never order twice, never order the wrong thing.

**In scope**
- Single product, single account, single delivery address, quantity 1.
- Modes A (notify) / B (cart + confirm) / C (full auto-order), selected by config. Default A + `--dry-run`.
- Telegram alerts and remote commands.
- Docker deployment on an India-region VPS with auto-restart.

**Out of scope**
- Multiple products or accounts, price tracking/history, UPI PIN automation, SMS/OTP interception, captcha solving, stealth/evasion tooling, any form of parallel or multi-IP hammering.

## 2. Decisions taken (2026-11-07)

| # | Decision | Note |
|---|---|---|
| D1 | Host on India-region cloud VPS | User's choice over my recommendation of a home machine. Risk accepted, mitigated by D2. |
| D2 | Session bootstrap: log in **headful on the user's PC**, copy the Playwright profile dir to the VPS | The VPS never does an interactive login; OTP happens once, locally. |
| D3 | Build through Mode C | Payment = Blinkit Money wallet only for first real run. |
| D4 | State in an atomically-written JSON file, not SQLite | ~6 keys, single writer. `os.replace` gives the same crash safety in ~20 lines. Spec Section 11 permits with justification. |
| D5 | Telegram via plain `requests` + `getUpdates` long-poll, not `python-telegram-bot` | Avoids an async framework for ~6 commands and 7 message types. |
| D6 | Every Blinkit selector starts as a TODO, resolved from real captured HTML | I cannot log into Blinkit. `main.py --capture` saves page HTML/screenshot to `logs/capture/` so selectors come from fact, not guesswork. |
| D7 | Dependencies: `playwright`, `pyyaml`, `requests`. Nothing else. | |
| D8 | WhatsApp via Evolution API added as a second **outbound** alert channel; Telegram keeps all inbound commands | User request, 2026-11-07. Inbound WhatsApp would need a public webhook server on the VPS — disproportionate for 6 commands. Base URL, instance id and destination number unverified (probe blocked). |
| D9 | **Payment = Cash on Delivery via blinkit.com** (replaces D3 wallet) | 2026-11-11. Web has no Blinkit Money. Wallet would need app control over wireless ADB, which Android resets on every reboot (a human step). User chose COD. |
| D10 | **Host = VPS, Blinkit traffic relayed through the user's old Android 16 phone (Tailscale exit node)** | VPS IP gets 403. The user's own home IP, not a rented proxy pool. No laptop. |
| D11 | **Headful Chromium under Xvfb** on the VPS | `/checkout` Turnstile blocks headless; a plain headful browser passes. No challenge solving or spoofing. |
| D12 | Keep watching the other car while one order is out for delivery | Restocks are short. The lock already serialises payments. |
| D13 | F9 (Appium app-buyer) shelved | Superseded by F11. |

## 3. Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| Datacenter IP flagged / geo-fenced (D1) | Bot blind, or wrong dark-store stock | Explicit block + location-drift detection each loop; alert and back off, never hammer. Fall back to home host if it trips repeatedly. |
| Selectors wrong on day one (D6) | False OUT_OF_STOCK forever — the silent failure that loses the item | Positive-control check: identity assertion must pass, else ERROR not OUT_OF_STOCK. Heartbeat reports last successful identity match. |
| Blinkit UI change mid-watch | Same as above | Unknown-layout path saves HTML + screenshot and alerts. |
| Automating a consumer app conflicts with Blinkit ToS | Account action | One account, one session, ≥20 s floor between checks, no evasion tooling. User accepts. |
| Wallet balance short at checkout | Missed order | Pre-checkout balance read vs total payable; alert "pay manually NOW" rather than failing silently. |

## 4. Features, in build order

Each has a doc in `features/`. Sequenced by dependency.

| # | Feature | Doc | Spec phase |
|---|---|---|---|
| F1 | Config, state and single-order lock | `01-config-state.md` | — |
| F2 | Watcher (session, location, availability) | `02-watcher.md` | Phase 1 |
| F3 | Notifier (alerts, heartbeat, commands) | `03-notifier.md` | Phase 2 |
| F4 | Deployment (Docker, restart, bootstrap) | `04-deployment.md` | Phase 3 |
| F5 | Cart automation (Mode B) | `05-cart.md` | Phase 4 |
| F6 | Checkout and payment (Mode C) | `06-checkout.md` | Phase 5 |
| F7 | Hardening (backoff, capture, recovery) | `07-hardening.md` | Phase 6 |

| F8 | Multi-product | `08-multi-product.md` | — |
| F9 | Appium app-buyer (SHELVED, D13) | `09-appium-app-buyer.md` | — |
| F10 | Home relay + VPS headful deploy | `10-home-relay-vps.md` | — |
| F11 | Web checkout, Cash on Delivery | `11-web-cod-checkout.md` | Phase 5 |
| F12 | Delivery tracking | `12-delivery-tracking.md` | — |

**2026-11-11 build order:** F10 gate test (VPS reaches `/checkout` through the phone) → F11 (dry run, then one supervised cheap COD order) → F12 → new Evolution GO id wired in → cut over: stop the laptop watcher, VPS live in Mode C. If the F10 gate fails, stop and report; nothing else gets built on it.

F1 before everything (the lock must exist before any code can order). F3 before F5/F6 so failures are visible. F7 last, it tightens what exists.

## 5. Files

```
build-docs/            PLAN ARCHITECTURE MEMORY TESTING CHANGELOG features/
config.yaml            product, delivery, polling, mode, safety, selectors
.env.example           TELEGRAM_*, EVOLUTION_BASE_URL/INSTANCE/APIKEY/TO_NUMBER, HEALTHCHECK_URL
main.py                entry point, arg parsing, scheduler loop, signal handling
checker.py             availability detection + identity assertion
executor.py            cart, pre-checkout validation, payment
notifier.py            Telegram send + command poll, Evolution API WhatsApp send
state.py               atomic JSON state, single-order lock
logger.py              rotating file log (stdlib handler, ~15 lines)
Dockerfile docker-compose.yml requirements.txt README.md
tests/                 pytest, HTML fixtures from --capture
logs/                  bot.log, capture/
```

## 6. Definition of done

`docker compose up` runs the bot; it survives `kill -9` and reboot; heartbeat and alerts arrive; it reports OUT_OF_STOCK correctly for the target product; all tests pass; `--dry-run` never presses pay; Section 13 checklist and the requirement→code map are complete in `TESTING.md`.

## 7. Phase 2: more stores through their Android apps (PROPOSED 2026-11-14, awaiting approval)

(The original §7 open questions were all answered 2026-11-07..12; see MEMORY.)

**Goal.** Watch the user's car list on Zepto, Swiggy Instamart and FirstCry as well as Blinkit, and order them by driving each store's **real Android app on the home relay phone**. User direction: these stores are not reachable on the web. Blinkit stays on the proven web path (F11).

**Out of scope.** UPI PIN / card / OTP automation; rooting, Magisk, integrity spoofing, emulators; an LLM in the polling loop (D18).

### Proposed decisions
| # | Decision | Why |
|---|---|---|
| D15 | Drive apps with plain `adb` (`am start` deep link, `uiautomator dump`, `input tap`), **not Appium** | Appium needs a Node + Java server on the VPS; the three operations we need are built into adb. `app_buyer.py` (Appium, capture only) is replaced. |
| D16 | VPS reaches the phone by **wireless ADB over Tailscale** (`100.90.34.88:5555`) | The phone is already the relay and on the tailnet, so stores see the same home IP. **Cost:** Android turns ADB-over-TCP off on every reboot; re-enabling is one human step (laptop USB `adb tcpip 5555`). Bot alerts "PHONE ADB LOST" once per outage. |
| D17 | **Pay = Cash on Delivery only.** A store without COD for this account is **alert-only** | No UPI PIN / card automation, ever (existing constraint). |
| D18 | Deterministic watcher, **no AI agent in the loop** (v1) | An agent costs money and seconds on every check; restocks sell out in minutes; a wrong tap spends money. Later option: LLM reads a screen dump only when the fixed rules fail. |
| D19 | Car list = per-store **share links** pasted into `config.yaml` | Every app's Share button gives a URL with the product id. No search automation. |
| D20 | One phone = one foreground app: app checks run **serially** | Parallel needs more phones. Sets the speed ceiling below. |

### Known risks
| Risk | Impact | Mitigation |
|---|---|---|
| One in-app check ≈ 8–12 s (deep link + render + dump) | 10 cars × 3 apps ≈ 30 checks ≈ 5 min per round | Short list; Blinkit stays on the faster web path; per-store priority. |
| Phone must stay unlocked, screen on, charging | Watching stops if it locks; an unlocked phone with shopping apps sits at home | "Stay awake while charging"; screen lock off or Smart Lock at home. User's call: security trade-off. |
| Phone reboot / power cut disables wireless ADB | App stores blind until a human re-enables | Debounced alert; Blinkit web watching continues. |
| Store has no COD for the account | No auto-order there | Alert-only for that store, found in F13 before building. |
| Deep link opens website/home, not the product | Can't check stock | F13 tests it first; in-app search only if needed. |
| Automating these apps breaks their ToS | Account restriction | ≥20 s floor per store, one account each, no evasion. Same acceptance as Blinkit. |
| App UI updates | Selector drift | Text-based matching, capture + alert on unknown screen (as web `unknown_layout`). |

### Features, build order
| # | Feature | Doc |
|---|---|---|
| F13 | **Feasibility spike** (no product code): per app, deep link → product, stock visible in dump, COD at checkout | `13-app-store-spike.md` |
| F14 | Phone driver (adb over Tailscale, health, capture) | `14-phone-driver.md` |
| F15 | Multi-store watchlist (store field, car list, per-store state keys) | `15-multi-store-watchlist.md` |
| F16 | Store adapters: Zepto → Instamart → FirstCry (watch, then COD order) | `16-store-adapters.md` |
| F17 | Car-list web editor (tailnet only), built 2026-11-14 at user request; covers F15's config part | `17-watchlist-web.md` |

F13 gates everything: a store that fails it is dropped or made alert-only before any code. Then F14 → F15 → F16, one store at a time, each committed separately: alert-only, then dry run, then live.

## 8. Phase 3: everything on the phone, agent orders, Chennai (PROPOSED 2026-12-15, awaiting approval)

**Found 2026-12-15**
- VPS bot blind since ~12-09 (phone reset, tailnet node gone, outages log-only).
- Phone = CMF Phone 1 (A015, Android 16, 5.3 GB RAM) running **HomeDroid**: Alpine 3.24 in proot, sshd :8022, cloudflared, Caddy, AdGuard, Home Assistant. No Google account, no store apps.
- Done today: SSH key `hw-bot-laptop` added; Alpine has `adb`, `curl`, `bash`, `python3`, `agy` 1.5.31 (runs). Alpine `adb` -> `127.0.0.1:5555` works once the phone's "Allow debugging" prompt is accepted.

**User decisions (MEMORY 12-15):** all on the phone, nothing on the VPS; agent orders; Evolution reused; outage reports via the agent only; Chennai address.

| # | Decision | Why |
|---|---|---|
| D21 | Every store, **Blinkit included**, is driven as an Android app over local adb (`127.0.0.1:5555`) from Alpine. Web/Playwright path retired. | Nothing on the VPS; Chromium in proot is heavier than the real app, and the app has COD + wallet. |
| D22 | **Watcher = plain code** (`phone_watch.py`, stdlib): per car, deep link -> `uiautomator dump` -> text rules -> IN_STOCK / OUT / UNKNOWN. No LLM per check. | Agent per check = seconds + quota every 20 s; plain code costs nothing. |
| D23 | **Agent (`agy -p`) places the order** when the watcher sees IN_STOCK, and handles UNKNOWN screens. | User choice. Risk logged: seconds per step; restocks last minutes. |
| D24 | Agent's only tools: `phonectl` (open/dump/tap/type/back) + `notify`. The final pay tap exists **only** as `phonectl pay`, which first runs the guard: order lock (atomic file), per-car `max_orders`, price cap, COD selected, Chennai address token on screen. Raw `adb` denied in agy settings. | A wrong tap spends money; the guard is code, not a prompt. |
| D25 | `agy` signed in on the phone by its own Google sign-in (not the laptop's token). | Supported path. Pending: user signs in. |
| D26 | `notify` = curl to the existing Evolution instance; apikey in a 600 file. | Already connected. |
| D27 | Supervisor: every 15 min `agy -p` reads `status.json` (last good check per car, errors, lock) and WhatsApps only what matters + one daily summary. | User: outages reported via the agent. |
| D28 | Processes kept alive by a detached proot (no `--kill-on-exit`) + restart-on-boot via HomeDroid's boot hook (spike). | HomeDroid's own proot kills children on exit. |
| D29 | Payment COD (D17 unchanged). Blinkit Money wallet allowed only if user says so. | No PIN/OTP automation. |

**Risks**
| Risk | Mitigation |
|---|---|
| Phone dies / Wi-Fi down -> nothing on the phone can report it | Recommend free external dead-man ping (healthchecks.io via `HEALTHCHECK_URL`). User's call. |
| Public cloudflared tunnel to Caddy on a phone that will hold logged-in shopping apps + adb + agent | Check tunnel target before store logins; restrict or require auth. |
| Wireless adb (5555) resets on reboot | Accepted 11-14 (D16): one human step after reboot; supervisor reports it. |
| Play Integrity needs Play-installed apps | Install from Play Store under the user's Google account, never sideload. |
| One screen: watcher and agent collide | Single lock file `phone.lock`; watcher pauses while the agent holds it. |
| RAM (HA + AdGuard + agent) | `agy` runs per event, not as a daemon. |

**User steps (blocking)**
1. Tap **Allow** (+ Always allow) on the phone's debugging prompt.
2. Add a Google account on the phone; finish the Antigravity sign-in page open in Chrome.
3. Install + log in (OTP): Blinkit, Zepto, Swiggy (Instamart), FirstCry; set the **Chennai** address in each.
4. Send the car list (or paste it into the F17 format) when ready.

**Build order** (each: doc -> tests -> local run -> commit)
1. F20 `phonectl` + guard (lock, caps, COD, address) — tests first.
2. F21 `phone_watch.py` for Blinkit app (share-link deep links) -> alert-only -> agent order dry run (stops at guard) -> live.
3. F22 supervisor cron + `notify`.
4. F24 control page, screen-off stock, keep-alive (built 2026-12-19).
5. F25 friends' site, alert only (built 2026-12-19).
4. Zepto, Instamart, FirstCry adapters (F13–F16 rules), one at a time.
5. VPS containers stopped (restart=no); removed only on user request.
