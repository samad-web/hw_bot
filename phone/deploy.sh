#!/usr/bin/env bash
# Laptop, phone on USB. Copies the phone code, re-enables wireless adb (Android drops it on every
# reboot, D16) and (re)starts the watcher in a crash-restart loop inside HomeDroid's Alpine.
# shortcut: needs the laptop after each phone reboot; a boot hook would not help while adb tcpip needs USB.
set -euo pipefail
cd "$(dirname "$0")/.."
ADB="${ADB:-adb}"
SSH=(ssh -i "${KEY:-$HOME/.ssh/hw_phone}" -o BatchMode=yes -p 18022 root@127.0.0.1)

"$ADB" tcpip 5555 >/dev/null && sleep 4
"$ADB" forward tcp:18022 tcp:8022 >/dev/null
"$ADB" shell settings put global stay_on_while_plugged_in 0   # stock comes from the web now: the screen may sleep

for f in state.py config.py watchlist_web.py phone/phonectl.py phone/panel.py phone/stock.py phone/friends.py phone/watch.py phone/order_prompt.md phone/run.sh; do
  "${SSH[@]}" "alpine -c 'mkdir -p /root/hw/phone/logs && cat > /root/hw/$f'" < "$f"
done
"${SSH[@]}" "alpine -c 'mkdir -p /root/.gemini/antigravity-cli && cat > /root/.gemini/antigravity-cli/settings.json'" < phone/agy-settings.json

# Home Assistant is the one thing HomeDroid restarts by itself, so it keeps the bot alive (phone/hw_bot.yaml).
"${SSH[@]}" "alpine -c 'cat > /var/lib/homeassistant/hw_bot.yaml; cd /var/lib/homeassistant
grep -q hw_bot.yaml configuration.yaml || { cp configuration.yaml configuration.yaml.before-hw-bot
printf \"\\nhomeassistant:\\n  packages:\\n    hw_bot: !include hw_bot.yaml\\n\" >> configuration.yaml; echo \"Home Assistant: restart it once to load the bot keep-alive\"; }'" < phone/hw_bot.yaml

# Stop the old watcher via its pid file (pkill -f would match this very ssh command), then start a
# detached proot: HomeDroid's own proot kills its children on exit.
"${SSH[@]}" 'D=/data/user/0/dev.homedroid/files/alpine/root/hw/phone
if [ -s $D/watch.pid ]; then p=$(cat $D/watch.pid); pkill -P $p; kill $p; rm -f $D/watch.pid; fi
for f in friends tunnel; do [ -s $D/$f.pid ] && kill $(cat $D/$f.pid) 2>/dev/null; rm -f $D/$f.pid; done; sleep 1
[ -s ~/hw-proot.cmd ] || alias alpine | sed -E "s/^alpine=.//; s/ --kill-on-exit//; s/ \/bin\/sh -l.?\$//" > ~/hw-proot.cmd
P=$(cat ~/hw-proot.cmd)
nohup sh -c "$P /bin/sh /root/hw/phone/run.sh" >/dev/null 2>&1 </dev/null &
sleep 4; echo "watcher pid: $(cat $D/watch.pid 2>/dev/null)"'
echo "deployed; tail the log: ${SSH[*]} \"alpine -c 'tail -f /root/hw/phone/logs/watch.log'\""
