#!/bin/sh
# 차가 켜질 때 로봇카 OLED 얼굴(oled.mqtt_face)을 차 본체(도커 밖)에서 켠다.
#
# 설치 (차 본체, 처음 한 번): docs/car-oled.md "자동으로 켜기" 참고
#   (crontab -l 2>/dev/null; echo "@reboot sh $HOME/shared/watchout/oled/scripts/autostart_oled.sh") | crontab -
#
# 이 스크립트의 두 단계 위 폴더(oled/와 demo/가 있는 곳)에서 실행한다.
# 그 폴더의 .venv(luma.oled, paho-mqtt)를 쓴다. 소리 안내(voice/)와 같은 .venv다.
# MQTT 방송국(mosquitto)이 늦게 켜져도 mqtt_face가 알아서 다시 연결한다 (그동안 "연결 끊김" 얼굴).
# 오른쪽 위 배터리 표시용 다리(도커 안 car.battery_mqtt_node)도 여기서 같이 켠다. 그래서 crontab은
# 이 줄 하나면 된다. 끄려면 WATCHOUT_OLED_BATTERY=0.

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$ROOT/.venv/bin/python"
CAR_ID="${WATCHOUT_CAR_ID:-wo-pi}"
# 화면 칩: 0.96인치 ssd1306, 1.3인치 sh1106, 2.42인치 ssd1309(우리 차)
DRIVER="${WATCHOUT_OLED_DRIVER:-ssd1309}"
# 화면이 거꾸로 붙었으면 WATCHOUT_OLED_ROTATE=2 (180도)
ROTATE="${WATCHOUT_OLED_ROTATE:-0}"
# 연결 방식: bitbang(기본, 우리 차: GPIO 직접), spi(하드웨어 SPI0), i2c. 예) WATCHOUT_OLED_BUS=i2c
BUS="${WATCHOUT_OLED_BUS:-bitbang}"
case "$BUS" in
    i2c) DEV=/dev/i2c-1 ;;
    spi) DEV=/dev/spidev0.0 ;;
    *) DEV=/dev/gpiochip0 ;;  # bitbang은 GPIO만 있으면 된다
esac
# MQTT 아이디·비밀번호 (#135): 차 노드·소리 안내와 같은 파일. 없으면 비밀번호 없이 접속한다.
MQTT_ENV="${WATCHOUT_MQTT_ENV:-$HOME/shared/mqtt.env}"
LOG="$(dirname "$0")/autostart_oled.log"
# GPIO·SPI·I2C 장치가 준비될 때까지 기다리는 횟수와 간격 (2초 x 30번 = 최대 1분)
TRIES=30
WAIT_S=2

# 배터리 다리: 컨테이너를 최대 5분 기다리므로 뒤에서 따로 돌린다 (이미 켜져 있으면 그 스크립트가 그냥 끝남).
# 바퀴 보드 프로그램이 나중에 켜져도 배터리 값이 오기 시작하면 바로 보낸다.
BATTERY_SCRIPT="$ROOT/car/scripts/autostart_battery.sh"
if [ "${WATCHOUT_OLED_BATTERY:-1}" != "0" ] && [ -f "$BATTERY_SCRIPT" ]; then
    sh "$BATTERY_SCRIPT" >/dev/null 2>&1 &
fi

if pgrep -f "oled.mqtt_face" >/dev/null 2>&1; then
    echo "$(date -Is) already running" >>"$LOG"
    exit 0
fi
if [ ! -x "$PY" ]; then
    echo "$(date -Is) no python venv at $PY" >>"$LOG"
    exit 1
fi

i=0
while [ "$i" -lt "$TRIES" ]; do
    if [ -e "$DEV" ]; then
        cd "$ROOT" || exit 1
        if [ -f "$MQTT_ENV" ]; then
            set -a
            . "$MQTT_ENV"
            set +a
        fi
        # -u: 출력을 바로 로그에 쓴다 (연결됨·끊김 확인용)
        nohup "$PY" -u -m oled.mqtt_face --id "$CAR_ID" --driver "$DRIVER" --bus "$BUS" \
            --rotate "$ROTATE" \
            >>"$LOG" 2>&1 &
        echo "$(date -Is) started" >>"$LOG"
        exit 0
    fi
    i=$((i + 1))
    sleep "$WAIT_S"
done
echo "$(date -Is) $DEV not found after $((TRIES * WAIT_S))s (SPI·I2C·GPIO 확인)" >>"$LOG"
exit 1
