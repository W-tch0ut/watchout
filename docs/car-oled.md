# 로봇카 OLED 얼굴

로봇카 라즈베리파이 5에 **OLED**(128×64 흑백, 2.42인치 SSD1309)를 달고, 펫 **눈 표정**과 **상태 글자**를 보여 준다.
코드는 `oled/`에 있다. 소리 안내(`voice/`, [car-voice.md](car-voice.md))와 같은 방식으로,
차 본체(도커 밖)에서 MQTT 상태를 따로 듣고 화면만 바꾼다. 화면 쪽이 멈추거나 고장 나도 **주행에는 영향이 없다.**

## 무엇을 보여 주나
| 차 상태 (`watchout/cars/{id}/status`의 `state`) | 표정 | 글자 |
|---|---|---|
| `searching` / `grabbing` | 윗부분이 평평한 집중한 눈, 1.5초마다 왼쪽·가운데·오른쪽으로 두리번 | 찾는 중 / 집는 중. 차 노드는 주인·집 마커를 찾는 동안에도 `moving`으로 보내므로, `moving`의 `msg`에 "찾"이 있으면 찾는 중으로 본다 |
| `idle` / `moving` / `approaching` / `following` / `delivering` / `hello_watchout` | 동그란 눈 (4초마다 깜빡) | 쉬는 중 / 가는 중 / 다가가는 중 / 따라가는 중 / 가져가는 중 / hello WatchOut |
| `arrived` (집 도착 "집에 도착했어요"는 3초 뒤 쉬는 중으로) | 웃는 눈 ^ ^ | 도착! |
| `show` (재롱 1·2) | 하트 눈 ♥ ♥ ↔ 웃는 눈 ^ ^ + 음표 ♪, 1.6초(재롱 음악 150BPM 4박 = 1마디)마다 번갈아 | (글자 없음) |
| 물어와 건네기: 차가 팔에 `release`를 보내고 **10초** 동안 (팔이 사람 쪽으로 뻗는 중) | 동그란 눈 | 기다려 주세요 |
| 물어와 건네기: `release` **10초** 뒤부터 팔이 끝낼 때까지 | 웃는 눈 ^ ^ 이 0.5초마다 통통 | 가져가 주세요 |
| 팔이 물건을 잡는 동안 (차 → 팔 `grab`부터 팔 `done`까지) | 집중한 눈, 두리번 | 집는 중 |
| 집 가기 중 (`moving`의 `msg`에 "집", 마커를 "찾"는 중은 찾는 중) | 동그란 눈 + 왼쪽 위 집 그림 | 집에 가는 중 |
| 조이스틱 조종 중 (`moving`의 `msg`가 "🎮 조종 중") | 동그란 눈이 조이스틱 쪽(앞이면 위, 왼쪽이면 왼쪽)으로 쏠림 | 조종 중 |
| 멈춘 까닭 (아래 표, **60초** 동안, 그 뒤 쉬는 중) | 까닭마다 | 까닭마다 |
| 쉬는 중인데 배터리 **10%** 이하 | 감은 눈 - - | 충전해 주세요 |
| 쉬는 중·기다리는 중인데 팔 보드 USB가 빠졌거나 팔 서비스 소식(`arm/status`)이 **10초** 넘게 없음 | 감은 눈 - - | 팔 꺼짐 |
| `stopped` | 크게 뜬 눈 | 멈춤 |
| `checking` / `alert_sent` | 걱정하는 눈썹 | 괜찮으세요? / 가족에게 알림 |
| `not_found` | 처진 눈 | 못 찾았어요 |
| (상태를 아직 못 받음) | 동그란 눈 | 차가 켜져 있으면(`online`) 쉬는 중, 모르면 기다리는 중 |
| MQTT 방송국과 끊김 | 감은 눈 - - | 연결 끊김 |
| 차 노드 꺼짐 (`watchout/cars/{id}/online`이 `false`) | 감은 눈 - - | 차 꺼짐 |

- **오른쪽 위 구석에 배터리 그림**: 안쪽 12칸을 남은 %만큼 채운다. **20% 이하**면 1초마다 깜빡인다.
  배터리 값은 도커 안 `car.battery_mqtt_node`가 바퀴 보드의 전압(ROS `/ros_robot_controller/battery`,
  mV)을 10초마다 `watchout/cars/{id}/battery`(`{"mv":7820,"percent":64}`)로 보낸다. 8.4V = 100%,
  6.8V = 0%로 곧게 나눈 대략 값이다(`car/battery.py`). 60초 넘게 안 오면 그림을 지운다.
- **건네기 "기다려 주세요" → "가져가 주세요"** (2026-12-16 사용자: 소리 대신 화면으로, 2026-12-17
  사용자: 팔을 뻗는 동안 "가는 중" 대신 "기다려 주세요", 다 뻗으면 "가져가 주세요"): 팔 서비스는 `release`를 받으면
  사람 쪽으로 천천히 다 뻗고(약 10.5초) **4초** 뒤 집게를 연다(#304). 다 뻗었다는 소식은 따로 오지
  않아서, OLED가 차 → 팔 명령(`watchout/cars/{id}/arm/cmd`)의 `release`를 들은 때부터 시간을 재어
  그동안은 "기다려 주세요"(`HANDOVER_WAIT`), **10초**(`HANDOVER_ASK_AFTER_S`) 뒤 "가져가 주세요"(통통 웃는 눈)를 띄운다. 집게가 열리기(약 14.5초) 전에 보인다.
  팔 답(`arm/status`)이 그 명령 id의 `done`이거나 건네기 답(`released`·`holding`)이면, 또는 팔에
  `stop`이 가면 내린다. 답을 놓쳐도 **60초** 뒤 내린다. 상황판의 `camera` 켜기 답은 무시한다.
  10초는 실물에서 다 뻗는 때에 맞춰 고칠 값이다.
- **멈춘 까닭** (#308): 차가 `idle`·`stopped`를 보낼 때 `reason`(#269)이 있으면 그것을, 없으면
  `msg` 글자(`oled/mqtt_face.py` `REASON_WORDS`)로 까닭을 어림한다. 2026-12-16 차 노드는 아직
  `reason`을 보내지 않아서 글자로 본다. 사람이 ✋ 멈춰로 멈춘 "멈췄어요"·"대기 중"은 까닭이 없다.

  | 까닭 | 표정 | 글자 |
  |---|---|---|
  | `obstacle` / `wheel_stuck` | 크게 뜬 눈 | 앞이 막혔어요 / 바퀴가 막혔어요 |
  | `lost_person` / `beacon_not_found` | 처진 눈 | 주인을 놓쳤어요 / 빛을 못 찾았어요 |
  | `lost_object` / `grab_failed` / `out_of_reach` | 처진 눈 | 물건을 못 찾았어요 / 못 잡았어요 / 팔이 안 닿아요 |
  | `marker_not_found` / `timeout` | 처진 눈 | 집을 못 찾았어요 / 시간이 다 됐어요 |
  | `estop` | X X 눈 | 강제 정지 |
  | `link_lost` / (차 와이파이) | 감은 눈 - - | 폰 연결 끊김 / 와이파이 끊김 |
  | `arm_no_reply` / `stop_unconfirmed` / `sensor_unavailable` | 걱정하는 눈썹 | 팔 응답 없음 / 팔 멈춤 확인 필요 / 센서를 못 써요 |

  `fall_check`(낙상 확인)는 "괜찮으세요?" 그대로다.
- **카메라가 켜진 것을 알리기** (#308, 영상 보호): 차가 팔에 보내는 손목 카메라 켜기(`camera`,
  `source:"car"`, 자동 밝기)를 듣는다. 낙상 신호(`fall` 토픽) 뒤 **10초** 안에 켜졌으면 출동 영상
  녹화(#199)로 보고 아무것도 얹지 않는다(최대 5분 10초. 왼쪽 위 ● 깜빡임은 2026-12-17 사용자 결정으로 뺐다). 그 밖에
  켜져 있거나 녹화 시간이 지났는데 아직 켜져 있으면 보호자 실시간 영상(#200)으로 보고 왼쪽 위
  **카메라 그림 + "보호자가 보는 중"**을 보인다(끄기를 놓쳐도 10분 뒤 지움). 이리 와 빛 찾기의
  어두운 노출 켜기와 상황판 켜기는 사람을 내보내지 않으므로 표시하지 않는다.
- **조종 중 눈**: 폰 조이스틱 `drive`(`cmd` 토픽, QoS 0)의 속도를 읽는다(다른 명령은 이름만, 위). 0.6초 넘게 안 오면 눈이
  가운데로 돌아온다. 보호자 조이스틱(인터넷 너머)은 속도를 못 들어 눈이 가운데다.
- **일하는 중 잠깐 선 것은 쉬는 중으로 안 바꿈** (2026-12-16 사용자: 물어와 중 멈췄다 갈 때마다,
  도착·가져가 주세요 앞뒤로 "쉬는 중"이 깜빡였음): 차는 일하다 잠깐 서도(차 쪽 도구가 명령을 하나씩
  보내 단계마다) `idle`("대기 중" 등)을 보낸다. 일하던 중 온 까닭 없는 `idle`은 **6초**(`IDLE_HOLD_S`)
  동안 앞 모습을 그대로 두고, 그 안에 다음 일이 오면 쉬는 중을 보이지 않는다. 폰이 물어와(`cmd`
  `grab`)를 보냈으면 팔 건네기 답(`released`·`holding`)까지(최대 **3분**, `FETCH_MAX_S`), 팔이 잡거나
  건네는 동안에도 쉬는 중을 가린다. ✋ 멈춰·🛑 강제 정지(`cmd` `stop`)·팔 멈춤, 멈춘 까닭, 집 도착,
  연결 끊김은 바로 보인다.
- **팔 꺼짐** (2026-12-17 사용자 결정): 팔 서비스(#123)는 켜져 있으면 2초마다 `arm/status`로
  `ready`·`working`을 보낸다. OLED가 MQTT에 붙은 뒤(또는 마지막 팔 소식 뒤) **10초**(`ARM_SILENT_S`)
  동안 아무 팔 소식(`ready`·`working`·`done`)도 못 들으면 팔 서비스가 꺼진 것으로 보고, 쉬는 중일 때만
  "팔 꺼짐"을 보인다(일하는 중 표정은 가리지 않음, 배터리 10% 이하 "충전해 주세요"가 먼저). 팔 서비스가
  다시 켜져 `ready`가 오면 바로 쉬는 중으로 돌아온다. 팔 서비스는 팔 보드 USB를 뽑아도 `ready`를 계속
  보내므로(2026-12-17 실물), OLED가 **1초**(`ARM_USB_CHECK_S`)마다 팔 보드가 꽂혀 있는지(`/dev/so_arm`
  또는 일련번호 `MOBILE_ARM_SERIAL`(기본 `5AAF218605`)의 `/dev/serial/by-id/*_<일련번호>-if*`,
  `arm/arm_port.py`와 같은 이름)도 보고, 빠졌으면 바로 "팔 꺼짐"이다. 차 상태를 아직 못 받은
  "기다리는 중"일 때도 보인다. 팔이 멈춤 확인을 못 해(`stop_unconfirmed`)
  소식을 잠시 안 보낼 때도 "팔 꺼짐"으로 보일 수 있다.
- 연결 문제가 상태보다 먼저 보인다. 끊겼으면 마지막 상태는 믿을 수 없기 때문이다.
  그다음 차례는 가져가 주세요 → 집는 중 → 차 상태(멈춘 까닭 포함) → 충전해 주세요 → 팔 꺼짐이다.
- 모르는 상태 이름은 보통 눈 + 이름 그대로(16글자까지) 보여 준다.
- 119는 실제로 연락하지 않으므로 글자도 "가족에게 알림"까지만 쓴다.
- 표정·글자는 `oled/face.py`의 `STATE_LOOKS`가 기준이다. 상태 이름은 `voice/announcer.py`와 같다.
- 명령(`cmd`)은 듣지 않는다. 표정은 차가 **실제로 하고 있는 일**(상태)을 따른다.
- PC에서 미리 보기: `python -m oled.preview --out oled_preview.png` (Pillow 필요. 그림은 커밋하지 않는다)

## 부품과 배선 (라즈베리파이 5)
우리 차 실물은 **2.42인치 SSD1309, 7핀 SPI 모듈**(뒷면 `SPI: R8`에 부품)이다.
회사마다 핀 이름이 달라서 같은 핀의 다른 이름을 함께 적었다.

**전원을 끄고**, **낱개 암-암 점퍼선**으로 꽂는다.
- 여러 가닥이 한 커넥터에 묶인 **납작 케이블은 쓰지 않는다.** 2026-12-15 실물: 납작 케이블로는 됐다 안 됐다 하다가
  아예 안 됐고, 같은 핀에 낱개 선으로 바꾸자 바로 됐다. 7개 중 한 가닥만 덜 닿아도 화면 전체가 안 나온다.

| OLED 핀 (다른 이름) | 라즈베리파이 핀 | GPIO | 설명 |
|---|---|---|---|
| 1 GND | GND (**6번** 핀, 다른 GND도 됨) | | |
| 2 VCC (VDD) | **5V (2번 또는 4번 핀)** | | 모듈 안 전압 조절 칩이 칩 전압을 맞춘다 (모듈 판매처 아두이노 예제도 5V) |
| 3 SCK (D0, CLK) | **37번** 핀 | GPIO26 | 시계 |
| 4 SDA (D1, MOSI, DIN) | **31번** 핀 | GPIO6 | 데이터 |
| 5 RES (RST) | **22번** 핀 | GPIO25 | 화면 초기화 |
| 6 DC (A0) | **36번** 핀 | GPIO16 | 명령/그림 구분. 바로 옆 35번(안쪽 줄)은 앰프 선 |
| 7 CS | **29번** 핀 | GPIO5 | 칩 선택 |

- **왜 하드웨어 SPI(19·23·24번)를 안 쓰나:** 우리 차는 파이 위아래 보드(AI HAT+·TurboPi 확장 보드) 중 하나가
  GPIO10(SPI0 MOSI, 19번)을 3.3V로 붙잡고 있다(`pinctrl set 10 op dl` 해도 `hi`). 그래서 프로그램이 빈 GPIO를
  직접 켜고 꺼서 SPI 신호를 만든다(`--bus bitbang`, 기본). 하드웨어 SPI보다 느리지만 128×64 한 장은 금방 그린다.
  위 핀은 0V·3.3V를 말한 대로 따라오는 것을 확인한 빈 핀이다.
- **5V에 꽂아도 파이가 안전한 이유:** 이 연결은 파이 → 모듈 한 방향뿐이라 모듈이 파이 핀으로 5V를 돌려보내지 않는다.
  (I2C 모드로 바꾸면 끌어올림 저항이 5V로 걸릴 수 있으니 그때는 3.3V에 꽂는다)
- **5V 핀 나눠 쓰기:** 파이 5V 핀은 2·4번 두 개뿐이고 앰프가 쓴다. 앰프 GAIN은 앰프 보드 Vin에 같이 묶고
  비운 5V 핀에 OLED VCC를 꽂거나, 빵판으로 5V 한 핀을 나눈다. 앰프 GAIN이 5V에 붙어 있는 것만 지키면 된다.
- **겹치는 핀 없음:** MAX98357A 앰프는 GPIO18(12번)·GPIO19(35번)·GPIO21(40번)을 쓴다.
- 화면이 거꾸로 보이면 프로그램에서 `--rotate 2`로 뒤집는다.

### 하드웨어 SPI로 쓸 때 (다른 차, GPIO10이 비어 있을 때)
`--bus spi`: SCK → 23번(GPIO11), SDA → 19번(GPIO10), CS → 24번(GPIO8, CE0), DC → 18번(GPIO24), RES → 22번(GPIO25).
`/boot/firmware/config.txt`에 `dtparam=spi=on`이 있어야 한다(아래 2번). 점퍼선이 길면 `--spi-hz 1000000`.

### I2C 모드 (뒷면 저항이 I2C 자리에 있을 때)
VCC는 **3.3V(17번 핀)**, GND는 25번에 꽂는다.

| OLED 핀 | **I2C일 때** | 설명 |
|---|---|---|
| SCK (D0) | **5번** (GPIO3 / SCL) | I2C 시계 |
| SDA (D1) | **3번** (GPIO2 / SDA) | I2C 데이터 |
| CS | **20번** (GND) | I2C에서는 0V로 묶어 둔다 |
| RES | 22번 (GPIO25) | 프로그램이 켤 때 한 번 리셋한다 |
| DC | 18번 (GPIO24) | I2C에서는 주소 선택. 프로그램이 0V로 둬서 주소 **0x3C** |

1. I2C 켜기: `grep i2c_arm /boot/firmware/config.txt`에 `dtparam=i2c_arm=on`이 없거나 `#`이 붙어 있으면 넣고(빼고) 재부팅
2. 화면 찾기 (선을 옮긴 뒤): `sudo apt install -y i2c-tools` → 프로그램을 한 번 켰다 끈 뒤(리셋·주소 핀 맞춤)
   `sudo i2cdetect -y 1` 표에 **`3c`**가 보이면 화면이 I2C로 대답한 것이다. 안 보이면 배선이나 모듈 문제다.
   (다른 숫자는 확장 보드 같은 다른 I2C 장치다. 주소가 다르면 같은 선을 같이 써도 된다)
3. 실행: `.venv/bin/python -m oled.mqtt_face --bus i2c --driver ssd1309`
4. 자동 켜기는 crontab 줄 앞에 `WATCHOUT_OLED_BUS=i2c WATCHOUT_OLED_DRIVER=ssd1309`를 붙인다.

## 라즈베리파이 설정 (차 본체, 처음 한 번)

### 1. 핀이 비어 있는지 확인 (꽂기 전에)
핀을 0V로, 3.3V로 한 번씩 놓고 그대로 따라오는지 본다. **따라오지 않는 핀은 다른 보드가 쓰는 핀**이다.
```
pinctrl set 5,6,16,25,26 op dl; pinctrl get 5,6,16,25,26
pinctrl set 5,6,16,25,26 op dh; pinctrl get 5,6,16,25,26
```
- 첫 줄은 전부 `lo`, 둘째 줄은 전부 `hi`여야 한다.
- 안 따라오는 핀이 있으면 다른 빈 핀으로 옮기고 `--sck`·`--sda`·`--cs-pin`·`--dc`·`--rst`에 GPIO 번호를 준다.

### 2. SPI 켜기 (`--bus spi`로 쓸 때만. bitbang은 필요 없다)
```
echo 'dtparam=spi=on' | sudo tee -a /boot/firmware/config.txt
sudo reboot
```
다시 켠 뒤 `ls /dev/spidev0.*`에 `/dev/spidev0.0`이 보이면 된다.
(이미 `dtparam=spi=on` 줄이 있으면 또 넣지 않는다: `grep spi /boot/firmware/config.txt`)

사용자 계정이 GPIO(·SPI)를 쓸 수 있는지 확인: `groups`에 `gpio`(SPI면 `spi`도)가 있어야 한다.
없으면 `sudo usermod -aG spi,gpio $USER` 뒤 다시 로그인한다.

### 3. 코드 올리기 (PC → 차)
[car-voice.md](car-voice.md) "코드 올리기"와 같은 곳(`~/shared/watchout`)에 올린다. PC PowerShell, `dev` 최신 코드 리포 폴더에서:
```
scp -r oled wo@<차 IP>:~/shared/watchout/
scp demo/__init__.py demo/protocol.py wo@<차 IP>:~/shared/watchout/demo/
scp car/battery.py car/battery_mqtt_node.py wo@<차 IP>:~/shared/watchout/car/
scp car/scripts/autostart_battery.sh wo@<차 IP>:~/shared/watchout/car/scripts/
```

배터리 표시는 도커 안 다리(`car.battery_mqtt_node`)가 있어야 나온다. OLED 자동 켜기 스크립트가
`car/scripts/autostart_battery.sh`를 같이 켜므로, OLED crontab 한 줄이면 차만 켜도 배터리가 나온다.
값은 바퀴 보드 프로그램(controller 런치, 차 노드 자동 실행이 켬)이 켜진 뒤부터 온다.
배터리 토픽 이름이 다르면 `docker exec h1-car zsh -ic "ros2 topic list"`로 찾아 `--topic`으로 준다.

### 4. 라이브러리 설치
소리 안내와 같은 `.venv`에 넣는다 (없으면 car-voice.md 3번처럼 먼저 만든다).
```
sudo apt install -y fonts-nanum
cd ~/shared/watchout && .venv/bin/pip install "luma.oled==3.16.0" "luma.core[gpio,spi]==2.6.0" paho-mqtt==2.2.0
```
- `fonts-nanum`은 한글 글꼴이다. 없으면 글자가 영어(`moving`, `are you ok?`)로 나온다.
- `luma.core[gpio]`는 파이 5용 GPIO 라이브러리(`rpi-lgpio`)를 같이 깐다. 옛날 `RPi.GPIO`는 파이 5에서 안 된다.
  `pip`가 `lgpio`를 만들다 실패하면 `sudo apt install -y swig liblgpio-dev` 뒤 다시 한다.

### 5. 시험
```
cd ~/shared/watchout
.venv/bin/python -m oled.mqtt_face
```
- 화면에 감은 눈 + "연결 끊김"이 잠깐 보였다가, 방송국에 붙으면 "기다리는 중"이나 지금 상태가 나온다.
- 차 방송국에 비밀번호가 걸려 있으면(#135) 먼저 `set -a; . ~/shared/mqtt.env; set +a`로 아이디·비밀번호를 읽는다.
  안 읽으면 `[OLED] 접속 거절 (Not authorized)`가 나온다. 자동 켜기 스크립트는 이 파일을 알아서 읽는다.
- 다른 창에서 상태를 흉내 내 본다:
  ```
  mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/status -m '{"state":"moving"}'
  mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/status -m '{"state":"arrived"}'
  ```
- `Ctrl+C`로 끄면 화면도 지워진다.

| 증상 | 할 일 |
|---|---|
| 쓰다가 글자가 위아래로 뒤집히고 화면이 절반쯤 밀려 눈이 잘림 | bitbang 신호가 튀어 칩 방향·줄 설정이 바뀐 것. 프로그램이 그림마다 설정(`SETUP_COMMANDS`와 켤 때 보낸 클럭·충전 시간·밝기 등)을 다시 보내고 3초마다 다시 그려 저절로 바로잡는다. 계속되면 선을 꾹 눌러 확인 |
| 차가 움직이다 보면 화면이 부르르 떨리거나 표정·글자 위치가 밀림 (껐다 켜면 괜찮음) | 진동·모터 잡음으로 bitbang 신호가 튀어 칩 설정(밝기·클럭·충전 시간 등)이 바뀐 것. 프로그램이 켤 때 보낸 칩 설정을 기억했다가 3초마다(그림이 바뀔 때도) 다시 보내 저절로 바로잡는다(2026-12-17). 자꾸 그러면 선을 테이프로 고정하고 모터 선에서 떨어뜨린다 |
| 화면이 아예 안 켜짐 | 배선(VCC 5V·GND), 납작 케이블이면 낱개 선으로, 모듈 뒷면이 SPI 모드인지 |
| 자글자글한 점만 가득 (그림 안 나옴) | 켜기 명령만 들어가고 그림이 안 들어간 것(점은 화면 메모리에 원래 있던 값). 선 하나가 덜 닿음 → 낱개 선으로 다시 꽂기 |
| 배선은 맞는데 깜깜함 | 1번처럼 핀이 따라오는지 확인. `--bus spi`면 `--spi-hz 1000000`으로 속도 낮추기 |
| 화면이 옆으로 밀림 | 1.3인치면 `--driver sh1106`, 0.96인치면 `--driver ssd1306` (기본은 2.42인치 `ssd1309`) |
| 위아래가 거꾸로 | `--rotate 2` |
| `PermissionError`(spidev·gpiochip) | 2번의 `spi`·`gpio` 그룹 |
| `GPIO busy` | 다른 프로그램이 그 핀을 씀(하드웨어 SPI가 켜져 있으면 GPIO8도) → `pgrep -af oled`로 남은 프로그램 확인, 다른 핀으로 옮기기 |
| `접속 거절 (Not authorized)` | 5번의 `mqtt.env` 읽기 |

### 6. 자동으로 켜기
```
(crontab -l 2>/dev/null; echo "@reboot sh $HOME/shared/watchout/oled/scripts/autostart_oled.sh") | crontab -
```
- 기본은 2.42인치 `ssd1309` + `bitbang`이다. 다른 모듈이나 거꾸로 붙인 경우 줄 앞에 설정을 붙인다:
  `@reboot WATCHOUT_OLED_DRIVER=sh1106 WATCHOUT_OLED_ROTATE=2 sh $HOME/shared/watchout/oled/scripts/autostart_oled.sh`
- 아이디·비밀번호는 `~/shared/mqtt.env`에서 읽는다(차 노드·소리 안내와 같은 파일).
- 확인: `cat ~/shared/watchout/oled/scripts/autostart_oled.log`(`started`, `[OLED] 연결됨`), `pgrep -af oled.mqtt_face`
- 끄려면 `pkill -f oled.mqtt_face`(화면도 지워진다), 자동 켜기를 없애려면 `crontab -e`에서 그 줄을 지운다.
