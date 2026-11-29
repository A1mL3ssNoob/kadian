"""Serve a beat-map folder on this machine only. Marks made on the page are written to
marks.json in that folder, where an agent can read them."""
from __future__ import annotations

import http.server
import json
import os
import webbrowser
from pathlib import Path

from .i18n import tr

MAX_BODY = 2_000_000


def serve(folder, port: int = 8765, open_browser: bool = False) -> None:
    root = Path(folder).resolve()
    if not (root / "map.json").is_file():
        raise SystemExit(tr(f"{root} has no map.json; make one with `kadian map` first.", f"{root} 里没有 map.json，先用 `kadian map` 生成。"))

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(root), **k)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("Accept-Ranges", "bytes")
            super().end_headers()

        def send_head(self):
            if self.path.split("?", 1)[0] == "/marks.json" and not (root / "marks.json").is_file():
                body = b"[]"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                import io

                return io.BytesIO(body)
            # byte ranges, so the browser can seek inside the video
            rng = self.headers.get("Range", "")
            path = self.translate_path(self.path)
            if not rng.startswith("bytes=") or not os.path.isfile(path):
                return super().send_head()
            size = os.path.getsize(path)
            try:
                a, _, b = rng[6:].split(",")[0].strip().partition("-")
                if a:
                    start, end = int(a), int(b) if b else size - 1
                else:
                    start, end = max(0, size - int(b)), size - 1
            except ValueError:
                return super().send_head()
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return None
            end = min(end, size - 1)
            f = open(path, "rb")
            f.seek(start)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            self._remaining = end - start + 1
            return f

        def copyfile(self, source, outputfile):
            n = getattr(self, "_remaining", None)
            if n is None:
                return super().copyfile(source, outputfile)
            self._remaining = None
            while n > 0:
                buf = source.read(min(65536, n))
                if not buf:
                    break
                outputfile.write(buf)
                n -= len(buf)

        def do_POST(self):  # noqa: N802
            if self.path.split("?", 1)[0] != "/marks":
                self.send_error(404)
                return
            n = int(self.headers.get("content-length", 0) or 0)
            if n > MAX_BODY:
                self.send_error(413)
                return
            try:
                marks = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(marks, list):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                self.send_error(400)
                return
            tmp = root / "marks.json.tmp"
            tmp.write_text(json.dumps(marks, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, root / "marks.json")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(tr(f"beat map: {url}  (folder {root}; marks are saved to marks.json there; Ctrl+C to stop)",
             f"卡点地图：{url}  （目录 {root}；页面上的标记存进这里的 marks.json；Ctrl+C 停止）"), flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
