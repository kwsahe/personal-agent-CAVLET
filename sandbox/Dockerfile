# AI 전용 가상 데스크톱. 실행 옵션(네트워크 차단, 읽기 전용, 권한 제거)은
# backend/app/tools/gui.py 의 RUN_ARGS 에서 강제한다.
FROM debian:trixie-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      xvfb openbox tint2 xdotool xclip maim x11-utils x11-xserver-utils \
      mousepad pcmanfm mate-calc firefox-esr \
      at-spi2-core python3-gi gir1.2-atspi-2.0 \
      fonts-nanum dbus-x11 adwaita-icon-theme ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home agent \
 && mkdir /work && chown agent:agent /work
# 작업 표시줄의 설정 창은 누를 때 실행할 명령을 적을 수 있어 지운다.
RUN rm -f /usr/bin/tint2conf
COPY --chmod=755 start.sh open-app.sh ui.py /usr/local/bin/
COPY welcome.html /opt/welcome.html
# 파일 관리자에서 글 파일을 열면 편집기가 열리게 한다. 다른 종류는 연결하지 않는다.
RUN printf '%s\n' '[Default Applications]' 'text/plain=org.xfce.mousepad.desktop' 'text/csv=org.xfce.mousepad.desktop' \
      'text/markdown=org.xfce.mousepad.desktop' 'application/json=org.xfce.mousepad.desktop' > /etc/xdg/mimeapps.list
# 브라우저는 작업 폴더의 파일만 연다. 주소 칸뿐 아니라 링크와 %2e%2e 같은 우회 주소도 브라우저가 직접 막는다.
RUN mkdir -p /etc/firefox/policies && printf '%s' '{"policies":{"BlockAboutConfig":true,"WebsiteFilter":{"Block":["<all_urls>"],' \
      '"Exceptions":["file:///work/*","file:///opt/welcome.html"]}}}' > /etc/firefox/policies/policies.json
USER agent
WORKDIR /work
# 모든 프로그램이 같은 D-Bus 세션을 써야 접근성 정보가 한곳에 모인다.
ENV DISPLAY=:99 LANG=C.UTF-8 HOME=/home/agent XDG_RUNTIME_DIR=/tmp/runtime XDG_CONFIG_HOME=/home/agent/.config \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/runtime/bus
CMD ["start.sh"]
