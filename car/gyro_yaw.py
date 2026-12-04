"""차가 실제로 도는 속도를 /imu 자이로에서 읽는다 (하우스 후면주차, #142).

보낸 회전 속도 × 시간으로 각도를 어림하면 바퀴가 미끄러진 만큼 틀린다 (10% 미끄러지면 180°에서 18°).
후면주차는 180° 돈 뒤 카메라 없이 뒤로 들어가므로 각도가 정확해야 한다. 그래서 자이로의
z축 회전 속도(rad/s, 왼쪽 +)를 쓴다.

- 자이로는 가만히 있어도 조금씩 0이 아닌 값(치우침)을 낸다. 차가 멈춰 있을 때(보낸 속도 0)의
  값을 평균 내 두었다가 움직일 때 뺀다. 멈춰 있을 때는 0을 돌려준다 (그동안 각도가 새지 않게).
- 자이로 값이 오래됐으면(끊겼으면) None → 위치 기억은 보낸 회전 속도로 돌아간다.
- 차에 IMU가 어느 방향으로 붙었는지에 따라 부호가 반대일 수 있다 → sign (-1이면 뒤집기).
  부호가 틀리면 돌 때마다 반대로 어림해 옆으로 맞추기가 점점 더 틀어진다. 그래서 돌라고 보낸
  방향(commanded)과 자이로 방향을 비교해, 반대인 일이 거듭되면 스스로 부호를 뒤집는다 (한 번만).
  확인이 끝나기 전(처음 돌 때 약 1초)에는 크게 돌 때 None을 돌려 보낸 속도로 어림하게 한다.

ROS·센서에 접근하지 않는다. 노드가 /imu 값을 on_imu()로 넣어 준다. 스레드 안전하지 않다.
"""

from __future__ import annotations

# 자이로 값이 이보다 오래되면 쓰지 않는다
DEFAULT_MAX_AGE_S = 0.2
# 멈춰 있을 때 치우침을 이 비율로 천천히 따라간다 (0.1초마다라면 약 5초 평균)
DEFAULT_BIAS_ALPHA = 0.02
# 부호 확인: 이만큼 이상 돌라고 보냈고 자이로도 이만큼 이상 돌 때만 비교한다 (rad/s)
SIGN_CHECK_MIN_CMD = 0.2
SIGN_CHECK_MIN_RATE = 0.1
# 반대 방향이 이만큼 더 많이 쌓이면 뒤집는다 (0.1초마다라면 약 1초 동안 돌 때)
SIGN_CHECK_VOTES = 8


class GyroYaw:
    def __init__(
        self,
        sign: float = 1.0,
        max_age_s: float = DEFAULT_MAX_AGE_S,
        bias_alpha: float = DEFAULT_BIAS_ALPHA,
    ) -> None:
        if sign not in (1.0, -1.0):
            raise ValueError("sign must be 1 or -1")
        if max_age_s <= 0 or not 0 < bias_alpha <= 1:
            raise ValueError("need max_age_s > 0 and 0 < bias_alpha <= 1")
        self._sign = sign
        self._max_age_s = max_age_s
        self._alpha = bias_alpha
        self._raw: float | None = None
        self._stamp = 0.0
        self._bias = 0.0
        self._votes = 0  # 같은 방향 +1, 반대 방향 -1
        self._sign_checked = False
        self.flipped = False  # 스스로 부호를 뒤집었으면 True (로그용)

    @property
    def bias(self) -> float:
        return self._bias

    @property
    def sign(self) -> float:
        return self._sign

    def on_imu(self, z_rate: float, stamp: float) -> None:
        """/imu angular_velocity.z (rad/s) 를 넣는다."""
        self._raw = z_rate
        self._stamp = stamp

    def rate(self, now: float, moving: bool, commanded: float = 0.0) -> float | None:
        """지금 차가 도는 속도 (rad/s, 왼쪽 +). 자이로가 없거나 오래됐으면 None.

        commanded: 지금 돌라고 보낸 회전 속도. 부호가 맞는지 확인하는 데 쓴다.
        """
        if self._raw is None or now - self._stamp > self._max_age_s:
            return None
        if not moving:
            self._bias += self._alpha * (self._raw - self._bias)
            return 0.0
        value = self._sign * (self._raw - self._bias)
        self._check_sign(value, commanded)
        if not self._sign_checked:
            # 부호가 맞는지 아직 모른다 → 보낸 회전 속도로 어림하게 한다 (틀린 부호로 쌓지 않게).
            # 직진처럼 거의 안 돌 때는 부호와 상관이 적으니 자이로를 쓴다.
            return None if abs(commanded) >= SIGN_CHECK_MIN_CMD else value
        return self._sign * (self._raw - self._bias)

    def _check_sign(self, value: float, commanded: float) -> None:
        if self._sign_checked:
            return
        if abs(commanded) < SIGN_CHECK_MIN_CMD or abs(value) < SIGN_CHECK_MIN_RATE:
            return
        self._votes += 1 if (value > 0) == (commanded > 0) else -1
        if self._votes >= SIGN_CHECK_VOTES:
            self._sign_checked = True  # 맞다 → 더 안 본다
        elif self._votes <= -SIGN_CHECK_VOTES:
            self._sign = -self._sign
            self._sign_checked = True
            self.flipped = True
