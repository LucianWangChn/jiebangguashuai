"""Local CORS forward proxy for the Product Agent web prototype.

Binds 127.0.0.1 ONLY. Forwards every request to the configured upstream
Product Agent and injects permissive CORS headers so a local browser page
(file:// or http://127.0.0.1:*) can call the four-interface HTTP MVP
(POST /api/v1/requests, POST /api/v1/authorizations,
 GET /api/v1/tasks?request_id=..., GET /api/v1/snapshot?device_id=...).

This is a LOCAL DEV HELPER only. It is not part of the product chain, adds
no business logic, and must never be exposed beyond loopback.

Usage:
    python cors_proxy.py --listen-port 8791 --upstream http://127.0.0.1:8790
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request as urlrequest


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    upstream = "http://127.0.0.1:8790"

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept")
        self.send_header("Access-Control-Max-Age", "600")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _forward(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {}
        for name in ("Authorization", "Content-Type", "Accept"):
            value = self.headers.get(name)
            if value:
                headers[name] = value
        req = urlrequest.Request(self.upstream + self.path, data=body, headers=headers, method=self.command)
        try:
            with urlrequest.urlopen(req, timeout=30) as resp:
                data = resp.read()
                self.send_response(resp.status)
                self._cors()
                self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except urlrequest.HTTPError as exc:
            data = exc.read()
            self.send_response(exc.code)
            self._cors()
            self.send_header("Content-Type", exc.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as exc:  # upstream unreachable etc.
            msg = json.dumps({"ok": False, "error": "proxy upstream failure: " + str(exc)}).encode()
            self.send_response(502)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

    def do_GET(self) -> None:  # noqa: N802
        self._forward()

    def do_POST(self) -> None:  # noqa: N802
        self._forward()

    def log_message(self, fmt, *args) -> None:  # quiet
        pass


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen-port", type=int, default=8791)
    parser.add_argument("--upstream", default="http://127.0.0.1:8790")
    args = parser.parse_args()
    ProxyHandler.upstream = args.upstream
    server = ThreadingHTTPServer(("127.0.0.1", args.listen_port), ProxyHandler)
    print("cors proxy listening on http://127.0.0.1:{} -> {}".format(args.listen_port, args.upstream), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
