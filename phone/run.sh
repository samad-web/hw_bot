#!/bin/sh
# Crash-restart loop for the watcher, inside Alpine. deploy.sh stops it through watch.pid.
cd /root/hw/phone || exit 1
echo $$ > watch.pid
adb connect 127.0.0.1:5555
while true; do python3 -u watch.py >> logs/watch.log 2>&1; sleep 10; done
