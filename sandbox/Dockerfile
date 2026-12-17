# AI 전용 가상 데스크톱. 실행 옵션(네트워크 차단, 읽기 전용, 권한 제거)은
# backend/app/tools/gui.py 의 RUN_ARGS 에서 강제한다.
FROM debian:trixie-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      xvfb openbox tint2 xdotool xclip maim x11-utils x11-xserver-utils \
      mousepad pcmanfm firefox-esr \
      fonts-nanum dbus-x11 adwaita-icon-theme ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home agent \
 && mkdir /work && chown agent:agent /work
COPY --chmod=755 start.sh open-app.sh /usr/local/bin/
COPY welcome.html /opt/welcome.html
USER agent
WORKDIR /work
ENV DISPLAY=:99 LANG=C.UTF-8 HOME=/home/agent
CMD ["start.sh"]
