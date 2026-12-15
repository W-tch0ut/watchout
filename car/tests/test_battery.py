from car.battery import EMPTY_MV, FULL_MV, BatteryReporter, battery_percent


def test_percent_range():
    assert battery_percent(FULL_MV) == 100
    assert battery_percent(EMPTY_MV) == 0
    assert battery_percent(7600) == 50
    assert battery_percent(9000) == 100  # 넘쳐도 100
    assert battery_percent(6000) == 0


def test_low_voltage_seen_on_car_is_about_20_percent():
    assert 25 <= battery_percent(7300) <= 35  # 2026-12-04 7.3V: 팔 든 차가 거의 못 감


def test_first_value_sent_at_once_then_every_10s():
    r = BatteryReporter(every_s=10)
    assert r.due(0.0) is None  # 받은 값이 없으면 안 보냄
    r.on_voltage(7600)
    assert r.due(0.0) == (7600, 50)
    r.on_voltage(7600)
    assert r.due(5.0) is None
    assert r.due(10.0) == (7600, 50)


def test_average_of_recent_values():
    r = BatteryReporter(average_of=2)
    for mv in (8400, 7600, 7800):  # 가장 오래된 8400은 빠짐
        r.on_voltage(mv)
    assert r.due(0.0) == (7700, 56)


def test_bad_voltage_ignored():
    r = BatteryReporter()
    assert r.on_voltage(0) is False
    assert r.on_voltage(65535) is False
    assert r.due(0.0) is None
