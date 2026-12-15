# 코드 지도 (SW 쪽)

어떤 파일이 어떤 일을 하는지 한 줄씩 정리했다. 2026-12-07 코드 정리 기준이고, 파일마다 맨 위 주석에 더 자세한 설명이 있다.
로봇카(`car/`, 카메라 쓰러짐 판단 포함)·로봇팔(`arm/`)·음성 안내(`voice/`)는 HW팀 코드라 여기에는 없다.

```
워치 (android/wear) ──Data Layer──▶ 폰 (android/mobile) ──MQTT──▶ 로봇카 (car/ · PC 데모는 demo/)
        ▲ 둘 다 쓰는 판단·형식: android/gesture, android/command          │
        └──────────────────────── 서버 (firebase/functions) ◀─────────────┘ 보호자 푸시·펫 채팅·받아쓰기
```

## 1. 공용 판단·형식 (`android/gesture`, `android/command`)
폰과 워치가 같이 쓰는 라이브러리. 화면·기기 없이 테스트할 수 있는 판단과 메시지 형식이 여기 있다.

**낙상·보러 오기·취소**
| 파일 | 하는 일 |
|---|---|
| `FallDetector.kt` | 자유낙하 → 충격 → 정지로 낙상 의심 판단 |
| `FallCoordinator.kt` | 워치 낙상 흐름의 판단 한 곳(#215): 묻기·취소·보러 오기 겹침·폰에 못 보냄·로봇카에 전달 안 됨 → 화면 상태와 할 일 (진행 중일 때만 `busy`, 카운트다운 진동은 초가 바뀔 때 한 번, 낙상 감지만 끄기 `onDetectionOff`, #259) |
| `FallAlertTimer.kt` | "괜찮으세요?" 10초 카운트다운과 취소 판정 (FallCoordinator가 씀) |
| `JoltDetector.kt` | "보러 오기" 신호 (충격 + 15초 가만히/크게 내려감 + 손목 방향 25°) |
| `FallModel.kt` · `FallModelDetector.kt` | 학습한 낙상 모델(#163): 충격 앞뒤 4초 창 → 낙상다움 점수, 0.97 이상이면 보러 오기 |
| `GradientTrees.kt` | PC에서 학습한 트리 모델 하나를 워치에서 계산 (낙상 모델·제스처 문지기가 같이 씀) |
| `HeightTracker.kt` | 기압계로 손목 높이가 내려간 양 계산 |
| `WristTwistDetector.kt` | 손목 두 번 돌리기로 "괜찮아요" |
| `SamsungFallWatcher.kt` | 갤럭시 기본 낙상 알림을 보고 보러 오기·취소·보내기 결정 |
| `ImpactProbe.kt` · `MotionProbe.kt` | 개발자 모드용 충격·움직임 요약 (기준값 맞추기) |

**제스처**
| 파일 | 하는 일 |
|---|---|
| `CustomGestures.kt` · `DtwMatcher.kt` | "내 제스처" 한 개의 모양, DTW 등록·비교·녹화에서 동작 구간 꺼내기 |
| `GestureGate.kt` | 제스처 문지기(#44): 동작 하나가 제스처인지 평소 움직임인지 점수 (모델 파일은 녹화 뒤에) |
| `src/test/.../tools/GateDataDump.kt` | PC 도구: 워치 녹화 → 문지기 특징 표 (`.\gradlew :gesture:gateData`) |
| `MotionSegmenter.kt` | 연속 센서 값에서 동작 하나 구간 자르기 |
| `GestureRecognizer.kt` · `Gesture.kt` | 규칙 기반 제스처 인식기 (녹화 도구용) |
| `GestureRecording.kt` | 학습용 녹화 CSV 쓰기·읽기 |
| `SessionCsv.kt` · `Ppg.kt` | 연속 기록 CSV 형식(이름표 `mark` 줄 포함), 삼성 심박 광센서 값 풀기 |
| `CollectProtocol.kt` · `CollectPause.kt` | 데이터 모으기(#236) adb 방송 명령·답 모양, 모으는 동안 실제 앱 감지 쉬기(최대 3시간) |
| `SensorSample.kt` · `RecentSamples.kt` · `SampleRateLimiter.kt` | 센서 값 한 개(g·자이로 크기, 착용 손 보정), 최근 값 버퍼, 솎아내기 |

**로봇카·폰·워치 메시지**
| 파일 | 하는 일 |
|---|---|
| `CarProtocol.kt` | 폰 ↔ 로봇카 MQTT 토픽·메시지 JSON, `source` 상수, 이름표 명령 목록 CarCommand (`demo/protocol.py`와 짝) |
| `CarButtons.kt` | 폰·워치가 같이 쓰는 로봇카 버튼 판 |
| `CarScanner.kt` | UDP 방송(47474)으로 로봇카 찾기 |
| `WatchLink.kt` | 폰 ↔ 워치 Data Layer 경로와 메시지, 펫 채팅 한 줄 모양(키 r·t·ts·c·w, 폰·워치 공용) |
| `BeaconBlinker.kt` | "이리 와" 빛 신호 깜빡임 시간 (250ms, 1초 3번 상한, 기본은 시간으로 안 꺼짐), 워치 명령은 로봇카 연결됐을 때만 켜기·연결 끊김·화면 끄기로 끄기 (#242) |
| `ServiceStartPlan.kt` | 워치 감지 서비스가 요청을 받았을 때 할 일 (포그라운드 시작 요청은 먼저 `startForeground`, #242) |
| `Json.kt` · `TapCounter.kt` | 작은 JSON 도우미(한 단계 객체와 그 배열), 7번 누르기(개발자 모드) |
| `command/PetChat.kt` | 펫 채팅 엔진 (낱말 해석 먼저, 못 알아들으면 서버 AI) |
| `command/RobotCommand.kt` | 로봇카 명령 한 개의 모양(모든 명령이 이것, #215), 가져올 물건, AI 값 검사 |
| `command/VoiceCommandParser.kt` · `VoiceConversation.kt` | 받아쓴 글자 → 명령 (멈춤 우선), 말 이어 받기 |

## 2. 워치 앱 (`android/wear`)
| 파일 | 하는 일 |
|---|---|
| `MainActivity.kt` | 화면 이동, 위에 덮는 오버레이(빛·낙상·폰 등록), 잠금 화면 위 띄우기 |
| `SensorStreamer.kt` | 가속도·자이로 50Hz, 기압·착용·심박 센서 읽기 |
| `core/WatchOutService.kt` | 백그라운드 감지 서비스 (켜 둘지 판단 `sync`: 로봇카 연결과 상관없이 낙상 감지, 다시 켜짐, wakelock은 낙상 감지가 켜져 있을 때만 #259, 요청 처리 순서 `ServiceStartPlan`) |
| `core/DetectionPipeline.kt` | 센서 값마다 낙상 → 보러 오기(규칙·학습 모델) → 손목 돌리기 → 내 제스처 판단 (데이터 모으는 중이면 모두 건너뜀. 제스처를 볼 일이 없으면 동작 자르기·심박 광센서 쉼, #259) |
| `core/CollectPauseStore.kt` · `CollectPauseReceiver.kt` | 도구 앱이 데이터 모으는 동안 감지 쉬기 저장·받기 (서명 권한 `COLLECT_PAUSE`, #236) |
| `core/DetectionSettings.kt` | 감지 설정(낙상, 개발자 모드, 화면 볼 때만). 낙상 감지가 바뀌면 서비스에 알림(묻던 것 정리·wakelock, #259) |
| `core/FallFlow.kt` | FallCoordinator가 정한 일 실행: 진동, 낙상 알림, 화면 켜기, 폰에 보내기(다시 보내기) |
| `demo/SamsungFallListener.kt` · `core/SamsungFallSim.kt` | 삼성 낙상 알림 엿보기(알림 접근 허용이 이름에 붙어 옛 패키지 그대로), 개발자 모드 흉내(5초) |
| `core/PhoneLink.kt` | 워치 ↔ 폰 주고받기(낙상은 다시 보내기), 폰 상태 반영, 제스처 목록·백업 |
| `core/PhoneCommands.kt` · `Beacon.kt` | 명령 보내기 한 길, 빛 신호 켜고 끄기 (연결 안 됐으면 안 켬, 화면 끄면 끔, #242) |
| `core/WatchState.kt` · `WatchViewModel.kt` | 화면·서비스가 같이 보는 상태, 내 제스처·설정 화면 두뇌 |
| `core/GestureCapture.kt` · `RemoteRegistrar.kt` · `CustomGestureStore.kt` | 제스처 녹화·폰에서 시작한 등록(폰 요청이 2분 없으면 취소, #259)·저장 |
| `core/ServiceNotifications.kt` · `Notifications.kt` · `Haptics.kt` · `MainThread.kt` · `ScreenEvents.kt` | 알림, 진동, 메인 스레드 도우미, 화면 켜짐 방송 받기 |
| `voice/*` | 누른 채 말하기(기기 안 인식) → 명령, 채팅 🎤 녹음(앱 전용 캐시 임시 파일, 보낸 뒤 바로 지움) |
| `HandPref.kt` | 찬 손 설정 (실제 앱과 도구 앱이 따로 저장) |
| `ui/MenuScreens.kt` | 첫 화면, 보호자 모드 화면, 개발자 메뉴 |
| `ui/HomeScreens.kt` | 로봇카 상태, 내 제스처 목록·등록 |
| `ui/FallScreens.kt` | 낙상 설정·시험 화면, 낙상 오버레이 |
| `ui/ChatScreens.kt` · `VoiceScreen.kt` | 펫 채팅, 누른 채 말하기 |
| `ui/BeaconOverlay.kt` · `Screens.kt` · `PaperPlane.kt` | 빛 신호 화면(꺼질 때 "괜찮으세요?" 묻는 중이면 잠금 화면 위 표시를 남김, #259), 공용 조각·색, 아이콘 |

**WatchOut 도구 앱 (`src/tools`, com.watchout.mobile.tools, 폰 없이 쓰는 개발 도구)**
| 파일 | 하는 일 |
|---|---|
| `ToolsActivity.kt` · `ui/ToolsMenuScreen.kt` | 도구 앱 화면 이동·메뉴, 빛 신호 테스트 |
| `GestureToolViewModel.kt` · `ContinuousRecorder.kt` · `RecordingStore.kt` | 실시간 인식·녹화 두뇌, 200Hz 연속 기록, 녹화 저장 |
| `ui/GestureToolScreens.kt` · `ui/SamsungCollectScreen.kt` | 실시간 인식·녹화, 삼성 제스처 수집 |
| `collect/*` · `ui/CollectDataScreen.kt` | 데이터 모으기(#236): PC가 adb 방송으로 기록 시작·이름표·끝(`CollectReceiver`), 기록 서비스, 실제 앱 감지 쉬기, 워치에서 시작하는 낙상 시연 화면 ([data-collect.md](data-collect.md)) |

## 3. 폰 앱 (`android/mobile`)
**앱 틀**
| 파일 | 하는 일 |
|---|---|
| `WatchOutApp.kt` | 앱 시작점, 앱 전체 부품 보관함(AppContainer: 낙상 길잡이·채팅방·보호자 질문·계정 세션도 여기서 만듦) |
| `MainActivity.kt` · `SignedInApp.kt` | 로그인 여부로 화면 고르기, 로그인 뒤 흐름(이름 → 모드) |
| `PatientMode.kt` · `GuardianMode.kt` | 본인 모드·보호자 모드 조립 (워치 확인은 화면이 보이는 동안만) |
| `session/AccountSession.kt` · `AppSessionTargets.kt` | 앱 하나의 계정 세션(#216): 로그인·모드에 따라 채팅 계정·보호자 질문 받기·로봇카 이름·사진을 켜고 끔. 로그아웃해도 로봇카 서비스는 그대로 |

**로봇카·워치 연결 (`car/`)**
| 파일 | 하는 일 |
|---|---|
| `CarConnectionService.kt` | 로봇카 MQTT 연결을 지키는 서비스(시스템이 죽이면 마지막 차로 다시 켜짐), 메시지 나눠 주기, 명령·낙상 보내기 |
| `LastCarStore.kt` · `CarBootReceiver.kt` | 마지막으로 붙은 차 기억(끊기만 지움), 폰을 켜거나 앱을 업데이트하면 서비스 다시 켜기 (#216) |
| `CarLink.kt` · `LinkWatchdog.kt` | MQTT 연결 하나(직접 다시 연결: 1초부터 늘려 20초마다, 오래 못 붙으면 같은 차 다시 찾기 #260, 1초 ping, `stop`은 앞 명령을 기다리지 않고 먼저), 살아 있는지 판단 |
| `BusyWakeHold.kt` | 로봇카가 일하는 동안만 폰 CPU를 깨워 두기(부분 wakelock, 시간 상한, #260) |
| `CarLogin.kt` · `ui/CarLoginDialog.kt` | 차 MQTT 아이디·비밀번호(차마다 저장, 입력 검사)와 거절됐을 때 뜨는 입력 팝업 (#189) |
| `CarFinder.kt` · `CarHub.kt` · `CarViewModel.kt` | 로봇카 찾기, 앱 전체 로봇카 상태, 🚗 화면 두뇌 |
| `CheckInQueue.kt` | 로봇카가 바쁠 때 "보러 오기"를 2분까지 들고 있기 |
| `StopNotice.kt` | 로봇카가 멈춘 까닭 카드와 🔁 다시 하기를 띄우고 닫는 규칙 (#269) |
| `PhoneCarCommands.kt` · `PhoneBeacon.kt` | 폰에서 명령 보내기 한 길, 폰 빛 신호 |
| `WatchBridge.kt` · `WatchMessageListener.kt` · `WatchRepository.kt` | 폰 → 워치 보내기, 워치 메시지 받기, 워치 연결 확인 |

**응급·알림**
| 파일 | 하는 일 |
|---|---|
| `emergency/FallRouter.kt` · `FallNotifier.kt` | 낙상 의심을 로봇카로 보낼지·기다릴지, 보낸 결과에 맞는 폰 알림·워치 답 글자 정하기(못 보내면 "확인하러 못 가요"), 폰 알림 띄우기 (#216). 워치 낙상·갤럭시 낙상을 못 보내면 보호자에게 "확인 못 한 낙상 의심"으로 알림 (#224) |
| `emergency/RobotFallHandler.kt` | 로봇카 낙상 결과 → 확정이면 보호자 문자·앱 알림 (문자 먼저, 저장·목록 읽기는 시간 제한, #257), 판단 못 함(`checked:false`)이면 "확인 못 한 낙상 의심"(5분에 한 번), 시험 낙상은 [테스트] |
| `alert/*` | 응급 알림 한 건 모양, Firestore 저장·읽기, 시험 사진 |
| `sms/*` | 보호자 문자 문구·설정·발송 (폰 유심, 119 금지). 긴 문자는 `SmsParts`가 직접 나누기도 함 (#194) |
| `push/*` | 보호자 폰 푸시 받기·띄우기, 토큰 등록 |

**사람·연결·채팅·백업**
| 파일 | 하는 일 |
|---|---|
| `auth/*` | 로그인·가입·재설정 (Firebase Auth, 구글) |
| `profile/*` | 역할·이름·로봇카 정보 저장 |
| `guardian/*` | 보호자 연락처 저장·검사·화면 두뇌 |
| `link/*` · `patient/PatientViewModel.kt` · `family/GuardianHomeViewModel.kt` | 환자 ↔ 보호자 초대 코드·연결(만들기·쓰기는 서버 함수), 본인·보호자 쪽 두뇌 |
| `chat/*` | 펫 채팅 대화방(`ChatRoom`, 화면은 `ChatHub`로 부름), 서버 함수 호출(`CloudCaller`), 보호자 질문 전달(`GuardianRelay` + 저장소 인터페이스), 기록 저장(`ChatCloudStore`), 🎤 녹음(앱 안 캐시 임시 파일, 끝나면 지움) |
| `backup/*` | 비밀번호 백업 만들기·불러오기(AES-GCM), 계정 초기화 |
| `video/*` | 보호자 응급 영상(#200): 차에 영상 토큰 넘기기(`CarVideoAuth`), 실시간 영상 세션·버튼 규칙, 출동 영상 다운로드, "보호자가 보고 있어요", 실시간 영상 위 보호자 조이스틱(`GuardianDrive`, #205) ([guardian-video.md](guardian-video.md)) |
| `onboarding/Onboarding.kt` · `dev/DevMode.kt` · `safety/SafetyPhrase.kt` · `gesture/GestureViewModel.kt` | 튜토리얼 단계, 개발자 모드(`user` 빌드엔 없음, `dev` 빌드는 켜진 채 시작·제목 7번으로 일반 모드, #254), 따라 쓰기 확인, ✋ 화면 두뇌 |

**화면 (`ui/`)**: `CarScreen`(🚗), `GestureScreen`(✋), `ChatScreen`·`ChatParts`(💬), `GuardianScreen`(보호자 연락처), `SmsScreen`(문자 설정), `SettingsScreen`·`SettingsParts`·`BackupButtons`(⚙️), `GuardianHomeScreen`·`AlertPhotoScreen`·`PhotoZoom`(사진 크게 보기 #198)·`LiveViewScreen`(실시간 영상 #200)·`GuardianModeHome`·`GuardianOnboarding`(보호자 모드), `PatientHome`·`LiveWatchBanner`(보고 있어요 #200)·`OnboardingScreen`·`InviteStep`(본인 모드), `LoginScreen`·`NameScreens`·`RoleScreens`, `TabGate`(연결 전 막기), `PhoneBeaconOverlay`(폰 빛), `SamsungFallGuide`·`WatchConnectScreen`(안내), `TypedConfirmDialog`·`PaperPlane`(공용)

## 4. PC 데모·도구·서버
| 파일 | 하는 일 |
|---|---|
| `demo/protocol.py` | MQTT 토픽·메시지 규약 (`CarProtocol.kt`와 짝, car/·voice/도 씀) |
| `demo/car.py` | PC가 로봇카 흉내 (`python -m demo.car --vision deny`) |
| `demo/discovery.py` | 차 찾기 방송·주소·내장 브로커 설정 (데모카가 쓰고, 차 노드도 바꿔 쓸 것 #218) |
| `demo/alert.py` · `demo/outbox.py` | 119 시뮬레이션 문자 본문, 결과를 파일로 남기기 |
| `tools/samsung_gesture_labeler.py` · `collect_samsung_gestures.ps1` | 삼성 제스처 순간의 센서 구간 자르기·요약 |
| `tools/collect/*` | 데이터 모으기 PC 화면(`python -m tools.collect`, 127.0.0.1:8765): 워치 기록 켜고 끄기·이름표, 파일 꺼내기, 이름표마다 실제 동작 시각 찾기(`align.py`), `data/collect/`에 저장 ([data-collect.md](data-collect.md)) |
| `tools/fall_model/train_export.py` | 낙상 모델 학습·내보내기 (sklearn, `tools/requirements-ml.txt`) |
| `tools/gesture_gate/train_gate.py` | 제스처 문지기 학습·성적·내보내기 ([gesture-gate.md](gesture-gate.md)) |
| `tools/tree_export.py` | 학습한 트리 모델 → 워치가 읽는 글자 형식 (두 학습이 같이 씀) |
| `tools/make_home_marker_sheet.py` | 집 ArUco 마커 A4 PDF 만들기 |
| `cloud/*` | 차에서 도는 SW 모듈(#200): 영상 토큰으로 로그인, 출동 영상 올리기, 실시간 프레임 보내기, 보호자 조이스틱 듣기(`remote_drive`, #205) (`VideoService` 하나만 차 노드가 부름) |
| `firebase/functions/index.js` | 서버 함수 6개 연결, uid별 하루 횟수(`takeQuota`) |
| `firebase/functions/video.js` | 차 영상 토큰·실시간 영상 시작/끝 검사 (#200) |
| `firebase/functions/fallPush.js` | 보호자 응급 푸시 |
| `firebase/functions/petChat.js` · `transcribe.js` | 펫 채팅 AI(앞 대화는 참고 글로만), 녹음 받아쓰기 (키는 Secret Manager) |
| `firebase/functions/guardianChatWake.js` | 보호자 질문이 오면 환자 폰 깨우기 |
| `firebase/functions/invite.js` | 초대 코드 만들기·쓰기 검사, 틀린 코드 10분 5번 제한 (#217) |
| `firebase/functions/usage.js` | 서버 함수 하루 횟수 (petChat 300 · transcribe 100 …, #217) |
| `firebase/firestore.rules` | 본인과 연결된 보호자만 읽고 쓰게 하는 규칙. 초대·연결 문서는 서버만 만든다 |
| `firebase/database.rules.json` · `storage.rules` | 실시간 영상 칸·출동 영상 파일: 그 환자 차 토큰만 쓰고 연결된 보호자만 읽기 (#200) |
