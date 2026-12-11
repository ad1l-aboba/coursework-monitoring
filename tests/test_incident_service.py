import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import incident_service


def alert(status="firing", start="2026-12-11T07:00:00Z", fingerprint="abcd"):
    return {
        "status": status,
        "fingerprint": fingerprint,
        "startsAt": start,
        "endsAt": "2026-12-11T07:04:00Z",
        "labels": {"alertname": "CourseworkHighHttp5xxRate", "severity": "critical"},
        "annotations": {"summary": "Ошибки 5xx <demo>"},
    }


class IncidentServiceTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "incidents.sqlite3"
        server = incident_service.create_server("127.0.0.1", 0, self.db, "http://localhost:8080")
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def request(self, path, data=None, headers=None):
        request = Request(self.url + path, data=data, headers=headers or {})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.read().decode()

    def send(self, *alerts):
        return self.request(
            "/webhook",
            json.dumps({"version": "4", "status": "firing", "alerts": alerts}).encode(),
            {"Content-Type": "application/json"},
        )[0]

    def ack(self, incident_id):
        return self.request(f"/incidents/{incident_id}/ack", b"", {"Origin": self.url})[0]

    def rows(self):
        return incident_service.list_incidents(self.db)

    def test_lifecycle_is_idempotent_and_persisted(self):
        self.assertEqual(self.send(alert()), 204)
        self.assertEqual(self.send(alert(start="2026-12-11T12:00:00+05:00")), 204)
        incident = self.rows()[0]
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.ack(incident["id"]), 200)
        first_ack = self.rows()[0]["acknowledged_at"]
        self.assertIsNotNone(first_ack)
        self.assertEqual(self.ack(incident["id"]), 200)
        self.assertEqual(self.rows()[0]["acknowledged_at"], first_ack)
        self.assertEqual(self.send(alert("resolved")), 204)
        self.assertEqual(self.send(alert()), 204)
        self.assertEqual(self.ack(incident["id"]), 409)
        self.assertEqual(self.rows()[0]["resolved_at"], "2026-12-11T07:04:00.000000Z")
        self.assertEqual(self.send(alert(start="2026-12-11T07:10:00Z")), 204)
        self.assertEqual(len(self.rows()), 2)
        with incident_service.create_server("127.0.0.1", 0, self.db, "") as restarted:
            self.assertEqual(len(incident_service.list_incidents(restarted.db)), 2)

    def test_batch_with_mixed_status_and_resolution_delivered_first(self):
        self.assertEqual(self.send(alert("resolved"), alert(fingerprint="ef01")), 204)
        self.assertEqual(self.send(alert()), 204)
        rows = {row["fingerprint"]: row for row in self.rows()}
        self.assertIsNotNone(rows["abcd"]["resolved_at"])
        self.assertIsNone(rows["ef01"]["resolved_at"])
        self.assertIsNone(rows["abcd"]["first_received_at"])

    def test_invalid_event_does_not_partially_write_a_batch(self):
        invalid = alert(fingerprint="bad")
        invalid["startsAt"] = "no date"
        self.assertEqual(self.send(alert(), invalid), 400)
        self.assertEqual(self.rows(), [])

    def test_storage_failure_rolls_back_the_batch(self):
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute(
                "CREATE TRIGGER reject BEFORE INSERT ON incidents WHEN NEW.fingerprint = 'ef01' "
                "BEGIN SELECT RAISE(ABORT, 'test'); END"
            )
        self.assertEqual(self.send(alert(), alert(fingerprint="ef01")), 503)
        self.assertEqual(self.rows(), [])

    def test_page_escapes_alert_text_and_rejects_cross_origin_ack(self):
        self.assertEqual(self.send(alert()), 204)
        _, page = self.request("/")
        self.assertIn("Ошибки 5xx &lt;demo&gt;", page)
        self.assertIn("Взять в работу", page)
        self.assertIn("http://localhost:8080", page)
        incident_id = self.rows()[0]["id"]
        self.assertEqual(
            self.request(f"/incidents/{incident_id}/ack", b"", {"Origin": "https://other.invalid"})[0],
            403,
        )
        self.assertIsNone(self.rows()[0]["acknowledged_at"])
