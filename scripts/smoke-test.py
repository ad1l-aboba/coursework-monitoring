import json
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen


METRIC = "coursework_http_requests_total"
QUERY = f'{METRIC}{{namespace="monitoring",app="coursework-demo"}}'


def read(url):
    with urlopen(url, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f"{url}: HTTP {response.status}")
        return response.read().decode()


def service_count(service):
    for line in read(service + "/metrics").splitlines():
        if line.startswith(METRIC + " "):
            return int(line.split()[1])
    raise RuntimeError(f"В /metrics нет {METRIC}")


def wait_for_count(prometheus, expected):
    url = prometheus + "/api/v1/query?" + urlencode({"query": QUERY})
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        result = json.loads(read(url))["data"]["result"]
        if len(result) == 1 and float(result[0]["value"][1]) == expected:
            return
        time.sleep(3)
    raise RuntimeError(f"Prometheus не зафиксировал значение {expected}: {result}")


def main(service, prometheus):
    if json.loads(read(service + "/health")) != {"status": "ok"}:
        raise RuntimeError("Сервис не готов")
    before = service_count(service)
    wait_for_count(prometheus, before)
    print(f"Prometheus до проверки: {before}", flush=True)
    for _ in range(10):
        read(service + "/")
    expected = before + 10
    if service_count(service) != expected:
        raise RuntimeError("Счётчик сервиса не увеличился ровно на 10")
    wait_for_count(prometheus, expected)
    print(f"Prometheus после 10 запросов HTTP 200: {expected}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
