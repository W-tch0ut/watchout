# 로봇카 음성 안내 (#68)

로봇카가 명령을 받았을 때와 상태가 바뀌었을 때 스피커로 말해 준다.
예) 명령 `{"cmd":"grab","target":"phone"}` → "가져올게요", 상태 `arrived` → "도착했습니다"

**음성 명령(말 알아듣기)은 워치 앱이 한다 (#69).** 마이크가 입 가까이 있어 잘 들리고, 차와 멀어도 되고,
쓰러졌을 때도 손목에 있기 때문이다. 워치는 알아들은 말을 제스처와 같은 명령 메시지로 바꿔
보낸다. 그래서 로봇카는 명령이 제스처에서 왔는지 음성에서 왔는지 구분하지 않는다.
로봇카에는 마이크를 달지 않는다.

## 안내 문장
| 받은 것 | 말하는 문장 |
|---|---|
| 명령 `stop` | 멈출게요 (급함) |
| 명령 `approach` / `follow` / `turn` / `move` / `strafe` / `grab` / `go_home` | 갈게요 / 따라갈게요 / 돌게요 / 움직일게요 / 비킬게요 / 가져올게요 / 집에 갈게요 |
| 상태 `moving` | 움직이는 중입니다 |
| 상태 `arrived` / `stopped` | 도착했습니다 / 멈췄습니다 (결과라서 바로) |
| 상태 `checking` | 괜찮으세요? 상태를 확인하고 있어요 (급함) |

- **차가 실제로 보내는 것만** 둔다(#220). 상태는 차 노드가 보내는 `idle`·`moving`·`arrived`·`stopped`·`checking`이고,
  `idle`은 소리 없이 기억만 한다. 예전에 미리 넣어 둔 `approaching`·`searching`·`following`·`grabbing`·`delivering`·
  `not_found`·`alert_sent`는 차가 보내지 않아 뺐다(팔 상태는 `arm/status` 토픽이라 소리 안내가 듣지 않는다.
  문자는 폰이 보내서 차가 `alert_sent`를 알 수 없다). 차가 새 상태를 보내게 되면 그때 다시 넣는다.
- 조이스틱 `drive`(#205)는 손을 대고 있는 동안 0.15초마다 와서 **일부러 대답하지 않는다**(1초에 7번 울림). 손을 뗀 `stop`과 그 뒤 상태(움직임·멈춤·막힘)도 마지막 `drive` 뒤 **2초** 안이면 소리 없음(2026-12-10 사용자 결정, `JOYSTICK_QUIET_S`). 낙상 확인 `checking`은 예외로 소리를 낸다.
- 앱 🔊/🔇: 폰이 `watchout/cars/{id}/speaker`에 `{"on":false}`(retained)를 붙이면 아무 소리도 내지 않는다(`Announcer.muted`). 상황판 스피커 버튼(`~/shared/speaker/wanted`)은 프로그램 자체를 끄는 것이고, 이것은 켜 둔 채 소리만 끈다.
- 앱 소리 크기 (#254): 같은 메시지의 `volume`(0~100%)으로 바꾼다. 폰 🔊 소리 창의 막대(또는 −/＋)로 5~100%를 5%씩 고르고(손을 뗄 때 한 번 보냄), 차는 `MAX_VOLUME`(0.8배)의 그만큼으로 다음 소리부터 낸다(`ClipSpeaker.set_volume_percent`). 50%가 0.4배로 지금 차 `--volume 0.4`와 같아 앱 처음 값이다. 재롱 음악은 50% 이상이면 아래 "음악 크기"대로 최대, 그 밑은 같은 비율로 작아진다(`MUSIC_FULL_AT_PERCENT`). `volume`이 없으면(옛 폰 앱) `--volume`으로 켠 크기 그대로다.
  손을 뗄 때 오는 `stop`에는 그대로 "삣!!"을 낸다(2026-12-09 사용자 결정).
- 같은 상태는 한 번만 말하고, 상태 안내 사이에는 3초 간격을 둔다. **급한 안내**와 도착·멈춤 같은 **결과 안내**는
  간격과 상관없이 바로, 기다리던 안내를 건너뛰고 말한다(출발 1초 만에 도착해도 도착 소리가 난다).
- 명령 대답(예: 📣 이리 와 "삐롱!") 뒤 **2초** 안에 온 출발(`moving`)은 소리를 내지 않는다(`REPLY_COVERS_MOVING_S`).
  대답이 이미 출발을 알렸고, 둘이 붙어 나면 길게 들렸다(2026-12-10 사용자 결정). 도착·막힘·낙상 확인은 그대로 낸다.
- `idle`처럼 소리 없는 상태도 기억한다. 그래서 `moving → idle → moving`이면 두 번째 출발도 알린다.
- 119는 실제로 연락하지 않으므로 119 안내는 없다.
- 상태 이름은 #34 상태 메시지와 맞춘다. 문장은 `voice/announcer.py`가 기준이다.

## 스피커에서 나는 소리: 펫 소리 (팀 결정, 2026-12-01)
로봇카는 위 문장을 **말로 하지 않고, 기분이 느껴지는 펫 소리**("삐요!", "뾰로로롱!")로 낸다.
위급 안내도 펫 소리로 한다. 실물로 들어 보니 사람 말투가 오히려 불쾌하게 들렸기 때문이다.
문장은 그대로 남아서 화면·로그(`[안내] 갈게요`)와 파일 이름표(`<id>.wav`)로 쓰인다.

코드는 `voice/clips/<id>.wav`를 틀 뿐이라, 펫 소리 파일을 같은 이름으로 넣으면 된다.
원본은 `펫소리_샘플.zip`(12개 소리, 44100Hz)이고, 공유 드라이브에 둔다(Git에 올리지 않음).
**파일이 없으면 소리를 내지 않고** 로그에 `[안내] 비킬게요 (소리 파일 없음: cmd_strafe.wav)`만 남긴다.
문장을 기계 목소리(espeak-ng)로 대신 읽지 않는다(#220, 전에는 읽었음).

| 안내 파일 (12개) | 펫 소리 |
|---|---|
| `cmd_stop` | 10 깜짝 "삣!!" |
| `cmd_approach`, `state_moving` | 새 "삐롱!" (0.2초, 2026-12-10 사용자 결정. 아래 "새로 만든 소리") |
| `cmd_move` | 01 부르면 대답 "삐요!" |
| `cmd_follow`, `cmd_grab` | 04 신나요 "뾰로로롱!" |
| `cmd_turn` | 12 기분 좋은 옹알이 "삐뽀뽀삐~" |
| `cmd_strafe` (새로, #220) | 05 찾았다! "삐삣!" (짧고 빠른 소리라 옆으로 비키기에 맞음) |
| `cmd_go_home` (새로, #220) | 06 가져왔어요 "뽀요요~♪" (기분 좋게 돌아가기) |
| `state_arrived` | 02 도착·반가워요 "삐삐뽀요~!" |
| `state_stopped` | 09 졸려요 "후아암…" |
| `state_checking` | 03 궁금해요 "삐?" |

**남는 소리** (지금 쓰는 안내가 없음, 새 안내가 생기면 먼저 여기서 고른다)

| 펫 소리 | 예전에 쓰던 곳 |
|---|---|
| 07 어디 갔지? "삐…우?" | `state_searching` (사람 찾는 중) |
| 08 슬퍼요 "삐이우우…" | `state_not_found` (물건을 못 찾음) |

차에 예전 파일(`state_searching.wav` 등)이 남아 있어도 부르지 않으니 그대로 둬도 된다.

**같은 안내에 소리 여러 개** (#252): `<id>_1.wav`, `<id>_2.wav` …처럼 번호를 붙여 두면 틀 때마다
하나를 랜덤으로 고른다(`voice/audio.py` `clip_choices`). `<id>.wav`가 있으면 그것도 후보에 들어간다.

**재롱잔치 소리** (#252, 2026-12-11 사용자 결정): 재롱 동안은 **음악만** 낸다(효과음 없음).
처음엔 신호마다 팡파레·통통·11번을 랜덤으로 냈는데 빼기로 했다. 차에 남은 `state_show_*.wav`는 부르지 않는다.
첫 `state:"show"`에 `music_show.wav`를 반복해서 틀고, `show`가 아닌 상태(끝·멈춤)·멈춤 명령·🔇에 끈다.
**끝맺기** (2026-12-15 사용자: 노래가 뚝 끊김): 재롱이 끝난 상태(`show`가 아님)를 받으면 음악을 바로 끊지 않고
다음 마디 첫 박(곡 처음부터 4박 = 1.6초마다, `MUSIC_BAR_S`)까지 튼 뒤 마무리 `music_show_end.wav`("빠-밤!" 약 1.8초)를
빈틈없이 이어 틀고 끝낸다(`Mixer.finish`). 그래서 끝나기까지 최대 약 3.4초 더 난다. 멈춤 명령·🔇은 지금처럼 바로 끈다.
마무리 파일이 없으면 마디 첫 박에서 조용히 끝난다.
끝 신호를 놓쳐도 **40초** 뒤 멈춘다. 재롱 중 다른 명령을 거절한 답("재롱잔치 중이에요…")은 음악을 끄지 않는다.
직접 만든 곡이다(150BPM, 8마디 12.8초, 다 장조 C·Am·F·G, 멜로디 + 베이스 + 퉁·탁·칫). 춤(`car/show.py` `SHOW_BPM`)과 박자가 같다.
**음악 크기** (2026-12-15 사용자: 노래가 작아 잘 안 들림): 음악은 안내 소리 크기(`--volume`, 차 0.4)와 상관없이
스피커 보호 한계 `MAX_VOLUME`(0.8배, `MUSIC_VOLUME`)로 튼다. 곡은 가장 큰 값을 0.98로 맞추고 tanh로 부드럽게 눌러
(`LOUD_DRIVE` 2.5) 북소리만 튀지 않고 멜로디·베이스도 크게 들리게 한다(평균 크기 약 2배). 삐요요 안내 소리는 그대로 0.4. 앱 소리 막대(#254)를 50% 밑으로 내리면 음악도 같은 비율로 작아진다.
0.8배를 넘기지 않는 것은 0.5W 스피커 보호 때문이다(위 "스피커 보호").
차 스피커는 장치를 한 번에 한 소리만 열 수 있어서, 음악 중에 다른 안내(멈춤 대답 등)가 나도 같이 들리게
`voice/mixer.py`가 더해 하나로 보낸다. 더한 값은 스피커 보호 한계(`MAX_VOLUME` 0.8배)에서 자른다.
```
python -m voice.make_show_clips --out voice/clips
```
차에서는 만든 `music_show.wav`·`music_show_end.wav`를 `~/watchout/voice/clips/`에 넣는다.

**새로 만든 소리** "삐롱!" (2026-12-10): 이리 와 소리가 길다고 해서("삐요!" 뒤 "삐뽀뽀삐~"가 붙어 "삐비비삑!삑")
코드로 만든 짧은 소리다. 48000Hz·1채널·16비트, "톡"(1600→1700Hz, 0.06초) + 쉼 0.03초 + 올라가는 음
(1900→2700Hz, 0.11초), 사인파 + 2배음 0.25, 빠르게 켜지고 천천히 줄어듦, 최대 0.7. 공유 드라이브에 `piryong.wav`로 둔다.
예전 소리는 차 `~/car-backup-1210c/`에 있다.

## 노트북에서 먼저 해 보기 (부품 없이)
```
pip install -r requirements.txt
python -m voice.run
```
`{"cmd":"approach","target":"user"}`, `cmd:grab`, `state:moving` 등을 입력하면 안내가 나온다.
소리 파일이 없으면 `[안내] 갈게요 (소리 파일 없음: cmd_approach.wav)`처럼 글자로만 보인다.

## 로봇카에 붙이기: MQTT를 따로 듣기 (도커 밖)
로봇카 주행 노드(`car/watchout_car_node.py`)는 도커 상자 안에서 돌고, MQTT 방송국(mosquitto)은
라즈베리파이 **본체**에 있다. 소리 안내는 본체에서 `voice/mqtt_listener.py`로 따로 돌린다.
같은 방송의 명령(`watchout/cars/{id}/cmd`)과 상태(`watchout/cars/{id}/status`)를 듣고 소리만 낸다.

```
워치 → 폰 → [MQTT 방송국 (본체)] → 차 노드 (도커 안) → 주행
                     └→ mqtt_listener (본체, 도커 밖) → 🔊 스피커
```

- 주행 코드를 고치지 않고, 도커에 소리 장치(`--device /dev/snd`)를 넘기지 않아도 된다.
- 멈춤은 차 노드가 먼저 처리하고, 소리는 같은 명령을 따로 듣고 낸다. 소리 쪽이 멈춰도 주행에는 영향이 없다.
- 소리를 내는 동안에도 (따로 도는 스레드라) 메시지를 계속 받는다. 받은 메시지 내용은 로그에 쓰지 않는다.
- 차 노드가 보내는 상태: `moving`(출발), `arrived`(사용자 앞 도착), `stopped`(장애물에 막혀 멈춤),
  `checking`(낙상 확인), `idle`(대기, 멈춤 명령 뒤 — 멈춤 명령 소리 "삣!!"이 이미 나서 따로 소리 없음).
  폰 앱은 상태 이름이 아니라 `msg`를 보여 주므로 이름을 나눠도 화면은 그대로다.
- 팔 상태(`working`·`done` 등)는 `arm/status` 토픽이라 소리 안내가 듣지 않는다. 팔 동작에 소리를 내려면
  `mqtt_listener.topics()`에 팔 토픽을 더하고 안내를 새로 정한다(남는 소리부터 쓴다).

### 자동으로 켜기 (차 본체, 처음 한 번)
차가 켜질 때 `voice/scripts/autostart_voice.sh`가 스피커(앰프)가 보일 때까지 기다렸다가
`mqtt_listener`를 켠다. 차 노드와 같은 폴더 `~/shared/watchout`(`voice/`·`demo/`·`.venv`·`voice/clips`가 있는 곳)을 기준으로 한다.
먼저 아래 "라즈베리파이 설정"의 코드 올리기·소리 준비를 끝낸다.
```
(crontab -l 2>/dev/null; echo "@reboot sh $HOME/shared/watchout/voice/scripts/autostart_voice.sh") | crontab -
crontab -l
```
확인: 차를 다시 켜고 1분쯤 뒤
```
cat ~/shared/watchout/voice/scripts/autostart_voice.log   # "started", "[소리 안내] 연결됨"
pgrep -af voice.mqtt_listener
```
- `crontab -l`에 감시 노드(#100) 줄과 이 줄이 함께 보이면 된다. 이 줄이 두 번 있으면 `crontab -e`에서 하나를 지운다.
- 등록 전에 손으로 시험해 볼 수 있다: `pkill -f voice.mqtt_listener; sh ~/shared/watchout/voice/scripts/autostart_voice.sh` 뒤 로그 확인.
- 이미 켜져 있으면 또 켜지 않는다. 손으로 켤 때도 먼저 `pgrep -af voice.mqtt_listener`로 확인한다.
- 스피커는 이름(`MAX98357A`)으로 찾는다. 안 되면 crontab 줄 앞에 `WATCHOUT_SPEAKER=0`을 붙인다.
- 끄려면 `pkill -f voice.mqtt_listener`, 자동 켜기를 없애려면 `crontab -e`에서 그 줄을 지운다.

## 부품과 배선 (라즈베리파이 5)
| 부품 | 연결 |
|---|---|
| MAX98357A 앰프 | 빵판, 아래 표 |
| 50mm 8Ω 0.5W 스피커 | 앰프의 `+` / `-` 단자 |

**전원을 끄고** 꽂는다.

| 앰프 핀 | 라즈베리파이 핀 |
|---|---|
| Vin | 5V (2번 핀) |
| GND | GND (6번 핀) |
| BCLK | GPIO18 (12번 핀) |
| LRC | GPIO19 (35번 핀) |
| DIN | GPIO21 (40번 핀) |
| GAIN | **Vin에 연결** (증폭 6dB로 낮춤, 스피커 보호) |
| SD | 연결 안 함 |

빵판 없이 암-암 점퍼선으로 바로 연결해도 된다. 이때는 Vin 핀에 선을 두 개 꽂을 수 없으므로
**GAIN을 라즈베리파이 4번 핀(5V)**에 연결한다. 2번과 4번은 같은 5V라서 "GAIN을 Vin에 연결"한 것과 같다.
스피커의 수 핀 끝은 앰프 초록 나사 단자에 바로 꽂고 조인다(빨강 `+`, 검정 `-`).

스피커 보호: 앰프는 8Ω에서 최대 약 1.4W를 낼 수 있는데 스피커는 0.5W다.
GAIN을 Vin에 연결하고(최대 약 0.7W), 프로그램이 소리 크기를 0.8배 이하(`MAX_VOLUME`)로 묶는다
(0.8² ≈ 0.64배 → 약 0.45W).

## 라즈베리파이 설정 (2026-12-01 실물에서 확인)

### 1. 앰프 켜기 (차 본체, 처음 한 번)
1. `/boot/firmware/config.txt` 맨 아래에 추가하고 재부팅:
   ```
   echo 'dtoverlay=max98357a,no-sdmode' | sudo tee -a /boot/firmware/config.txt
   sudo reboot
   ```
   `aplay -l`에 `card 2: MAX98357A`처럼 보이면 된다. 안 보이면 대신 `dtoverlay=hifiberry-dac`를 써 본다.
2. 소리 시험(삐 소리, 한 번만): `speaker-test -D plughw:MAX98357A -c 2 -t sine -f 440 -l 1`
3. 프로그램 설치: `sudo apt install -y libportaudio2 python3-venv mosquitto-clients`
   (`espeak-ng`는 차에서 말 음성 파일을 만들 때만 필요하다)

### 2. 코드 올리기 (PC → 차)
차 본체의 `~/shared/watchout`은 **Git 폴더가 아니다.** 차 노드와 같은 이 폴더에 PC에서 `scp`로 올린다
([robot-car-connect.md](robot-car-connect.md) "코드" 단계와 같은 곳. 컨테이너에서는 `/home/ubuntu/shared/watchout`).
1. **차 주소 확인** (차에서): `hostname -I`의 첫 번째 값. `172.17.…`은 도커 내부 주소라 쓰지 않는다.
   - 주소는 차를 다시 켜면 바뀔 수 있다. 노트북 PowerShell에서는 `wo-pi.local` 이름을 못 찾을 때가 있다.
   - `scp`가 `REMOTE HOST IDENTIFICATION HAS CHANGED`로 멈추면 **무시하지 않는다.** 그 주소가 다른 기기
     (같은 와이파이의 다른 팀 로봇)로 넘어갔을 수 있다. 차에서 `hostname -I`와
     `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`로 주소와 지문을 확인하고 맞는 주소로 다시 한다.
     처음 가는 주소에서 나오는 지문(`SHA256:…`)도 이 값과 같을 때만 `yes`를 입력한다.
2. **백업** (차에서, 덮어쓰기 전): `cp -r ~/shared/watchout/car ~/car-backup-<날짜>`
   (팀원이 시험용으로 올린 코드가 있을 수 있다)
3. **올리기** (PC PowerShell, `dev` 최신 코드가 있는 리포 폴더에서. 작업 브랜치 코드를 올리지 않는다):
   ```
   scp -r car voice wo@<차 IP>:~/shared/watchout/
   scp demo/__init__.py demo/protocol.py wo@<차 IP>:~/shared/watchout/demo/
   ```
   다시 올려도 차에만 있는 `.venv`와 `voice/clips`는 지워지지 않는다.

### 3. 소리 준비 (차 본체, 처음 한 번)
1. Python 작업 공간(venv). 시스템 Python에는 pip 설치가 막혀 있다:
   ```
   cd ~/shared/watchout && python3 -m venv .venv && .venv/bin/pip install sounddevice==0.5.6 paho-mqtt==2.2.0
   ```
2. **펫 소리 파일**(위 표, 공유 드라이브의 `펫소리_샘플.zip`을 안내 이름 12개로 맞춘 것)을 넣는다:
   ```
   scp -r voice/clips wo@<차 IP>:~/shared/watchout/voice/     # PC에서
   python -m voice.make_clips --list                          # 필요한 이름 12개
   ```
   예전 17개를 넣어 둔 차는 `cmd_strafe.wav`(05 "삐삣!")·`cmd_go_home.wav`(06 "뽀요요~♪") 두 개만 더 넣으면 된다.
   안 쓰는 예전 파일은 남아 있어도 된다.
   말로 하는 음성 파일이 필요하면(시험용) 둘 중 하나로 만든다.
   - 윈도우 노트북, Heami 목소리: `python -m voice.make_clips --engine windows --out voice/clips` 후 위처럼 복사
   - 차에서 바로 (espeak-ng, 로봇 같은 목소리): `.venv/bin/python -m voice.make_clips --out voice/clips`
   - 둘 다 기기 안에서 글자를 읽어 만들고, 인터넷으로 보내지 않는다.
   - 팀원이 녹음한 파일을 같은 이름(`python -m voice.make_clips --list`)으로 넣어도 된다.
   - 소리 파일은 Git에 올리지 않는다. 공유 드라이브에 둔다.

### 4. 시험 (차 본체, `cd ~/shared/watchout`)
- 키보드로: `.venv/bin/python -m voice.run --speaker-device MAX98357A` → `cmd:approach` 입력 → "삐롱!"
  (장치 이름이 안 맞으면 `.venv/bin/python -m sounddevice`에서 `MAX98357A` 줄의 맨 앞 번호를 쓴다)
- MQTT로: `pkill -f voice.mqtt_listener; sh voice/scripts/autostart_voice.sh` 뒤
  `mosquitto_pub -h localhost -q 1 -t watchout/cars/wo-pi/cmd -m '{"cmd":"approach"}'` → "삐롱!"
- 잘 되면 위 "자동으로 켜기"를 등록한다. 소리가 이상하면 `tail -20 voice/scripts/autostart_voice.log`를 본다.

앰프 장치를 직접 열면 정해진 형식만 받아서, 펫 소리 원본(44100Hz)이나 22050Hz·1채널 소리를 그대로 보내면
`Invalid sample rate` 오류가 난다. 그래서 `ClipSpeaker`는 소리를 **48000Hz, 2채널**
(`OUTPUT_RATE`, `OUTPUT_CHANNELS`)로 바꿔서 튼다(`convert_pcm16`). 녹음 파일도 16비트 wav면 형식은 상관없다.

소리 안내를 도커 안에서 돌려야 한다면 컨테이너에 소리 장치를 넘겨 줘야 한다(`--device /dev/snd`).
지금 방식(본체에서 따로 듣기)에서는 필요 없다.
