#!/bin/sh
# Crash-restart loop for the watcher, inside Alpine. deploy.sh stops it through watch.pid.
cd /root/hw/phone || exit 1
# One copy only: Home Assistant runs this every few minutes as a "start it if it died" check.
if [ -s watch.pid ] && grep -q run.sh "/proc/$(cat watch.pid)/cmdline" 2>/dev/null; then exit 0; fi
echo $$ > watch.pid
mkdir -p logs
adb connect 127.0.0.1:5555
( while true; do python3 -u friends.py >> logs/friends.log 2>&1; sleep 10; done ) &
while true; do python3 -u watch.py >> logs/watch.log 2>&1; sleep 10; done
