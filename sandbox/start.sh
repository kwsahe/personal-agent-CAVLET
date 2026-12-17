#!/bin/sh
# 가상 화면을 띄우고 창 관리자를 붙인다. Xvfb 가 죽으면 컨테이너도 끝난다.
set -e
export XDG_RUNTIME_DIR=/tmp/runtime XDG_CONFIG_HOME=/home/agent/.config
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME" && chmod 700 "$XDG_RUNTIME_DIR"
Xvfb :99 -screen 0 "${SCREEN:-1024x768}x24" -nolisten tcp &
XVFB=$!
for _ in $(seq 1 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
xsetroot -solid '#dfe7e2' 2>/dev/null || true
openbox &
tint2 >/dev/null 2>&1 &
touch /tmp/ready
wait "$XVFB"
