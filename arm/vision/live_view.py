"""시험 중 손목 카메라 화면을 웹 브라우저로 보기 (2026-12-10).

차 안 127.0.0.1 에서만 열림 (밖에서 못 붙음). PC 는 ssh -L 8097:127.0.0.1:8097 로 터널을 뚫고
http://127.0.0.1:8097/ 을 연다 (taught_grab_test.bat 가 해 줌). 사진은 저장하지 않고 보여 주기만 한다.

    view = LiveView().start()
    view.update(frame)     # BGR 사진 (그림 그린 것)
    view.stop()
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8097
PAGE = """<!doctype html><meta charset="utf-8"><title>손목 카메라</title>
<body style="margin:0;background:#111;color:#eee;font-family:sans-serif;text-align:center">
<p style="margin:6px">손목 카메라 (시험 중에만 보임) — 초록 상자 = AI 가 찾은 물건,
빨간 + = 위치를 잰 점, 파란 + = 기준(테이프 위) 점, 노란 테두리 = 화면 끝에 잘림</p>
<img id="v" src="/stream" style="max-height:92vh"
 onerror="setTimeout(()=>{this.src='/stream?'+Date.now()},1000)">
</body>"""


class LiveView:
    def __init__(self, port=PORT, host="127.0.0.1"):
        self.port, self.host = port, host
        self._jpg = None
        self._cond = threading.Condition()
        self._server = None

    def start(self):
        view = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # 터미널을 어지럽히지 않게
                pass

            def do_GET(self):
                if self.path.startswith("/stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    last = None
                    try:
                        while view._server is not None:
                            with view._cond:
                                view._cond.wait_for(
                                    lambda seen=last: view._jpg is not seen or view._server is None,
                                    1.0,
                                )
                                jpg = view._jpg
                            if jpg is None or jpg is last:
                                continue
                            last = jpg
                            self.wfile.write(
                                b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
                                % len(jpg)
                            )
                            self.wfile.write(jpg + b"\r\n")
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        return
                elif self.path in ("/", "/index.html"):
                    body = PAGE.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError as e:  # 포트를 다른 것이 씀 → 화면만 못 봄, 시험은 계속
            print(f"  (카메라 화면 못 엶: {e})")
            self._server = None
            return self
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def update(self, frame):
        if self._server is None:
            return
        import cv2

        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            with self._cond:
                self._jpg = buf.tobytes()
                self._cond.notify_all()

    def stop(self):
        srv, self._server = self._server, None
        if srv is not None:
            with self._cond:
                self._cond.notify_all()
            srv.shutdown()
            srv.server_close()
            time.sleep(0.05)
