#!/bin/sh
# 차가 켜질 때 속도 명령 감시 노드(#90)를 h1-car 컨테이너 안에서 켠다 (#100).
#
# 설치 (차 본체, 처음 한 번): docs/robot-car-connect.md "감시 노드 자동 실행" 참고
#   (crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_watchdog.sh") | crontab -
#
# 카메라·바퀴 런치는 켜지 않는다. 팀원이 손으로 켤 때 두 개가 겹쳐 충돌하기 때문이다.

CONTAINER=h1-car
NODE=car.cmd_vel_watchdog_node
WORKDIR=/home/ubuntu/shared/watchout
LOG="$(dirname "$0")/autostart_watchdog.log"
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
        docker exec -d -w "$WORKDIR" "$CONTAINER" \
            zsh -ic "python3 -m $NODE > /tmp/watchdog.log 2>&1"
        echo "$(date -Is) started" >>"$LOG"
        exit 0
    fi
    i=$((i + 1))
    sleep "$WAIT_S"
done
echo "$(date -Is) container $CONTAINER not ready after $((TRIES * WAIT_S))s" >>"$LOG"
exit 1
