#!/bin/sh
# 팔 서비스 지킴이 (차 본체에서 돈다, #219). 팔 서비스(arm/scripts/30_arm_service.py)를 늘 하나만 켜 둔다.
#
# 설치 (차 본체, 처음 한 번, sudo 필요 없음): docs/robot-car-connect.md "팔 서비스 자동 실행"
#   (crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/arm/scripts/arm_keeper.sh") | crontab -
#
# - 팔 보드가 USB에 보이면 팔 서비스를 켠다. 켜지면 팔에 힘만 들어가 지금 자세를 붙잡고,
#   그 뒤로는 MQTT 명령(arm/cmd)으로만 움직인다.
# - 팔 보드 USB가 빠졌다 다시 붙으면(선 흔들림, 2026-12-09 하루 여러 번) 팔 서비스는 옛 연결을 붙잡고
#   "관절 값을 못 읽었어요"만 내므로 다시 켠다. 보드가 없으면 팔이 움직일 수 없어 바로 다시 켜도 된다.
# - 두 개가 뜨면 같은 MQTT 이름으로 서로 끊으며 팔이 계속 멈춘다 → 모두 끄고 하나만 켠다.
# - 잠깐 쉬기(다른 팔 도구를 쓸 때): touch ~/shared/.arm_keeper_off  (지우면 다시 지킴)
#   그동안 팔 서비스는 켜지도 끄지도 않는다. 지킴이 자체를 끄려면: pkill -f arm_keeper.sh
# - MQTT 비밀번호(#135)는 ~/shared/mqtt.env 를 컨테이너 안에서 그 자리에서 읽기만 한다 (명령 줄에 안 보임).
#   파일이 없으면 비밀번호 없이 접속한다.
# - 팔 코드 폴더가 다르면(예: 개인 복사본) ARM_DIR 로 바꾼다:
#   ARM_DIR=/home/ubuntu/shared/mobile_arm sh arm_keeper.sh

SHARED=${SHARED:-/home/wo/shared}                          # 차 본체 공유 폴더 (쉬기 표시·기록)
ARM_DIR=${ARM_DIR:-/home/ubuntu/shared/watchout/arm}        # 컨테이너 안 팔 코드 폴더
ARM_SERIAL=${ARM_SERIAL:-5AAF218605}                         # 팔 보드 일련번호 (arm_port.ARM_SERIAL)
ARM_DEV=/dev/serial/by-id/usb-1a86_USB_Single_Serial_${ARM_SERIAL}-if00
MQTT_ENV=/home/ubuntu/shared/mqtt.env                        # 컨테이너 안 경로
OFF_FLAG="$SHARED/.arm_keeper_off"
LOG="$SHARED/arm_keeper.log"
LOCK=/tmp/arm_keeper.lock                                    # 지킴이는 하나만 (개인 복사본 지킴이와도 같은 잠금)
CHECK_S=3
CONTAINER=h1-car
SERVICE=30_arm_service
# 실제 팔 서비스(python)만 센다. 켜는 동안 잠깐 있는 zsh 껍데기는 세지 않는다
SERVICE_PROC="^python3 scripts/30_arm_service.py"

log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$LOG"; }

# 지킴이는 하나만
exec 9>"$LOCK"
# 막 끈 지킴이의 sleep 등이 잠금을 몇 초 더 쥐고 있을 수 있어 조금 기다린다
if ! flock -w 10 9; then
  echo "arm keeper already running"
  exit 0
fi

# 팔 보드 USB가 몇 번째로 붙은 것인지 (다시 붙으면 바뀜). 없으면 빈 값
board_id() {
  [ -e "$ARM_DEV" ] || return 0
  node=$(readlink -f "$ARM_DEV")
  echo "$node:$(stat -c %i "$node" 2>/dev/null)"
}

count_services() {
  # pgrep -c는 하나도 없어도 0을 찍고 실패로 끝난다. docker가 실패하면 빈 값 → 0
  c=$(docker exec "$CONTAINER" pgrep -fc "$SERVICE_PROC" 2>/dev/null)
  echo "${c:-0}"
}

stop_services() {
  # Ctrl+C 와 같은 신호 → 팔 서비스가 스스로 멈추고 정리. 10초 안에 안 꺼지면 강제로
  docker exec "$CONTAINER" pkill -INT -f "$SERVICE" 2>/dev/null
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    [ "$(count_services)" = 0 ] && return 0
    sleep 1
  done
  docker exec "$CONTAINER" pkill -KILL -f "$SERVICE" 2>/dev/null
  sleep 1
}

start_service() {
  # 지난 기록의 "ready"를 보고 켜졌다고 착각하지 않게 먼저 지운다
  docker exec "$CONTAINER" rm -f /tmp/arm_service.log
  # zsh -i 로 켜야 .typerc 를 읽어 ROS_DOMAIN_ID=2 가 된다
  docker exec -d -w "$ARM_DIR" "$CONTAINER" zsh -ic \
    "if [ -f $MQTT_ENV ]; then set -a; . $MQTT_ENV; set +a; fi; python3 scripts/30_arm_service.py > /tmp/arm_service.log 2>&1"
  for _ in $(seq 1 30); do
    if docker exec "$CONTAINER" grep -aq "arm service ready" /tmp/arm_service.log 2>/dev/null; then
      log "arm service ready"
      return 0
    fi
    sleep 1
  done
  log "arm service did not report ready in 30s"
}

log "keeper start ($ARM_DIR)"
served_board=""
while true; do
  sleep "$CHECK_S"
  [ -e "$OFF_FLAG" ] && continue
  docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$CONTAINER" || continue
  board=$(board_id)
  [ -n "$board" ] || continue  # 팔 보드가 없다 (전원·USB). 붙을 때까지 기다린다
  n=$(count_services)
  if [ "$n" -gt 1 ]; then
    log "$n arm services running → keep one"
    stop_services
    n=0
  elif [ "$n" = 1 ] && [ -n "$served_board" ] && [ "$board" != "$served_board" ]; then
    log "arm board USB reconnected ($served_board → $board) → restart arm service"
    stop_services
    n=0
  fi
  if [ "$n" = 0 ]; then
    log "start arm service ($board)"
    start_service
  fi
  served_board="$board"
done
