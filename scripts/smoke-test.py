import json
import re
import sys
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen


METRIC = "coursework_http_requests_total"
QUERY = f'{METRIC}{{namespace="monitoring",app="coursework-demo"}}'
RULE = "CourseworkHighHttp5xxRate"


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


def wait_for_incident(journal, status, seconds):
    attributes = f'data-rule="{RULE}" data-status="{status}"'
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        page = read(journal + "/")
        if page.count(attributes) == 1:
            return page
        if page.count(attributes) > 1:
            raise RuntimeError(f"В журнале появились дубли со статусом «{status}»")
        time.sleep(3)
    raise RuntimeError(f"Инцидент {RULE} не перешёл в статус «{status}» за {seconds} с")


def check_incident(service, prometheus, journal):
    started = time.monotonic()
    for _ in range(2):
        try:
            with urlopen(Request(service + "/", data=b""), timeout=5) as response:
                raise RuntimeError(f"Ожидался ответ 501, получен {response.status}")
        except HTTPError as error:
            with error:
                if error.code != 501:
                    raise
    page = wait_for_incident(journal, "Новый", 180)
    detected = time.monotonic() - started
    query = 'up{namespace="monitoring",app="coursework-demo"}'
    result = json.loads(read(prometheus + "/api/v1/query?" + urlencode({"query": query})))
    if not any(float(item["value"][1]) == 1 for item in result["data"]["result"]):
        raise RuntimeError("Во время инцидента Prometheus не видит доступную цель")

    card = re.search(
        f'<article data-rule="{RULE}" data-status="Новый">(.*?)</article>', page, re.DOTALL
    )
    action = re.search(r'action="(/incidents/[0-9]+/ack)"', card[1])
    incident_id = action[1].split("/")[2]
    with urlopen(Request(journal + action[1], data=b"", headers={"Origin": journal}), timeout=5):
        pass
    wait_for_incident(journal, "В работе", 15)
    print(f"Цель доступна при HTTP 5xx; карточка № {incident_id}, обнаружение за {detected:.1f} с", flush=True)

    recovery_started = time.monotonic()
    for _ in range(60):
        read(service + "/")
    closed = wait_for_incident(journal, "Восстановлено", 360)
    if f"Восстановлено · № {incident_id}" not in closed:
        raise RuntimeError("Восстановление не связано с исходной карточкой")
    print(f"Карточка № {incident_id} закрыта через {time.monotonic() - recovery_started:.1f} с", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
    if len(sys.argv) == 4:
        check_incident(*sys.argv[1:])
