from car.camera_switch import CameraSwitch


def test_starts_off():
    assert CameraSwitch().on is False


def test_recording_turns_on_and_off():
    cam = CameraSwitch()
    assert cam.set_recording(True) is True
    assert cam.set_recording(True) is None  # 이미 켜짐
    assert cam.set_recording(False) is False


def test_recording_end_keeps_camera_while_guardian_watches():
    cam = CameraSwitch()
    cam.set_recording(True)
    assert cam.set_watching(True) is None  # 이미 켜져 있어 다시 보낼 필요 없음
    assert cam.set_recording(False) is None  # 보호자가 보는 중 → 끄지 않음
    assert cam.on is True
    assert cam.set_watching(False) is False  # 마지막 사용자가 끝내면 끔


def test_watching_alone():
    cam = CameraSwitch()
    assert cam.set_watching(True) is True
    assert cam.set_watching(True) is None
    assert cam.set_watching(False) is False
    assert cam.set_watching(False) is None


def test_watching_end_keeps_camera_while_recording():
    cam = CameraSwitch()
    cam.set_watching(True)
    cam.set_recording(True)
    assert cam.set_watching(False) is None
    assert cam.on is True


def test_fall_check_keeps_camera_after_recording_ends():
    switch = CameraSwitch()
    assert switch.set_checking(True) is True
    assert switch.set_recording(True) is None
    assert switch.set_recording(False) is None  # 따라 보기 중: 녹화가 끝나도 켜 둔다
    assert switch.set_checking(False) is False
