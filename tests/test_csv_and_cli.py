"""Tests for CSV import/export roundtrip and end-to-end CLI subcommands."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

import crm
from export_crm.csv_io import export_leads_to_csv, import_leads_from_csv
from export_crm.db import get_connection, init_db, list_leads
from export_crm.radar import evaluate_lead_radar


class TestCsvAndCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "cli_test.sqlite3")
        self.fixed_now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_csv_import_bilingual_headers_and_export_roundtrip(self) -> None:
        init_db(self.db_path, now=self.fixed_now)
        csv_content = (
            "姓名,公司,邮箱,国家,产品,数量,贸易条款,询盘原文\n"
            "Elena Rossi,Milano Outdoor Srl,elena@milano.example.com,Italy,Aluminum Pergola 4x3m,10 sets,CIF,Need CIF Genoa quote by May\n"
            "Elena Rossi,Milano Outdoor Srl,elena@milano.example.com,Italy,Aluminum Pergola 4x3m,10 sets,CIF,Need CIF Genoa quote by May\n"
            "Lucas Meyer,Zurich Solar AG,lucas@zurichsolar.example.com,Switzerland,Solar Street Light 60W,60 pcs,FOB,Need CE and IP66 docs\n"
        )
        conn = get_connection(self.db_path)
        try:
            res = import_leads_from_csv(conn, csv_content, now=self.fixed_now)
            self.assertEqual(res["created_count"], 2)
            self.assertEqual(res["skipped_duplicates"], 1)
            self.assertEqual(res["error_count"], 0)

            leads = [evaluate_lead_radar(l, now=self.fixed_now) for l in list_leads(conn)]
            exported = export_leads_to_csv(leads, include_bom=True)
            self.assertTrue(exported.startswith("\ufeff"))
            rows = list(csv.DictReader(io.StringIO(exported.lstrip("\ufeff"))))
            self.assertEqual(len(rows), 2)
            names = {r["buyer_name"] for r in rows}
            self.assertEqual(names, {"Elena Rossi", "Lucas Meyer"})
        finally:
            conn.close()

    def test_cli_init_demo_radar_export_doctor(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = crm.main(["--db", self.db_path, "init", "--demo", "--now", "2026-12-30T12:00:00Z"])
        self.assertEqual(rc, 0)
        self.assertIn("SYNTHETIC DEMO", buf.getvalue())

        # Deterministic radar JSON output
        buf_radar = io.StringIO()
        with redirect_stdout(buf_radar):
            rc2 = crm.main(["--db", self.db_path, "radar", "--now", "2026-12-30T12:00:00Z", "--json"])
        self.assertEqual(rc2, 0)
        report = json.loads(buf_radar.getvalue())
        self.assertEqual(report["total_leads"], 8)
        self.assertEqual(report["rescue_count"], 6)
        self.assertEqual(report["bucket_counts"]["overdue_first_reply"], 2)
        self.assertEqual(report["bucket_counts"]["day3_quote_check"], 2)
        self.assertEqual(report["bucket_counts"]["day7_value_followup"], 1)
        self.assertEqual(report["bucket_counts"]["day14_keep_warm"], 1)

        # Export CSV to file
        out_csv = Path(self.tmp.name) / "out.csv"
        buf_exp = io.StringIO()
        with redirect_stdout(buf_exp):
            rc3 = crm.main(["--db", self.db_path, "export", "--format", "csv", "-o", str(out_csv)])
        self.assertEqual(rc3, 0)
        self.assertTrue(out_csv.exists())
        self.assertIn("Erik Lindqvist", out_csv.read_text(encoding="utf-8"))

        # Doctor self-check
        buf_doc = io.StringIO()
        with redirect_stdout(buf_doc):
            rc4 = crm.main(["--db", self.db_path, "doctor"])
        self.assertEqual(rc4, 0)
        doc = json.loads(buf_doc.getvalue())
        self.assertEqual(doc["journal_mode"].lower(), "wal")
        self.assertEqual(doc["products_count"], 3)
        self.assertEqual(doc["leads_count"], 8)

    def test_csv_export_neutralizes_formula_injection(self) -> None:
        leads = [
            {
                "id": 1,
                "buyer_name": "=cmd|' /C calc'!A0",
                "company": "+1+2",
                "email": "@SUM(1+1)",
                "whatsapp": "+46 555-0101",
                "country": "-2+3",
                "raw_inquiry": "  =HYPERLINK(\"https://evil.example\")",
                "quote_amount": 12500.5,
                "missing_specs": ["missing_incoterm"],
            }
        ]
        exported = export_leads_to_csv(leads)
        rows = list(csv.DictReader(io.StringIO(exported)))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["buyer_name"], "'=cmd|' /C calc'!A0")
        self.assertEqual(row["company"], "'+1+2")
        self.assertEqual(row["email"], "'@SUM(1+1)")
        self.assertEqual(row["whatsapp"], "'+46 555-0101")
        self.assertEqual(row["country"], "'-2+3")
        self.assertEqual(row["raw_inquiry"], "'  =HYPERLINK(\"https://evil.example\")")
        self.assertEqual(row["quote_amount"], "12500.5")
        self.assertEqual(row["missing_specs"], "missing_incoterm")


if __name__ == "__main__":
    unittest.main()
