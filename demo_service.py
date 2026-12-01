from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address):
        self.request_count = 0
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
            body = (
                "# HELP coursework_http_requests_total Successful requests to the demo route.\n"
                "# TYPE coursework_http_requests_total counter\n"
                f"coursework_http_requests_total {count}\n"
            ).encode()
            self.respond(200, body, "text/plain; version=0.0.4; charset=utf-8")
        else:
            self.respond(404, b'{"error":"not found"}\n')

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
