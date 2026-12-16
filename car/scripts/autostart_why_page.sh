#!/bin/sh
# 차가 켜질 때 "왜 안 됐나" 페이지(car/why_page.py, 포트 8082)를 h1-car 컨테이너 안에서 켠다.
# 폰 브라우저로 http://<차 주소>:8082 를 열면 마지막 물어와가 왜 안 됐는지 보인다 (2026-12-16).
#
# 설치 (차 본체, 처음 한 번):
#   (crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_why_page.sh") | crontab -
#
# 기록 글자만 읽고 차·팔에 명령을 보내지 않아 ROS·MQTT가 필요 없다.

CONTAINER=h1-car
WORKDIR=/home/ubuntu/shared/watchout
LOG="$(dirname "$0")/autostart_why_page.log"
# 컨테이너가 준비될 때까지 기다리는 횟수와 간격 (5초 x 60번 = 최대 5분)
TRIES=60
WAIT_S=5

i=0
until docker ps --format "{{.Names}}" | grep -qx "$CONTAINER"; do
    i=$((i + 1))
    if [ "$i" -ge "$TRIES" ]; then
        echo "$(date -Is) container not ready" >>"$LOG"
        exit 1
    fi
    sleep "$WAIT_S"
done
if docker exec "$CONTAINER" pgrep -f "car.why_page" >/dev/null 2>&1; then
    echo "$(date -Is) already running" >>"$LOG"
    exit 0
fi
docker exec -d -w "$WORKDIR" "$CONTAINER" sh -c "python3 -m car.why_page > /tmp/why_page.log 2>&1"
echo "$(date -Is) started" >>"$LOG"
