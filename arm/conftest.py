"""로봇팔(arm/) 테스트 설정.

scripts/ 안의 03_move_test.py · 05_reach_test.py 는 진짜 팔을 움직이는 실행 파일이라
이름이 *_test.py 여도 pytest 가 테스트로 모으지 않게 뺀다.
"""

collect_ignore_glob = ["scripts/*"]
