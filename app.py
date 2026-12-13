"""Склад запчастей. Два управляемых сбоя доступны только с хоста."""
import json
import signal
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

slow = False
stock = {"item": "SSD", "available": 12}


def simulate_hang(signum, frame):
    global slow
    slow = True  # Новый процесс снова стартует с False.


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if slow:
            time.sleep(8)
        if Path("/control/unavailable").exists():
            code, data = 503, {"status": "unavailable"}
        elif self.path == "/health":
            code, data = 200, {"service": "stock07", "status": "ok"}
        elif self.path == "/stock":
            code, data = 200, stock
        else:
            code, data = 404, {"error": "unknown route"}
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass  # Клиент уже прервал долгий запрос.

    def log_message(self, fmt, *args):
        if self.path != "/health":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    signal.signal(signal.SIGUSR1, simulate_hang)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
