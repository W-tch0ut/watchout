# mobile_arm — 자율주행차 위 로봇팔 (움직이기 · 사람/물체 인식 · 학습 사진)

자율주행차(MentorPi 메카넘)에 SO-ARM101 을 싣고, **자동차의 Raspberry Pi 5** 로 팔 + 카메라 AI 를 돌린다.
ArmStudio 앱 없이 파이썬 코드가 USB 로 팔을 직접 움직인다. 같은 폴더가 **윈도우 PC 와 Pi 에서 그대로** 돈다.

## 폴더

| 파일 | 하는 일 |
|---|---|
| `config.py` | **설정 모음** (카메라 번호, 사람 감지 규칙, 집을 물체 이름). 나중에 UI 도 이것을 씀 |
| `arm_port.py` | 팔 포트를 안전하게 고름. 자동차 보드(`/dev/rrc`)·라이다는 거부 |
| `arm_ik.py` | **좌표 → 관절 계산** (역기구학). 닿지 않는 곳(너무 멂·바닥 아래·뒤쪽)은 거부 |
| `arm_skills.py` | 팔 기술: `pick_at(좌표)` · `handover()`(뻗고 4초 뒤 놓기) · `carry` · `fold`. **움직이는 도중에도 안전 확인** |
| `taught_grab.py` | **가르친 자세 집기** (#311): 손목 카메라로 물건이 몇 cm 어긋났나 한 번 재고, 가르친 자세를 그만큼 옮겨 집기. `measure_only` = 재기만 |
| `taught_poses.py` | 손으로 가르친 쥐는 자세 저장 · 검사 · 옮기기 |
| `arm_service.py` · `scripts/30_arm_service.py` | **지금 차에서 쓰는 팔 서비스** (#123). `arm/cmd` 를 듣고 단계별(잡기 · 건네기 등)로 움직임 |
| `ros_common.py` | ROS2 켜기 · 끄기 공용 (깊이 카메라 · 차 연결이 같이 씀) |
| `legacy/` | **예전 방식(#92 초안, 팔이 혼자 찾기~건네기)** 모음 — 운영에서 안 씀, 가상 시험 · 점검용 (#219). 아래 4줄 |
| `legacy/mission_fetch.py` | 임무 순서표: 물체 찾기 → 다가가기 → 집기 → 사람 찾기 → 다가가기 → 건네기 → 물러나기 → 접기 |
| `legacy/car_link.py` | 차 연결 창구: `FakeCar`(가상) · `Ros2Car`(실제 차, ROS2). 끝나면 꼭 0 속도 |
| `legacy/grab_service.py` | 옛 **grab(집어 와)** 받기 → 임무 실행. MQTT 는 가상 시험 전용 토픽(`arm_sim/…`)만 씀 |
| `legacy/11·17·21_*.py` | 옛 임무(가상) · 차 점검(`--nudge`) · 옛 grab 서비스(가상) |
| `sim_world.py` | 가상 세계 (실물 없이 임무 전체 시험) |
| `vision/locate.py` | 화면 속 상자 → 차 기준 위치 (m). `DepthLocator` = 깊이 카메라의 잰 거리로 계산 |
| `vision/depth_camera.py` | 차량 깊이 카메라(HP60C)를 ROS2 로 **받기만** (차 프로그램과 안 부딪힘) |
| `vision/grip_align.py` | 손목 카메라로 **집기 직전 위치 맞춤** (`data/grip_cam.json` 사용) |
| `vision/object_finder.py` · `live_view.py` | 재는 동안만 AI 모델(차는 Hailo)을 열기 · 시험 중 화면 보기 (`127.0.0.1` 에서만 열림) |
| `vision/` | 카메라 읽기 · YOLO 인식 · 항상 켜진 안전 감시(`watcher`) |
| `vision/hailo_detector.py` | 자동차 Pi 의 **Hailo-8** 로 인식 (InferVStreams 방식). 결과 모양은 YOLO 와 같음 |
| `requirements-hailo.txt` | 자동차 Pi **도커 안**(h1-car: 파이썬 3.10.12 · OpenCV 4.5.4 · NumPy 1.26.4)에서 더 깔 것. **팀 공용이라 OpenCV · NumPy 는 덮어쓰지 않음** |
| `soarm/` | 로봇팔 SDK (`fake` = 가상 팔, 자세는 `poses_fake.json` 에 따로 저장) |
| `data/calibration.json` | 이 팔의 관절 범위 (다른 팔이면 다시 보정) |
| `data/poses.json` | 실물 팔에 가르친 자세 (04 로 만듦) |
| `models/yolov8s.pt` | 기본 AI 모델 = **사람 감지(안전)** 담당. 자동차 Hailo 예제와 같은 YOLOv8s (검증됨) |
| `models/yolo11s.pt` | 내 물체 학습의 **출발점** (YOLO11s: v8s 보다 정확하고 가벼움) |
| `models/my_best.*` | 내가 학습한 모델 (13 으로 만듦). 있으면 기본 모델과 **함께** 돌아감 |
| `make_package.py` · `install_pi.sh` | Pi 로 옮길 파일 만들기 · Pi 에 설치 |

## 단계별 실행 (PowerShell, 이 폴더에서)

팔 없이 먼저 `fake`(가상 팔)로 해 보고, 실물은 `COM5` 처럼 포트 이름을 준다 (`01_find_usb.py` 로 확인).

    .venv\Scripts\python scripts\00_check_setup.py              # 설치 점검 (안 움직임)
    .venv\Scripts\python scripts\02_check_motors.py COM5        # 모터 6개 점검 (안 움직임)
    .venv\Scripts\python scripts\03_move_test.py COM5 base      # 관절 하나 10° 왕복
    .venv\Scripts\python scripts\04_teach_poses.py COM5         # 고정 자세 4개 가르치기
    .venv\Scripts\python scripts\05_reach_test.py 22 0 5        # 좌표 계산만 (--move 로 실물 이동 → 자로 재기)
    .venv\Scripts\python scripts\06_camera_detect.py            # 카메라로 사람·물체 인식 (q 로 끝)
    .venv\Scripts\python scripts\07_collect_images.py my_cup    # 학습 사진 모으기 (Space 저장)
    .venv\Scripts\python scripts\10_measure_range.py            # 이 팔의 관절 범위 재기 (모터에 안 씀)
    .venv\Scripts\python legacy\11_fetch_mission.py --sim      # 찾아서 사람에게 건네기 (가상 세계)
    .venv\Scripts\python scripts\13_train.py --check            # 내 물체 학습 준비 확인 (뺀 --check = 학습)
    .venv\Scripts\python scripts\14_export_for_hailo.py         # 내 모델 → Hailo 변환 준비
    .venv\Scripts\python scripts\16_grip_cam_calib.py cup COM5  # 손목 카메라 보정 (한 번, 팔이 차 위에서)
    .venv\Scripts\python legacy\11_fetch_mission.py --sim --bias 0.04 -0.03   # 위치 오차를 손목 카메라가 고치나 (가상)

Pi 에서는 포트를 안 적어도 된다: 팔 보드 **일련번호**로 자동으로 찾는다 (`arm_port.ARM_SERIAL`).

**고정 자세는 4개뿐**: `drive_fold`(빈손 주행) · `carry`(들고 주행) · `look`(찾기) · `handover`(건네기).
물체를 집는 위치는 가르치지 않는다 — 차가 움직이므로 **카메라가 찾은 좌표로 그때그때 계산**한다.

## 가르친 자세 집기 (#311)

팔 서비스는 `grab`·`measure` 를 받으면 그 물건의 파일이 **다 있을 때만** 이 방식을 쓴다.
`grab` 은 파일이 없으면 예전 방식(`pick_at`)으로 집고, `measure` 는 팔을 움직이지 않고 `not_ready` 로 답한다.

| 파일 (`data/` 아래, **저장소에 없음**) | 내용 | 만드는 법 |
|---|---|---|
| `grab_poses/<집게>/<물건>.json` | 손으로 가르친 쥐는 자세 | `scripts/59_teach_by_hand.py <물건>` |
| `grab_poses/지금_집게.txt` | 지금 달린 집게 이름 | 집게를 바꿀 때 |
| `grab_presets/<물건>.json` | 벌림 · 힘 · 내려가는 속도 | 손으로 적음 (필요한 키: `taught_grab._with_preset`) |
| `taught_ref/<집게>/<물건>.json` · 기준 사진 | 가르친 자리에서 카메라에 보이는 모습 | `scripts/53_taught_grab_test.py <물건> --ref` |
| `grab_mode.txt` | 집는 방식. **`coarse`** (한 번 재기) 로 둔다 | 손으로 적음 |

- 이 값들은 **팔 · 집게마다 달라서** 저장소에 넣지 않는다. 차에 있는 것이 원본이니 **차 파일을 덮어쓰거나 지우지 말 것**
  (`data/` 를 통째로 복사하지 않기). 팔을 새로 조립하거나 집게를 바꾸면 다시 가르친다
- 차에서는 `sh scripts/53_run_on_car.sh <물건>` · `59_run_on_car.sh <물건>` 으로 돌린다 (팔 서비스를 잠깐 쉬게 함)
- 4cm 넘게 어긋나거나(`too_far`) 안 보이면(`not_seen`) 집지 않고 접은 뒤 잰 값을 차에 알린다
- 문제가 생기면 `MOBILE_ARM_TAUGHT_GRAB=0` 으로 서비스를 켜면 예전 방식으로 돌아간다
- `servo` 방식(가까이에서 다시 재기)은 코드는 있지만 실물에서 검증이 끝나지 않아 쓰지 않는다
- 물체별 기준선(`config.HAILO_CLASS_CONFIDENCE`)은 2026-12-15 에 다시 학습한 모델 기준이다. 모델 파일은 저장소에 없고(#280) 차에 있다

## 안전 규칙

- 처음엔 팔 주변 50cm 비우기, 토크를 풀 때는 팔을 손으로 받치기
- **Ctrl+C** = 그 자리에서 정지 (토크 유지). **진짜 비상정지는 팔 전원 하드웨어 버튼**
- 임무(11)의 규칙: ① 차가 멈췄다는 확인 전에는 팔이 안 움직임 ② 팔을 뻗은 채로 차가 안 움직임
  ③ 사람이 가까우면 팔 정지 (집기 80cm · 건네기 35cm) ④ 카메라·AI 가 끊기면 팔 정지
- 건네기: 사람이 물건을 **살짝 당기면**(모터 부하 변화) 놓는다. 놓은 뒤 차가 먼저 물러나고 팔을 접는다
- `config.py` 의 **차 위 실측값**(팔 받침 높이·위치, 카메라 시야각)을 재서 넣어야 좌표가 맞는다

## 라즈베리파이로 옮기기

**① PC 에서 파일 만들기**

    .venv\Scripts\python make_package.py                 # dist\mobile_arm_<날짜>.tar.gz + .sha256
    .venv\Scripts\python make_package.py --with-dataset  # 모은 사진까지

`.venv`(컴퓨터마다 따로 설치), 가상 팔 자세, `.env`·키 파일은 **빠진다**.

**② 보관용 Pi → 자동차 Pi 로 복사** (SSH 로 암호화돼서 전송)

    scp dist\mobile_arm_<날짜>.* <사용자>@<보관용Pi주소>:~/
    # 보관용 Pi 에서 자동차 Pi 로:
    scp ~/mobile_arm_<날짜>.* <사용자>@<자동차Pi주소>:~/

**③ 자동차 Pi 에서 확인 · 설치**

    sha256sum -c mobile_arm_<날짜>.sha256     # OK 가 나와야 함 (깨지거나 바뀌지 않았다는 뜻)
    tar xzf mobile_arm_<날짜>.tar.gz && cd mobile_arm
    bash install_pi.sh                        # 가상환경 · 라이브러리 · 권한 · 점검
    . .venv/bin/activate
    python scripts/09_export_for_pi.py        # AI 를 Pi 용 빠른 형식으로 (한 번)
    python scripts/06_camera_detect.py --headless

Pi 에서는 포트를 안 적으면 `/dev/so_arm` 을 쓴다 (`udev/99-mobile-arm.rules` 를 먼저 채워 넣기).
**팔을 차에 올린 뒤에는 높이가 바뀌므로 `04_teach_poses.py` 로 자세를 다시 가르친다.**

## 자동차 Pi: Hailo-8 + 도커에서 돌리기

자동차 Pi 에는 Hailo-8(AI 계산 전용 칩)이 있다. CPU 보다 훨씬 빠르다 (yolov8s 사진 1장 ≈ 11ms).

| 항목 | 값 |
|---|---|
| 칩 / 드라이버 | Hailo-8 / HailoRT 4.23.0 (Pi 본체에 `hailo-all`) |
| 도커 안 설치 | `sh /home/ubuntu/shared/hailo/install_in_container.sh` (약 10초, 파이썬 3.10) |
| 예제 모델 | `/home/ubuntu/shared/hailo/models/yolov8s_h8.hef` (다른 모델: 본체 `/usr/share/hailo-models/`) |
| 예제 코드 | `/home/ubuntu/shared/hailo/hailo_person_test.py` |

**⚠️ InferVStreams 방식만 사용.** 지금 커널에서 `create_infer_model` 방식은 `HAILO_STREAM_NOT_ACTIVATED` 오류.
`vision/hailo_detector.py` 는 처음부터 InferVStreams 로 짜 두었다.

**인식기 고르기** (`config.DETECTOR`, 또는 환경변수 `MOBILE_ARM_DETECTOR`)

- `auto`(기본): Hailo 칩 · 라이브러리 · .hef 가 다 있으면 Hailo, 아니면 YOLO(CPU). 내 PC 에선 자동으로 CPU
- `hailo`: Hailo 만 (없으면 오류로 알려 줌) — 자동차에서 확실히 Hailo 로 돌리고 싶을 때
- `yolo`: 항상 CPU

**도커 안에서 순서**

    sh /home/ubuntu/shared/hailo/install_in_container.sh     # ① HailoRT (한 번)
    cd mobile_arm
    pip install -r requirements-hailo.txt                    # ② 시리얼만 (OpenCV 4.5.4 는 이미 있음 — 덮어쓰지 않기)
    MOBILE_ARM_DETECTOR=hailo python scripts/00_check_setup.py
    MOBILE_ARM_DETECTOR=hailo python scripts/06_camera_detect.py --headless

`09_export_for_pi.py`(NCNN 변환)는 Hailo 를 쓰면 필요 없다.

**컨테이너에 넘겨야 할 장치** (필요한 것만, `--privileged` 는 쓰지 않기)

    --device /dev/hailo0        # Hailo 칩
    --device /dev/video0        # 카메라 (번호는 MOBILE_ARM_CAMERA 로)
    --device /dev/so_arm        # 로봇팔 USB (udev 규칙은 Pi 본체에 넣음)

**자동차 프로그램과 Hailo 를 같이 쓸 때**

Hailo 칩은 기본적으로 **한 프로그램만** 잡을 수 있다. 두 번째 프로그램은 "장치 사용 중" 오류가 나고,
그러면 팔은 '모르면 멈춤' 규칙대로 안 움직인다 (안전).

- 지금: 자동차 쪽과 **시험 시간을 겹치지 않게** 미리 말하고 쓴다
- 나중에 동시 사용: Pi 본체에서 `hailort` 서비스를 켜고, 두 프로그램 모두 공유 모드로 연다
  (이쪽은 `MOBILE_ARM_HAILO_SHARED=1`). 둘이 나눠 쓰므로 조금 느려진다 → `fps` 확인
- **내 모델(`my_best.hef`)이 있으면 자동으로 공유 모드** (사람 모델 + 내 모델 2개가 칩을 번갈아 씀)
  → 이때도 `hailort` 서비스가 켜져 있어야 함. 공유 모드는 실물 Hailo 에서 아직 시험 전

## 카메라 2대 역할

| 카메라 | 역할 | 연결 |
|---|---|---|
| 차량 깊이 카메라 Angstrong HP60C (차 앞) | 물체 찾기 · **거리(m) 직접 측정** · 사람 감시 | ROS2 토픽 받기 (`vision/depth_camera.py`) |
| 손목(그리퍼) 카메라 | 집기 직전 위치 맞춤 · 잡혔는지 확인 | USB (`config.CAMERA`) |

깊이 카메라는 차 바로 앞(약 25~30cm 안)에서 거리를 못 잰다 → 팔이 집는 곳이 그 구역이라 **마지막은 손목 카메라**.

**깊이 카메라 (차 프로그램이 켬: `ros2 launch peripherals depth_camera.launch.py`)**

| 항목 | 값 |
|---|---|
| 컬러 | `/ascamera/camera_publisher/rgb0/image` (bgr8, 640×480, 초당 15장) |
| 거리 | `/ascamera/camera_publisher/depth0/image_raw` (16UC1, mm) |
| 렌즈 정보 | `/ascamera/camera_publisher/depth0/camera_info` |
| 시야각 | 가로 58.7° · 세로 45.8° |
| ROS_DOMAIN_ID | 2 |

- 도커는 ROS2 가 서로 찾을 수 있게 `--network host --ipc host` 필요 (팀원 컨테이너 설정 확인)
- ⚠ 실측해서 `config.py` 에 넣기: `DEPTH_CAM_X / Y / Z`(렌즈 위치), `DEPTH_CAM_PITCH_DEG`(숙인 각도)
- ⚠ 팀원 확인: 거리 사진이 컬러 사진과 **같은 자리로 맞춰져(정렬) 나오는지**. 안 맞으면 몇 cm 어긋남

**차 카메라로 인식 시험 · 사진 모으기** (자동차 Pi 도커 안. 차 쪽은 카메라만 켜 두면 됨)

    python scripts/06_camera_detect.py --car --headless     # ① 학습 없이: 사람 · 컵이 잘 잡히나 + 몇 m
    python scripts/07_collect_images.py my_cup --car --auto 1 --max 200   # ② 안 잡히는 물체만 사진 모으기

순서: ① 로 먼저 확인 → 안 잡히는 물체만 ② → 이름표 → 13 학습. 사람은 기본 모델이 알아서 학습 필요 없음.
파일 이름에 `_car_`(차 카메라) · `_wrist_`(손목 카메라)가 붙어서 나중에 구분 가능.

**손목 카메라 보정 (`16_grip_cam_calib.py`, 한 번)**: 물체를 집게 정중앙에 놓으면 그 화면 자리와,
팔을 2cm 씩 움직일 때 화면이 얼마나 움직이는지를 잰다. 카메라 나사가 풀리거나 각도가 바뀌면 다시.
집을 때: 물체 위 6cm → 손목 카메라로 최대 4번 고침 → 내려가 집기. 6cm 넘게 고쳐야 하면 = 엉뚱한 것 → 안 집음.

## 차 연결 (ROS2 Humble, 도커 h1-car, ROS_DOMAIN_ID=2)

| 무엇 | 토픽 | 비고 |
|---|---|---|
| 차 움직이기 (개발 중) | `controller/cmd_vel` (geometry_msgs/Twist) | 0.03~0.30 m/s 에서 바퀴가 돎. 15cm = 0.05 m/s × 3초 |
| 차 움직이기 (제품) | MQTT `watchout/cars/wo-pi/cmd` · 답 `.../status` | #82 단일 바퀴 노드에 **팀 형식(#34)** 으로 요청 |
| 움직였나 (명령 기준) | `/odom` (nav_msgs/Odometry, 약 90Hz) | 보낸 명령으로 계산한 값 → 참고만 |
| 실제로 멈췄나 | `/imu` (sensor_msgs/Imu) | 0 속도 → 0.5초 뒤 → IMU 가 조용하면 '멈춤' |

**⚠ 차는 마지막으로 받은 속도를 계속 유지한다 (프로그램이 죽어도 굴러감).**
`Ros2Car` 는 움직이는 동안 1초에 15번 속도를 보내고, 끝 · 오류 · Ctrl+C · 프로그램 종료 때 0 을 3번 보낸다.
그래도 강제 종료(`kill -9`)나 전원 문제는 못 막는다. 제품(request) 모드에서는 #82 노드가 움직임마다 몇 초 안에
스스로 끝내므로 팔 프로그램이 죽어도 차는 멈춘다. 남은 위험은 **#82 노드 자체가 죽는 경우** → 팀원이 할 일로 적어 둔
별도 **cmd_vel 감시 프로그램**으로 막을 예정 (팀원 답변 2026-11-30). 그 전까지 첫 시험은 **바퀴를 띄우고**.

**안전장치**
- `Ros2Car()` 는 기본이 **읽기만**. 움직이려면 `Ros2Car(allow_drive=True)` + 스크립트에서 사용자 Enter 확인
  (같은 와이파이 · 같은 ROS_DOMAIN_ID 의 다른 Pi 에서 실수로 차를 움직이지 않게)
- 출발 전 `controller/cmd_vel` 에 **다른 프로그램(팀원 시험 노드 · #82 노드)이 있으면 거부** (명령이 섞이면 위험)
  — 단 팀원 감시 프로그램 `cmd_vel_watchdog` 는 뺀다 (평소엔 안 보내고, 움직임 명령이 0.5초 끊기면 0 을 3번 보냄).
  우리는 0.067초마다 보내므로 감시 프로그램에 걸리지 않음
- 임무는 '멈췄다' 확인을 최대 5초 기다리고, 없으면 집지 않고 다시 다가가기부터

**점검 (`legacy/17_car_check.py`)**

    python legacy/17_car_check.py --watch           # 읽기만: odom · IMU 숫자와 '멈췄나' (1초마다)
    python legacy/17_car_check.py --nudge 0.10      # 앞으로 10cm (확인 후). 뒤로는 -0.10

`--watch` 로 차를 가만히 둘 때 · 손으로 밀 때 숫자를 보고 `config.py` 의 `IMU_QUIET_GYRO` · `IMU_QUIET_ACC_STD` 를 정한다.

⚠ `--nudge`(direct 모드)는 **점검 도구**다: 차 노드의 장애물 멈춤(StopPolicy)을 거치지 않고 `controller/cmd_vel` 로 직접 보낸다.
다른 프로그램이 있는지는 **출발 직전에 한 번만** 본다 → `--nudge` 가 끝날 때까지 차 노드(`car.watchout_car_node`)를
끈 채로 두고, 앞뒤 50cm 를 비운다 (#219). 운영 중 팔이 차를 움직일 때는 차 노드에 `move`·`turn`·`strafe` 를 부탁한다(#122).

**#82 요청 메시지 = 팀 형식(#34, 팀 리포 `CLAUDE.md` "명령 메시지 형식")** — 새 형식을 만들지 않는다

    팔 → 차  {"cmd": "turn",   "angle_deg": 15,  "source": "arm", "ts": ..., "id": "a1b2c3d4"}   # 도, 왼쪽 +
    팔 → 차  {"cmd": "move",   "dist_cm": 12,    "source": "arm", "ts": ..., "id": "..."}        # cm, 앞 +
    팔 → 차  {"cmd": "strafe", "dist_cm": -5,    "source": "arm", "ts": ..., "id": "..."}        # cm, 왼쪽 + (추가 예정)
    팔 → 차  {"cmd": "stop", "source": "arm", "ts": ...}
    차 → 팔  watchout/cars/wo-pi/status  {"state": "idle", "msg": "...", "id": "a1b2c3d4"}        # id 답은 추가 예정

- 팔은 m · rad 로 계산하고, 보낼 때만 cm · 도로 바꾼다 (`car_link.team_commands`). 순서: 돌기 → 앞뒤 → 옆
- #82 상한을 지킨다: 앞 ≤100cm, 뒤 ≤30cm, 회전 ≤180°. 1cm · 1° 미만은 안 보냄
- 끝 판단: 같은 `id` 의 `idle` 답 (#82 에 추가 예정). 그 전까지는 '보낸 뒤 온 idle 답'. 답이 없으면 시간 초과 → stop
- `strafe` 는 #34 에 아직 없음 → 팀원이 추가 예정 (팀원 4단계 옆걸음 피하기에도 씀). 추가 전에는 차가 거절 → 팔은 다음 단계에서 다시 봄
- `MOBILE_ARM_CAR_MODE=request` 로 켠다. MQTT 아이디 · 비밀번호를 걸면 `MOBILE_ARM_MQTT_USER` · `MOBILE_ARM_MQTT_PASS`
  (환경변수 · `.env` 로만, 코드에 쓰지 않기)

## (옛) 폰의 grab 명령 받기 (`legacy/grab_service.py`, `legacy/21_grab_service.py`)

    폰 ──{"cmd":"grab","target":"cup"}──▶ #82 노드 ──arm/cmd──▶ 팔: 찾기 → 다가가기 → 집기 → 사람 찾기 → 건네기
    폰 ◀────────────── #82 노드 ◀──arm/status── 진행(working, 단계 이름) · 결과(done)

ℹ 이 표는 [W-tch0ut/watchout#92](https://github.com/W-tch0ut/watchout/issues/92) 의 **옛 초안**(팔이 혼자 찾기~건네기)이다.
확정된 형식은 단계를 나눈 팔 서비스(`arm_service.py` · `scripts/30_arm_service.py`, #123)이고, CLAUDE.md "명령 메시지 형식" 표에 있다
(`grab` → `picked`/`failed`, `release` → `released`/`holding`, `stop` → `stopped`). `grab_service.py` 는 가상 세계 시험용으로 남긴다.

| 팔이 보내는 결과 (`result`) | 뜻 |
|---|---|
| `handed` | 건넸어요 |
| `holding` | 집었지만 못 건넴 (들고 있음) |
| `failed` | 못 함 (물체가 안 보임 · 모르는 물건 · 시간 초과 180초 · 다른 일 하는 중). 가상 세계에서 한 번에 약 73초 |
| `stopped` | stop 받고 멈춤 (움직이는 도중에도 바로) |

- 팀 물건 이름 → 카메라 이름: `phone`→`cell phone`, `remote`→`remote`, `cup`→`cup` (기본 모델).
  `medicine` · `glasses` 는 아직 모름 → 바로 "학습 필요" 로 답함. 내 모델에 같은 이름으로 학습하면 자동으로 됨
- 한 번에 grab 하나만. 하는 중에 온 grab 은 거절

    python legacy/21_grab_service.py --sim            # 가상 세계 + 키보드로 명령 (grab cup / stop / q)
    python legacy/21_grab_service.py --sim --mqtt     # 가상 세계 + 진짜 MQTT (가상 시험 전용 토픽 arm_sim/cmd · arm_sim/status)

- `--mqtt` 는 진짜 `arm/cmd`·`arm/status` 를 **쓰지 않는다** (#219). 그 토픽은 팔 서비스(30) 것이고 차 노드가 듣는다.
  전에는 같은 토픽을 써서 30 과 같이 켜면 명령 하나에 답이 둘(가짜 결과 포함) → 차 노드가 엉뚱하게 잠기거나 풀릴 수 있었다.
  시험할 때는 `arm_sim/cmd` 로 보내고 `arm_sim/status` 를 본다 (차 노드는 이 토픽을 듣지 않음)

## 내 물체 학습 (YOLO11s)

| 역할 | 모델 | 이유 |
|---|---|---|
| 사람 감지 (안전) | YOLOv8s (`yolov8s_h8.hef`) | 자동차 Hailo 에서 이미 검증됨 → 안전은 확실한 것으로 |
| 내 물체 찾기 | YOLO11s 에서 학습 | 정확도 47.0 vs 44.9 (COCO), 계산량 21.5 vs 28.6 |

YOLO11 의 Hailo 변환은 아직 우리 차에서 시험 전. 변환 뒤 정확도가 많이 떨어지면
`MOBILE_ARM_MY_BASE=yolov8s` 로 13 을 다시 돌리면 된다 (사진 · 이름표는 그대로 재사용).
**정확도를 가장 크게 좌우하는 것은 모델 버전보다 '팔 카메라 시점에서 찍은 사진'** 이다.

**왜 '함께' 돌리나:** 내 모델은 내 물체만 안다. 내 모델로 바꿔 버리면 **사람 감지(안전)가 사라진다.**
그래서 사람은 항상 기본 모델이 찾고, 내 모델은 물체 찾기만 더한다. 기본 모델이 `person` 을 모르면 아예 시작하지 않는다.

1. **사진 모으기**: `07_collect_images.py my_cup` 로 200~500장 — **팔이 차에 올라간 지금 높이 · 각도**에서
2. **이름표 달기**(라벨링): Label Studio · CVAT 등(내 PC 에서 실행)으로 상자 그리기 → **YOLO 형식**으로 내보내기
3. **폴더 맞추기**
   - `dataset/classes.txt` — 물체 이름 한 줄에 하나 (영어 · 숫자 · `_`)
   - `dataset/labels/<물체>/<사진이름>.txt` — 사진(`dataset/images/<물체>/<사진이름>.jpg`)과 같은 자리 · 같은 이름
4. **확인**: `13_train.py --check` (사진·이름표 짝, 잘못된 이름표를 알려 줌)
5. **학습**: `13_train.py` → `models/my_best.pt` + `my_best.labels.json`. 이후 06 · 11 이 자동으로 함께 씀
   - 이 PC 는 그래픽카드(GPU)가 없어 느림 → 시험은 `--epochs 3`, 진짜 학습은 아래 GPU 서버 화면 권장
   - **GPU 서버 학습 화면**: `scripts/28_gpu_train_ui.py` — 출발 모델 · 바퀴 수 · 일찍 멈추기 · batch 를 고르고
     시작 → 진행 · 물체별 점수 → 결과(`my_best.*`) · 확인 사진 받기. 공용 서버라 **GPU 1번 고정**
     (`CUDA_VISIBLE_DEVICES=1`, 메모리가 모자라면 GPU 를 바꾸지 말고 batch 를 줄임).
     서버 주소는 코드에 없음 → 각자 PC 에 `setx MOBILE_ARM_GPU_HOST "계정@서버주소"`, 접속은 SSH 열쇠로만
   - **사진 묶음**: 사진 모으기(23)의 `∅ 물체 없음`(background) · `★ 여러 개`(mixed) 칸 — 물체가 없는 사진과
     여러 물체가 겹친 사진도 꼭 섞기 (안 그러면 처음 보는 물건을 억지로 아는 물체로 부름)
6. **Hailo 준비**: `14_export_for_hailo.py` → `models/hailo_export/` (ONNX · 보정 사진 · 이름 목록 · `compile_hef.sh`)
7. **Hailo 변환**(x86 리눅스 PC 또는 WSL2): Hailo Dataflow Compiler + Model Zoo 설치 후 `bash compile_hef.sh`
   - 자동차 Pi 의 **HailoRT 4.23.0 과 짝이 맞는 버전**이어야 함 (Hailo 개발자 사이트 회원가입 필요)
8. `my_best.hef` + `my_best.labels.json` 을 자동차 Pi 의 `models/` 에 → 사람 모델과 함께 Hailo 로 돎

`hailo_export/` 는 차에 필요 없어서 `make_package.py` 가 뺀다.

## 보안 메모

- **AI 모델(.pt) 파일은 믿을 수 있는 것만**: .pt 는 열 때 안의 코드가 실행될 수 있는 형식. 공식 모델이나 내가 학습한 것만 사용
  (github.com/ultralytics/assets 공식: `yolov8s.pt` SHA256 `1f47a78b…aa78a`, `yolo11s.pt` SHA256 `85a76fe8…502d5`).
  `.hef` · `.onnx` 도 내가 만든 것만
- Colab 에 사진을 올릴 때: 사람 얼굴 · 집 안이 찍힌 사진은 빼거나, 공유 링크를 '나만 보기' 로
- **ROS2 는 기본적으로 암호화 · 비밀번호가 없다.** `ROS_DOMAIN_ID=2` 는 '방 번호' 일 뿐 잠금이 아님 →
  같은 와이파이의 누구나 카메라 영상을 보거나, 차에 움직이라는 명령(cmd_vel)을 보낼 수 있다.
  두 프로그램이 같은 자동차 Pi 안에 있으면 ROS2 를 'Pi 안에서만' 쓰게 하기
  (ROS2 Humble: `ROS_LOCALHOST_ONLY=1`, Jazzy: `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, 차 · 팔 프로그램 둘 다).
  밖에서 봐야 하면 SROS2(ROS2 암호화) 또는 랜선 · 별도 네트워크 — 팀원과 함께 정하기
- **팀원 도커(h1-car)가 `--privileged` 로 켜져 있음**: 컨테이너가 Pi 의 거의 모든 권한을 가진다
  (컨테이너 안 프로그램이 뚫리면 Pi 전체가 위험). 필요한 장치만 `--device /dev/hailo0` · `--device /dev/video0` ·
  `--device /dev/so_arm` 식으로 주는 것을 권장 — 팀원과 상의. (`--network host` · `--ipc host` 는 ROS2 에 필요)
- 파일은 `scp`(암호화) 로 옮기고 `sha256sum -c` 로 확인. 모르는 USB · 메신저로 받은 파일은 쓰지 않기
- Pi: 기본 비밀번호 바꾸기, 가능하면 비밀번호 대신 SSH 키
- 와이파이 비밀번호·토큰은 코드에 쓰지 말고 `.env` 에 (패키지·git 에서 자동 제외)
- 시리얼 권한은 `dialout` 그룹만 (`MODE="0660"`). `0777` 금지
- 나중에 UI(웹 화면)를 만들 때: 처음엔 `127.0.0.1`(Pi 안에서만) 로 열고, 밖에서 쓰려면 비밀번호 필수
