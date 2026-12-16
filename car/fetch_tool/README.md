# 물어와 도구 (차 전용)

차 노드(`car/fetch_runner.py`)가 🐶 물어와·📦 가져와 명령을 받으면 이 폴더의 `fetch_run.py`를 자식 프로그램으로 켠다.
차에서는 이 파일들을 `~/shared/watchout/`(리포 맨 위)에 두고 거기서 실행한다. 다른 모듈을 맨 위 이름으로 가져오기 때문이다
(`import search_run` 등).

| 파일 | 하는 일 |
|---|---|
| `fetch_run.py` | 이리 와 → 등지기 → 찾기 → 물건 앞 → 잡기 전 맞추기(`car/grab_align.py`) → 잡기 → 돌아오기 → 건네기 |
| `search_run.py` | 손목 카메라로 물건 찾기 (`car/object_search.py`) |
| `owner_run.py` | 주인 찾기·빛 찾기 도우미 |
| `arm_model.py` | 성완님 손목 학습 모델(`my_best.hef`)로 물건 찾기 |
| `obj_wrist.py` | 예전 일반(COCO) 모델로 물건 찾기 |
| `mqtt_tool.py` | 차 MQTT 접속 (`~/shared/mqtt.env` 아이디·비밀번호, 비밀번호는 찍지 않음) |
| `test_sound.py` | 시험 중 차 스피커로 펫 소리 내기 (pytest 시험 파일 아님) |

- 빛 찾기 `beacon.py`는 성완님 `arm/vision/beacon.py`와 같은 파일을 차 맨 위에 복사해 둔다.
- 차 ROS2·헤일로 칩·팔 서비스가 있어야 돌아서 PC 단위 시험은 없다. 판단 부분은 `car/` 모듈(찾기·맞추기·지휘자)에 있고 거기서 시험한다.
- 실행 기록은 차 `/tmp/fetch_run.log`. 왜 안 됐는지는 `http://<차 주소>:8082`(`car/why_page.py`).
