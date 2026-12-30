"""Deterministic tests for Silence Radar time buckets, sorting, and buyer local clock."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from export_crm.db import format_iso
from export_crm.radar import build_radar_report, compute_buyer_local_time, evaluate_lead_radar


class TestSilenceRadar(unittest.TestCase):
    def setUp(self) -> None:
        # Wednesday 2026-12-30 14:00 UTC -> 09:00 EST (US), 15:00 CET (DE), 23:00 JST (JP)
        self.now = datetime(2026, 12, 30, 14, 0, 0, tzinfo=timezone.utc)

    def _make_lead(self, lead_id: int, stage: str, hours_ago: float, tz: str = "UTC", next_due_hours: float = None):
        last_ts = format_iso(self.now - timedelta(hours=hours_ago))
        next_ts = format_iso(self.now + timedelta(hours=next_due_hours)) if next_due_hours is not None else None
        return {
            "id": lead_id,
            "buyer_name": f"Buyer {lead_id}",
            "stage": stage,
            "timezone": tz,
            "last_contact_at": last_ts,
            "created_at": last_ts,
            "next_follow_up_at": next_ts,
        }

    def test_all_silence_buckets_deterministic(self) -> None:
        cases = [
            (self._make_lead(1, "new", hours_ago=6), "on_track", "normal"),
            (self._make_lead(2, "new", hours_ago=14), "overdue_first_reply", "urgent"),
            (self._make_lead(3, "new", hours_ago=30), "overdue_first_reply", "critical"),
            (self._make_lead(4, "quoted", hours_ago=48), "on_track", "normal"),
            (self._make_lead(5, "quoted", hours_ago=84), "day3_quote_check", "high"),
            (self._make_lead(6, "quoted", hours_ago=24 * 8), "day7_value_followup", "high"),
            (self._make_lead(7, "clarifying", hours_ago=24 * 16), "day14_keep_warm", "medium"),
            (self._make_lead(8, "won", hours_ago=24 * 40), "closed", "normal"),
            (self._make_lead(9, "paused", hours_ago=24 * 25), "closed", "normal"),
            (self._make_lead(10, "sample", hours_ago=24, next_due_hours=-2), "due_soon", "normal"),
        ]
        for lead, expected_bucket, expected_severity in cases:
            ev = evaluate_lead_radar(lead, now=self.now)
            self.assertEqual(ev["radar_bucket"], expected_bucket, f"Lead {lead['id']} failed bucket")
            self.assertEqual(ev["radar_severity"], expected_severity, f"Lead {lead['id']} failed severity")

    def test_priority_ordering_in_report(self) -> None:
        leads = [
            self._make_lead(10, "clarifying", hours_ago=24 * 15),   # day14
            self._make_lead(11, "quoted", hours_ago=24 * 8),        # day7
            self._make_lead(12, "quoted", hours_ago=24 * 4),        # day3
            self._make_lead(13, "new", hours_ago=15),               # overdue 15h
            self._make_lead(14, "new", hours_ago=28),               # overdue 28h
        ]
        report = build_radar_report(leads, now=self.now)
        self.assertEqual(report["rescue_count"], 5)
        ordered_ids = [item["id"] for item in report["rescue_leads"]]
        self.assertEqual(ordered_ids, [14, 13, 12, 11, 10])

    def test_buyer_local_clock_business_vs_night(self) -> None:
        # At 14:00 UTC on Wednesday:
        # Berlin (UTC+1) -> 15:00 business hours
        de = compute_buyer_local_time("Europe/Berlin", self.now)
        self.assertEqual(de["local_time"], "15:00")
        self.assertTrue(de["is_business_hours"])
        self.assertTrue(de["ok_to_ping"])

        # Tokyo (UTC+9) -> 23:00 after hours / night
        jp = compute_buyer_local_time("Asia/Tokyo", self.now)
        self.assertEqual(jp["local_time"], "23:00")
        self.assertFalse(jp["is_business_hours"])
        self.assertFalse(jp["ok_to_ping"])


if __name__ == "__main__":
    unittest.main()
