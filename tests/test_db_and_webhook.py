"""Tests for SQLite WAL initialization, migrations, Webhook auth/idempotency, and HTTP API."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from export_crm.db import (
    add_timeline_event,
    create_lead,
    get_connection,
    get_lead,
    init_db,
    list_products,
    upsert_product,
)
from export_crm.demo_data import seed_demo_data
from export_crm.server import create_server


class TestDatabaseAndWebhook(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["EXPORT_CRM_QUIET"] = "1"
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test_crm.sqlite3")
        self.fixed_now = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
        init_db(self.db_path, now=self.fixed_now)

        conn = get_connection(self.db_path)
        try:
            seed_demo_data(conn, now=self.fixed_now)
        finally:
            conn.close()

        self.token = "test-webhook-secret-999"
        self.server = create_server(
            host="127.0.0.1",
            port=0,
            db_path=self.db_path,
            webhook_token=self.token,
            now_provider=lambda: self.fixed_now,
        )
        self.port = self.server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: object = None,
        headers: dict = None,
    ):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8")
            return err.code, json.loads(raw) if raw else {}

    def test_db_wal_and_migrations_idempotent(self) -> None:
        init_db(self.db_path, now=self.fixed_now)
        conn = get_connection(self.db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
            versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()]
            self.assertEqual(versions, [1])
            self.assertEqual(len(list_products(conn)), 3)
        finally:
            conn.close()

    def test_webhook_rejects_missing_or_wrong_token(self) -> None:
        payload = {"email": "buyer@nordic.example.com", "message": "Need 100 pcs SOL-LIGHT-60W"}
        status_missing, _ = self._request("POST", "/api/webhook/inquiry", body=payload)
        self.assertEqual(status_missing, 401)

        status_wrong, _ = self._request(
            "POST",
            "/api/webhook/inquiry",
            body=payload,
            headers={"X-Webhook-Token": "wrong-token"},
        )
        self.assertEqual(status_wrong, 401)

    def test_webhook_creates_parses_and_deduplicates_within_window(self) -> None:
        payload = {
            "name": "Ingrid Holm",
            "company": "Fjord Solar AS",
            "email": "ingrid@fjordsolar.example.com",
            "country": "Norway",
            "message": "Interested in 80 pcs SOL-LIGHT-60W CIF Oslo, IP66 required.",
        }
        headers = {"X-Webhook-Token": self.token}

        status1, data1 = self._request("POST", "/api/webhook/inquiry", body=payload, headers=headers)
        self.assertEqual(status1, 201)
        self.assertFalse(data1["deduplicated"])
        lead = data1["lead"]
        self.assertEqual(lead["product_sku"], "SOL-LIGHT-60W")
        self.assertEqual(lead["incoterm"], "CIF")
        self.assertEqual(lead["destination_port"], "Oslo")
        self.assertEqual(lead["timezone"], "Europe/Oslo")
        self.assertIn("missing_target_delivery", lead["missing_specs"])

        # Same payload 2 hours later -> deduplicated
        self.fixed_now = self.fixed_now + timedelta(hours=2)
        status2, data2 = self._request("POST", "/api/webhook/inquiry", body=payload, headers=headers)
        self.assertEqual(status2, 200)
        self.assertTrue(data2["deduplicated"])
        self.assertEqual(data2["lead"]["id"], lead["id"])

        # Same payload 26 hours later (outside 24h dedupe window) -> creates new record
        self.fixed_now = self.fixed_now + timedelta(hours=26)
        status3, data3 = self._request("POST", "/api/webhook/inquiry", body=payload, headers=headers)
        self.assertEqual(status3, 201)
        self.assertFalse(data3["deduplicated"])
        self.assertNotEqual(data3["lead"]["id"], lead["id"])

    def test_mark_followed_up_resets_silence_and_advances_stage(self) -> None:
        # Lead #1 is seeded as 'new' and 29h silent
        status, before = self._request("GET", "/api/leads/1")
        self.assertEqual(status, 200)
        self.assertEqual(before["lead"]["stage"], "new")
        self.assertEqual(before["lead"]["radar_bucket"], "overdue_first_reply")

        status_m, after = self._request(
            "POST",
            "/api/leads/1/mark-followed-up",
            body={"channel": "email", "summary": "Sent first grounded reply", "remind_in_days": 3},
        )
        self.assertEqual(status_m, 200)
        updated = after["lead"]
        self.assertEqual(updated["stage"], "clarifying")
        self.assertEqual(updated["radar_bucket"], "on_track")
        self.assertEqual(updated["silence_hours"], 0.0)
        self.assertEqual(updated["next_follow_up_at"], "2027-01-02T10:00:00Z")
        self.assertGreaterEqual(len(updated["timeline"]), 2)

    def test_product_upsert_and_quick_quote_log(self) -> None:
        conn = get_connection(self.db_path)
        try:
            prod = upsert_product(
                conn,
                {
                    "sku": "TEST-SKU-01",
                    "name": "Modular Partition Wall",
                    "moq": "20 sets",
                    "lead_time_days": "14 days",
                    "incoterms_supported": "EXW, FOB",
                },
                now=self.fixed_now,
            )
            self.assertEqual(prod["sku"], "TEST-SKU-01")

            lead = create_lead(conn, {"buyer_name": "Test Buyer", "stage": "clarifying"}, now=self.fixed_now)
            _, updated = add_timeline_event(
                conn,
                lead_id=lead["id"],
                event_type="quote_sent",
                summary="Sent formal FOB quote",
                quote_amount=12500,
                quote_currency="USD",
                now=self.fixed_now,
            )
            self.assertEqual(updated["stage"], "quoted")
            self.assertEqual(updated["quote_amount"], 12500.0)
            reloaded = get_lead(conn, lead["id"], include_timeline=True)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded["stage"], "quoted")
        finally:
            conn.close()

    def test_security_headers_and_static_path_traversal_blocked(self) -> None:
        req = urllib.request.Request(f"{self.base_url}/api/health", method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

        status_trav, _ = self._request("GET", "/../crm.py")
        self.assertIn(status_trav, (403, 404))


if __name__ == "__main__":
    unittest.main()
