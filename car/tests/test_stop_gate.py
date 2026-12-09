"""StopGate: 멈춤 뒤에 멈춤 전에 계산한 속도가 나가지 않는지 (#182)."""

import threading

from car.stop_gate import StopGate


class Recorder:
    def __init__(self):
        self.sent: list[tuple[float, float, float]] = []

    def __call__(self, linear_x: float, linear_y: float, angular_z: float) -> None:
        self.sent.append((linear_x, linear_y, angular_z))


def test_send_goes_out_when_no_stop_in_between():
    pub = Recorder()
    gate = StopGate(pub)
    ticket = gate.ticket()
    assert gate.send(ticket, (0.2, 0.0, 0.0)) is True
    assert pub.sent == [(0.2, 0.0, 0.0)]


def test_speed_computed_before_stop_is_dropped():
    # #182 재현: 타이머가 속도를 계산한 뒤, 보내기 전에 멈춤이 끼어든다
    pub = Recorder()
    gate = StopGate(pub)
    ticket = gate.ticket()  # 타이머: 0.2m/s를 계산함
    gate.stop(repeat=3)  # MQTT 스레드: 멈춤
    assert gate.send(ticket, (0.2, 0.0, 0.0)) is False  # 타이머: 늦게 보내려 함
    assert pub.sent == [(0.0, 0.0, 0.0)] * 3  # 마지막으로 나간 건 0
    assert pub.sent[-1] == (0.0, 0.0, 0.0)


def test_new_ticket_after_stop_sends_again():
    pub = Recorder()
    gate = StopGate(pub)
    gate.stop(repeat=1)
    assert gate.send(gate.ticket(), (0.0, 0.0, 0.5)) is True
    assert pub.sent[-1] == (0.0, 0.0, 0.5)


def test_stop_repeat_must_be_positive():
    gate = StopGate(Recorder())
    try:
        gate.stop(repeat=0)
    except ValueError:
        return
    raise AssertionError("repeat=0 should be rejected")


def test_stop_and_send_never_interleave():
    # 보내는 중에 멈춤이 끼어들어도 0 사이에 다른 속도가 섞이지 않는다
    pub = Recorder()
    gate = StopGate(pub)
    done = threading.Event()

    def timer():
        while not done.is_set():
            gate.send(gate.ticket(), (0.2, 0.0, 0.0))

    worker = threading.Thread(target=timer)
    worker.start()
    for _ in range(200):
        gate.stop(repeat=3)
    done.set()
    worker.join()
    # 멈춤 묶음(0이 3번) 사이에 다른 값이 끼지 않았는지. 멈춤이 연달아 오면 0이 6·9번 이어진다
    run = 0
    for value in pub.sent:
        if value == (0.0, 0.0, 0.0):
            run += 1
        else:
            assert run % 3 == 0, f"stop burst broken after {run} zeros"
            run = 0
    assert run % 3 == 0
