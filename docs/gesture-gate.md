# 제스처 문지기 (#44): 녹화 → 학습 → 워치

"내 제스처" 비교(DTW) 앞에서 **방금 움직임이 일부러 한 제스처인지, 평소 움직임인지**만 가르는 작은 모델이다.
어떤 제스처인지는 지금처럼 사용자가 등록한 동작과 비교해서 정한다(직접 등록은 그대로, 2026-12-03 결정).

지금 상태: 학습·내보내기·워치 계산 코드는 다 있고, **우리 워치 녹화가 없어서 모델 파일만 없다.**
모델 파일이 생기면 워치는 동작마다 문지기 점수를 logcat `WatchOutGate`에 남기기만 한다(막지 않음).
하루 차 보고 성적이 맞으면 그때 막게 켠다.

## 1. 녹화 (워치 **WatchOut 도구** 앱, 약 40분)
녹화는 워치에만 저장된다. PC로 옮긴 뒤 `data/gesture_gate/raw/`(Git 밖)에 둔다.

| 무엇 | 어떻게 | 얼마나 |
|---|---|---|
| 제스처 | 데이터 모으기 → 등록해 둔 제스처마다 녹화. 서서·앉아서·팔 내린 채 섞기 | 제스처마다 **20번** (2.5초씩) |
| 평소 움직임 (짧게) | 데이터 모으기 → **일상 동작(idle)** 으로 녹화: 컵 들기, 머리 만지기, 폰 집기 | 20번 이상 |
| 평소 움직임 (길게) | 연속 기록을 켜 두고 평소처럼 지내기: 타자, 폰 보기, 먹기, 걷기. **이 동안 제스처는 하지 않는다** | **30분 이상** (길수록 좋음) |

PC로 옮기기 (워치 adb 연결 뒤):
```
adb pull /sdcard/Android/data/com.watchout.mobile.tools/files/gestures data/gesture_gate/raw/clips
adb pull /sdcard/Android/data/com.watchout.mobile.tools/files/sessions data/gesture_gate/raw/sessions
```

## 2. 특징 표 만들기 (워치와 같은 코드)
```
cd android
.\gradlew :gesture:gateData -Pin=data/gesture_gate/raw -Pout=data/gesture_gate/gate_table.csv
```
- 제스처 녹화 → 등록 화면과 같은 `DtwMatcher.extractSegment`로 동작 하나를 꺼낸다 (`idle`은 평소 움직임)
- 연속 기록 → 감지 서비스와 같은 `MotionSegmenter`로 자른 구간이 모두 평소 움직임
- 특징 63개는 `GestureGateFeatures`(Kotlin) 한 곳에서만 계산한다. 그래서 PC와 워치 값이 어긋날 일이 없다
- 표에는 원본 센서 값이 없고 특징만 있다

## 3. 학습
```
pip install -r tools/requirements-ml.txt
python -m tools.gesture_gate.train_gate data/gesture_gate/gate_table.csv
```
- 성적은 묶음(제스처는 녹화한 날·제스처, 연속 기록은 파일)을 떼어 놓고 잰다
- 제스처를 90%·95%·98% 남길 때 평소 움직임이 몇 % 통과하는지, **1시간에 몇 번** 통과하는지 보여 준다
- 기본은 제스처 95%를 남기는 기준으로 `android/gesture/src/main/resources/gesture_gate.txt`를 쓴다(`--keep`으로 바꿈)
- 데이터가 모자라면(제스처 60개 미만, 연속 기록 0.5시간 미만, 묶음 1개) 경고하고, 떼어 놓을 묶음이 없으면 학습하지 않는다

## 4. 워치에 넣기
`gesture_gate.txt`가 생기면 `GestureGateTest`의 "아직 학습한 문지기 파일이 없으면 null" 테스트를 바꾸고,
`.\gradlew :wear:installAppDebug`로 설치한다. 개발자 모드에서 동작마다 `WatchOutGate` 점수가 남는다.

## 낙상 모델과 같은 틀
| | 낙상 모델 (#163) | 제스처 문지기 (#44) |
|---|---|---|
| 모델 | 트리 200개 × 2 (v1·v2) | 트리 150개 × 1 |
| 특징 계산 | Python(`tools/fall_model`)과 Kotlin(`FallModel`) 두 곳, 테스트 벡터로 맞춤 | Kotlin(`GestureGateFeatures`) 한 곳 |
| 학습 | `python -m tools.fall_model.train_export` | `python -m tools.gesture_gate.train_gate` |
| 워치 계산 | `GradientTrees` (같이 씀) | `GradientTrees` (같이 씀) |
| 글자 형식 | `tools/tree_export.py`가 씀 | 같음 |
