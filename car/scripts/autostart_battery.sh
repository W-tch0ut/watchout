#!/bin/sh
# 차가 켜질 때 배터리 → MQTT 다리(car.battery_mqtt_node)를 h1-car 컨테이너 안에서 켠다.
# OLED 얼굴 오른쪽 위 배터리 표시용. 바퀴 보드 프로그램(controller 런치)이 켜져 있어야 값이 온다.
#
# 설치 (차 본체, 처음 한 번):
#   (crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_battery.sh") | crontab -

CONTAINER=h1-car
NODE=car.battery_mqtt_node
WORKDIR=/home/ubuntu/shared/watchout
MQTT_ENV=/home/ubuntu/shared/mqtt.env
LOG="$(dirname "$0")/autostart_battery.log"
# 컨테이너가 준비될 때까지 기다리는 횟수와 간격 (5초 x 60번 = 최대 5분)
TRIES=60
WAIT_S=5

i=0
while [ "$i" -lt "$TRIES" ]; do
    if docker exec "$CONTAINER" true 2>/dev/null; then
        if docker exec "$CONTAINER" pgrep -f "$NODE" >/dev/null 2>&1; then
            echo "$(date -Is) already running" >>"$LOG"
            exit 0
        fi
        # zsh로 실행해야 .typerc를 읽어 ROS_DOMAIN_ID=2가 된다.
        # 비밀번호가 명령 줄(ps)에 보이지 않게 컨테이너 안에서 파일을 읽기만 한다 (#135).
        LOAD_ENV="if [ -f $MQTT_ENV ]; then set -a; . $MQTT_ENV; set +a; fi"
        docker exec -d -w "$WORKDIR" "$CONTAINER" \
            zsh -ic "$LOAD_ENV; python3 -m $NODE > /tmp/battery_node.log 2>&1"
        echo "$(date -Is) started" >>"$LOG"
        exit 0
    fi
    i=$((i + 1))
    sleep "$WAIT_S"
done
echo "$(date -Is) container $CONTAINER not ready after $((TRIES * WAIT_S))s" >>"$LOG"
exit 1
