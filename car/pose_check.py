"""차에서 자세 AI(YOLOv8-Pose, 헤일로)를 쓰기 전에 먼저 확인한다 (#46).
차는 안 움직이고 카메라도 안 쓴다.

    python3 -m car.pose_check                 # 모델 찾기 · 출력 모양 · 속도
    python3 -m car.pose_check --model 경로.hef

확인하는 것
1. 모델 파일(.hef)이 있는지 (없으면 찾은 .hef 목록을 보여 줌)
2. 출력이 칸 크기 3가지(8·16·32) × (상자 64 · 점수 1 · 관절 51) 모양인지
   → parse_pose_outputs 가 읽을 수 있나
3. 사진 한 장에 몇 ms 걸리는지 (빈 사진 20번 평균)
헤일로는 한 번에 한 프로그램만 쓸 수 있다:
사람 다가가기 노드(#84) 등이 헤일로를 쓰고 있으면 끄고 실행.
"""

from __future__ import annotations

import argparse
import glob
import os
import time

import numpy as np

from car.pose_estimator import DEFAULT_POSE_MODEL_PATH, HailoPoseEstimator, _group_by_stride

SEARCH = ["/usr/share/hailo-models/*.hef", "/home/ubuntu/shared/hailo/models/*.hef"]


def main() -> None:
    p = argparse.ArgumentParser(description="자세 AI 확인 (#46)")
    p.add_argument("--model", default=DEFAULT_POSE_MODEL_PATH)
    p.add_argument("--runs", type=int, default=20)
    args = p.parse_args()

    if not os.path.exists(args.model):
        print(f"✗ 모델 없음: {args.model}")
        found = sorted(f for pattern in SEARCH for f in glob.glob(pattern))
        print("  찾은 .hef:", *(found or ["(없음)"]), sep="\n   ")
        print("  pose 가 들어간 파일이 있으면 --model 로 주고 다시 실행")
        return
    print(f"모델: {args.model}")
    with HailoPoseEstimator(args.model) as est:
        image = np.zeros((480, 640, 3), dtype=np.uint8)  # 빈 사진 (사람 없음)
        outputs, letterbox = est.infer_raw(image)
        print(f"입력: {est._model_width}×{est._model_height}")
        for name, array in outputs.items():
            a = np.asarray(array)
            print(f"  출력 {name}: {a.shape}  값 범위 {a.min():.2f} ~ {a.max():.2f}")
        groups = _group_by_stride(outputs, est._model_height)
        ok = sorted(groups) == [8, 16, 32]
        print(f"{'✓' if ok else '✗'} 칸 크기별 묶음: {sorted(groups)} (기대 [8, 16, 32])")
        t0 = time.perf_counter()
        for _ in range(args.runs):
            est.estimate(image)
        ms = (time.perf_counter() - t0) / args.runs * 1000
        people = len(est.estimate(image))
        print(f"속도: 사진 한 장 {ms:.1f} ms (변환 · 풀기 포함), 빈 사진의 사람 {people}명")
    print("다음: python3 -m car.watchout_car_node --vision pose  → 폰 낙상 테스트(바퀴 띄우고)")


if __name__ == "__main__":
    main()
