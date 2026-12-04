from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address):
        self.request_count = 0
        self.response_counts = {f"{number}xx": 0 for number in range(1, 6)}
        self.counter_lock = Lock()
        super().__init__(address, DemoHandler)


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            with self.server.counter_lock:
                self.server.request_count += 1
            self.respond(200, b'{"message":"Monitoring demo"}\n')
        elif path == "/health":
            self.respond(200, b'{"status":"ok"}\n')
        elif path == "/metrics":
            with self.server.counter_lock:
                count = self.server.request_count
                response_counts = self.server.response_counts.copy()
            statuses = "".join(
                f'coursework_http_responses_total{{status_class="{status}"}} {total}\n'
                for status, total in response_counts.items()
            )
            body = (
                "# HELP coursework_http_requests_total Successful requests to the demo route.\n"
                "# TYPE coursework_http_requests_total counter\n"
                f"coursework_http_requests_total {count}\n"
                "# HELP coursework_http_responses_total HTTP responses except metrics and health checks.\n"
                "# TYPE coursework_http_responses_total counter\n"
                f"{statuses}"
            ).encode()
            self.respond(200, body, "text/plain; version=0.0.4; charset=utf-8")
        else:
            self.respond(404, b'{"error":"not found"}\n')

    def log_request(self, code="-", size="-"):
        # Этот метод вызывается и для ответов, которые HTTP-сервер формирует сам.
        if isinstance(code, int) and 100 <= code <= 599:
            path = getattr(self, "path", "").split("?", 1)[0]
            if path not in ("/health", "/metrics"):
                with self.server.counter_lock:
                    self.server.response_counts[f"{code // 100}xx"] += 1
        super().log_request(code, size)

    def respond(self, status, body, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def create_server(host, port):
    return DemoServer((host, port))


if __name__ == "__main__":
    with create_server("0.0.0.0", 8080) as server:
        server.serve_forever()
