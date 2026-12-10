# arm/scripts — 무엇을 지금 쓰나 (#219)

파일은 옮기지 않았다. 차 지킴이·`.bat`·팀원이 외워 둔 명령이 이 경로를 쓰기 때문이다.
대신 아래 표로 "운영 / 준비·보정 / 실험·확인"을 나눠 둔다. 새 스크립트를 만들면 이 표에도 한 줄 넣는다.
옛 방식(#92 초안: 팔이 혼자 찾기~건네기)인 11 · 17(차 점검) · 21 은 `arm/legacy/` 로 옮겼다.

⚠ 팔을 움직이는 스크립트를 차에서 쓰기 전에 팔 서비스를 먼저 끈다 (팔 보드는 한 프로그램만 열 수 있다).
`touch ~/shared/.arm_keeper_off; docker exec h1-car pkill -INT -f 30_arm_service` — 자세한 것은
`docs/robot-car-connect.md` "팔 서비스 자동 실행".

## 운영 (차에서 쓴다)

| 파일 | 하는 일 |
|---|---|
| `30_arm_service.py` | **팔 서비스**: 팔 보드·손목 카메라를 열어 두고 MQTT `arm/cmd` 를 받는다 (#123) |
| `arm_keeper.sh` | 팔 서비스 지킴이: 늘 하나만 켜 두고, 팔 USB 가 다시 붙으면 다시 켠다 (차 본체, @reboot) |
| `15_fold.py` | 기본 자세로 접기 (쉴 때 · 차 출발 전) |

## 준비 · 보정 (팔 · 카메라를 새로 달았을 때 한 번)

| 파일 | 하는 일 | 팔이 움직이나 |
|---|---|---|
| `00_check_setup.py` | 설치 점검 | 아니요 |
| `01_find_usb.py` | 꽂힌 USB 장치 보기 | 아니요 |
| `02_check_motors.py` | 모터 6개 점검 (읽기만) | 아니요 |
| `03_move_test.py` | 관절 하나 10° 왕복 (처음 움직여 보기) | 예 |
| `04_teach_poses.py` | 자세 가르치기 → `data/poses.json` | 손으로 |
| `08_zero_check.py` | 0 자세로 보내 눈으로 각도 확인 | 예 |
| `10_measure_range.py` | 관절 범위 재기 → `data/calibration.json` | 손으로 |
| `16_grip_cam_calib.py` | 손목 카메라 보정 → `data/grip_cam.json` | 예 |
| `17_cam_intrinsics.py` | 손목 카메라 렌즈 보정 (체스판) | 아니요 |
| `19_base_dir_check.py` | 받침 회전 방향이 설계도와 같은지 | 예 |
| `20_check_floor_board.py` | 바닥 위치 정확도 (체스판) | 예 |
| `27_gripper_load.py` | 집게 힘 재기 → `arm_skills.GRASP_LOAD` | 집게만 |
| `29_mark_spot.py` | 물건 놓을 자리 표시 | 예 |

## AI 학습 (PC · GPU 서버)

| 파일 | 하는 일 |
|---|---|
| `06_camera_detect.py` | 카메라로 사람 · 물체 인식해 보기 |
| `07_collect_images.py` · `23_collect_ui.py` | 학습 사진 모으기 (23 = 화면 버전) |
| `22_label_tool.py` · `24_label_ui.py` | 이름표 달기 (24 = 쉬운 화면 버전). 사진은 PC 밖으로 안 나감 |
| `13_train.py` · `28_gpu_train_ui.py` | 학습 (28 = GPU 서버 화면) |
| `09_export_for_pi.py` · `14_export_for_hailo.py` | Pi(NCNN) · Hailo 용으로 바꾸기 |
| `gpu/` | GPU 서버 쪽 도구 |

## 실험 · 확인 (필요할 때만)

| 파일 | 하는 일 | 팔이 움직이나 |
|---|---|---|
| `05_reach_test.py` | 좌표 정확도 (`--move` 일 때만 움직임) | `--move` 때 |
| `18_near_view.py` | 근접 모드: 손목을 숙여 차 앞 바닥 물체 위치 계산 | 예 |
| `24_beacon_range.py` | 워치 빛 신호가 2~4m 에서 보이나 | 아니요 |
| `26_wrist_grab_test.py` | 손목 카메라로 집기 → 들기 → 내려놓기 | 예 |

## PC 도구

| 파일 | 하는 일 |
|---|---|
| `25_pi_power.py` | Pi 끄기 · 다시 시작 · 백업 화면. 주소는 화면에서 저장한 값 → 환경변수(`MOBILE_ARM_WI_HOST` · `MOBILE_ARM_CAR_HOST`) → 기기 이름 순 |

- 번호가 겹치는 것(`24_*` 두 개)과 빈 번호(11·12·21, 11·17·21 의 옛 것은 `legacy/`)는 그대로 둔다. 번호를 바꾸면 위의 경로들이 깨진다.
