from car.fall_putdown import PLACE_COMMAND, PLACE_TIMEOUT_S, STOP_SETTLE_S, put_down


class FakeArm:
    """끝 답과 걸린 시간을 차례로 준다."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.stops = 0
        self.clock = 0.0
        self.logs = []

    def call(self, cmd, timeout):
        self.sent.append((cmd, timeout))
        result, took = self.replies.pop(0)
        self.clock += took
        return result

    def stop(self):
        self.stops += 1

    def sleep(self, s):
        self.clock += s

    def run(self):
        return put_down(self.call, self.stop, self.sleep, lambda: self.clock, self.logs.append)


def test_stops_arm_first_then_places_beside_the_car():
    arm = FakeArm([("placed", 9.5)])
    assert arm.run() == "placed"
    assert arm.stops == 1
    assert arm.sent == [(PLACE_COMMAND, PLACE_TIMEOUT_S)]
    assert arm.sent[0][0]["where"] == "side"
    assert arm.clock >= STOP_SETTLE_S + 9.5


def test_nothing_held_is_placed_right_away():
    arm = FakeArm([("placed", 0.1)])
    assert arm.run() == "placed"
    assert len(arm.sent) == 1


def test_quick_failure_means_still_stopping_so_try_once_more():
    arm = FakeArm([("failed", 0.1), ("placed", 9.0)])
    assert arm.run() == "placed"
    assert len(arm.sent) == 2


def test_slow_failure_is_not_retried():
    arm = FakeArm([("failed", 8.0)])
    assert arm.run() == "failed"
    assert len(arm.sent) == 1


def test_gives_up_after_two_quick_failures():
    arm = FakeArm([("failed", 0.1), ("failed", 0.1)])
    assert arm.run() == "failed"
    assert len(arm.sent) == 2


def test_no_reply_is_none():
    arm = FakeArm([(None, 5.0)])
    assert arm.run() is None
    assert arm.logs[-1] == "fall put down: no reply"


def test_command_is_a_copy():
    arm = FakeArm([("placed", 1.0)])
    arm.run()
    arm.sent[0][0]["dir"] = "right"
    assert PLACE_COMMAND["dir"] == "left"
