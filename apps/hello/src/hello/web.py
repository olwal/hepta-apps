"""Serve the hello-hepta page on localhost and open it.

    uv run hello-web                       # http://127.0.0.1:8766/
    uv run hello-web --port 8000 --no-browser

The page talks to the board itself (its HTTP API, CORS is open); this only hands out
the files in static/. It listens on 127.0.0.1 only. The page also works opened straight
from disk (static/index.html), as it uses a plain script and no fetch of its own files.
"""

import argparse
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

STATIC = files("hello").joinpath("static")


class Handler(SimpleHTTPRequestHandler):
    # Explicit types: on Windows the registry can map .js to text/plain.
    extensions_map = {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        "": "application/octet-stream",
    }

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # edits show up on reload
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="hello-web", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser")
    args = ap.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(STATIC)))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"serving {url}  (Ctrl-C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
