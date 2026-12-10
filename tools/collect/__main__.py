"""python -m tools.collect [--port 8765] [--root data/collect] [--adb 경로] [--no-browser]"""

from __future__ import annotations

import argparse
import webbrowser
from pathlib import Path

from tools.collect import store
from tools.collect.adb import Adb
from tools.collect.server import DEFAULT_PORT, HOST, CollectApp, make_server


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="WatchOut 데이터 모으기 화면 (#236)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--root", type=Path, default=store.DEFAULT_ROOT, help="저장할 곳 (data/ 아래)")
    ap.add_argument("--adb", default=None, help="adb 경로 (없으면 찾아봄)")
    ap.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않음")
    a = ap.parse_args(argv)

    app = CollectApp(Adb(a.adb), a.root)
    srv = make_server(app, a.port)
    url = f"http://{HOST}:{srv.server_address[1]}/"
    print(f"데이터 모으기 화면: {url}  (끝내려면 Ctrl+C)")
    print(f"저장하는 곳: {app.root}")
    if not app.adb.path:
        print("주의: adb를 찾지 못했어요. ANDROID_HOME을 정하거나 --adb로 알려 주세요")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
