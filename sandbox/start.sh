#!/bin/sh
# 가상 화면을 띄우고 창 관리자를 붙인다. Xvfb 가 죽으면 컨테이너도 끝난다.
set -e
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME/pcmanfm/default" && chmod 700 "$XDG_RUNTIME_DIR"
# 파일 관리자의 아이콘 보기는 접근성 정보를 내지 않는다. 목록 보기만 파일 이름과 크기를 글로 알려 준다.
printf '[ui]\nview_mode=list\nside_pane_mode=hidden;places\n' > "$XDG_CONFIG_HOME/pcmanfm/default/pcmanfm.conf"
dbus-daemon --session --address="$DBUS_SESSION_BUS_ADDRESS" --nofork --nopidfile >/dev/null 2>&1 &
Xvfb :99 -screen 0 "${SCREEN:-1024x768}x24" -nolisten tcp &
XVFB=$!
for _ in $(seq 1 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
for _ in $(seq 1 50); do [ -S /tmp/runtime/bus ] && break; sleep 0.1; done
xsetroot -solid '#dfe7e2' 2>/dev/null || true
openbox &
tint2 >/dev/null 2>&1 &
touch /tmp/ready
wait "$XVFB"
