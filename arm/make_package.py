"""mobile_arm 폴더를 파일 하나(.tar.gz)로 묶기 → 라즈베리파이로 옮길 때 사용

    python make_package.py                    코드 + 보정값 + 자세 + AI 모델
    python make_package.py --with-dataset     모은 학습 사진(dataset/)까지

결과: dist/mobile_arm_<날짜>_<시각>.tar.gz  와  같은 이름 .sha256 (지문 파일)
빼는 것: .venv(컴퓨터마다 따로 설치), __pycache__, 가상 팔 자세, .env · 키 파일(비밀값)
"""

import hashlib
import sys
import tarfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
with_dataset = "--with-dataset" in sys.argv

SKIP_DIRS = {
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    ".git",
    "runs",
    "hailo_export",
}  # 통째로 뺄 폴더 (hailo_export = 리눅스 PC 변환용, 차에는 불필요)
SKIP_FILES = {"poses_fake.json", ".env"}  # 뺄 파일 이름
SKIP_SUFFIX = {".pyc", ".key", ".pem", ".tar.gz"}  # 뺄 확장자 (비밀키 등)
if not with_dataset:
    SKIP_DIRS.add("dataset")


def keep(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        return False
    if path.name in SKIP_FILES or path.name.startswith(".env"):
        return False
    return not any(path.name.endswith(s) for s in SKIP_SUFFIX)


def tar_filter(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0  # 내 PC 사용자 정보는 넣지 않음
    info.uname = info.gname = ""
    if info.isfile():
        info.mode = 0o755 if info.name.endswith(".sh") else 0o644  # .sh 는 실행 가능하게
    else:
        info.mode = 0o755
    return info


files = sorted(p for p in ROOT.rglob("*") if p.is_file() and keep(p))
dist = ROOT / "dist"
dist.mkdir(exist_ok=True)
out = dist / f"mobile_arm_{datetime.now():%Y%m%d_%H%M}.tar.gz"
with tarfile.open(out, "w:gz") as tar:
    for f in files:
        data = f.read_bytes()
        if f.suffix in {".sh", ".rules"}:  # 윈도우 줄바꿈(CRLF)이면 리눅스에서 오류 → LF 로
            data = data.replace(b"\r\n", b"\n")
        info = tar_filter(
            tar.gettarinfo(str(f), arcname=f"mobile_arm/{f.relative_to(ROOT).as_posix()}")
        )
        info.size = len(data)
        import io

        tar.addfile(info, io.BytesIO(data))

digest = hashlib.sha256(out.read_bytes()).hexdigest()
(out.with_suffix("").with_suffix(".sha256")).write_bytes(
    f"{digest}  {out.name}\n".encode()
)  # 리눅스 줄바꿈(LF)으로

print(f"파일 {len(files)}개 → {out}  ({out.stat().st_size / 1e6:.1f} MB)")
print(f"지문(SHA256): {digest}")
print(
    "\nPi 에서:  sha256sum -c "
    + out.with_suffix("").with_suffix(".sha256").name
    + "   (OK 가 나오면 온전함)"
)
