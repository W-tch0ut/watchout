"""칩 연결 하나를 모델 2개가 같이 쓰는지 (HailoChip) — 진짜 칩 없이 가짜 hailo_platform 으로 확인."""

import sys
import types

import numpy as np
import pytest

import config
from vision import detector as detmod


class _Log(list):
    pass


def _fake_hailo(log):
    """hailo_platform 흉내: 무엇을 만들고 켜고 닫았는지 log 에 적음"""
    m = types.ModuleType("hailo_platform")
    ns = types.SimpleNamespace

    class VDevice:
        def __init__(self, params=None):
            self.params = params
            log.append(("vdevice", params))

        @staticmethod
        def create_params():
            return ns(scheduling_algorithm=None, multi_process_service=False, group_id=None)

        def configure(self, hef, cfg):
            return [ns(activate=lambda p: _ctx(log, "activate"), create_params=lambda: None)]

        def release(self):
            log.append(("release",))

        def __enter__(self):
            return self

        def __exit__(self, *e):
            self.release()

    class InferVStreams:
        def __init__(self, group, i, o):
            log.append(("pipe_open",))

        def __enter__(self):
            return self

        def __exit__(self, *e):
            log.append(("pipe_close",))

        def infer(self, data):
            return {"out": [[np.zeros((0, 5)) for _ in range(80)]]}

    m.VDevice = VDevice
    m.InferVStreams = InferVStreams
    m.HEF = lambda path: ns(
        get_input_vstream_infos=lambda: [ns(name="in", shape=(64, 64, 3))],
        get_output_vstream_infos=lambda: [ns(name="out")],
    )
    m.ConfigureParams = ns(create_from_hef=lambda hef, interface: None)
    m.InputVStreamParams = ns(make=lambda g, format_type: None)
    m.OutputVStreamParams = ns(make=lambda g, format_type: None)
    m.FormatType = ns(UINT8=1, FLOAT32=2)
    m.HailoStreamInterface = ns(PCIe=1)
    m.HailoSchedulingAlgorithm = ns(ROUND_ROBIN="RR")
    return m


class _ctx:
    def __init__(self, log, name):
        log.append((name,))

    def __enter__(self):
        return self

    def __exit__(self, *e):
        pass


@pytest.fixture
def log(monkeypatch):
    lg = _Log()
    monkeypatch.setitem(sys.modules, "hailo_platform", _fake_hailo(lg))
    return lg


FRAME = np.zeros((48, 64, 3), dtype=np.uint8)


def test_two_models_share_one_vdevice_without_service(log):
    from vision.hailo_detector import HailoChip, HailoDetector

    chip = HailoChip(service=False)
    a, b = HailoDetector(device=chip), HailoDetector(device=chip)
    a.detect(FRAME)
    b.detect(FRAME)
    made = [e for e in log if e[0] == "vdevice"]
    assert len(made) == 1  # 칩 연결은 한 번만
    p = made[0][1]
    assert p.scheduling_algorithm == "RR"  # 번갈아 쓰기
    assert p.multi_process_service is False  # 서비스 없이 (B′)
    assert ("activate",) not in log  # 순서 관리자가 켬 → 직접 activate 안 함


def test_service_mode_sets_group(log):
    from vision.hailo_detector import HailoChip, HailoDetector

    chip = HailoChip(service=True)
    HailoDetector(device=chip).detect(FRAME)
    p = [e for e in log if e[0] == "vdevice"][0][1]
    assert p.multi_process_service is True and p.group_id == "SHARED"  # 팀 노드와 같은 이름표 (A)


def test_alone_still_activates(log):
    from vision.hailo_detector import HailoDetector

    HailoDetector(shared=False).detect(FRAME)
    assert ("activate",) in log  # 혼자 쓰기는 예전처럼 직접 켬


def test_close_order_streams_then_chip(log):
    from vision.hailo_detector import HailoChip, HailoDetector

    chip = HailoChip(service=False)
    a, b = HailoDetector(device=chip), HailoDetector(device=chip)
    multi = detmod.MultiDetector([a, b], owner=chip)
    multi.detect(FRAME)
    multi.close()
    closes = [e[0] for e in log if e[0] in ("pipe_close", "release")]
    assert closes == ["pipe_close", "pipe_close", "release"]  # 모델 먼저, 칩 연결은 마지막에 한 번


def test_chip_released_even_if_model_close_fails():
    released = []
    bad = types.SimpleNamespace(
        names=["cup"], close=lambda: (_ for _ in ()).throw(RuntimeError("x"))
    )
    owner = types.SimpleNamespace(close=lambda: released.append(1))
    with pytest.raises(RuntimeError):
        detmod.MultiDetector([bad, bad], owner=owner).close()
    assert released == [1]  # 오류가 나도 칩은 반납


def test_make_detector_uses_one_chip(log, monkeypatch):
    if not (config.MY_MODEL_HEF.exists() and config.MY_LABELS.exists()):
        pytest.skip("models/my_best.hef 없음")
    monkeypatch.setattr(detmod, "hailo_ready", lambda: (True, "가짜"))
    monkeypatch.setattr(config, "HAILO_SHARED", False)
    det = detmod.make_detector()
    assert isinstance(det, detmod.MultiDetector) and det.owner is not None
    assert det.owner.service is False  # 기본은 서비스 없이 → 공유 소켓 없어도 시작됨
    det.detect(FRAME)
    det.close()
    assert len([e for e in log if e[0] == "vdevice"]) == 1


def test_hailo_ready_shared_needs_socket(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "hailo_platform", types.ModuleType("hailo_platform"))
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    import pathlib

    monkeypatch.setattr(
        pathlib.Path, "exists", lambda self: "hailort_uds" not in str(self)
    )  # 칩·모델은 있고 소켓만 없음
    monkeypatch.setattr(config, "HAILO_SHARED", True)
    monkeypatch.setenv("HAILORT_SERVICE_ADDRESS", "unix:///nowhere/hailort_uds.sock")
    ok, why = detmod.hailo_ready()
    assert not ok and "소켓" in why


def test_service_socket_path(monkeypatch):
    monkeypatch.setenv(
        "HAILORT_SERVICE_ADDRESS", "unix:///home/ubuntu/shared/.hailort/hailort_uds.sock"
    )
    assert config.hailo_service_socket() == "/home/ubuntu/shared/.hailort/hailort_uds.sock"
    monkeypatch.delenv("HAILORT_SERVICE_ADDRESS")
    assert config.hailo_service_socket() == "/tmp/hailort_uds.sock"
