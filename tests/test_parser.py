"""Tests for offline inquiry parsing (English, WhatsApp, mixed CN/EN) and missing specs detection."""

from __future__ import annotations

import unittest

from export_crm.demo_data import DEMO_PRODUCTS
from export_crm.parser import parse_inquiry


class TestInquiryParser(unittest.TestCase):
    def test_parse_english_email_full_specs(self) -> None:
        raw = """From: Daniel Novak <d.novak@alpinemodular.example.com>
Subject: Quote for 25 sets ALU-PERG-400
WhatsApp: +49 555-0148

Hi team,
We need 25 sets of motorized aluminum pergola 4x3m in RAL 7016, 230V CE certified.
Please quote CIF Hamburg, target delivery by April 20.

Best regards,
Daniel Novak
Alpine Modular GmbH
"""
        parsed = parse_inquiry(raw, products=DEMO_PRODUCTS)
        self.assertEqual(parsed["buyer_name"], "Daniel Novak")
        self.assertEqual(parsed["company"], "Alpine Modular GmbH")
        self.assertEqual(parsed["email"], "d.novak@alpinemodular.example.com")
        self.assertEqual(parsed["whatsapp"], "+49 555-0148")
        self.assertEqual(parsed["country"], "Germany")
        self.assertEqual(parsed["timezone"], "Europe/Berlin")
        self.assertEqual(parsed["product_sku"], "ALU-PERG-400")
        self.assertEqual(parsed["incoterm"], "CIF")
        self.assertEqual(parsed["destination_port"], "Hamburg")
        self.assertIn("25", parsed["quantity"])
        self.assertIn("CE", parsed["specs_summary"])
        self.assertIn("230V", parsed["specs_summary"])
        self.assertNotEqual(parsed["target_delivery"], "")
        self.assertEqual(parsed["missing_specs"], [])

    def test_parse_whatsapp_with_missing_specs(self) -> None:
        raw = "[10:15] Mateo Silva: Hi, saw your 60W commercial solar street light. Can you send catalog? +34 555-0199"
        parsed = parse_inquiry(raw, products=DEMO_PRODUCTS)
        self.assertEqual(parsed["channel"], "whatsapp")
        self.assertEqual(parsed["buyer_name"], "Mateo Silva")
        self.assertEqual(parsed["country"], "Spain")
        self.assertEqual(parsed["timezone"], "Europe/Madrid")
        self.assertEqual(parsed["product_sku"], "SOL-LIGHT-60W")
        # Should detect missing quantity, incoterm, port, and delivery
        self.assertIn("missing_quantity", parsed["missing_specs"])
        self.assertIn("missing_incoterm", parsed["missing_specs"])
        self.assertIn("missing_destination_port", parsed["missing_specs"])
        self.assertIn("missing_target_delivery", parsed["missing_specs"])
        self.assertNotIn("missing_contact_channel", parsed["missing_specs"])

    def test_parse_mixed_cn_en_inquiry(self) -> None:
        raw = (
            "联系人: David Park\n"
            "邮箱: dpark@seoulstore.example.com\n"
            "产品: Heavy-Duty Boltless Warehouse Shelving 2000kg\n"
            "数量: 1x40HQ\n"
            "目的港: Busan\n"
            "需要 FOB 报价，交期 within 30 days"
        )
        parsed = parse_inquiry(raw, products=DEMO_PRODUCTS)
        self.assertEqual(parsed["buyer_name"], "David Park")
        self.assertEqual(parsed["country"], "South Korea")
        self.assertEqual(parsed["timezone"], "Asia/Seoul")
        self.assertEqual(parsed["product_sku"], "MOD-RACK-HD20")
        self.assertEqual(parsed["incoterm"], "FOB")
        self.assertEqual(parsed["destination_port"], "Busan")
        self.assertIn("40HQ", parsed["quantity"])
        self.assertIn("within 30 days", parsed["target_delivery"].lower())


if __name__ == "__main__":
    unittest.main()
