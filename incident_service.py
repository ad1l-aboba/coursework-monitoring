import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Время должно содержать часовой пояс")
    return utc_text(parsed)


def parse_alerts(payload):
    if payload["version"] != "4" or not isinstance(payload["alerts"], list) or not payload["alerts"]:
        raise ValueError("Ожидается непустой пакет Alertmanager версии 4")
    records = []
    received_at = utc_text(datetime.now(timezone.utc))
    for alert in payload["alerts"]:
        status = alert["status"]
        if status not in ("firing", "resolved"):
            raise ValueError("Неизвестный статус оповещения")
        fingerprint = alert["fingerprint"]
        name = alert["labels"]["alertname"]
        severity = alert["labels"].get("severity", "")
        summary = alert["annotations"].get("summary", name)
        if not all(isinstance(value, str) for value in (fingerprint, name, severity, summary)):
            raise ValueError("Некорректные поля оповещения")
        if not fingerprint.strip() or not name.strip():
            raise ValueError("Отсутствует идентификатор или имя правила")
        started_at = parse_timestamp(alert["startsAt"])
        resolved_at = parse_timestamp(alert["endsAt"]) if status == "resolved" else None
        if resolved_at is not None and resolved_at < started_at:
            raise ValueError("Оповещение снято раньше своего начала")
        first_received_at = received_at if status == "firing" else None
        records.append((fingerprint, started_at, name, severity, summary, first_received_at, resolved_at))
    return records


def save_alerts(db, records):
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executemany(
            """
            INSERT INTO incidents (
                fingerprint, started_at, name, severity, summary, first_received_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (fingerprint, started_at) DO UPDATE SET
                resolved_at = excluded.resolved_at
            WHERE incidents.resolved_at IS NULL AND excluded.resolved_at IS NOT NULL
            """,
            records,
        )


def list_incidents(db):
    with closing(sqlite3.connect(db)) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(
            "SELECT * FROM incidents ORDER BY resolved_at IS NOT NULL, started_at DESC, id DESC"
        ).fetchall()


def acknowledge(db, incident_id):
    with closing(sqlite3.connect(db)) as connection, connection:
        updated = connection.execute(
            """
            UPDATE incidents SET acknowledged_at = COALESCE(acknowledged_at, ?)
            WHERE id = ? AND resolved_at IS NULL
            """,
            (utc_text(datetime.now(timezone.utc)), incident_id),
        )
        if updated.rowcount:
            return 303
        exists = connection.execute("SELECT 1 FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return 409 if exists else 404


def display_time(value):
    if value is None:
        return "—"
    return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M:%S UTC")


def render_card(row, grafana_url):
    status = "Восстановлено"
    duration = ""
    action = ""
    if row["resolved_at"]:
        elapsed = datetime.fromisoformat(row["resolved_at"]) - datetime.fromisoformat(row["started_at"])
        duration = f"<div><dt>Длительность оповещения</dt><dd>{int(elapsed.total_seconds())} с</dd></div>"
    else:
        status = "В работе" if row["acknowledged_at"] else "Новый"
        if not row["acknowledged_at"]:
            action = (
                f'<form method="post" action="/incidents/{row["id"]}/ack">'
                "<button>Взять в работу</button></form>"
            )
    link = f'<a href="{escape(grafana_url, quote=True)}">Открыть Grafana</a>' if grafana_url else ""
    return f"""
        <article data-rule="{escape(row['name'], quote=True)}" data-status="{status}">
          <p class="status">{status} · № {row['id']}</p>
          <h3>{escape(row['summary'])}</h3>
          <p class="meta">{escape(row['name'])} · {escape(row['severity'] or 'Без приоритета')}</p>
          <dl>
            <div><dt>Начало оповещения</dt><dd>{display_time(row['started_at'])}</dd></div>
            <div><dt>Первый сигнал в журнале</dt><dd>{display_time(row['first_received_at'])}</dd></div>
            <div><dt>Взят в работу</dt><dd>{display_time(row['acknowledged_at'])}</dd></div>
            <div><dt>Снятие оповещения</dt><dd>{display_time(row['resolved_at'])}</dd></div>
            {duration}
          </dl>
          {action} {link}
        </article>
    """


def render_page(incidents, grafana_url):
    active = []
    closed = []
    for row in incidents:
        group = closed if row["resolved_at"] else active
        group.append(render_card(row, grafana_url))
    return f"""<!doctype html>
    <html lang="ru"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Журнал инцидентов</title>
    <style>
      body {{ margin: 0; font: 1rem/1.55 system-ui, sans-serif; color: #192d2c; background: #eff5f3; }}
      main {{ max-width: 58rem; margin: 3rem auto; padding: 0 1.2rem; }}
      h1 {{ margin: .3rem 0; font-size: clamp(2rem, 5vw, 3.5rem); line-height: 1.1; }}
      section {{ margin: 2.5rem 0; }}
      article {{ padding: 1.3rem; margin: .8rem 0; background: white; border: 1px solid #adc2bd;
                 border-radius: .7rem; overflow-wrap: anywhere; }}
      .status {{ color: #00574b; font-weight: 700; margin-top: 0; }}
      .meta {{ color: #405750; }}
      dl {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr)); }}
      dt {{ font-weight: 600; }}
      dd {{ margin: 0 0 .45rem; font-variant-numeric: tabular-nums; }}
      form {{ display: inline-block; margin: 0 1rem .5rem 0; }}
      button {{ color: white; background: #00574b; cursor: pointer; border: 0; border-radius: .35rem;
                padding: .65rem .9rem; font: inherit; }}
      a {{ color: #00574b; }}
    </style></head><body><main>
    <header><p>Мониторинг серверов · курсовой проект № 11</p>
    <h1>Журнал инцидентов</h1>
    <p>Проверьте активные оповещения и историю восстановления. Время указано в UTC.</p></header>
    <section><h2>Активные ({len(active)})</h2>
    {''.join(active) or '<p>Нет активных инцидентов.</p>'}</section>
    <section><h2>История ({len(closed)})</h2>
    {''.join(closed) or '<p>Пока нет закрытых инцидентов.</p>'}</section>
    </main></body></html>"""


class IncidentHandler(BaseHTTPRequestHandler):
    def respond(self, status, body="", content_type="text/plain; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        if status == 303:
            self.send_header("Location", "/")
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def operator_host(self):
        host = self.headers.get("Host", "")
        return host if re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", host) else ""

    def do_GET(self):
        if self.path == "/health":
            self.respond(200, "OK")
        elif self.path != "/":
            self.respond(404, "Страница не найдена")
        elif not self.operator_host():
            self.respond(403, "Используйте локальный адрес журнала")
        else:
            try:
                incidents = list_incidents(self.server.db)
            except sqlite3.Error:
                self.respond(503, "Хранилище временно недоступно")
                return
            self.respond(200, render_page(incidents, self.server.grafana_url), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path == "/webhook":
            self.receive_alerts()
            return
        match = re.fullmatch(r"/incidents/([1-9][0-9]{0,17})/ack", self.path)
        if not match:
            self.respond(404, "Страница не найдена")
        elif not self.operator_host() or self.headers.get("Origin") != f"http://{self.operator_host()}":
            self.respond(403, "Действие доступно только со страницы журнала")
        else:
            try:
                status = acknowledge(self.server.db, int(match[1]))
            except sqlite3.Error:
                self.respond(503, "Хранилище временно недоступно")
                return
            message = {303: "", 404: "Инцидент не найден", 409: "Инцидент уже закрыт"}
            self.respond(status, message[status])

    def receive_alerts(self):
        if self.headers.get_content_type() != "application/json":
            self.respond(415, "Ожидается application/json")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1_048_576:
                raise ValueError("Некорректный размер пакета")
            records = parse_alerts(json.loads(self.rfile.read(length)))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            self.respond(400, "Некорректное оповещение Alertmanager")
            return
        try:
            save_alerts(self.server.db, records)
        except sqlite3.Error:
            self.respond(503, "Хранилище временно недоступно")
            return
        self.respond(204)


def create_server(host, port, db, grafana_url):
    if grafana_url:
        parsed_url = urlsplit(grafana_url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
            raise ValueError("Для Grafana требуется абсолютная HTTP(S)-ссылка")
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                started_at TEXT NOT NULL,
                name TEXT NOT NULL,
                severity TEXT NOT NULL,
                summary TEXT NOT NULL,
                first_received_at TEXT,
                acknowledged_at TEXT,
                resolved_at TEXT,
                UNIQUE (fingerprint, started_at)
            )
            """
        )
    server = ThreadingHTTPServer((host, port), IncidentHandler)
    server.db = db
    server.grafana_url = grafana_url
    return server


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Использование: python incident_service.py ПУТЬ_К_БАЗЕ")
    with create_server(
        os.environ.get("INCIDENT_HOST", "127.0.0.1"),
        int(os.environ.get("INCIDENT_PORT", "18082")),
        sys.argv[1],
        os.environ.get("GRAFANA_URL", ""),
    ) as journal:
        journal.serve_forever()
