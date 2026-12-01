#!/usr/bin/env python3
"""
Static server for the frontend during development.

Deliberately separate from the API. backend/api/app.py mounts no static files
and exposes no route that takes a path -- that is part of how "this service
never serves audio" is kept structurally true rather than merely intended.
Serving the UI from the same process would put a file-serving route into the
one component that must not have one.

    python frontend/serve.py          # http://127.0.0.1:5173
"""
import functools
import http.server
import pathlib
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
root = pathlib.Path(__file__).resolve().parent

# The one non-frontend file the page needs: the original project's crowd-noise
# recording, for the "crowd noise" degradation. Served from where it lives in
# matlab_reference/ rather than copied, since that folder is the checksummed
# reference and audio is never duplicated into the repository. It is noise,
# not music -- the API still serves no audio of any kind.
CROWD = root.parent / "matlab_reference" / "crowd_noise.mp3"


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        # In development the API is a separate process on port 8000; the
        # committed config.js says "same origin", which is right only when
        # deployed. Answer it here instead of editing the file.
        if self.path.split("?", 1)[0] == "/config.js":
            body = b"window.API_BASE = 'http://127.0.0.1:8000';\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def translate_path(self, path):
        if path.split("?", 1)[0] == "/assets/crowd_noise.mp3":
            return str(CROWD)
        return super().translate_path(path)

    def end_headers(self):
        # Development server: make the browser revalidate every file, so an
        # edited app.js is picked up on a plain reload instead of the browser
        # running a cached old copy next to new HTML.
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


handler = functools.partial(Handler, directory=str(root))
print(f"Frontend  -> http://127.0.0.1:{PORT}")
print("Expecting API at http://127.0.0.1:8000 (uvicorn backend.api.app:app)")
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()
