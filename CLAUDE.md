# CLAUDE.md

이 파일은 WatchOut 팀원들이 쓰는 Claude가 프로젝트 규칙을 지키도록 하기 위한 문서다.
프로젝트 소개(문제 정의, 유즈케이스, 설계)는 [README.md](README.md)를 본다.

## 프로젝트 요약
- **환자 곁을 지키는 반려 로봇카.** 평소에는 스마트워치 제스처로 로봇카와 놀고, 사용자가 쓰러지면 상태를 확인해 가족·119에 알린다. 핵심은 **"평소엔 친구, 위급할 땐 구조자"**이고, 워치와 카메라로 **두 번 확인해서 오알림을 줄이는 것**이다.
- 핵심 요구사항:
  - **제스처 조종**: 워치 제스처(가속도·자이로)로 로봇카를 부르고 움직인다.
  - **이중 확인 쓰러짐 감지**: 워치 충격 감지 → 로봇카가 다가감 → 카메라로 쓰러짐 확인. **둘 다 맞을 때만** 응급 상황으로 판단한다.
  - **괜찮아요 취소**: 충격 직후 워치가 진동으로 묻고, **10초 안에 취소하면** 알림을 보내지 않는다.
  - **응급 연락**: 가족에게 알림 + 상태 정보(사진, 움직임 여부)를 보내고, 119에 연락한다(시뮬레이션).
  - **로봇팔 도움**: 카메라로 물건을 찾아 로봇팔로 집어 가져다준다.
  - **영상 보호**: 카메라 영상은 로봇카 안에서만 분석한다. 응급 상황에서만 가족에게 사진을 보낸다.
  - **음성 명령·안내**: 워치 마이크로 말을 알아듣고("이리 와", "멈춰") 제스처와 같은 명령 메시지로 보낸다. 로봇카는 받은 명령과 지금 상태를 스피커에서 펫 소리로 알려 준다(#68 `voice/`, #69 워치). 로봇카에는 마이크를 달지 않는다.
- 하드웨어: 로봇카·로봇팔은 **이미 조립된 상태**다. 필요한 부품(케이블, 센서, 거치대 등)은 팀과 상의해 구매할 수 있다.
- 범위 밖 (관련 기능을 제안하지 않는다):
  - **실제 119 자동 신고**: 데모에서는 화면·문자 시뮬레이션으로만 처리한다. 코드에서 실제 119로 전화·문자를 보내지 않는다.
  - **의료 진단**: 병명이나 원인을 판단하지 않는다. 쓰러짐 여부와 움직임 유무만 다룬다.
  - **여러 방·계단 이동**: 로봇카는 한 공간 안에서만 움직인다.

## 역할과 담당 영역
| 팀 | 담당 | 영역 |
|---|---|---|
| 🔧 HW — 로봇카 | 최소리 | 주행 제어, 사용자에게 다가가기, 장애물 정지, 카메라 영상 받기 |
| 🔧 HW — 로봇팔 | 조성완 | 로봇팔 집기·놓기, 위치 보정, 물건 위치 찾기, 카메라 쓰러짐 판단 AI(#46) |
| 💻 SW | 구주영, 김은진 | 워치 앱·제스처·충격 감지, 폰 앱, 워치↔차 통신, 서버·응급 알림, 보호자 앱 |

- HW와 SW는 **명령 메시지**(예: `{"cmd": "approach"}`, `{"cmd": "grab", "target": "phone"}`)로 만난다. 형식은 아래 "명령 메시지 형식"을 따른다.

## 명령 메시지 형식 (#34)
- **통신**: Wi-Fi + MQTT (포트 1883). 브로커는 로봇카 본체의 mosquitto, 데모에서는 PC. **폰**이 차에 접속하고, 워치는 폰을 거친다.
- **차 찾기**: 차가 1초마다 UDP 방송(포트 **47474**)
  `{"type":"watchout_car","id":"wo-pi","name":"WatchOut 로봇카","host":"<차 IP>","port":1883}`
- **토픽** (`{id}` = 차 id, 실제 차는 `wo-pi`)

| 토픽 | 방향 | 내용 |
|---|---|---|
| `watchout/cars/{id}/cmd` | 폰 → 차 | `{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":1796...}` |
| `watchout/cars/{id}/status` | 차 → 폰 | `{"state":"moving","msg":"사용자에게 가는 중"}` (`state`: `idle`·`moving`·`arrived`(사용자 앞 도착)·`stopped`(장애물에 막힘)·`checking`. 폰은 `msg`를 보여 주고, 로봇카 소리 안내는 `state`로 소리를 고른다. 명령에 `id`가 있었으면 그 명령의 답에 같은 `id`를 넣는다(#122)) |
| `watchout/cars/{id}/arm/cmd` | 차 → 팔 | `{"cmd":"grab","target":"cup","id":"..."}` · `{"cmd":"stop"}` 등 (형식은 #92) |
| `watchout/cars/{id}/arm/status` | 팔 → 차 | `{"id":"...","state":"working"}`(잡는 중, 몇 초마다) · `{"state":"done","result":"picked"}` 등 (형식은 #92) |
| `watchout/cars/{id}/fall` | 폰 → 차 | `{"event":"fall_suspected","ts":1796...,"impact_g":3.1,"source":"sensor"}` |
| `watchout/cars/{id}/fall/result` | 차 → 폰 | `{"confirmed":true,"msg":"...","ts":(받은 값),"impact_g":(받은 값),"moving":false,"photo_b64":"..."}` |

- **명령(`cmd`)**: `stop` · `approach`/`follow` (`target:"user"`) · `move` (`dist_cm`, 앞 +) · `turn` (`angle_deg`, 왼쪽 +) · `strafe` (`dist_cm`, 옆걸음 왼쪽 +, #122) · `grab` (`target`: `phone`·`medicine`·`remote`·`glasses`·`cup`) · `go_home`
- `source`(`gesture`·`voice`·`button`·`chat`·`arm`), `gesture`, `ts`(epoch ms), `id`는 덧붙이는 정보다. `chat`은 펫 채팅(#113)에서 보낸 명령. 받는 쪽은 **모르는 필드와 모르는 명령은 무시**한다.
- `fall/result`의 `ts`·`impact_g`는 받은 낙상 의심 값을 그대로 돌려준다 (폰은 자기가 보낸 것과 맞는 결과만 받는다). `moving`·`photo_b64`(320×240 JPEG, Base64, 500KB 이하)는 **쓰러짐이 확정됐을 때만** 넣는다.
- 모든 메시지는 QoS 1(최소 한 번 전달)로 보낸다.
- **팔이 잡는 동안** (#122 `ArmHandoff`, 성완님과 합의): 팔이 `arm/status`로 `working`을 보내는 동안 차는 `source:"arm"`의 `move`·`turn`·`strafe`만 받고, 다른 명령은 "멈춤만 받아요"로 거절한다. `stop`은 누가 보내도 바로 받고, 폰·워치의 `stop`은 팔에도 넘긴다. 잡는 중이 아닐 때 온 팔의 이동 부탁은 받지 않는다. `working`이 **5초** 넘게 안 오면 멈추고 주도권을 되찾는다. 팔의 이동 부탁이 끝나면(막혀서 멈춰도) 같은 `id`로 `idle`을 보낸다
- 코드: `demo/protocol.py`(Python)와 `android/gesture/.../CarProtocol.kt`(Kotlin). **한쪽을 바꾸면 다른 쪽과 이 표도 같이 바꾼다.**

## 기술 스택 (안)
- 워치: Wear OS, Kotlin / 제스처 인식 TensorFlow Lite
- 로봇카·로봇팔: 조립 완료된 로봇카·로봇팔 + 카메라, 제어 코드는 Python
- 비전 AI: MediaPipe Pose 또는 YOLO-Pose (쓰러짐 판단), OpenCV
- 음성: 워치는 삼성 음성 입력(기기 안), 펫 채팅 🎤 바로 말하기는 서버 함수 `transcribe`(OpenAI `gpt-transcribe`, #118 팀 결정), 로봇카 안내는 미리 만든 펫 소리 파일(`voice/clips/`) + MAX98357A 앰프·스피커
- 통신: 워치 ↔ 로봇카 BLE 또는 Wi-Fi(MQTT)
- 서버: Firebase (Authentication, Firestore, Cloud Messaging 알림)

## ROS2 설정
- **`ROS_DOMAIN_ID = 2`** (팀 값). 같은 와이파이에서 Hiwonder 기본값(0)을 쓰는 다른 팀 로봇과 메시지가 섞이지 않게 한다.
- 로봇카·로봇팔 등 ROS2를 쓰는 모든 기기와 코드는 이 값을 쓴다. 코드에서 다른 값으로 바꾸지 않는다.
- Hiwonder 도커 컨테이너에서는 `/home/ubuntu/ros2_ws/.typerc`의 `export ROS_DOMAIN_ID=`에서 설정한다.

## 개발 환경
아래는 지금 리포·기기에서 실제로 쓰는 버전이다 (2026-11-30). 버전을 올리면 해당 설정 파일과 이 표를 같은 PR에서 바꾼다.

| 항목 | 버전 | 어디서 정하나 |
|---|---|---|
| Android Studio (선택) | 2026.2.2 | 앱을 빌드하는 PC만. 없어도 된다: JDK 17 이상 + Android SDK가 있으면 `android/`에서 `.\gradlew :mobile:installDebug`로 빌드·설치한다. SDK 위치는 `android/local.properties`의 `sdk.dir` (커밋 안 함) |
| Kotlin / AGP / Gradle | 2.4.21 / 9.5.3 / 9.9.2 | `android/gradle/libs.versions.toml`, `gradle-wrapper.properties` |
| JDK (컴파일 대상) | 17 | 각 모듈 `build.gradle.kts` |
| Android SDK | compile 37, target 36, min 26(폰) / 30(워치, Wear OS 3+) | 각 모듈 `build.gradle.kts` |
| Firebase BOM | 35.2.0 | `libs.versions.toml` |
| Python (PC·CI) | 3.12 | `.python-version` |
| Python (로봇카 컨테이너 h1-car) | 3.10.12 (ROS2 Humble) | Hiwonder 이미지 `ros:humble-export` |
| OpenCV / NumPy (PC 데모) | 5.1.0.95 / 2.2.6 | `demo/requirements.txt`, `requirements.txt` |
| OpenCV / NumPy (로봇카 컨테이너) | 4.5.4 / 1.26.4 | 컨테이너에 설치된 것 (우리 코드는 둘 다에서 돈다) |
| MQTT | paho-mqtt 2.2.0 (Python), Paho 1.2.5 (Android), mosquitto 2.0.21 (차 본체) | `demo/requirements.txt`, `libs.versions.toml` |
| Node.js (푸시 함수) | 22 | `firebase/functions/package.json` |
| TensorFlow Lite / MediaPipe | 아직 안 씀 (#44, #46에서 정해 기록) | |

- Python 버전은 `.python-version` 파일이 기준이다 (CI도 이 파일을 읽는다).
- Python 의존성은 `requirements.txt`(실행용)와 `requirements-dev.txt`(lint·테스트 도구)에 **버전을 고정**해서 관리한다. 패키지를 추가하면 해당 파일도 함께 수정한다.

## 데이터 규칙
- **워치 센서**: 6축 데이터, 가속도(ax, ay, az, 단위 m/s²) + 자이로(gx, gy, gz, 단위 rad/s)
- **카메라**: 로봇카 카메라 영상·사진
- 아래 값은 지금 코드가 쓰는 값이다. 값을 바꾸면 코드와 이 문서를 **같은 PR에서** 바꾼다.

### 제스처 데이터 (#41)
- 샘플링: **50Hz** (`SensorStreamer`, 20ms 간격. 더 자주 오면 18ms보다 가까운 샘플은 건너뜀)
- 한 번 녹화: 3초 카운트다운 → **2.5초** 녹화 (정상이면 약 125개, 50개 미만이면 버림)
- CSV (`GestureRecording`): 첫 줄은 `#` 정보 줄, 그다음 헤더
  ```
  # label=push,hand=LEFT,rate_hz=50,started_at=2026-11-27T10:15:30.120+09:00
  timestamp_ms,ax,ay,az,gx,gy,gz
  ```
  - `timestamp_ms`는 녹화 시작을 0으로 한 상대 시간. 값은 착용 손 보정 **전** 원본(보정은 학습 코드에서 `hand`를 보고 한다)
  - pandas: `pd.read_csv(path, comment="#")`
- 파일 이름: `<제스처id>__yyyyMMdd-HHmmss-SSS.csv` (예: `push__20261127-101530-120.csv`)
- 연속 기록(`ContinuousRecorder`, 삼성 제스처 수집용): 200Hz 요청(실제 약 100Hz), `session__<시각>.csv`, 헤더 `epoch_ms,sensor,values...`(`sensor`: `acc`·`gyr`·`ppg`)
- 제스처 인식 신뢰도: **0.5 미만이면 무시**(`GestureRecognizer.minConfidence`)

### 충격(낙상 의심) 감지 (#45, `FallDetector`)
가속도 크기 g = √(ax²+ay²+az²) / 9.81 (`SensorSample.accelG()`). 손짓만으로도 2~3g가 나와서 충격만 보면 오알림이 난다. 실제로 넘어져도 손목에는 자유낙하가 거의 없어서(2026-11-30 실측) 기압계 높이도 본다.
1. 시작(둘 중 하나):
   - 자유낙하 + 충격: g < **0.5** 가 **150ms** 이상, 그 뒤 **1초** 안에 g > **1.6**
   - 충격 + 높이: g > **1.6** 충격 뒤 손목이 기압계로 **0.4m** 넘게 내려가 있음 (`HeightTracker`, 기압계가 있을 때만)
2. 정지: 충격 뒤 **2.5초** 동안 거의 안 움직임 (자이로 크기 ≤ **0.8 rad/s**, |g − 1| ≤ **0.3**)
- 그다음 워치가 진동 + "괜찮으세요?" → **10초** 안에 취소하면 알리지 않고, 아니면 폰을 거쳐 로봇카에 `fall`을 보낸다 (`FallAlertTimer`).
- **"쿵!" 보러 오기** (`JoltDetector`, `source:"check"`): 낙상보다 느슨하게, 로봇카가 한가할 때만 와서 본다. 충격 g > **1.6** 뒤 1.2~4초 사이 **0.15m** 넘게 내려가 있거나, 자유낙하 + 충격(**0.8초** 안), 또는 g > **4** 센 충격. 한 번 부르면 **20초** 동안 다시 부르지 않는다.
- 갤럭시 워치 기본 낙상 감지(`SamsungFallWatcher`, `source:"samsung"`)도 로봇카를 부른다.
- 낙상 의심 `source`: `sensor`(위 감지) · `check` · `samsung` · `test_button`(워치 시험) · `phone_test`(폰 시험)

### 워치 빛 신호 (#102, `BeaconBlinker`)
"이리 와"(`approach`)를 보내면 워치 화면이 깜빡이고, 로봇카가 제자리에서 돌며 팔 카메라로 이 빛을 찾아 워치 주인에게 간다. **팔 카메라의 빛 찾기는 이 값을 기준으로 만든다.**
- 화면 전체 흰색 **250ms** ↔ 검은색 **250ms** 반복 = **1초에 2번** 깜빡임. 깜빡이는 동안 화면 켜짐 유지, 밝기 최대
- 깜빡임은 **1초에 3번을 넘지 않는다** (광과민성 발작 위험). 코드에서 더 빠른 값은 만들 수 없게 막는다
- **20초** 뒤 저절로 꺼진다 (개발자 모드 "빛 신호 테스트"는 **60초**). 화면을 누르면 끄고 로봇카에 `stop`을 보낸다. `approach`가 아닌 다른 명령을 보내도 끈다
- **로봇카가 도착하면 자동으로 꺼진다** (#105): 폰이 로봇카 `status`의 `state`를 워치 연결 상태에 `car_state`로 실어 보내고(폰 → 워치 `WatchLink.status`, 로봇카 메시지 형식은 그대로), 워치는 깜빡이기 시작한 뒤 일하는 상태(`moving` 등)를 한 번이라도 받았다가 서 있는 상태(`idle`·`arrived`·`stopped` 등, `CarProtocol.isCarFree`와 같은 목록)를 받으면 끈다. 시작 직후의 서 있는 상태(출발 전·지난번 도착)는 무시한다. `car_state`가 없으면(옛 폰 앱) 20초 뒤 꺼진다
- **폰에서 보내도 켜진다** (#124·#125): 폰 💬 채팅(워치로 한 말 포함)이나 🚗 로봇카 탭 **📣 이리 와 / ✋ 멈춰** 버튼(`source:"button"`)이 로봇카에 명령을 보내면, 폰이 워치에 `/watchout/msg/beacon` `{"cmd":"approach"}`를 보내고 워치는 위와 같은 규칙으로 켜고 끈다. `approach`는 로봇카에 실제로 보냈을 때만 알리고, 다른 명령은 못 보냈어도 알린다(끄기). 워치 제스처로 온 명령은 다시 알리지 않는다. 로봇카 명령 메시지 형식은 그대로

### 음성 (#69 워치, #68 로봇카)
- **워치 음성 명령**: 워치 마이크로 버튼을 누른 동안만 듣고, 받아쓴 글자에서 명령 메시지만 만들어 보낸다. 멈춤 단어(`멈춰·정지·스톱·그만`)는 다른 말과 섞여 있어도 `stop`이 이긴다.
- **로봇카 소리 안내**: 명령·상태 이름별 문장은 `voice/announcer.py`가 기준이다(화면·로그와 소리 파일 이름표 `<id>.wav`). 스피커는 문장을 말하지 않고 **펫 소리**를 낸다(팀 결정, 위급 안내 포함). 어떤 안내에 어떤 소리를 쓰는지는 [docs/car-voice.md](docs/car-voice.md)가 기준이다.
- 스피커(0.5W) 보호: 앰프 GAIN을 5V에 연결하고, 소리 크기는 `MAX_VOLUME` **0.8배** 이하. 앰프에는 **48000Hz·2채널**로 보낸다.

### 팔 서비스 (#123, `arm/arm_service.py` · `arm/scripts/30_arm_service.py`)
가져오기는 단계별로 나눈다: 1 물건 찾기 · 2 물건 앞에 가기 · 4 주인한테 가기는 최소리, 3 잡기 · 5 건네기는 성완님. 팔 보드·손목 카메라는 한 프로그램만 열 수 있어서 **팔 서비스 하나가 열어 두고** `watchout/cars/{id}/arm/cmd`로 명령을 받는다(답은 `arm/status`, 명령마다 `id`, 답에 같은 `id`).
- 명령: `pose`(`name`: `fold`·`look`·`carry` → `pose_ok`) · `look`(`pan_deg`, 왼쪽 +, ±**60°** 안. 받침 관절은 +가 오른쪽이라 부호를 뒤집어 보낸다, 실물 확인) · `camera`(`on` → 켜 있는 동안만 손목 화면을 ROS2 `/arm/wrist_cam/image/compressed`로 JPEG **10장/초**) · `grab`(`target`, 물건 위치 `x_cm`·`y_cm`는 차 중심 기준 → `picked`/`failed`(`reason`, `retry`), 잡으면 `carry` 자세) · `release`(사람이 당기면 놓기, **10초** 안 받으면 `holding`, 놓으면 접은 뒤 `released`) · `stop`
- 동작 중 **2초**마다 `working`, 쉬는 동안 `ready`. 한 번에 한 동작만(`busy`로 거절, `stop`·`camera`는 예외). `stop`은 동작을 기다리지 않고 바로 멈춘다. MQTT가 끊기면 스스로 멈춘다
- 팔을 실제로 움직이는 일은 성완님 `ArmSkills`를 그대로 부른다(그 파일은 고치지 않는다). 접기만 서보 속도 **300**으로 부른다(기본 70은 look에서 접는 데 약 17초, 300은 약 7초). 시작하면 팔 힘을 켜서 지금 자세를 붙잡고, 끝낼 때도 힘은 그대로 둔다(축 처지지 않게)

### 로봇카 판단 기준값
- 차·팔 크기: 차 폭 **17.5cm**, 카메라 렌즈 높이 **9.3cm**, 로봇팔은 달리는 동안 기본 자세로 고정되고 꼭대기가 바닥에서 **35cm**(물건을 들어도 같음, #104). 장애물로 보는 높이는 바닥에서 **3~40cm**(팔 35cm + 여유 5cm). 그보다 높으면 차와 팔이 밑으로 지나간다
- 장애물 (#80 `StopPolicy`): **0.70m**부터 감속(멈춤 거리 바로 앞 30% 속도), **0.40m**에서 멈춤. 0.30m보다 가까이 보던 장애물이 사라지면 사각지대(카메라는 약 15~20cm 안을 못 잼)로 보고 멈춤. 0.5초보다 오래된 거리 값은 무시. "가운데"는 차 중심에서 좌우 **0.20m** 안(차 폭 17.5cm + 양쪽 여유 약 11cm, #97). 0.30~0.70m에서 본 가운데 장애물은 **0.3초** 동안 안 보이거나 멀어 보여도 그 거리로 본다(길 가장자리 깜빡임, #97)
- 사람 다가가기 (#84 `PersonApproach`, 시험용 노드): 사람 찾기 신뢰도 **0.5** 이상(헤일로 YOLOv8s), 가장 가까운 사람을 고름(주인 구별은 워치로 나중에). 최대 **0.30m/s**(#97 바닥 시험 후 0.15에서 올림, 문제가 생기면 낮춤), **1.00m**부터 감속(최소 30%), **0.60m**에서 도착·멈춤. 방향이 **20°**보다 틀어지면 제자리 회전(최대 **0.6rad/s**), **4°** 안이면 직진. 사람이 안 보이면 0.5초 기다린 뒤 마지막으로 본 쪽으로 0.3rad/s로 돌며 찾고, **10초** 지나면 포기. 최대 30초. 앞 장애물은 `StopPolicy`를 따른다
- 옆걸음 비켜 가기 (#94 `Sidestep`): 앞 0.40m 안이 막혔고 사람이 장애물보다 **0.20m** 이상 뒤에 있으면, 왼쪽·오른쪽 중 더 빈 쪽(비슷하면 사람 쪽)으로 **0.15m/s** 옆걸음. 앞(0.50m 안)이 뚫리면 **0.10m** 더 가서 다시 다가가기. 한 번에 최대 **0.30m**, 가는 쪽이 0.50m 안에 막히거나 다 가도 안 뚫리면 멈춤(blocked). 한 번 다가가는 동안 최대 **3번**. 카메라는 차 바로 옆을 못 본다
- 옆 장애물 기억 (#97 `SideMemory`): 왼쪽·오른쪽 **0.50m** 안에 보이던 장애물이 시야 밖으로 사라지면 "차 옆에 있다"고 보고, 그 거리 + **0.30m**를 더 갈 때까지 그쪽으로 꺾기·옆걸음·찾기 회전을 하지 않는다(그쪽으로 20°보다 돌아야 하면 천천히 곧장 지나감). 사람을 놓쳤을 때 마지막으로 본 사람과 앞 가운데 장애물이 모두 **0.70m** 안이면 도착으로 본다(다리만 보여 인식이 끊김)
- 머리 위 장애물 기억 (#104 `OverheadMemory`): 길 위 **25~40cm** 높이에 걸린 장애물(선반·책상 아래처럼 아래는 뚫림)은 가까이 가면 시야 위로 사라진다(40cm 높이는 약 0.73m 앞에서). 본 위치를 기억하고 차가 움직인 만큼(보낸 속도로 어림한 앞·옆·회전) 옮겨 가며 앞 장애물로 보고, 멈춤·옆걸음을 그대로 한다. 차 뒤로 **0.30m** 지나가거나, 보여야 할 거리(+0.10m)인데 안 보이거나, **2m**보다 멀어지면 잊는다
- 물건 앞에 가기 (#117 `ObjectApproach`, 가져오기 2단계): 서는 자리는 물건이 **팔 받침 앞 24cm, 좌우 가운데**(팔이 닿는 칸: 받침 앞 15~33cm, 좌우 ±10cm, 성완님 값). 물건 쪽으로 돌고(**10°**보다 틀어지면 제자리 회전, **3°** 안까지 맞춤, 최대 0.4rad/s) **0.15m/s**로 다가가다 남은 거리 **25cm**에서 멈춘다. **0.5초** 뒤 다시 잰 위치로 좌우가 **2cm**보다 어긋나면 옆걸음, 그다음 남은 앞뒤를 **0.05m/s** "시간 × 속도"로 간다(깊이 카메라는 15~20cm 안을 못 잼. 보지 않고 가는 거리는 앞 35cm·뒤 10cm·옆 15cm까지). 물건보다 10cm 이상 가까운 장애물이 0.40m 안이면 멈춤(비켜 가기는 나중에). 물건이 **1.5초** 안 보이면 놓침, 최대 **40초**. 도착하면 3단계(잡기)로 넘기고, 잡는 동안 위치 고치기는 3단계가 맡는다. 차 중심 → 렌즈, 차 중심 → 팔 받침 거리는 차에서 재서 넣는다
- 속도 명령 감시 (#90 `CmdVelWatchdog`): 움직이라는 명령이 오다가 **0.5초** 동안 `/controller/cmd_vel`·`/cmd_vel` 명령이 없으면 0 속도를 보낸다. 바퀴 노드는 움직이는 동안 0.5초보다 자주(0.1초마다) 보내야 한다
- 움직임 상한 (#82 `car/motion.py`): 앞뒤 기본 0.2m/s(최대 0.3), 회전 1.0rad/s(최대 2.0), 다가가기 최대 5초, 앞 ≤100cm, 뒤 ≤30cm, 옆(`strafe`) ≤15cm·최대 0.15m/s(옆은 카메라가 못 봄), 회전 ≤180°. **10cm 이하** 이동은 **0.05m/s**로 천천히(#122). 팔이 잡는 동안 팔이 부탁한 10cm 이하 앞 이동은 장애물 판단을 하지 않는다(집을 물건이 장애물로 잡힘). 막혀서 1초 넘게 서 있으면 도착으로 본다
- 쓰러짐 판단(카메라): **#46에서 정해 기록한다.** 그 전에는 차 노드의 `--vision ask`로 사람이 y/n을 정한다
- 응급 사진: 320×240 JPEG, 500KB 이하, 쓰러짐 확정 때만. 차에 저장하지 않는다
- 원본 데이터(`data/`), 영상·사진, 녹음, 대용량 모델 파일, 안내 소리 파일(`voice/clips/`)은 **Git에 커밋하지 않는다**. 공유 드라이브에 두고, 리포에는 위치와 형식 설명만 남긴다.
  - 예외: 로봇팔 손목 카메라 학습 사진 `arm/dataset/wrist_20261201/`(물건만 찍힌 175장·이름표, 약 16MB, #40). 사람·집 안이 찍힌 사진은 예외 없이 올리지 않는다.

## 보안·개인정보
- `google-services.json`, `.env`, API 키, 키스토어 파일은 **절대 커밋하지 않는다**. `.gitignore`에 포함되어 있는지 확인한다.
- 코드에 키나 비밀번호를 직접 적지 않는다.
- 카메라 영상과 움직임 데이터는 민감 정보다(얼굴, 집 안 모습, 건강 상태). **영상과 센서 원본 데이터를 서버나 로그로 보내지 않는다.** 영상은 로봇카 안에서만 분석한다.
- 응급 상황이 확정됐을 때만 가족에게 사진과 상태 정보를 보낸다.
- **음성도 민감 정보다.** 펫 채팅의 🎤 바로 말하기는 녹음을 서버 함수 `transcribe`를 거쳐 OpenAI로 보내 글자로 바꾼다 (팀 회의 결정, #118). 이것 말고 목소리를 밖으로 보내는 길을 새로 만들 때는 먼저 팀에 알린다.
  - 녹음 원본은 폰·워치·서버 어디에도 파일로 저장하지 않고, 로그에 남기지 않는다. 서버는 받아쓴 글자만 돌려준다.
  - 펫 채팅 글은 서버 함수 `petChat`을 거쳐 OpenAI로 간다. OpenAI 키는 Secret Manager `OPENAI_API_KEY`에만 두고 코드·채팅에 적지 않는다.
- 보호자 연락처는 Firestore `users/{uid}/guardians`에 저장한다. 서버 저장 암호화(Firestore 기본)와 HTTPS 전송을 쓰고, 보안 규칙(`firebase/firestore.rules`)으로 **본인만** 읽고 쓰게 한다.
  - 폰 안의 키(Android Keystore)로 한 번 더 암호화하지 않는다. 그러면 응급 알림을 보내는 서버(#50)가 번호를 읽을 수 없기 때문이다.
  - 연락처를 로그에 출력하지 않는다.
- 로그인 토큰은 Firebase SDK가 앱 전용 저장소에 보관한다. 코드에서 토큰을 직접 저장하지 않고, 앱 백업·기기 이전에서 빠지게 한다(`allowBackup="false"`, `data_extraction_rules.xml`).

## 하드웨어·응급 기능 구현 주의
- **119는 실제로 연락하지 않는다.** 테스트와 데모에서는 시뮬레이션(화면 표시, 팀원 번호로 문자 등)만 쓴다.
- **응급 문자(보호자 알림)는 환자 폰이 직접 보낸다** (팀 결정, #72의 `SmsSender` 방식). 로봇카나 PC 데모에 문자 발송 경로를 따로 만들지 않는다.
- 로봇카·로봇팔 코드는 **멈춤 명령을 항상 가장 먼저** 처리하고, 통신이 끊기면 스스로 멈추게 한다.
- Hiwonder controller는 마지막 속도를 계속 유지한다. 차를 쓰는 동안 `python3 -m car.cmd_vel_watchdog_node`를 켜 두어, 명령 노드가 죽어도 차가 멈추게 한다 (#90). 차가 켜질 때 `car/scripts/autostart_watchdog.sh`(crontab `@reboot`)로 자동으로 켜진다 (#100, 설치는 `docs/robot-car-connect.md`).
- 음성 명령에서도 멈춤 단어는 문장이 끝나기를 기다리지 않고(중간 받아쓰기에서) 가장 먼저 보낸다. 로봇카 소리 안내는 멈춤 명령을 처리한 **뒤에** 내고, 소리를 내는 동안에도 주행 코드를 막지 않는다.
- 모터·로봇팔 제어 로직(속도 제한, 각도 범위 등)은 실제 기기 없이도 테스트할 수 있게 하드웨어 접근 부분과 분리해서 작성한다.

## 설계 문서화 (UML)
구현한 구조는 **PlantUML**로 `docs/uml/`에 정리한다. 코드와 설계 그림이 항상 같이 움직이도록 한다.

- **언제:** 클래스·모듈을 새로 만들거나, 클래스/메서드/관계를 바꾸면 **같은 PR 안에서** 다이어그램을 작성·갱신한다.
- **위치·이름:** `docs/uml/<모듈명>.puml` (영문 소문자 + 하이픈)
  - 예) `docs/uml/gesture-recognizer.puml`, `docs/uml/fall-detector.puml`, `docs/uml/car-controller.puml`
- **종류:**
  - 클래스 구조 → 클래스 다이어그램
  - 처리 흐름(충격 감지 → 괜찮으세요? → 로봇카 이동 → 카메라 확인 → 응급 알림) → 시퀀스 또는 액티비티 다이어그램
- **표기법:**
  - 파일은 `@startuml` / `@enduml`로 감싼다.
  - 접근 제어자: `+` public, `-` private, `#` protected
  - 추상: `abstract class`, 추상 메서드는 `{abstract}`
  - 관계: `<|--` 상속, `<|..` 인터페이스 구현, `*--` 합성, `o--` 집합, `-->` 의존
  - 속성·메서드에 타입을 적는다. 예) `- windowSize: Int`, `+ predict(window: FloatArray): GestureResult`
- **기준:** 코드와 다이어그램이 다르면 **코드가 기준**이다. 다이어그램을 코드에 맞춰 고친다.
- **보기:** GitHub는 PlantUML을 그림으로 보여주지 않는다. VS Code의 PlantUML 확장으로 미리 보고, README나 발표에 쓸 그림은 PNG/SVG로 내보내 `docs/uml/img/`에 둔다.

```plantuml
' 예시: docs/uml/fall-detector.puml
@startuml
interface FallDetector {
    + detect(frame: ndarray): FallResult
}
class PoseFallDetector {
    - pose_model: PoseModel
    - threshold: float
    + detect(frame: ndarray): FallResult
}
class FallResult {
    + is_fallen: bool
    + confidence: float
    + is_moving: bool
}
FallDetector <|.. PoseFallDetector
PoseFallDetector --> FallResult
@enduml
```

## 테스트와 정적 분석 (CI)
PR을 올리거나 `main`/`dev`에 push하면 GitHub Actions(`.github/workflows/ci.yml`)가 자동으로 검사한다.
**CI가 실패(❌)한 PR은 merge하지 않는다.**

### Python
| 검사 | 도구 | 로컬에서 실행 |
|---|---|---|
| Lint (버그 가능성, import 정렬 등) | ruff | `ruff check .` (자동 수정: `ruff check --fix .`) |
| 포맷 | ruff format | `ruff format .` |
| 단위 테스트 | pytest | `pytest` |

- 설정은 `pyproject.toml`에 있다. 규칙을 바꾸려면 팀과 합의 후 이 파일을 수정한다.
- 처음 한 번 도구 설치: `pip install -r requirements-dev.txt`
- **PR을 올리기 전에** 위 세 명령을 로컬에서 실행해 통과시킨다.

### 테스트 작성 규칙
- 함수·클래스를 만들면 **같은 PR에서** 테스트를 함께 작성한다.
- 테스트 파일은 코드 옆의 `tests/` 폴더에 `test_<모듈명>.py`로 만들고, 함수 이름은 `test_`로 시작한다.
  - 예) `vision/fall_detector.py` → `vision/tests/test_fall_detector.py`
- 특히 다음 로직은 반드시 테스트한다: 충격 감지 기준 판단, 10초 취소 판정, 이중 확인(워치 + 카메라) 판단, 명령 메시지 만들기·해석, 멈춤 명령 우선 처리.
- 테스트에 센서 원본 데이터나 실제 영상·사진 파일을 쓰지 않는다. 센서 값, 자세 좌표 같은 작은 가짜 데이터를 코드 안에서 만들어 쓴다.

### Kotlin (앱)
- Android 프로젝트가 생성되면 ktlint / Android Lint와 JUnit 테스트를 CI에 추가한다 (#30).

## 브랜치 전략
```
main        ← 항상 실행 가능한 안정 버전 (직접 push 금지, PR로만 merge)
 └─ dev     ← 개발 통합 브랜치
     ├─ feature/#이슈번호-기능명   예) feature/#12-gesture-register
     ├─ fix/#이슈번호-버그명       예) fix/#20-volume-crash
     └─ docs/#이슈번호-문서명      예) docs/#3-readme
```
- 모든 작업은 **이슈를 먼저 만들고** 그 번호로 브랜치를 만든다.
- 기능 브랜치는 `dev`에서 만들고, PR도 `dev`로 보낸다.
- `main`과 `dev`에 직접 커밋하거나 push하지 않는다.

## 작업 순서
```bash
git switch dev
git pull origin dev
git switch -c feature/#12-gesture-register
# ... 작업 ...
git add .
git commit -m "feat: 제스처 등록 화면 추가 (#12)"
git push -u origin feature/#12-gesture-register
# GitHub에서 dev로 Pull Request 생성 → 리뷰 → merge
```

## 커밋 메시지
형식: `타입: 내용 (#이슈번호)` — 내용은 한국어로 쓴다.

| 타입 | 의미 |
|---|---|
| `feat` | 새 기능 |
| `fix` | 버그 수정 |
| `docs` | 문서 수정 |
| `refactor` | 동작 변경 없는 코드 정리 |
| `model` | AI 모델·학습 코드 |
| `chore` | 설정, 빌드, 기타 |

- 커밋은 작게, 자주 한다. 서로 관계없는 변경을 한 커밋에 섞지 않는다.

## Pull Request
- 제목: `[타입] 내용` 예) `[feat] 제스처 등록 화면`
- 본문에 무엇을 왜 바꿨는지 쓰고, `Closes #이슈번호`를 넣는다.
- 구조를 바꾼 PR은 본문에 갱신한 다이어그램 파일(`docs/uml/...puml`)을 적는다.
- **merge는 PM(리포 관리자)만 한다.** PM이 PR 내용을 확인하고 merge하는 것이 최종 승인이다. 팀원끼리 서로 PR을 읽고 Approve·댓글을 남기는 것은 권장한다.
- merge한 브랜치는 삭제한다 (merge 직후 **Delete branch** 버튼).
- `main`과 `dev`는 GitHub 브랜치 보호로 다음이 강제된다: PR로만 merge, CI(`Python lint & test`) 통과 필수, PM만 merge 가능, 강제 덮어쓰기(force push)·삭제 금지. 관리자도 예외 없이 적용된다.
- Android CI(`Android test & lint`)는 Android 코드가 `dev`에 처음 merge될 때 필수 조건에 추가한다 (#30). 그 전에 추가하면 검사가 실행되지 않아 모든 PR의 merge가 막힌다.
- 아직 merge할 단계가 아닌 프로토타입 PR은 **Draft**로 올린다.

## Claude 작업 규칙
- 답변과 설명은 한국어로 한다.
- 작성하거나 수정한 코드는 무엇을 왜 그렇게 했는지 자세히 설명한다.
- 클래스·모듈을 구현하거나 구조를 바꾸면, "설계 문서화 (UML)" 규칙에 따라 해당 `.puml` 파일도 함께 작성·수정하고 다이어그램 내용을 설명한다.
- 코드를 작성하면 테스트도 함께 작성하고, 작업을 마치기 전에 `ruff check .`, `ruff format --check .`, `pytest`를 실행해 결과를 사용자에게 알린다.
- 작업 전에 지금 브랜치가 `main`/`dev`가 아닌 작업 브랜치인지 확인한다. 아니면 위 규칙대로 브랜치를 만들자고 제안한다.
- 커밋과 push는 사용자가 요청할 때만 하며, 위 커밋 메시지 규칙을 따른다.
- 다른 팀원 담당 영역의 파일을 크게 고쳐야 하면, 먼저 사용자에게 알리고 이슈/Discord로 공유하도록 권한다.
- merge 충돌이 나면 상대방 코드를 임의로 지우지 말고, 양쪽 변경 내용을 설명한 뒤 사용자와 함께 해결한다.
- 센서 데이터 형식, 신뢰도 기준값처럼 팀이 정한 값이 이 문서에 있으면 그대로 따르고, 바꿔야 하면 이 문서도 함께 수정하자고 제안한다.
