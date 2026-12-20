# AI in Practice Hub | https://aiinpracticehub.com
"""A local stand-in for an OpenAI-compatible chat server. Tests only."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StandIn:
    def __init__(self, script=None):
        self.script = list(script or ["ok"])
        self.requests = []
        self._index = 0
        self._lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _handler(self):
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                try:
                    body = json.loads(raw.decode("utf-8"))
                except json.JSONDecodeError:
                    body = {"raw": raw.decode("utf-8", "replace")}
                with parent._lock:
                    action = "ok"
                    if parent._index < len(parent.script):
                        action = parent.script[parent._index]
                        parent._index += 1
                    parent.requests.append(
                        {
                            "path": self.path,
                            "body": body,
                            "authorization": self.headers.get("Authorization", ""),
                            "action": action,
                        }
                    )
                if action == "500":
                    payload = parent._echo(self)
                    data = json.dumps({"error": payload}).encode("utf-8")
                    self.send_response(500)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "429":
                    data = b'{"error":"busy"}'
                    self.send_response(429)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "403":
                    data = b'{"error":{"message":"forbidden"}}'
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "400":
                    auth = self.headers.get("Authorization", "")
                    payload = {
                        "error": {
                            "message": "E400MARKER API key not valid",
                            "status": "API_KEY_INVALID",
                            "authorization": auth,
                        }
                    }
                    data = json.dumps(payload).encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "401leak":
                    auth = self.headers.get("Authorization", "")
                    payload = {
                        "error": {
                            "message": "bad "
                            + auth
                            + " fixt****9f3c LEAKMARKER"
                        }
                    }
                    data = json.dumps(payload).encode("utf-8")
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "drop":
                    self.close_connection = True
                    return
                if action in {"401", "rejected"}:
                    data = b'{"error":{"message":"Incorrect API key provided","type":"invalid_request_error"}}'
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if action == "timeout":
                    # Longer than the helper's test timeout, so the client fails and the kernel stays up.
                    time.sleep(3)
                    return
                data = json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": "The context does not contain the answer."
                                }
                            }
                        ]
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, fmt, *args):
                return

        return Handler

    @staticmethod
    def _echo(handler):
        return "echo " + handler.headers.get("Authorization", "")

    @property
    def url(self):
        host, port = self.server.server_address
        return "http://" + host + ":" + str(port) + "/v1"

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.server.shutdown()
        self.server.server_close()
