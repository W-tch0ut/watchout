"""차에서 도는 SW 모듈 (#200): 출동 영상 올리기·실시간 프레임 보내기 (docs/guardian-video.md).

차 노드는 `cloud.video_service.VideoService` 하나만 쓴다.
표준 라이브러리만 쓰고(OpenCV는 프레임 줄일 때만),
Python 3.10(차 컨테이너)과 3.12(PC)에서 돈다.
"""
