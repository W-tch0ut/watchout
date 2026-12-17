# 로봇카 접속 방법

| 항목 | 값 |
|---|---|
| 호스트 이름 | `wo-pi` |
| 사용자 | `wo` |
| 비밀번호 | 팀 채팅 참고 |

노트북을 차와 같은 와이파이에 연결한 뒤 접속한다.

## SSH

```
ssh wo@wo-pi.local
```

## 화면 (VNC)

TigerVNC에 `wo-pi.local` 입력 → 사용자 `wo`, 비밀번호 입력

## 비밀번호 없이 접속 (선택)

Windows PowerShell에서 한 번 실행 (비밀번호 한 번 입력):

```
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh wo@wo-pi.local "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

`id_ed25519.pub`이 없으면 먼저 `ssh-keygen -t ed25519` 실행.

`~/.ssh/config`에 추가하면 `ssh wo-pi`로 접속할 수 있다:

```
Host wo-pi
  HostName wo-pi.local
  User wo
  ServerAliveInterval 30
```

## 참고

- 관리자 명령(`sudo`)은 같은 비밀번호를 쓴다.
- 도커는 `sudo` 없이 쓸 수 있다. 이미지: `ros:humble-export`
- 차를 쓸 때는 팀 채팅에 미리 알린다.

## 감시 노드 자동 실행 (#100)

Hiwonder controller는 마지막 속도를 계속 유지한다. 그래서 바퀴 명령을 보내던 노드가 죽으면 차가 계속 굴러간다.
감시 노드(`car/cmd_vel_watchdog_node.py`, #90)가 이를 막는다. 차가 켜질 때 저절로 켜지게 해 둔다.

- 하는 일: 움직이라는 명령이 오다가 **0.5초** 동안 끊기면 0 속도를 보낸다. 바퀴 노드는 움직이는 동안 0.1초마다 명령을 보내야 한다.
- 켜는 것은 감시 노드뿐이다. 카메라·바퀴 런치는 아래 "실행"대로 손으로 켜거나, "차 노드 자동 실행"(#165)을 설치해 함께 켠다(이미 켜져 있으면 또 켜지 않는다).

처음 한 번 설치 (차 본체, `sudo` 필요 없음). 코드는 아래 "코드" 단계대로 `~/shared/watchout/car`에 올려 둔다.

```
(crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_watchdog.sh") | crontab -
crontab -l
```

확인: 차를 다시 켜고 1분쯤 뒤

```
cat ~/shared/watchout/car/scripts/autostart_watchdog.log    # "started" 한 줄
docker exec h1-car pgrep -af cmd_vel_watchdog               # python3 -m car.cmd_vel_watchdog_node
```

- 스크립트는 컨테이너가 준비될 때까지 최대 5분 기다리고, 이미 켜져 있으면 또 켜지 않는다.
- 2026-12-01 확인: 라즈베리파이가 켜지고 17초 뒤 자동으로 켜짐.
- 끄려면 `crontab -e`에서 그 줄을 지운다.

## 차 노드 자동 실행 (#165)

차를 켜면 폰 앱에서 바로 쓸 수 있게, 아래 "폰 앱에 실제 차 연결하기"의 탭 1~3(카메라·바퀴·차 노드)을 저절로 켠다.

- 순서: 컨테이너 → Wi-Fi 주소 → mosquitto가 준비될 때까지 기다림(각각 최대 5분) → 카메라·바퀴 런치(다른 스크립트가 1분 안에 켜면 그대로 씀, 아니면 켬) → 차 노드. 차 노드가 이미 켜져 있으면 또 켜지 않는다.
- 켤 때 설정: `--vision none`(낙상 확인에 y/n을 칠 사람이 없어 비전 AI #46 전까지 항상 "판단 못 함" `checked:false`, 폰이 보호자에게 "확인 못 한 낙상 의심"으로 알림, #262), `--home-after-s 20`(일이 끝나고 20초 조용하면 팔 접고 집으로, 2026-12-17 사용자 결정. 전에는 0 = 끔), `--home-start docked`(차는 주차 자리에서 켠다고 보고 처음 위치를 기억. 켠 뒤 옮겨도 집 가기 때 먼저 둘러보고 마커로 다시 잡음), `--host <Wi-Fi 주소>`.
- 켜진 뒤 명령이 오기 전에는 차가 움직이지 않는다.

처음 한 번 설치 (차 본체, `sudo` 필요 없음). 위 "감시 노드 자동 실행"도 함께 설치해 둔다.

```
(crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/car/scripts/autostart_car_node.sh") | crontab -
crontab -l
```

확인: 차를 다시 켜고 1~2분 뒤 폰 앱 → 🚗 로봇카 → 로봇카 찾기에 "WatchOut 로봇카"가 보인다.

```
cat ~/shared/watchout/car/scripts/autostart_car_node.log    # "started car node, host …"
docker exec h1-car tail /tmp/car_node.log                   # ready: …, MQTT connected
```

- **다른 바퀴 노드나 시험 도구를 쓰기 전에 차 노드를 끈다** (두 노드가 같은 바퀴에 명령하면 서로 덮어쓴다). 노드가 0 속도를 보내고 꺼진다:
  `docker exec h1-car pkill -INT -f '[w]atchout_car_node'`
- 낙상 시험에서 y/n으로 정하려면 위처럼 끄고 아래 "실행" 탭 3을 손으로 켠다.
- 노드가 중간에 죽으면 다시 켜지지 않는다. 손으로 켜거나 차를 다시 켠다.
- 자동 실행을 끄려면 `crontab -e`에서 그 줄을 지운다.

## 팔 서비스 자동 실행 (#219)

팔 보드·손목 카메라는 한 프로그램만 열 수 있어서 팔 서비스(`arm/scripts/30_arm_service.py`, #123) 하나가 열어 둔다.
지킴이 `arm/scripts/arm_keeper.sh`가 차 본체에서 돌며 그 팔 서비스를 **늘 하나만** 켜 둔다.

- 팔 보드가 USB에 보이면 켠다. 켜지면 팔에 힘만 들어가 지금 자세를 붙잡고, 명령(`arm/cmd`)이 올 때만 움직인다.
- 팔 보드 USB가 빠졌다 다시 붙으면 팔 서비스를 다시 켠다(옛 연결을 붙잡고 "관절 값을 못 읽었어요"만 내기 때문).
- 두 개가 떠 있으면 모두 끄고 하나만 켠다(같은 MQTT 이름으로 서로 끊음).
- MQTT 비밀번호는 `~/shared/mqtt.env`를 컨테이너 안에서 읽기만 한다(없으면 비밀번호 없이).

처음 한 번 설치 (차 본체, `sudo` 필요 없음):

```
(crontab -l 2>/dev/null; echo "@reboot sh /home/wo/shared/watchout/arm/scripts/arm_keeper.sh") | crontab -
crontab -l
```

확인:

```
tail ~/shared/arm_keeper.log                # "start arm service …" → "arm service ready"
docker exec h1-car tail /tmp/arm_service.log
```

- **다른 팔 도구(보정·시험 스크립트)를 쓸 때**는 먼저 지킴이를 쉬게 하고 팔 서비스를 끈다:
  `touch ~/shared/.arm_keeper_off; docker exec h1-car pkill -INT -f 30_arm_service` (다 쓰면 `rm ~/shared/.arm_keeper_off`)
- 지킴이 자체를 끄려면 `pkill -f arm_keeper.sh`. 자동 실행을 끄려면 `crontab -e`에서 그 줄을 지운다.
- 팔 코드를 다른 폴더(개인 복사본 등)에서 돌리면 `ARM_DIR=/home/ubuntu/shared/mobile_arm`을 앞에 붙인다.
  지킴이는 잠금 파일 하나(`/tmp/arm_keeper.lock`)를 같이 써서 둘이 동시에 돌지 않는다.
- `arm/legacy/`의 옛 프로그램(#92 초안)은 운영에서 쓰지 않는다. `21_grab_service.py --mqtt`는 가상 시험 전용 토픽(`arm_sim/…`)만 쓴다.

## 폰 앱에 실제 차 연결하기 (#82)

PC 데모 로봇카(`demo/car.py`) 대신 **실제 차가** 폰과 직접 이야기한다. 메시지 형식은 `docs/demo.md`의 MQTT 규약과 같다.
코드: `car/watchout_car_node.py`, 그림: `docs/uml/real-car-link.puml`

### 처음 한 번 준비

1. **MQTT 브로커 (차 본체, 컨테이너 밖)**: 폰이 접속하는 우체국이다. 차를 켜면 자동으로 뜬다.

   ```
   sudo apt install -y mosquitto
   printf 'listener 1883 0.0.0.0\nallow_anonymous true\n' | sudo tee /etc/mosquitto/conf.d/watchout.conf
   sudo systemctl restart mosquitto
   ```

   비밀번호를 걸려면 아래 "MQTT 비밀번호 켜기·끄기"를 본다.
   mosquitto를 설치할 수 없으면 노드를 `--embedded-broker`로 실행한다 (컨테이너에 `amqtt` 설치 필요).
2. **MQTT 라이브러리 (컨테이너 안)**: `docker exec h1-car python3 -m pip install paho-mqtt==2.2.0`
3. **코드 (PC PowerShell, 리포 폴더에서)**: 차 본체 `~/shared`는 컨테이너의 `/home/ubuntu/shared`와 같은 폴더다.
   `car/`와 `demo/protocol.py`만 쓴다 (`demo/.venv`는 올리지 않는다). 코드를 고치면 `scp`만 다시 하고 노드를 다시 켠다.

   ```
   ssh wo@<차 IP> "mkdir -p ~/shared/watchout/demo"
   scp -r car wo@<차 IP>:~/shared/watchout/
   scp demo/__init__.py demo/protocol.py wo@<차 IP>:~/shared/watchout/demo/
   ```

   PC에서 `wo-pi.local`을 못 찾으면(`Could not resolve hostname`) 차에서 `hostname -I`로 IP(`192.168.0.…`)를 보고 IP로 접속한다.
   `172.17.…`은 도커 내부 주소라 쓰지 않는다. IP는 차를 다시 켜면 바뀔 수 있다.

### MQTT 비밀번호 켜기·끄기 (#135)

비밀번호가 없으면 같은 Wi-Fi의 누구나 차·팔에 명령(`move`, `grab`, 팔 `pose` …)을 보낼 수 있다. 그래서 브로커에 아이디·비밀번호를 건다.
**비밀번호는 코드·깃허브·채팅에 적지 않는다.** 차 본체에서만 만들고, 커밋하지 않는 파일에 둔다.

| 아이디 | 누가 쓰나 | 어디에 넣나 |
|---|---|---|
| `watchout-car` | 차 노드 · 팔 서비스 · 소리 안내 (모두 차 안) | 차 본체 `~/shared/mqtt.env` (권한 600) |
| `watchout-phone` | 폰 앱 | 폰 🚗 로봇카 화면의 아이디·비밀번호 팝업 (#189) |

`~/shared/mqtt.env` 모양 (컨테이너에서는 `/home/ubuntu/shared/mqtt.env`로 보인다):

```
WATCHOUT_MQTT_USER=watchout-car
WATCHOUT_MQTT_PASS=<차에서 만든 긴 무작위 글자>
```

- 차 노드·소리 안내의 자동 실행 스크립트가 이 파일을 읽는다. 손으로 켤 때는 먼저 `set -a; . ~/shared/mqtt.env; set +a`
  (컨테이너 안은 `/home/ubuntu/shared/mqtt.env`). 파일이 없으면 지금처럼 비밀번호 없이 접속한다.
- 아이디만 있고 비밀번호가 없는 등 반쪽 설정이면 차 노드·팔 서비스가 켜지자마자 `MQTT 설정 오류`로 멈춘다.
- 브로커가 거절하면 `MQTT connected` 대신 `MQTT refused (Bad user name or password)`가 찍힌다.
- PC 데모(`demo/car.py`)·팔 프로그램(PC)도 같은 환경변수를 읽는다. 팔은 옛 이름 `MOBILE_ARM_MQTT_USER`·`_PASS`도 된다.

**켜기** (차 본체 `ssh wo@<차 IP>`, 폰·소리 안내·팔 담당과 같은 날 함께):

```
umask 077
# 1) 비밀번호 두 개를 무작위로 만든다 (화면·명령 기록에 남기지 않고 파일로만)
CAR_PW=$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-24)
PHONE_PW=$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-24)
printf 'WATCHOUT_MQTT_USER=watchout-car
WATCHOUT_MQTT_PASS=%s
' "$CAR_PW" > ~/shared/mqtt.env
printf 'watchout-car:%s
watchout-phone:%s
' "$CAR_PW" "$PHONE_PW" > /tmp/mqtt_passwd
printf '%s
' "$PHONE_PW" > ~/mqtt_phone_password.txt   # 폰에 한 번 넣고 지운다
unset CAR_PW PHONE_PW
# 2) mosquitto용 파일로 바꿔(해시) 옮긴다
mosquitto_passwd -U /tmp/mqtt_passwd
sudo install -o root -g mosquitto -m 640 /tmp/mqtt_passwd /etc/mosquitto/passwd && rm /tmp/mqtt_passwd
# 3) 이름 없는 접속을 막는다
printf 'listener 1883 0.0.0.0
allow_anonymous false
password_file /etc/mosquitto/passwd
' | sudo tee /etc/mosquitto/conf.d/watchout.conf
sudo systemctl restart mosquitto
# 4) 차 프로그램을 다시 켠다 (새 비밀번호로 접속)
docker exec h1-car pkill -f car.watchout_car_node; sh ~/shared/watchout/car/scripts/autostart_car_node.sh
pkill -f voice.mqtt_listener; sh ~/shared/watchout/voice/scripts/autostart_voice.sh
```

- 확인: `tail /tmp/car_node.log`(컨테이너 안)에 `MQTT connected (Success)`, 비밀번호 없이는 막히는지
  `mosquitto_sub -h localhost -t '#' -C 1 -W 3` → `Connection error: Not authorized`.
- 폰: 차에 붙으면 아이디·비밀번호 팝업이 뜬다 → `watchout-phone`과 `cat ~/mqtt_phone_password.txt` 값을 넣고, 넣은 뒤 `rm ~/mqtt_phone_password.txt`.
- 팔 서비스(`30_arm_service.py`)는 켜기 전에 `set -a; . /home/ubuntu/shared/mqtt.env; set +a`.
- 손으로 시험할 때 `mosquitto_pub`·`mosquitto_sub`는 비밀번호가 명령 줄에 남지 않게 설정 파일로 준다:
  `printf -- '-u watchout-car
-P %s
' "$(grep PASS ~/shared/mqtt.env | cut -d= -f2-)" > ~/.config/mosquitto_pub` (`mosquitto_sub`도 같은 이름 파일, 권한 600).

**되돌리기** (비밀번호 끄기): 차 쪽 프로그램은 `mqtt.env`가 있어도 비밀번호 없는 브로커에 그대로 붙는다.

```
printf 'listener 1883 0.0.0.0
allow_anonymous true
' | sudo tee /etc/mosquitto/conf.d/watchout.conf
sudo systemctl restart mosquitto
```

비밀번호를 바꿀 때는 "켜기"를 처음부터 다시 한다(두 파일을 새로 만듦). 비밀번호가 새어 나갔다고 생각되면 바로 바꾼다.

### 실행 (터미널 5개)

| 탭 | 들어가기 | 명령 | 확인 |
|---|---|---|---|
| 0 차 본체 | `ssh wo@<차 IP>` | `systemctl is-active mosquitto` | `active` |
| 1 카메라 | + `docker exec -it h1-car zsh` | `ros2 launch peripherals depth_camera.launch.py` | `ERROR` 없음 |
| 2 바퀴 | 〃 | `ros2 launch controller controller.launch.py` | `[ros_robot_controller] ... start` |
| 4 확인 | 〃 | `ros2 topic hz /ascamera/camera_publisher/depth0/image_raw` (`rgb0/image`도) | 15 Hz 근처 |
| 3 이 노드 | 〃 | `cd /home/ubuntu/shared/watchout` 후 `python3 -m car.watchout_car_node --vision ask --host <차 IP>` | `ready: ...`, `MQTT connected (Success)` |

- 컨테이너는 **`zsh`로** 들어간다. `bash`로 들어가면 `.typerc`를 안 읽어 `ROS_DOMAIN_ID`가 비고, 노드가 `⚠ ROS_DOMAIN_ID=None`을 띄운다.
- 카메라가 `uvc_open:Busy` / `ret: -82`로 안 열리면 카메라 USB를 뽑았다 다시 꽂는다 (앞서 비정상 종료돼 잠긴 상태).
- `--host`: 폰에 알려 줄 차 주소. 안 주면 자동으로 찾지만, 도커 주소를 잘못 고르지 않게 적어 준다.
- **끌 때는 탭 3(노드) → 2(바퀴) → 1(카메라) 순서**로 `Ctrl+C`. 노드가 먼저 0 속도를 보내고 꺼진다. `h1-car` 컨테이너 자체는 끄지 않는다.
- 폰 앱 → 🚗 로봇카 → 로봇카 찾기 → **"WatchOut 로봇카"**. 폰과 차는 같은 와이파이여야 한다.
- 워치 없이 명령 시험 (탭 0, 처음 한 번 `sudo apt install -y mosquitto-clients`):

  ```
  mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/cmd -m '{"cmd":"approach","target":"user"}'
  mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/cmd -m '{"cmd":"stop"}'
  ```

- 낙상 시험: 워치 개발자 모드의 🆘 낙상 감지 데모 → 낙상 테스트 → 탭 3에서 y/n. 결과 줄 `fall result sent: confirmed=True, moving=False, photo=8KB`에서
  `photo=none`이면 컬러 영상을 못 받은 것이다 (위에 `no color frame` 경고가 함께 나온다). 확정(y)이면 폰이 보호자에게 **진짜 문자**를 보내니 보호자 번호를 팀원 번호로 둔다.
- `--vision ask`: 낙상 확인 때 노드 터미널에서 y/n으로 쓰러짐을 정한다 (`auto` 항상 쓰러짐, `deny` 항상 아님, 기본 `none` 판단 못 함 `checked:false`. `ask`인데 입력 창이 없으면 판단 못 함으로 보낸다). 실제 비전 AI는 #46.
- `--speed 0.2`(m/s, 최대 0.3), `--turn-speed 1.0`(rad/s), `--approach-s 5`(이리 와 최대 초). 바퀴가 안 돌면 배터리(`http://차주소:8081`, 7.4V 근처면 충전)와 속도를 확인한다.

### 차가 하는 일

| 명령 | 차 |
|---|---|
| `stop` | 받는 즉시 0 속도 (언제나 가장 먼저) |
| `approach`, `follow` | 앞으로 천천히 최대 `--approach-s`초. 70cm부터 느려지고 40cm 앞에서 멈춘다(#80). 1초 넘게 막혀 있으면 "사용자 앞에 왔어요" |
| `move` | 앞 최대 100cm(장애물 판단), 뒤 최대 30cm(뒤에는 카메라 없음) |
| `turn` | 제자리 회전 최대 180° (왼쪽 +) |
| `strafe` | 옆걸음 최대 15cm (왼쪽 +). 옆은 카메라가 못 봐서 천천히 (10cm 이하는 0.05m/s) |
| `grab` | 아직 못 함 → 폰에 안내 |
| `go_home` | 하우스(집)로 돌아가 후면주차한다 (아래 "하우스" 참고). 이미 주차 자리면 "이미 집에 있어요" |
| 낙상 의심 | 다가가기 → 컬러 사진 → 쓰러짐 판단 → `fall/result`. 확정일 때만 움직임·사진(320×240) |
| (자동) | 일이 끝나고 20초 동안 명령이 없으면 집으로 간다. 응급 확정·멈춤 뒤에는 다음 명령까지 안 간다 |

안전: 모든 움직임은 몇 초 안에 끝나고, 브로커와 연결이 끊기면 바로 멈춘다. 노드를 끌 때 0 속도를 여러 번 보낸다.
노드가 전원 차단 등으로 갑자기 죽으면 controller가 마지막 속도를 유지할 수 있으니, 처음 시험은 바퀴를 띄우고 한다.
사진은 차에 저장하지 않는다. 문자는 차가 아니라 폰이 보낸다.

### 하우스(집) 준비와 시험

차는 "보낸 속도 + 자이로로 어림한 위치"로 집 앞까지 가서, 벽의 마커를 보며 다가간 뒤 **180° 돌아 뒤로 들어간다(후면주차)**.
그래서 쉬는 동안 카메라는 방을 보고, 명령이 오면 앞으로 바로 나간다. 기준값은 CLAUDE.md "로봇카 판단 기준값"의 하우스 줄에 있다.

```
 벽 ┃▣ 마커(바닥에서 9.3cm)
    ┃ 20cm  ← 주차 자리: 차 중심, 카메라는 방 쪽(→)
    ┃ 50cm  ← 돌기 지점: 여기서 180° 돌고 뒤로 30cm
    ┃ 70cm  ← 입구 지점: 여기서 벽을 보고 서서 마커로 다시 잰다
```

1. **집**: 가장 간단하게는 [`docs/home/home-marker-a4.pdf`](home/home-marker-a4.pdf) 한 장을 벽에 붙이면 그 앞이 집 자리다.
   상자 집을 쓰려면 앞이 뚫린 상자의 뒷벽에 붙인다. 안쪽 폭은 차 폭(17.5cm) + 좌우 여유 5cm 이상, 높이는 팔 꼭대기(35cm)보다 높게(40cm 이상).
   차는 벽 앞 50cm에서 돌므로, 상자 앞면이 벽에서 약 35cm보다 앞으로 나와 있으면 돌다가 부딪힌다.
2. **마커 인쇄**: `home-marker-a4.pdf`를 **실제 크기(100%), '용지에 맞춤' 끄고** 인쇄 → 맨 위 칸에 카드(교통·체크카드, 85.6 × 54mm)를 올려 **딱 맞는지** 확인(자가 있으면 검은 사각형 17cm) →
   PDF에 "실제 크기로 인쇄" 설정이 들어 있어 보통은 인쇄 창이 100%로 열린다. 카드보다 칸이 작으면 '용지에 맞춤'으로 줄어든 것이니 다시 인쇄한다.
   남에게 인쇄를 부탁할 때: "A4 한 장, 실제 크기 100%('용지에 맞춤' 끄기), 흑백, 광택 없는 종이로 뽑아 주세요. 위 칸에 카드를 올려 딱 맞으면 됩니다."
   →
   **종이 아래 가장자리를 바닥에 닿게**, 평평하게 붙인다 (마커 가운데가 바닥에서 약 10.5cm. 위치 계산에 높이는 안 쓰니 렌즈 높이와 꼭 같지 않아도 된다). 흰 여백을 자르지 않는다.
   마커는 A4에 들어가는 가장 큰 **17cm**다 (8cm는 실물에서 약 1.5m, 17cm는 가짜 카메라 계산으로 약 3~4m까지 읽힘). 노드 기본 `--home-marker-size-m`도 0.17이라, **옛 8cm 마커를 쓰면 거리가 두 배 넘게 틀린다** (그때는 `--home-marker-size-m 0.08`).
   다시 만들기: `python -m tools.make_home_marker_sheet docs/home/home-marker-a4.pdf` (OpenCV·Pillow 필요).
3. **차 컨테이너에 aruco가 있는지**: 2026-12-03 확인함 (`h1-car` OpenCV 4.5.4에 `cv2.aruco.detectMarkers` 있음).
   다시 볼 때 (PowerShell에서 따옴표가 깨지지 않게 따옴표 없는 형태로):
   `ssh wo@<차 IP> "docker exec h1-car python3 -c 'import cv2; print(cv2.__version__); print(cv2.aruco.detectMarkers)'"`
   → `<built-in function detectMarkers>`가 나오면 된다. `AttributeError`가 나면 노드가 `home marker off`를 띄우고 `go_home`은 "꺼져 있어요"라고 답한다.
   팀 공용 컨테이너라 OpenCV를 다른 버전으로 덮어쓰지 말고 팀과 먼저 상의한다.
4. **노드를 켠다** (어디서 켜도 된다): 주차 자리는 차 **뒤**가 마커 쪽, 카메라가 방 쪽. 마커가 차 뒤 한가운데, 차 중심에서 20cm(`--home-dock-gap-m`).
   기본(`--home-start unknown`)은 어디인지 모르고 켰다고 보고, 처음 집에 갈 때 제자리에서 돌며 마커부터 찾는다. 켠 뒤 손으로 옮겨도 된다.
   주차 자리에 놓고 켰고 옮기지 않을 거면 `--home-start docked`가 더 정확하다.
   집 가기를 시작할 때 3초 안에 마커를 본 게 아니면 **먼저 둘러본다** (기억은 손으로 옮기거나 바퀴가 미끄러지면 틀린다).
   30° 돌고 0.8초 서서 보기를 한 바퀴 + 한 칸(약 25초). 찾으면 마커로 위치·방향을 다시 잡고, 못 찾으면(너무 멂) 기억으로 입구 쪽으로 가다가 보이면 고친다.
   가짜 차 시험(손으로 옮김 200번, 기억은 엉뚱): 마커가 보이는 거리 안이면 모두 주차. 보이는 거리 밖이고 기억도 틀리면 "집을 못 찾았어요".
   둘러봐도 안 보이고 기억도 없으면(방 반대편 구석 등), 서서 볼 때 잰 앞 거리로 **가장 넓게 빈 쪽**으로 최대 1m 가서(앞 0.40m에 막히면 거기서) 다시 둘러본다. 최대 2번, 사방이 0.9m보다 좁으면 "집을 못 찾았어요".
   가짜 차 시험(4m × 4m 방, 기억 없이 아무 데서나 150번): 마커가 3m까지 보이면 150번 모두 주차, 2m까지만 보이면 147번.
   마커 크기를 바꿨으면 차 노드는 `--home-marker-size-m <m>`, 확인 도구 `home_marker_check`는 `--marker-size-m <m>`로 맞춘다.
   자동 복귀(일 끝나고 20초 조용하면 집으로) 때 마커를 아직 못 봤으면 폰에 "자동 복귀를 위해 마커를 찾습니다"를 띄우고 돌며 마커부터 찾는다. 한 바퀴 돌아도 못 찾으면 "집을 못 찾았어요"로 끝내고 다음 명령까지 다시 가지 않는다.
   이때 차 방향은 마커 각도로 정하는데 한 장은 ±8° 틀릴 수 있어서, 벽 앞에 서서 약 1초(10장) 평균 낸 뒤부터 자이로만 믿는다.
   시험(가짜 차, 각도 ±8° 흔들림 50번): 모두 주차, 각도 최대 약 5°·좌우 최대 약 2.4cm 틀림. 주차 자리에서 켠 것보다는 덜 정확하다.
5. **자이로 부호 확인** (180°를 정확히 돌려고 `/imu`의 z 회전 속도를 쓴다):
   `ros2 topic echo /imu --field angular_velocity.z` 를 띄우고 차를 손으로 **왼쪽(반시계)**으로 돌린다 → **+** 값이면 기본 그대로,
   **−** 값이면 노드에 `--imu-yaw-sign -1`. `/imu`가 없으면 `--imu-yaw-sign 0`(보낸 속도로만 어림, 10% 미끄러지면 18° 틀림).
   부호가 틀려도 노드가 처음 돌 때(약 1초) 보낸 방향과 비교해 스스로 뒤집고 로그에 `imu yaw sign looked reversed → flipped`를 남긴다. 이 로그가 보이면 다음부터 `--imu-yaw-sign -1`로 켠다.
   (2026-12-04 `wo-pi`: 왼쪽 90° → +89°, 부호 맞음)
   **차를 움직이지 않고 한 번에 보기**: 컨테이너(`zsh`)에서 `python3 -m car.home_marker_check`. 켤 때 차가 마커를 똑바로 보게 놓는다.
   - `gyro:` 켠 뒤로 돈 각도 (왼쪽으로 90° 돌리면 +90° 근처)
   - `marker:` 마커 각도까지 쓴 위치 (각도가 ±8°씩 튀어 좌우가 크게 흔들려도 정상)
   - `주행:` 실제 집 가기가 쓰는 값 (방향은 자이로, 위치만 마커). 벽 앞 70cm 가운데면 x≈+0.50, 좌우 0~2cm
   - `사진 …`: 크기·형식·밝기·네모 후보 수. 마커가 안 보일 때 까닭을 좁힌다
   속도 명령을 보내지 않으니 다른 노드가 켜져 있어도 된다. 사진은 저장하지 않는다.
6. 시험 (처음은 바퀴를 띄우지 말고 바닥에서, 손은 `stop` 명령 위에). 폰 🚗 로봇카 탭 **🏠 제자리로** 버튼도 같은 `go_home`을 보낸다:

   ```
   mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/cmd -m '{"cmd":"move","dist_cm":60}'
   mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/cmd -m '{"cmd":"go_home"}'
   ```

   첫 줄: 방 쪽으로 60cm 간다. 둘째 줄: 벽 쪽으로 돌아가 마커 앞에서 180° 돌고 뒤로 들어간다 → `go_home finished: docked`.
   폰 🚗 로봇카 탭에 단계가 바뀔 때마다 "집 앞으로 가는 중 → 집 쪽으로 도는 중 → 집 마커를 보는 중 → 마커를 보며 집에 다가가는 중 → 뒤돌아서는 중 → 뒤로 주차하는 중"이 뜨고,
   끝나면 "집에 도착했어요"나 못 간 까닭("집을 못 찾았어요…" 등)이 뜬다. 차 로그에는 `go_home stage: ...`로 남는다.
   마커를 못 찾았거나 놓쳤으면 괄호 안에 까닭이 붙는다:
   - `컬러 카메라 사진이 안 와요` / `컬러 카메라 정보(camera_info)가 안 와요` → 카메라 노드·토픽(`/ascamera/camera_publisher/rgb0/...`) 확인
   - `카메라 사진을 못 읽어요: ...` → 사진 형식(encoding)이 bgr8·rgb8이 아님
   - `카메라 사진 좌우가 뒤집혀 있어요` → 카메라가 거울 사진을 보냄 (뒤집어서 읽게 고쳐야 함)
   - `다른 마커(id N)만 보였어요` → 다른 번호 마커를 인쇄함
   - `사진 N장에서 마커가 안 보였어요` → 사진은 잘 오는데 마커가 화면에 없음: 높이·조명·거리(입구 0.70m에서 보여야 함) 확인
   "집 앞에 똑바로 못 섰어요"는 마커는 봤지만 세 번 맞춰도 안 맞은 것이다. 괄호 안에 마지막으로 잰 값이 붙는다 (예: `마커 앞에서 오른쪽으로 12cm 벗어남, 각도 3°`, 좌우는 마커를 바라보는 사람 기준).
   매번 같은 쪽으로 비슷하게 벗어나면 카메라가 차 가운데에 있지 않거나 `--lens-x-m`이 틀린 것, 매번 다르면 마커가 기울었거나 구겨진 것이다.
   다 들어간 뒤 차 중심이 마커에서 20cm ± 5cm, 카메라가 방을 똑바로(± 5°) 보는지 자로 잰다.
- `--lens-x-m`: 차 중심(앞뒤 바퀴 축 한가운데) → 컬러 렌즈 앞면까지 앞쪽 거리. 2026-12-03 줄자로 8~10cm → 기본 0.09. 자동 복귀를 끄려면 `--home-after-s 0`.
- 뒤로 들어가는 30cm는 카메라가 못 보는 쪽이라 기억(보낸 속도 + 자이로)으로만 간다. 바퀴가 10% 미끄러지면 3cm쯤 덜 들어간다. 그 30cm 안에는 물건을 두지 않는다.
- 위치 어림은 이 노드가 보낸 속도만 센다. 다른 노드(`approach_node` 등)가 바퀴를 움직이면 그만큼은 모른다 → 마커를 찾아 돈다.

### 폰의 "연결됨"이 진짜인지 확인 (#126)

폰은 1초마다 자기한테 확인 편지(`ping`, `{"ts":…,"every_ms":1000}`)를 보내고, 15초 동안 아무것도 못 들으면 "로봇카 응답 없음"을 띄우고 연결을 새로 만든다.
차 노드도 이 편지를 듣고, 받은 적이 있는데 3초 동안 안 오면(예전 폰 앱처럼 `every_ms`가 없으면 12초) 하던 동작을 스스로 멈춘다 (`car/link_guard.py`).
노드는 접속하면 `online {"online":true}`를 붙여 두고(retained), 꺼지거나 죽으면 `{"online":false}`가 붙는다(유언).
그림: `docs/uml/phone-watch-link.puml`의 `phone-watch-link-liveness`.

탭 0(차 본체)에서 한 창을 열어 둔다: `mosquitto_sub -v -t 'watchout/cars/wo-pi/#'`

| 시험 | 하는 법 | 기대 |
|---|---|---|
| 평소 | 폰 연결 후 30초 둔다 | 창에 `watchout/cars/wo-pi/ping/phone-…`이 1초마다 나온다. `ss -tn \| grep 1883`에 폰 주소가 `ESTAB` |
| 출생 신고 | 노드를 켠다 | 창에 `online {"online": true}`. 폰 연결 직후에도 바로 받는다 |
| 노드 정상 종료 | 탭 3에서 `Ctrl+C` | 창에 `online {"online": false}`, 폰은 바로 "로봇카 프로그램이 꺼져 있어요" |
| 노드 갑자기 죽음 | 탭 0에서 `pkill -9 -f watchout_car_node` | 약 22초 안에(keepalive 15초 × 1.5) mosquitto가 `{"online": false}`를 붙이고, 폰도 같은 안내 |
| 다시 켜짐 | 노드를 다시 켠다 | 폰이 스스로 "연결됨"으로 돌아온다 (폰에서 아무것도 안 눌러도) |
| 브로커 재시작 | `sudo systemctl restart mosquitto` | 폰이 잠깐 "연결 끊김" → 10초 안에 다시 "연결됨" |
| 폰↔차 길이 끊김 (#126 증상) | 폰 Wi-Fi를 30초 껐다 켜거나, 화면을 끄고 3분 뒤 켠다 | 15초 안에 "로봇카 응답 없음 · 다시 연결하는 중" → 다시 "연결됨". 그 사이 채팅 "이리 와"는 "연결 안 됨"으로 답한다 (조용히 버리지 않는다) |

PC 데모(`demo/car.py`, amqtt)에서도 같은 시험을 할 수 있다. PC에서 엿보기는 paho로 `watchout/#`을 구독한다.
amqtt는 CONNECT 전에 끊긴 연결을 닫지 않아 `netstat`에 `CLOSE_WAIT`이 남고 `No data to decode MQTT packet fixed header`를 찍는다.
이것은 브로커 쪽 찌꺼기일 뿐이고, 폰은 위 확인으로 스스로 다시 연결한다.

### 실제 차 시험 결과 (2026-11-30, 바퀴 띄움)

| 시험 | 결과 |
|---|---|
| 이리 와 (`mosquitto_pub`) | 바퀴가 돌고 5.0초 뒤 `time_up`으로 멈춤 |
| 움직이는 도중 멈춤 | 출발 0.8초 뒤 `STOP` → 바로 멈춤 |
| 폰에서 찾기·연결 | "WatchOut 로봇카" 발견, 연결됨 |
| 낙상 n | 다가가기 → `confirmed=False`, 문자 없음 |
| 낙상 y (앞에 물건) | 1.1초 뒤 `blocked (obstacle)` = 도착으로 보고 확인 → `confirmed=True` |
| 낙상 y (앞이 빔) | 5초 다가가기 → `confirmed=True, moving=False, photo=8KB`, 보호자 문자·보호자 앱 사진 확인 |
| 노드 종료 | `MQTT disconnected → stopped` |

### 폰 버튼 판 시험 (2026-12-03, #137)

폰 🚗 로봇카 탭의 📣 이리 와 · ✋ 멈춰와 🎮 다른 명령(`CarButtons`)으로 실제 차(`wo-pi`)를 움직여 봤다.
차 노드만 켜고(다른 시험 프로그램은 끔), 처음은 바퀴를 띄우고 한다. 폰은 갤럭시 A17(SM-A175N).

| 시험 | 결과 |
|---|---|
| 폰에서 찾기·연결 | `wo-pi`가 저절로 나오고 연결됨, "응답 없음" 안 뜸 |
| ✋ 멈춰 (아래 고정 버튼·위 버튼) | 바로 멈춤 |
| ⬆ 앞으로 · ⬇ 뒤로 · ↺ ↻ 돌기 · ⬅ ➡ 옆걸음 | 버튼대로 움직이고 멈춤 |
| 📣 이리 와 | 앞으로 다가가다 멈춤, 가는 도중 ✋ 멈춰로 바로 섬 |
| 가져오기 5개 | 바퀴 안 움직이고 폰에 안내 글 (아직 못 하는 기능) |
| 워치 빛 신호 (📣 이리 와 → 워치 깜빡임) | **아직 안 함** (워치 없이 시험). 워치가 연결돼 있지 않아도 폰 앱은 문제없음 |
