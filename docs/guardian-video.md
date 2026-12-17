# 보호자 응급 영상 (#199 차 · #200 폰·서버)

쓰러짐이 **확정된 뒤에만**, 그 환자와 연결된 보호자가 집 밖에서 두 가지를 본다 (2026-12-08 팀 합의).

1. **📹 실시간 영상**: 로봇팔 손목 카메라를 지금 본다. 한 번 켜면 최대 **3분**, 녹화·저장 없음.
2. **⬇ 출동 영상**: 낙상 신호를 받은 때부터 최대 **5분** 녹화한 MP4(`car/dispatch_recorder.py` `CLIP_S`). 서버에 **7일** 둔다.

영상 규칙 문장은 CLAUDE.md "보안·개인정보"가 기준이다. 이 문서는 흐름과 형식을 적는다.

## 누가 무엇을

| 단계 | 누가 | 코드 |
|---|---|---|
| 녹화·확정 안 되면 지우기·outbox | 차 (최소리, #199) | `car/dispatch_recorder.py` |
| 서버에 올리기·실시간 프레임 보내기 | 차에서 도는 **SW 모듈** (#200) | `cloud/` (차 폴더 밖, 차 노드가 부르기만) |
| 차에 쓸 수 있는 토큰 받기·넘기기 | 환자 폰 (#200) | `video/CarVideoAuth.kt` |
| 토큰 만들기·실시간 시작/끝 | 서버 함수 (#200) | `firebase/functions/video.js` |
| 보기·다운로드·"보호자가 보고 있어요" | 보호자 폰·환자 폰 (#200) | `video/`, `ui/` |

## 차가 서버에 쓰는 권한 (오래 쓰는 비밀번호 없음)

차는 직접 Firebase에 올린다 (2026-12-09 #199에서 최소리 동의). 차에는 관리자 키도, 오래 쓰는 계정 비밀번호도 두지 않는다.

1. 차가 `fall/result`로 쓰러짐 확정을 보낸다 → 환자 폰이 보호자 알림 `users/{환자}/alerts/{알림}`을 만든다 (지금과 같음).
2. 환자 폰이 서버 함수 **`carVideoToken({alertId})`**를 부른다.
   - 서버: 부른 사람이 그 알림의 환자 본인이고, 알림 `source`가 `robot`(또는 시연용 시험 알림 `test`, 2026-12-16 사용자 결정)이고, 만든 지 **10분** 안이면 Firebase 사용자 지정 토큰(custom token)을 만든다.
   - uid `car_{환자 uid}`, 추가 값(claims) `car_patient: 환자 uid`, `car_alert: 알림 id`. 이 값으로 보안 규칙이 **그 환자·그 알림 칸에만** 쓰게 한다.
3. 환자 폰이 MQTT `watchout/cars/{id}/video/auth`로 차에 넘긴다 (QoS 1, retained 아님):
   ```json
   {"token":"<custom token>","api_key":"<웹 API 키>","bucket":"<Storage 버킷>","db_url":"<Realtime DB 주소>",
    "patient":"<환자 uid>","alert":"<알림 id>","ts":<낙상 의심 ts>}
   ```
   - `api_key`·`bucket`·`db_url`은 앱의 `FirebaseOptions` 값(비밀이 아님). 차 코드·파일에 적지 않는다.
4. 차의 `cloud` 모듈은 토큰을 **메모리에만** 두고, Identity Toolkit `signInWithCustomToken`으로 ID 토큰(1시간)과 새로 고침 토큰을 받는다. 받은 뒤 **24시간**이 지나면 버린다(그 뒤 실시간 영상은 안 됨). 차 프로그램이 다시 켜지면 없어진다.

**서버가 실제로 막는 것** (#258). 사용자 지정 토큰은 1시간 안에 로그인해야 하지만, 로그인해서 받은 **새로 고침 토큰은 기한이 없다**. 차가 24시간 뒤 버리는 것은 차의 약속일 뿐이라, 훔친 토큰으로는 계속 새 ID 토큰을 받을 수 있다. 그래서 서버 쪽에서 둘로 끊는다.

- 규칙: 차 토큰으로 하는 모든 일(`request` 읽기, `frame` 쓰기, `drive` 읽기, 출동 영상 올리기)은 **로그인한 때(`auth_time`)부터 24시간**까지만 받는다. 새로 고침해도 `auth_time`은 그대로라 24시간이 지나면 새 ID 토큰도 거절된다. 사용자 지정 토큰은 만든 뒤 1시간 안에 써야 하므로, 토큰을 만든 때부터 최대 약 25시간이다.
- `carVideoToken`이 새 토큰을 만들 때마다 그 환자 차(`car_{환자}`)의 새로 고침 토큰을 먼저 끊는다(`revokeRefreshTokens`). 그래서 앞 알림 때 넘긴 토큰은 다음 낙상 확정 뒤 이미 받은 ID 토큰이 끝날 때(최대 1시간)까지만 쓸 수 있다.
- `frame` 쓰기는 보호자가 보는 중(`request.until` > 지금)일 때만 받는다(지우기는 언제나). 실시간 칸은 환자마다 하나라 `car_alert`로 좁히지 않는다(보호자는 24시간 안의 지난 알림에서도 켤 수 있는데 차는 마지막 알림 토큰만 들고 있다). 출동 영상은 `car_alert`와 파일 이름이 같아야 한다.

같은 Wi-Fi 누구나 MQTT를 볼 수 있으므로, 토큰을 훔쳐도 **그 환자의 실시간 프레임 칸과 그 알림의 영상 파일 하나**에만 쓸 수 있게 규칙으로 좁힌다. 읽기는 연결된 보호자만이라 토큰으로 영상을 볼 수는 없다.

## 출동 영상

- 저장 위치: Storage `dispatch/{환자 uid}/{알림 id}.mp4` (`video/mp4`, **30MB** 이하)
- 차 모듈은 `video/auth`를 받으면 outbox에서 그 낙상 의심과 맞는 영상(녹화 시작이 `ts` 앞 **15초** ~ 뒤 **5분** 안, 가장 가까운 것)을 골라 올리고, 올리면 차에서 지운다. 실패하면 30초 간격으로 최대 5번 다시 한다. 아직 녹화 중이면 끝날 때까지 기다린다(outbox에 들어오면 올림).
- 보안 규칙: 쓰기는 `car_patient == 환자 && car_alert == 알림`인 토큰만, 새로 만들기만(덮어쓰기·지우기 안 됨). 읽기는 `users/{환자}/links/{보호자}`가 있는 보호자만(Firestore를 보는 규칙).
- 7일 삭제: 버킷 수명 규칙 [`firebase/storage-lifecycle.json`](../firebase/storage-lifecycle.json)(`dispatch/` 앞머리, 만든 지 7일, 아래 "배포" 2). 보호자 앱도 알림이 7일 지나면 버튼을 숨긴다.
- 보호자 앱: [⬇ 출동 영상 다운로드] → 로그인한 채로 Storage `getFile`로 앱 캐시의 임시 파일에 받고, "다운로드"(Android 10+는 공용 다운로드 폴더, 8~9는 앱의 다운로드 폴더)로 옮긴 뒤 임시 파일을 지운다. **다운로드 주소(`downloadUrl`)는 쓰지 않는다** (#258): 그 주소에는 오래 가는 토큰이 붙어 주소만 알면 누구나 규칙 없이 받을 수 있다. 파일이 아직 없으면 "영상 준비 중(차가 올리는 중이에요)". 누르기 전에 "다운로드한 영상은 이 폰에 남아요"를 알린다.

## 실시간 영상

Realtime Database 한 칸에 JPEG을 덮어쓴다(지나간 장면을 남기지 않는다). WebRTC는 TURN 서버가 필요해 쓰지 않는다.

| 위치 | 내용 | 쓰기 | 읽기 |
|---|---|---|---|
| `live/{환자}/request` | `{"until":<ms>,"by":"<보호자 이름>","rev":<n>}` | 서버 함수만 | 환자 본인, 그 환자 차 토큰(로그인 뒤 24시간) |
| `live/{환자}/viewers/{보호자}` | `<until ms>` (`viewers/_rev` = 바뀐 횟수) | 서버 함수만 | 그 보호자 본인 |
| `live/{환자}/frame` | `{"jpg":"<Base64 JPEG>","ts":<ms>}` | 그 환자 차 토큰만(로그인 뒤 24시간), 보는 중(`request.until` > 지금)일 때만, `jpg` **200KB** 이하 | `viewers/{나}`가 지금보다 뒤인 보호자 |
| `liveEnds/{환자}` | `<마지막 until ms>` | 서버 함수만 | 없음 (정리 함수만) |

1. 보호자가 [📹 실시간 영상 보기]를 누르면 서버 함수 **`startLiveView({patientUid, alertId})`**:
   - 부른 사람이 그 환자와 연결된 보호자이고, 알림 `source`가 `robot`·`test`이고 만든 지 **24시간** 안이면
   - `viewers/{보호자} = 지금 + 3분`(트랜잭션, `viewers/_rev` 하나 올림), `request = {until: 보호자들 중 가장 늦은 값, by, rev}`를 쓰고 `{until}`을 돌려준다.
   - `request`는 트랜잭션으로, 칸의 `rev`가 내 것보다 크면 쓰지 않는다 (#258). 끄기·켜기가 겹쳐 `request` 쓰기 순서가 바뀌어도 마지막 `viewers`에 맞는 값이 남는다(예: A 끄기의 "until=지금"이 B 켜기 뒤에 도착해 B의 영상을 끄는 일).
   - 켜기 전에 보던 사람이 없었으면 `frame`에 남은 지난 장면을 먼저 지운다. `liveEnds/{환자}`에 끝 시각을 적는다(정리용).
2. 차 모듈은 **1초**마다 `request`를 읽는다. `until`이 지금보다 뒤면 `wants_camera`가 참 → 차 노드가 팔 카메라를 켜고 프레임을 넘긴다. 모듈은 **초당 5장**까지만, 가로 **480**px·JPEG 품질 **60**으로 줄여 `frame`에 덮어쓴다.
3. 보호자 화면은 `frame`을 듣고 그림을 바꾼다. 남은 시간을 보여 주고, 3분이 되면 닫는다. [끄기] → **`stopLiveView({patientUid})`**(내 `viewers`를 지우고 남은 보호자가 없으면 `request.until = 지금`, 서버가 `frame`·`drive`도 지운다).
4. `until`이 지나면 차는 프레임 보내기를 멈추고 `frame`을 지운다(마지막 장면도 남기지 않음). 차가 꺼지거나 끊겨 못 지우면, 서버 함수 **`cleanupLiveView`**(10분마다)가 `liveEnds`에서 끝난 지 1분 넘은 환자를 찾아 보는 사람이 없으면 `frame`·`drive`를 지운다. 그래서 마지막 장면은 서버에 최대 약 11분 남을 수 있다.
5. 보는 동안 환자 폰은 `request`를 듣고 "👀 ○○님(보호자)이 로봇카 카메라로 보고 있어요"를 띄운다. 차는 `watching`이 참인 동안 소리·상태로 알린다(차 노드, #199).

데이터 양: 480×360 JPEG 약 25KB × 5장 × 180초 ≈ 23MB (Base64로 약 30MB).

## 보호자 조이스틱 (#205)

낙상 확인 뒤 환자 폰 조이스틱을 저절로 열던 것을 없애고, **보호자가 실시간 영상을 보는 동안** 영상 위 반투명 🕹 조이스틱으로 로봇카를 움직여 살펴본다 (2026-12-09 사용자 결정). 모양·속도는 환자 폰 조이스틱(`DriveOverlay`·`DriveControl`)과 같다.

| 위치 | 내용 | 쓰기 | 읽기 |
|---|---|---|---|
| `live/{환자}/drive` | `{"vx":<m/s>,"vy":<m/s>,"wz":<rad/s>,"seq":<n>,"ts":<ms>}` | `viewers/{나}`가 지금보다 뒤인 보호자. vx ±0.3·vy ±0.15·wz ±1.0 안, `ts`는 서버 시각 ±**10초** 안, 다른 칸 없음 | 그 환자 차 토큰(로그인 뒤 24시간) |

1. 보호자 폰(`GuardianDrive`): 손가락이 닿아 있는 동안 **0.2초**마다 seq를 하나씩 올려 덮어쓴다. 손을 떼면·화면을 떠나면 0 속도를 한 번 쓴다.
   - `ts`는 쓴 때다: 폰 시계 + Realtime Database `.info/serverTimeOffset`(서버 시계와의 차이)로 맞춘 epoch ms (`ServerClock`, #258). Firebase는 인터넷이 끊긴 동안 쓰기를 모아 두었다가 다시 이어지면 한꺼번에 보내므로, 지난 속도로 움직이지 않게 넣는다. `ServerValue.TIMESTAMP`는 서버에 닿은 때로 바뀌어 늦게 간 값도 새것처럼 보이므로 쓰지 않는다. 영상이 켜진 뒤(서버가 보는 사람으로 적은 뒤)에만 조이스틱이 나온다. 🔒 조종 끝으로 숨기고 🎮 조종으로 다시 연다.
2. 차(`cloud.remote_drive.RemoteDrive`, `VideoService`의 `video-drive` 스레드): 보는 동안(`request.until` > 지금) 이 칸을 Realtime Database REST **스트리밍(SSE)**으로 듣는다. seq가 바뀐 값마다 폰 조이스틱과 같은 `drive` 명령(`source:"guardian"`, `ts` 0)을 만들어 `on_drive`로 넘긴다.
   - 연결하자마자 오는 첫 값은 지난 값일 수 있어 따르지 않는다(seq만 기억).
   - `ts`가 차 시계로 **1.5초**보다 오래된 값은 따르지 않고, 움직이던 중이면 0 속도를 넘긴다(`MAX_AGE_S`). `ts`가 없으면 이상한 값으로 본다. 차 시계가 맞아야 한다(NTP). 차 시계가 틀리면 조이스틱이 안 먹는 쪽으로 틀린다(움직이지 않음).
   - 칸이 지워지거나 이상한 값·연결 끊김이면, 움직이던 중이면 0 속도를 한 번 넘긴다.
   - `cancel`·`auth_revoked`·끊김이면 **2초** 뒤 새 토큰으로 다시 잇는다. 보는 사람이 없으면 듣지 않는다.
3. 차 노드는 받은 `drive`를 MQTT로 온 명령과 똑같이 처리한다: 한 번에 **1초**만 가고(`GUARDIAN_DRIVE_HOLD_S`. 폰 조이스틱은 0.5초. 인터넷을 거쳐 값 사이가 0.5~1초로 벌어져 0.5초면 출발·멈춤을 되풀이해 바퀴가 거의 안 돌았다, 2026-12-10), 앞은 장애물(`StopPolicy`)을 따른다. 인터넷이 끊겨 새 값이 안 오면 1초 뒤 스스로 선다.
4. `stopLiveView`에서 보는 보호자가 아무도 안 남으면 서버가 `drive`·`frame` 칸을 지운다(아무도 안 끄면 `cleanupLiveView`).

- 보호자는 로봇카 `status`를 받지 않아 "🚧 장애물" 알림은 아직 보호자 화면에 뜨지 않는다(로봇카는 그대로 선다).
- 환자 폰의 ✋ 멈춰는 늘 바로 먹지만, 보호자가 계속 밀면 다음 값부터 다시 움직인다.
- 인터넷을 거치므로 폰 조이스틱보다 늦게(실물 2026-12-10: 값 사이 0.4~1.5초) 따라온다.

## 상황 종료·직접 신고 (#275)

보호자가 알림을 마무리하는 버튼 둘. 🔔 알림 카드와 📹 실시간 영상 화면(아래) 둘 다에 있고, 한 번 더 묻는다. 2026-12-15 사용자 결정.

| 버튼 | 알림에 남는 것 | 영상 | 환자 폰 | 로봇카 |
|---|---|---|---|---|
| ✅ 상황 종료 | "○○님이 상황을 종료했어요" | 끔 | 기록 + 폰 알림 "✅ 상황이 끝났어요" | 팔 접고 집으로 |
| 🚑 직접 신고 | "○○님이 119에 신고했어요 (시뮬레이션)" | 끔 | 기록만 | 팔 접고 집으로 |

- **실제 119에는 연락하지 않는다** (CLAUDE.md). 직접 신고는 기록·화면뿐이다.
- 🆘 빨간 낙상 화면(#275)은 **환자 폰에만** 있다(보호자 앱은 위 카드·영상 화면 버튼 그대로). 환자가 화면의 버튼으로 끝내면 같은 칸에 **환자 이름으로** 마무리가 남고(보안 규칙: 본인도 한 번만), 그 기록으로 환자 폰이 로봇카에 또 보내지는 않는다 ([docs/uml/fall-alarm.puml](uml/fall-alarm.puml)).
- 기록: 알림 문서에 `closedBy`·`closedByName`·`closedAt`(서버 시각)·`closedReason`(`ended`·`reported`). 보안 규칙(`firebase/firestore.rules`)이 연결된 보호자만, 이 네 칸만, **한 알림에 한 번만** 쓰게 한다. 버튼은 아직 마무리 전이고 만든 지 **하루** 안의 알림에만 보인다.
- 로봇카까지: 보호자 폰은 집 와이파이 안의 로봇카에 닿지 않는다. 그래서 **환자 폰**(로봇카 연결 서비스)이 자기 알림 목록을 듣다가, **2분** 안에 마무리된 알림을 처음 보면 한 번만 MQTT `{"cmd":"go_home","fold_arm":true,"source":"guardian","ts":...}`를 보낸다(`SituationCloseWatch`). 오래된 마무리는 따르지 않는다(앱을 늦게 켜도 로봇카가 갑자기 움직이지 않게). 환자 폰이 로봇카에 연결돼 있지 않으면 기록만 남고 로봇카는 움직이지 않는다("최근 일"에 남김).
- 차 노드: 팔 서비스에 `pose fold`를 보내고 접기가 끝난 뒤(`pose_ok`, 최대 20초) 집으로 간다. 팔을 든 채 달리지 않게 하려는 것이고, 못 접으면(팔 서비스 꺼짐·실패·시간 초과) "팔을 다 접지 못했지만 집으로 가요"를 알리고 그 자세로 집에 간다(2026-12-17 사용자 결정). 접는 동안 다른 명령은 멈춤만 받고, 멈춤이 오면 팔도 서고 집에 가지 않는다. `source:"guardian"`이라 🛑 강제 정지 뒤에는 따르지 않는다. 2026-12-16부터는 `fold_arm`이 없는 집 가기(🏠 버튼·자동 복귀)도 똑같이 팔부터 접는다. `fold_arm`을 모르는 옛 차는 그냥 집으로 간다.

## 차 노드가 할 일 (#199, 최소리)

> 2026-12-10 `car/watchout_car_node.py`에 붙였다(끄기 `--no-guardian-video`). 손목 카메라는 녹화와 실시간이 같이 쓰므로 `car/camera_switch.py` `CameraSwitch`가 둘 다 끝났을 때만 끈다. 녹화 스레드가 0.05초마다 보호자가 보는지 보고(`_sync_live_camera`), 받은 JPEG를 그대로 `offer_frame`에 넘긴다. 실제 차는 `--vision none`(판단 못 함)으로 켜져 있어 쓰러짐이 확정되지 않으므로, 시험할 때는 `--vision auto`로 켠다.

`cloud.video_service.VideoService` 하나만 만들어 쓴다. 모든 메서드는 예외를 밖으로 내지 않는다.

```python
from cloud.video_service import VideoService

video = VideoService(outbox_dir=recorder.outbox_dir)   # 차 노드 시작 때
client.message_callback_add(protocol.video_auth_topic(car_id),
                            lambda c, u, m: video.on_auth(m.payload))  # MQTT
video.start()                                          # 요청 확인·올리기 스레드
# 녹화 스레드에서: 남긴 영상이 outbox에 들어오면
video.on_clip_kept(outcome.path)
# 팔 카메라 루프에서
if video.wants_camera: ...팔 카메라 켜기...
video.offer_frame(frame)  # BGR ndarray 또는 JPEG bytes. 초당 5장으로 알아서 거름
video.watching            # "보호자가 보고 있어요" 안내용
video.close()             # 끝낼 때

# 보호자 조이스틱 (#205): 만들 때 on_drive를 넘기면 보는 동안 drive 명령(JSON 글)을 준다.
# MQTT cmd로 온 것과 똑같이 처리한다 (parse_command → 명령 처리)
video = VideoService(outbox_dir=..., on_drive=lambda payload: handle(protocol.parse_command(payload)))
```

## 배포 (merge 뒤, 사용자 허락)

1. Realtime Database 만들기(asia-southeast1, 잠금 모드로 시작) → `firebase deploy --only database`
2. Storage 규칙 `firebase deploy --only storage`. 수명 규칙(7일 삭제)은 Firebase 배포로 올라가지 않아 따로 넣는다. 기준 파일은 [`firebase/storage-lifecycle.json`](../firebase/storage-lifecycle.json)(`dispatch/` 앞머리, 만든 지 7일):
   ```bash
   # 1) 지금 버킷 수명 규칙 보기 (이미 있는 이미지 1일 규칙 등)
   gcloud storage buckets describe gs://<버킷> --format="default(lifecycle_config)"
   # 2) 넣기. --lifecycle-file은 버킷의 수명 규칙 전체를 바꾸므로, 1)에 다른 규칙이 있으면
   #    그 규칙을 storage-lifecycle.json의 rule 목록에 더한 파일로 넣는다 (이미지 1일 규칙이 dispatch/에 걸리지 않는지 앞머리 확인)
   gcloud storage buckets update gs://<버킷> --lifecycle-file=firebase/storage-lifecycle.json
   # (예전 도구) gsutil lifecycle set firebase/storage-lifecycle.json gs://<버킷>
   ```
3. 함수 서비스 계정에 **서비스 계정 토큰 생성자**(`roles/iam.serviceAccountTokenCreator`) 권한 → custom token 서명에 필요
4. `firebase deploy --only functions` (보호자 조이스틱 #205: `database.rules.json`의 `drive` 규칙도 `--only database`로 다시 올린다). #258부터 10분마다 도는 `cleanupLiveView`가 있어 Cloud Scheduler API가 필요하다(처음 배포 때 Firebase가 켜자고 묻는다).
   - #258 규칙(`drive.ts` 필수, 차 토큰 24시간)·함수·앱·차 `cloud/`는 같이 올린다. 규칙만 먼저 올리면 옛 보호자 앱의 조이스틱 쓰기(`ts` 없음)가 거절되고, 차만 먼저 바꾸면 옛 앱 값(`ts` 없음)을 따르지 않는다(둘 다 움직이지 않는 쪽).
5. 새 앱을 환자·보호자 폰에 설치, 차에 `cloud/` 포함된 코드 받기

## 차 없이 시험하기 (PC 데모카)

`python -m demo.car --vision deny --video`처럼 `--video`를 붙이면 PC 데모카가 웹캠(없으면 회색 그림)으로 같은 흐름을 흉내 낸다 (`demo/video_camera.py`, 녹화는 차와 같은 `DispatchRecorder`, 올리기는 `cloud.VideoService`). 쓰러짐 확정은 `--vision auto`(확정) 또는 `ask`(y/n)로 만든다. 서버(위 배포 1~4)가 있어야 실제로 올라가고 보인다.
