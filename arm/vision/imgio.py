"""사진 저장 · 읽기 (한글 폴더 이름에서도 되게).

윈도우에서 cv2.imwrite / cv2.imread 는 경로에 한글(예: '개인 프로젝트')이 있으면
오류도 없이 실패한다 (저장 안 됨 / None). 2026-11-30 사진 모으기가 0장이던 원인.
→ 사진을 '메모리에서 jpg 로 바꾼 뒤' 파이썬이 직접 파일로 쓴다 (파이썬은 한글 경로 OK).

    save_image(path, frame)     # 성공하면 True
    img = load_image(path)      # 실패하면 None
"""

from pathlib import Path

import cv2
import numpy as np


def save_image(path, img, quality=95):
    """사진 저장. 확장자(.jpg / .png)대로 바꿔서 씀. 실패하면 False"""
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix or ".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return False
    path.write_bytes(buf.tobytes())
    return True


def load_image(path):
    """사진 읽기 (BGR). 없거나 깨졌으면 None"""
    try:
        data = np.frombuffer(Path(path).read_bytes(), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)
