"""Tests for zero-hallucination follow-up drafter: fact grounding, [Confirm Price] guardrails, anti-fluff."""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone

from export_crm.demo_data import DEMO_PRODUCTS
from export_crm.drafter import BANNED_CLICHES, generate_follow_up_draft
from export_crm.radar import evaluate_lead_radar


class TestGroundedDrafter(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 30, 14, 0, 0, tzinfo=timezone.utc)
        self.product = DEMO_PRODUCTS[0]  # ALU-PERG-400
        self.settings = {"sender_name": "Alex Chen", "company_name": "HarborLine Export Demo Co."}

    def test_unquoted_lead_inserts_confirm_price_and_grounds_facts(self) -> None:
        lead = evaluate_lead_radar(
            {
                "id": 1,
                "buyer_name": "Erik Lindqvist",
                "company": "Nordic Modular Supply AB",
                "country": "Sweden",
                "timezone": "Europe/Stockholm",
                "stage": "new",
                "product_sku": "ALU-PERG-400",
                "product_interest": self.product["name"],
                "quantity": "15 sets",
                "missing_specs": ["missing_incoterm", "missing_target_delivery"],
                "quote_amount": None,
                "last_contact_at": "2026-12-29T08:00:00Z",
            },
            now=self.now,
        )
        draft = generate_follow_up_draft(
            lead, product=self.product, settings=self.settings, channel="email", language="en"
        )
        self.assertEqual(draft["engine"], "offline-grounded")
        self.assertIn("[Confirm Price]", draft["body"])
        self.assertIn("[Confirm Price]", draft["placeholders_to_verify"])
        # Grounded MOQ & lead time from Product Fact Sheet
        self.assertIn("10 sets", draft["body"])
        self.assertIn("20-25 days", draft["body"])
        self.assertIn("CE", draft["body"])
        self.assertTrue(len(draft["grounded_facts"]) >= 4)
        # Anti-fluff check
        lowered = draft["body"].lower()
        for cliche in BANNED_CLICHES:
            self.assertNotIn(cliche, lowered)

    def test_quoted_day3_uses_exact_quote_and_no_cliche(self) -> None:
        lead = evaluate_lead_radar(
            {
                "id": 3,
                "buyer_name": "Marcus Vance",
                "company": "Pacific Rim Hardware LLC",
                "country": "United States",
                "timezone": "America/New_York",
                "stage": "quoted",
                "product_sku": "MOD-RACK-HD20",
                "product_interest": DEMO_PRODUCTS[2]["name"],
                "quantity": "220 units",
                "incoterm": "DDP",
                "destination_port": "Los Angeles",
                "quote_amount": 28600,
                "quote_currency": "USD",
                "missing_specs": [],
                "last_contact_at": "2026-12-26T08:00:00Z",
            },
            now=self.now,
        )
        draft = generate_follow_up_draft(
            lead, product=DEMO_PRODUCTS[2], settings=self.settings, channel="email", language="en"
        )
        self.assertIn("USD 28,600", draft["body"])
        self.assertNotIn("[Confirm Price]", draft["body"])
        self.assertIn("DDP to Los Angeles", draft["body"])
        lowered = draft["body"].lower()
        for cliche in BANNED_CLICHES:
            self.assertNotIn(cliche, lowered)

    def test_whatsapp_and_multilingual_drafts(self) -> None:
        lead = evaluate_lead_radar(
            {
                "id": 5,
                "buyer_name": "Carlos Vega",
                "stage": "quoted",
                "timezone": "Europe/Madrid",
                "product_sku": "ALU-PERG-400",
                "product_interest": self.product["name"],
                "quantity": "12 sets",
                "quote_amount": None,
                "missing_specs": [],
                "last_contact_at": "2026-12-21T10:00:00Z",
            },
            now=self.now,
        )
        for lang in ("en", "es", "zh"):
            wa = generate_follow_up_draft(
                lead, product=self.product, settings=self.settings, channel="whatsapp", language=lang
            )
            self.assertEqual(wa["subject"], "")
            self.assertIn("[Confirm Price]", wa["body"])
            self.assertTrue(len(wa["body"]) > 30)

    def test_byok_ai_graceful_fallback_without_key(self) -> None:
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        try:
            lead = evaluate_lead_radar(
                {
                    "id": 6,
                    "buyer_name": "Tariq Al-Mansoor",
                    "stage": "clarifying",
                    "timezone": "Asia/Dubai",
                    "last_contact_at": "2026-12-12T10:00:00Z",
                    "missing_specs": [],
                },
                now=self.now,
            )
            draft = generate_follow_up_draft(lead, product=None, use_ai=True)
            self.assertEqual(draft["engine"], "offline-grounded")
            self.assertTrue(any("OPENAI_API_KEY" in w for w in draft["warnings"]))
            self.assertTrue(any("No Product Fact Sheet" in w for w in draft["warnings"]))
        finally:
            if old_key is not None:
                os.environ["OPENAI_API_KEY"] = old_key


if __name__ == "__main__":
    unittest.main()
