"""Backups are copied to a bucket once each, and a failed copy is tried again."""

import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

SCRIPT = Path(__file__).parent.parent / "infrastructure/production/copy-away.sh"


def test_each_backup_is_copied_once(tmp_path):
    got, refuse = [], {"platform-20270102T0200.tar.age"}

    class Bucket(BaseHTTPRequestHandler):
        def do_PUT(self):
            name = self.path.removeprefix("/secret/o/")
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(403 if name in refuse else 200)
            self.end_headers()
            if name not in refuse:
                got.append((name, body))

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Bucket)
    Thread(target=server.serve_forever, daemon=True).start()
    link = tmp_path / "link"
    link.write_text(f"http://127.0.0.1:{server.server_port}/secret/o/\n")
    folder = tmp_path / "backups"
    folder.mkdir()

    def copy():
        return subprocess.run(["sh", SCRIPT, folder, link], check=False, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})

    assert copy().returncode == 1  # no backup is a fault, not a success
    for day in "12":
        (folder / f"platform-2027010{day}T0200.tar.age").write_bytes(b"backup " + day.encode())
    first = copy()
    assert first.returncode == 1 and "Could not copy platform-20270102T0200" in first.stderr
    assert "secret" not in first.stdout + first.stderr
    refuse.clear()
    assert copy().returncode == 0
    assert copy().stdout == ""
    assert got == [(f"platform-2027010{d}T0200.tar.age", b"backup " + d.encode()) for d in "12"]

    link.write_text("http://example.com/o/")
    assert copy().returncode == 2  # never without encryption
    server.shutdown()
