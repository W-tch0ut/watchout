#!/bin/sh
# 차 호스트에서: 팔 서비스를 잠깐 쉬게 하고 53 시험을 돌린 뒤, 지킴이가 서비스를 다시 켜게 한다.
#   sh ~/shared/mobile_arm/scripts/53_run_on_car.sh remote --ref
# 지킴이(~/shared/arm_keeper.sh)는 .arm_keeper_off 가 있는 동안 팔 서비스를 켜지도 끄지도 않는다.
SHARED="${WATCHOUT_SHARED:-$HOME/shared}"
FLAG="$SHARED/.arm_keeper_off"

# 12-11: 창을 X 로 닫으면 차 안의 시험 프로그램은 계속 살아 있어서 카메라 · 칩 · 팔을 붙잡음
#        → 다음 시험이 '켜는 중...' 에서 멈췄음. 시작 전에도, 끝날 때(창 닫기 포함)에도 남은 시험을 멈춘다.
stop_leftover() {
  docker exec h1-car pkill -INT -f "^python3 scripts/53_taught_grab_test" 2>/dev/null || return 0
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do   # 팔을 접고 끝날 때까지 (최대 20초)
    docker exec h1-car pgrep -f "^python3 scripts/53_taught_grab_test" >/dev/null 2>&1 || return 0
    sleep 1
  done
  docker exec h1-car pkill -KILL -f "^python3 scripts/53_taught_grab_test" 2>/dev/null
}

cleanup() {
  stop_leftover
  rm -f "$FLAG"
  echo
  echo "팔 서비스는 지킴이가 몇 초 안에 다시 켭니다."
}

touch "$FLAG"
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

if docker exec h1-car pgrep -f "^python3 scripts/53_taught_grab_test" >/dev/null 2>&1; then
  echo "지난번 시험이 아직 돌고 있어요 → 팔을 접고 멈추는 중 (최대 20초)..."
  stop_leftover
fi

echo "팔 서비스 잠깐 끄는 중..."
docker exec h1-car pkill -INT -f "[3]0_arm_service" 2>/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do
  docker exec h1-car pgrep -f "[3]0_arm_service" >/dev/null 2>&1 || break
  sleep 1
done
if docker exec h1-car pgrep -f "[3]0_arm_service" >/dev/null 2>&1; then
  echo "팔 서비스가 안 꺼졌어요. 시험을 하지 않습니다."
  exit 1
fi

docker exec -it -w /home/ubuntu/shared/mobile_arm h1-car zsh -ic "python3 scripts/53_taught_grab_test.py $*"
