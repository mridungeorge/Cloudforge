"""A stand-in for the Messages API, for running the project with no account and no network.

It answers POST /v1/messages with a fixed text reply. Point the app at it with
APP_MODEL=live APP_MODEL_BASE_URL=http://localhost:8089 ANTHROPIC_API_KEY=lab
"""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 (the base class names it)
        length = int(self.headers.get("content-length", "0"))
        request = json.loads(self.rfile.read(length) or b"{}")
        body = json.dumps(
            {
                "id": "msg_lab",
                "type": "message",
                "role": "assistant",
                "model": request.get("model", "lab"),
                "content": [{"type": "text", "text": "[lab stub] reply"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        ).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8089), Handler).serve_forever()  # noqa: S104 (inside the lab only)
