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
import http.server
import functools
import pathlib
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
root = pathlib.Path(__file__).resolve().parent

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
print(f"Frontend  -> http://127.0.0.1:{PORT}")
print(f"Expecting API at http://127.0.0.1:8000 (uvicorn backend.api.app:app)")
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()
