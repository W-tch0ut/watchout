#!/bin/sh
# 차가 켜질 때 차 노드(#82)를 h1-car 컨테이너 안에서 켜서, 폰 앱에서 바로 쓸 수 있게 한다 (#165).
#
# 설치 (차 본체, 처음 한 번): docs/robot-car-connect.md "차 노드 자동 실행" 참고
#   (crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_car_node.sh") | crontab -
#
# 차 노드는 카메라·바퀴 런치가 있어야 일한다. 다른 스크립트가 이미 켰으면 그대로 쓰고, 없으면 켠다.
# 켤 때 설정 (2026-12-04 결정):
#   --vision pose      낙상 확인은 손목 카메라 자세 모델(헤일로)로 누운 사람을 찾아 확정 (2026-12-16 사용자 결정, 전에는 none)
#                      (checked:false → 폰이 보호자에게 "확인 못 한 낙상 의심"으로 알림, #262.
#                      전에는 deny("쓰러지지 않음")라 차를 켜 두면 진짜 낙상도 알림이 안 갔다)
#   --home-after-s 60  일이 끝나고 1분 조용하면 팔을 접고 집으로 (2026-12-17 사용자 결정, 전에는 0 = 끔).
#                      켠 뒤 집 자리(5cm·15°)를 벗어난 적이 없으면 가지 않는다 (켠 자리가 집, 바퀴 시험은 안 셈)
#   --home-start docked  차는 집(주차 자리)에서 켠다고 보고 처음 위치를 기억한다 (#142).
#                        켠 뒤 손으로 옮겨도, 집 가기 때 먼저 둘러보고 마커로 다시 잡으니 괜찮다

CONTAINER=h1-car
NODE=car.watchout_car_node
WORKDIR=/home/ubuntu/shared/watchout
WIFI_IF=${WIFI_IF:-wlan0}
MQTT_ENV=/home/ubuntu/shared/mqtt.env
LOG="$(dirname "$0")/autostart_car_node.log"
# 컨테이너·Wi-Fi가 준비될 때까지 기다리는 횟수와 간격 (5초 x 60번 = 최대 5분)
TRIES=60
WAIT_S=5
# 다른 스크립트(차마다 다름)가 카메라·바퀴를 켤 시간을 준다. 그 안에 안 켜지면 여기서 켠다.
LAUNCH_GRACE_TRIES=12
# 런치를 켠 뒤 노드가 뜰 때까지 기다리는 시간
LAUNCH_SETTLE_S=10

say() {
    echo "$(date -Is) $*" >>"$LOG"
}

running() {
    docker exec "$CONTAINER" pgrep -f "$1" >/dev/null 2>&1
}

# zsh로 실행해야 .typerc를 읽어 ROS_DOMAIN_ID=2가 된다.
start_in_container() {
    docker exec -d -w "$WORKDIR" "$CONTAINER" zsh -ic "$1"
}

wifi_ip() {
    ip -4 -o addr show "$WIFI_IF" 2>/dev/null | awk '{split($4, a, "/"); print a[1]; exit}'
}

wait_until() {
    i=0
    while [ "$i" -lt "$2" ]; do
        if eval "$1"; then
            return 0
        fi
        i=$((i + 1))
        sleep "$WAIT_S"
    done
    return 1
}

if ! wait_until 'docker exec "$CONTAINER" true 2>/dev/null' "$TRIES"; then
    say "container $CONTAINER not ready after $((TRIES * WAIT_S))s"
    exit 1
fi
if running "$NODE"; then
    say "already running"
    exit 0
fi

# 폰에 알려 줄 주소: 도커 주소(172.17.…)가 아니라 Wi-Fi 주소를 쓴다.
if ! wait_until '[ -n "$(wifi_ip)" ]' "$TRIES"; then
    say "no Wi-Fi address on $WIFI_IF after $((TRIES * WAIT_S))s"
    exit 1
fi
HOST=$(wifi_ip)

# 차 노드는 브로커가 늦게 떠도 다시 접속하지만(#182), 준비 확인을 빨리 하려고 mosquitto를 먼저 기다린다.
if ! wait_until 'systemctl is-active --quiet mosquitto' "$TRIES"; then
    say "mosquitto not active after $((TRIES * WAIT_S))s"
    exit 1
fi

started_launch=0
for launch in "depth_camera.launch.py:peripherals" "controller.launch.py:controller"; do
    file=${launch%%:*}
    package=${launch##*:}
    if ! wait_until 'running "$file"' "$LAUNCH_GRACE_TRIES"; then
        start_in_container "ros2 launch $package $file > /tmp/autostart_$package.log 2>&1"
        say "started $file"
        started_launch=1
    fi
done
if [ "$started_launch" -eq 1 ]; then
    sleep "$LAUNCH_SETTLE_S"
fi

# MQTT 아이디·비밀번호 (#135): 차 본체 ~/shared/mqtt.env(= 컨테이너 /home/ubuntu/shared/mqtt.env)가 있으면
# 컨테이너 안에서 읽는다. 비밀번호가 명령 줄(ps)에 보이지 않게 파일을 그 자리에서 읽기만 한다. 없으면 비밀번호 없이.
LOAD_ENV="if [ -f $MQTT_ENV ]; then set -a; . $MQTT_ENV; set +a; fi"
start_in_container "$LOAD_ENV; python3 -m $NODE --vision pose --home-after-s 60 --home-start docked --host $HOST > /tmp/car_node.log 2>&1"
say "started car node, host $HOST"
