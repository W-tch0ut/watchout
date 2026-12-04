"""차가 실제로 도는 속도를 /imu 자이로에서 읽는다 (하우스 후면주차, #142).

보낸 회전 속도 × 시간으로 각도를 어림하면 바퀴가 미끄러진 만큼 틀린다 (10% 미끄러지면 180°에서 18°).
후면주차는 180° 돈 뒤 카메라 없이 뒤로 들어가므로 각도가 정확해야 한다. 그래서 자이로의
z축 회전 속도(rad/s, 왼쪽 +)를 쓴다.

- 자이로는 가만히 있어도 조금씩 0이 아닌 값(치우침)을 낸다. 차가 멈춰 있을 때(보낸 속도 0)의
  값을 평균 내 두었다가 움직일 때 뺀다. 멈춰 있을 때는 0을 돌려준다 (그동안 각도가 새지 않게).
- 자이로 값이 오래됐으면(끊겼으면) None → 위치 기억은 보낸 회전 속도로 돌아간다.
- 차에 IMU가 어느 방향으로 붙었는지에 따라 부호가 반대일 수 있다 → sign (-1이면 뒤집기).

ROS·센서에 접근하지 않는다. 노드가 /imu 값을 on_imu()로 넣어 준다. 스레드 안전하지 않다.
"""

from __future__ import annotations

# 자이로 값이 이보다 오래되면 쓰지 않는다
DEFAULT_MAX_AGE_S = 0.2
# 멈춰 있을 때 치우침을 이 비율로 천천히 따라간다 (0.1초마다라면 약 5초 평균)
DEFAULT_BIAS_ALPHA = 0.02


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

    @property
    def bias(self) -> float:
        return self._bias

    def on_imu(self, z_rate: float, stamp: float) -> None:
        """/imu angular_velocity.z (rad/s) 를 넣는다."""
        self._raw = z_rate
        self._stamp = stamp

    def rate(self, now: float, moving: bool) -> float | None:
        """지금 차가 도는 속도 (rad/s, 왼쪽 +). 자이로가 없거나 오래됐으면 None."""
        if self._raw is None or now - self._stamp > self._max_age_s:
            return None
        if not moving:
            self._bias += self._alpha * (self._raw - self._bias)
            return 0.0
        return self._sign * (self._raw - self._bias)
