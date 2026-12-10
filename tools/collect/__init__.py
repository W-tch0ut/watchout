"""데이터 모으기 도구 (#236): PC에서 워치 기록을 켜고 끄고, 이름표를 붙여 data/collect에 둔다.

    python -m tools.collect [--port 8765]

- session.py: 워치 기록 파일(collect__*.csv) 읽기 → 50Hz 칸
- align.py: 이름표(표시)마다 실제로 일이 일어난 때 찾기
- store.py: 확인한 이름표를 data/collect/<날짜>/ 에 저장·읽기
- adb.py: adb로 워치에 시작·표시·끝·상태 보내기, 파일 꺼내기
- server.py: 127.0.0.1 에서만 여는 웹 화면
"""
