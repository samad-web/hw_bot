# F24 — Control page, screen-off watching, keep-alive

## Purpose
User (2026-12-19): "I wasn't able to stop the watcher"; choose the cars on the phone; work without the screen on. The watcher had also been dead since 2026-12-17 00:33: a WebView update made Android kill HomeDroid, and nothing restarted the bot.

## Architecture
- `phone/panel.py`: page at http://127.0.0.1:8099, on the phone only, a thread inside `watch.py`. On/off switch (the `paused` file), car list, home location, friends (F25). Writes config.json atomically; the watcher re-reads it every round.
- Off means off: `watch` stops checking and `check_pay` refuses, so the agent cannot pay either.
- `phone/stock.py`: stock from the public product page for a location (`gr_1_lat`/`gr_1_lon` cookies). One honest request per car, no screen. On a refusal the watcher reads from the app for 10 minutes; nothing tries to get around a block.
- `watch.buy`: the web says in stock -> confirm in the app -> order. A failed car is left alone for 5 minutes.
- `watch.cannot_order`: one alert when a screen lock is set or the adb link is gone (after a reboot). Also shown on the page.
- Keep-alive: `phone/hw_bot.yaml` is a Home Assistant package (HomeDroid starts Home Assistant by itself). On start and every 5 minutes it runs `run.sh`, which exits if a copy is running.

## Impact map
- `phonectl.check_pay` (off switch), `phonectl.open_product` (shared by watch and fast_order), `run.sh`, `deploy.sh`, `config.json` (`home`, `enabled`), Home Assistant `configuration.yaml` (backup: `configuration.yaml.before-hw-bot`).

## Edge cases
- Blinkit ignores a link identical to the one that started the app: the slug is unique every time.
- A web page for another place or product is `Unreadable`, never "out of stock".
- Other web pages cannot post to the control page: exact Host and Origin checks.
- Phone reboot: checks and alerts come back by themselves; ordering needs USB + `phone/deploy.sh` (Android drops adb tcpip).

## Acceptance criteria
1. Switch off stops checks and payment; switch on resumes without a restart.
2. Cars can be added, edited, switched off and removed; bad input changes nothing.
3. Stock is read with the screen off.
4. A killed bot comes back by itself, as one copy, and stays off if it was off.
5. A lock or lost link gives one alert.
