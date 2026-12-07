"""Serve the browser version on localhost and open it.

    uv run quakes-web                      # http://127.0.0.1:8765/
    uv run quakes-web --board 192.168.1.42 --port 8000 --no-browser

The page itself fetches the USGS feed and drives the board over its HTTP API; this
server only hands out the static files, the plate polygons and the mapping tables (so
the JavaScript has no copy of mapping.py). It listens on 127.0.0.1 only.

Why a server rather than opening index.html as a file: browsers block ES modules and
fetch() from file:// pages, and an http://localhost page may call LAN devices like
http://hepta.local, where a page on a public https host would be blocked.
"""

import argparse
import json
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import urlencode

from quakes import mapping, usgs

STATIC = files("quakes").joinpath("static")
PLATES = files("quakes").joinpath("data/pb2002_plates.json")


def groups_json() -> bytes:
    return json.dumps(
        {
            "groups": [{"label": lab, "name": name, "codes": sorted(codes)} for lab, name, codes in mapping.GROUPS],
            "level_min": mapping.LEVEL_MIN,
            "level_max": mapping.LEVEL_MAX,
            "mag_max": mapping.MAG_MAX,
            "duration_min_s": mapping.DURATION_MIN_S,
            "duration_max_s": mapping.DURATION_MAX_S,
            "feed_floor": usgs.FEED_FLOOR,
        }
    ).encode()


class Handler(SimpleHTTPRequestHandler):
    # Explicit types: on Windows, mimetypes reads the registry, which can map .js to
    # text/plain, and browsers refuse to run a module served that way.
    extensions_map = {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".json": "application/json",
        ".css": "text/css",
        "": "application/octet-stream",
    }

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/groups.json":
            return self._send(groups_json(), "application/json")
        if path == "/plates.json":
            return self._send(PLATES.read_bytes(), "application/json")
        return super().do_GET()

    def _send(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # edits show up on reload
        super().end_headers()

    def log_message(self, fmt, *args):
        pass  # quiet; errors still show via log_error

    def log_error(self, fmt, *args):
        super().log_message(fmt, *args)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="quakes-web", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--board", help="board hostname or IP to connect to (default: the page remembers; hepta.local)")
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser")
    args = ap.parse_args(argv)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(STATIC)))
    url = f"http://127.0.0.1:{args.port}/"
    if args.board:
        url += "?" + urlencode({"board": args.board})
    print(f"serving {url}  (Ctrl-C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
