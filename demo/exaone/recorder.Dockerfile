# 가상 데스크톱을 밖에서 찍기만 하는 녹화 전용 이미지. 가상 데스크톱 이미지에는 아무것도 더하지 않는다.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home agent
USER agent
ENTRYPOINT ["ffmpeg"]
