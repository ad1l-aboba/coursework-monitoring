import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from demo_service import create_server


class DemoServiceTest(unittest.TestCase):
    def setUp(self):
        self.server = create_server("127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def request(self, path):
        return urlopen(self.base + path, timeout=3)

    def counter(self):
        with self.request("/metrics") as response:
            self.assertEqual(response.headers.get_content_type(), "text/plain")
            metric = response.read().decode().splitlines()
        self.assertIn("# TYPE coursework_http_requests_total counter", metric)
        return int(next(line.split()[1] for line in metric if line.startswith("coursework_http_requests_total ")))

    def test_only_demo_requests_increment_counter(self):
        self.assertEqual(self.counter(), 0)
        with self.request("/health") as response:
            self.assertEqual(response.status, 200)
        self.assertEqual(self.counter(), 0)

        for _ in range(3):
            with self.request("/") as response:
                self.assertEqual(response.status, 200)

        self.assertEqual(self.counter(), 3)
        self.assertEqual(self.counter(), 3)

    def test_unknown_path_returns_404(self):
        with self.assertRaises(HTTPError) as error:
            self.request("/unknown")
        with error.exception as response:
            self.assertEqual(response.code, 404)
        self.assertEqual(self.counter(), 0)

    def test_status_counts_exclude_health_and_metrics(self):
        with self.request("/") as response:
            self.assertEqual(response.status, 200)
        with self.request("/health") as response:
            self.assertEqual(response.status, 200)
        with self.assertRaises(HTTPError) as error:
            self.request("/unknown")
        with error.exception as response:
            self.assertEqual(response.code, 404)
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(self.base + "/", method="POST"), timeout=3)
        with error.exception as response:
            self.assertEqual(response.code, 501)

        with self.request("/metrics") as response:
            lines = response.read().decode().splitlines()
        for status_class in ("2xx", "4xx", "5xx"):
            self.assertIn(f'coursework_http_responses_total{{status_class="{status_class}"}} 1', lines)
        self.assertEqual(self.counter(), 1)
