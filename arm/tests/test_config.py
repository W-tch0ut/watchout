"""config.path_exists 시험 — 권한이 없는 경로에서도 불러오기가 멈추지 않는지 (#150)"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402


class _Locked(type(Path())):
    """exists() 를 부르면 CI 컴퓨터처럼 PermissionError 를 던지는 가짜 경로"""

    def exists(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(self))


def test_permission_error_counts_as_missing():
    assert config.path_exists(_Locked("/home/ubuntu/shared/model.hef")) is False


def test_existing_file_is_found(tmp_path):
    f = tmp_path / "model.hef"
    f.write_bytes(b"")
    assert config.path_exists(f) is True


def test_missing_file_is_not_found(tmp_path):
    assert config.path_exists(tmp_path / "none.hef") is False


def test_hailo_hef_is_always_a_path_string():
    # 어떤 컴퓨터에서 불러와도 후보 중 하나(또는 환경변수 값)가 문자열로 정해진다
    assert isinstance(config.HAILO_HEF, str) and config.HAILO_HEF.endswith(".hef")
