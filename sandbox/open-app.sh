#!/bin/sh
# 허용된 프로그램 네 가지만 연다.
case "$1" in
  # 이미 열려 있어도 부를 때마다 새 창이 뜨게 한다. 그러지 않으면 탭만 늘거나 아무 일도 없어 실패로 보인다.
  editor)     exec mousepad --opening-mode=window >/dev/null 2>&1 ;;
  files)      exec pcmanfm --new-win /work >/dev/null 2>&1 ;;
  calculator) exec mate-calc >/dev/null 2>&1 ;;
  browser)    mkdir -p /home/agent/ff
              echo 'user_pref("datareporting.policy.firstRunURL", "");' > /home/agent/ff/user.js
              GNOME_ACCESSIBILITY=1 exec firefox-esr --profile /home/agent/ff --new-window file:///opt/welcome.html >/dev/null 2>&1 ;;
  *) echo "unknown app" >&2; exit 2 ;;
esac
