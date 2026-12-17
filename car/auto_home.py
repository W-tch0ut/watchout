"""일이 끝나면 알아서 집으로 돌아갈지 정한다 (하우스 복귀).

규칙
- 차가 일을 하는 동안(움직임, 집 가기, 낙상 확인, 팔이 잡는 중)은 "바쁨"이다.
- 바쁨이 끝나고 delay_s 동안 새 명령이 없으면 집으로 간다.
- 켠 뒤 집 자리를 한 번도 벗어나지 않았으면 가지 않는다. 켠 자리가 집이다(--home-start docked).
  바퀴 시험처럼 앞뒤좌우 5cm·15° 안(HomeTracker 주차 자리 허용치)에서만 움직인 것은 움직인 것으로
  보지 않는다. 움직이지 않는 명령(멈춤·스피커 등)만으로는 세기 시작하지 않는다
  (2026-12-17 사용자 결정).
- 이미 집 안이면, 또는 집 마커 기능이 꺼져 있으면(aruco 없음) 가지 않는다.
- 집 마커를 아직 못 봤으면(어디인지 모르고 켬) 마커부터 찾으러 간다. 못 찾으면 잠금이 걸려
  되풀이하지 않는다.
- 잠금(hold): 아래일 때는 사용자가 새 명령을 줄 때까지 자동으로 가지 않는다.
  · 응급(쓰러짐 확정): 사용자 곁에 남는다.
  · 멈춤 명령: 사용자가 "여기 있어"라고 한 것으로 본다.
  · 집 가기가 실패함(못 찾음·막힘): 같은 실패를 되풀이하지 않는다.

시각만 받고 모터·MQTT에 접근하지 않는다. 스레드 안전하지 않다 (노드에서 lock으로 감싼다).
"""

from __future__ import annotations

# 일이 끝나고 이만큼 조용하면 집으로 간다. 같이 놀다가 잠깐 쉬는 동안 바로 가 버리지 않게 넉넉히.
# 2026-12-17 사용자 결정: 20초 → 1분
DEFAULT_DELAY_S = 60.0

AUTO_HOME_MESSAGE = "일이 끝나서 집으로 돌아가요"
AUTO_SEARCH_MESSAGE = "자동 복귀를 위해 마커를 찾습니다"


def departure_message(home_known: bool) -> str:
    """자동으로 출발할 때 폰에 보낼 말. 집 위치를 모르면 마커부터 찾는다고 알린다."""
    return AUTO_HOME_MESSAGE if home_known else AUTO_SEARCH_MESSAGE


class AutoHome:
    def __init__(self, delay_s: float = DEFAULT_DELAY_S) -> None:
        if delay_s < 0:
            raise ValueError("delay_s must not be negative")
        self._delay_s = delay_s
        self._last_busy_at: float | None = None
        self._worked = False  # 켠 뒤 집 자리를 한 번이라도 벗어났나 (출발해도 그대로)
        self._held = False
        self._hold_reason = ""

    @property
    def enabled(self) -> bool:
        """delay_s가 0이면 자동 복귀를 끈다."""
        return self._delay_s > 0

    @property
    def worked(self) -> bool:
        """켠 뒤 집 자리를 한 번이라도 벗어났나. False면 아직 켠 자리(집)에 그대로 있다."""
        return self._worked

    @property
    def held(self) -> bool:
        return self._held

    @property
    def hold_reason(self) -> str:
        return self._hold_reason

    def note_busy(self, now: float) -> None:
        """차가 일하는 중이다 (0.1초마다 부른다). 기다리는 시간을 처음부터 다시 센다."""
        self._last_busy_at = now

    def note_left_home(self) -> None:
        """차가 집 자리(5cm·15° 안)를 벗어났다. 바퀴 시험처럼 그 안에서만 움직이면 부르지 않는다."""
        self._worked = True

    def hold(self, reason: str) -> None:
        """새 명령이 올 때까지 자동 복귀를 멈춘다."""
        self._held = True
        self._hold_reason = reason

    def on_user_command(self, now: float) -> None:
        """사용자 명령이 왔다 → 잠금을 풀고, 세고 있었으면 기다리는 시간을 처음부터 센다.

        아직 세지 않고 있었으면(켠 뒤 일하지 않음·자동으로 출발한 뒤) 명령만으로는 세기 시작하지
        않는다. 그 명령으로 차가 움직이면 note_busy가 센다.
        """
        self._held = False
        self._hold_reason = ""
        if self._last_busy_at is not None:
            self._last_busy_at = now

    def should_go_home(self, now: float, *, idle: bool, docked: bool, marker_on: bool) -> bool:
        """지금 집으로 출발할까.

        idle: 차가 아무 일도 안 하는 중. docked: 이미 집 안. marker_on: 집 마커 찾기를 쓸 수 있음.
        집 마커를 본 적이 없어도 간다 (가서 마커부터 찾는다).
        """
        if not self.enabled or self._held or not idle or docked or not marker_on:
            return False
        if self._last_busy_at is None or not self._worked:
            return False  # 켠 뒤 아직 집 자리를 벗어난 적이 없다 (켜진 자리에 그대로 있다)
        return now - self._last_busy_at >= self._delay_s

    def on_departed(self) -> None:
        """자동으로 출발했다 → 다음 일이 끝날 때까지 다시 세지 않는다."""
        self._last_busy_at = None
