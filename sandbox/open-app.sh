#!/bin/sh
# 허용된 프로그램 세 가지만 연다.
export XDG_RUNTIME_DIR=/tmp/runtime XDG_CONFIG_HOME=/home/agent/.config
case "$1" in
  editor)  exec dbus-run-session mousepad >/dev/null 2>&1 ;;
  files)   exec dbus-run-session pcmanfm /work >/dev/null 2>&1 ;;
  browser) mkdir -p /home/agent/ff
           echo 'user_pref("datareporting.policy.firstRunURL", "");' > /home/agent/ff/user.js
           exec firefox-esr --no-remote --profile /home/agent/ff file:///opt/welcome.html >/dev/null 2>&1 ;;
  *) echo "unknown app" >&2; exit 2 ;;
esac
