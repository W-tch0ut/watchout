#!/bin/sh
# 차가 켜질 때 로봇카 소리 안내(voice.mqtt_listener)를 차 본체(도커 밖)에서 켠다 (#68).
#
# 설치 (차 본체, 처음 한 번): docs/car-voice.md "자동으로 켜기" 참고
#   (crontab -l 2>/dev/null; echo "@reboot sh $HOME/watchout/voice/scripts/autostart_voice.sh") | crontab -
#
# 이 스크립트의 두 단계 위 폴더(voice/와 demo/가 있는 곳)에서 실행한다.
# 그 폴더의 .venv(sounddevice, paho-mqtt)와 voice/clips(펫 소리 파일)를 쓴다.
# MQTT 방송국(mosquitto)이 늦게 켜져도 mqtt_listener가 알아서 다시 연결한다.

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$ROOT/.venv/bin/python"
# 장치 번호는 켤 때마다 바뀔 수 있어 이름으로 찾는다. 안 되면 WATCHOUT_SPEAKER=0 처럼 번호를 준다.
DEVICE="${WATCHOUT_SPEAKER:-MAX98357A}"
CAR_ID="${WATCHOUT_CAR_ID:-wo-pi}"
LOG="$(dirname "$0")/autostart_voice.log"
# MQTT 아이디·비밀번호 (#135): 차 노드와 같은 파일. 없으면 비밀번호 없이 접속한다.
MQTT_ENV="${WATCHOUT_MQTT_ENV:-$HOME/shared/mqtt.env}"
# 스피커(앰프)가 준비될 때까지 기다리는 횟수와 간격 (5초 x 60번 = 최대 5분)
TRIES=60
WAIT_S=5

if pgrep -f "voice.mqtt_listener" >/dev/null 2>&1; then
    echo "$(date -Is) already running" >>"$LOG"
    exit 0
fi
if [ ! -x "$PY" ]; then
    echo "$(date -Is) no python venv at $PY" >>"$LOG"
    exit 1
fi

i=0
while [ "$i" -lt "$TRIES" ]; do
    if aplay -l 2>/dev/null | grep -q MAX98357A; then
        cd "$ROOT" || exit 1
        if [ -f "$MQTT_ENV" ]; then
            set -a
            . "$MQTT_ENV"
            set +a
        fi
        # -u: 출력을 바로 로그에 쓴다 (연결됨·끊김 확인용)
        nohup "$PY" -u -m voice.mqtt_listener --id "$CAR_ID" --speaker-device "$DEVICE" \
            >>"$LOG" 2>&1 &
        echo "$(date -Is) started" >>"$LOG"
        exit 0
    fi
    i=$((i + 1))
    sleep "$WAIT_S"
done
echo "$(date -Is) speaker MAX98357A not found after $((TRIES * WAIT_S))s" >>"$LOG"
exit 1
