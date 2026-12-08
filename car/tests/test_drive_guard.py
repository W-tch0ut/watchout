"""조이스틱 조종 받기 규칙 테스트 (#205): 같은 답 줄이기, 멈춤보다 늦게 온 drive 버리기."""

from car.drive_guard import DriveGuard
from demo.protocol import drive, parse_command


def _cmd(text):
    return parse_command(text)


def test_drive_sent_before_stop_is_stale():
    g = DriveGuard()
    g.on_stop(_cmd('{"cmd":"stop","ts":1000}'))
    assert g.is_stale(_cmd(drive(0.2, 0, 0, ts=999)))
    assert g.is_stale(_cmd(drive(0.2, 0, 0, ts=1000)))
    assert not g.is_stale(_cmd(drive(0.2, 0, 0, ts=1001)))  # 손을 떼고 다시 민 것


def test_drive_without_time_is_never_stale():
    g = DriveGuard()
    g.on_stop(_cmd('{"cmd":"stop","ts":1000}'))
    assert not g.is_stale(_cmd(drive(0.2, 0, 0, ts=0)))


def test_stop_without_time_does_not_drop_drives():
    g = DriveGuard()
    g.on_stop(_cmd('{"cmd":"stop"}'))
    assert not g.is_stale(_cmd(drive(0.2, 0, 0, ts=5)))


def test_other_commands_are_never_stale():
    g = DriveGuard()
    g.on_stop(_cmd('{"cmd":"stop","ts":1000}'))
    assert not g.is_stale(_cmd('{"cmd":"move","dist_cm":10,"ts":10}'))


def test_same_message_reported_once_per_gap():
    g = DriveGuard(report_gap_s=2.0)
    assert g.should_report("못 가요", 0.0)
    assert not g.should_report("못 가요", 1.0)
    assert g.should_report("못 가요", 2.1)
    assert g.should_report("조종 중", 2.2)  # 다른 말은 바로


def test_stop_resets_reports():
    g = DriveGuard()
    assert g.should_report("못 가요", 0.0)
    g.on_stop(_cmd('{"cmd":"stop","ts":1}'))
    assert g.should_report("못 가요", 0.1)
