#!/bin/sh
# 가상 화면을 띄우고 창 관리자를 붙인다. Xvfb 가 죽으면 컨테이너도 끝난다.
# -noreset 이 없으면 xsetroot 가 끝나는 순간 화면이 초기화되어 배경색이 검정으로 돌아간다.
set -e
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME/pcmanfm/default" && chmod 700 "$XDG_RUNTIME_DIR"
# 파일 관리자의 아이콘 보기는 접근성 정보를 내지 않는다. 목록 보기만 파일 이름과 크기를 글로 알려 준다.
printf '[ui]\nview_mode=list\nside_pane_mode=hidden;places\n' > "$XDG_CONFIG_HOME/pcmanfm/default/pcmanfm.conf"
dbus-daemon --session --address="$DBUS_SESSION_BUS_ADDRESS" --nofork --nopidfile >/dev/null 2>&1 &
Xvfb :99 -screen 0 "${SCREEN:-1024x768}x24" -nolisten tcp -noreset &
XVFB=$!
for _ in $(seq 1 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
for _ in $(seq 1 50); do [ -S /tmp/runtime/bus ] && break; sleep 0.1; done
xsetroot -solid '#dfe7e2' 2>/dev/null || true
openbox &
# 작업 표시줄에는 열린 창과 시계만 둔다. 실행 단추와 누르면 명령을 실행하는 설정은 뺀다.
sed 's/^panel_items.*/panel_items = TC/; /_command *=/d' /etc/xdg/tint2/tint2rc > "$XDG_CONFIG_HOME/tint2rc"
tint2 -c "$XDG_CONFIG_HOME/tint2rc" >/dev/null 2>&1 &
touch /tmp/ready
wait "$XVFB"
