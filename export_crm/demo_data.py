"""100% synthetic demo dataset — Fictional buyers, SKUs & quotes only (@example.com)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from .db import (
    add_timeline_event,
    create_lead,
    format_iso,
    set_setting,
    upsert_product,
    utc_now,
)
from .parser import compute_missing_specs

SYNTHETIC_DISCLAIMER = "SYNTHETIC DEMO — Fictional buyers, SKUs & quotes only"

DEMO_PRODUCTS: List[Dict[str, Any]] = [
    {
        "sku": "ALU-PERG-400",
        "name": "Motorized Aluminum Louvered Pergola 4x3m",
        "category": "Outdoor Architectural Structures",
        "moq": "10 sets (mixed sizes OK for trial order)",
        "lead_time_days": "20-25 days after deposit & shop drawing sign-off",
        "sample_lead_time_days": "7-10 days (1x corner joint & louver kit)",
        "incoterms_supported": "EXW, FOB Ningbo, CIF, DDP",
        "certifications": "CE, EN 13561 wind-load Class 6, ISO 9001, IP65 motor",
        "key_specs": "6063-T5 extruded aluminum, 220V/110V tubular motor, powder-coated RAL 7016/9016, integrated rain gutter",
        "reference_price": "",
        "notes": "Synthetic demo SKU. Confirm exact FOB/DDP unit pricing before quoting.",
    },
    {
        "sku": "SOL-LIGHT-60W",
        "name": "All-in-One Commercial Solar Street Light 60W",
        "category": "Commercial Solar Lighting",
        "moq": "50 pcs",
        "lead_time_days": "15-18 days",
        "sample_lead_time_days": "5 days (air courier ready)",
        "incoterms_supported": "EXW, FOB Shenzhen, CIF, DDP",
        "certifications": "CE, RoHS, IP66, IK08, UN38.3 LiFePO4 battery report",
        "key_specs": "60W Bridgelux LED 160 lm/W, 12.8V 36Ah LiFePO4, monocrystalline panel, microwave motion sensor, 3-5 rainy days backup",
        "reference_price": "",
        "notes": "Synthetic demo SKU. Confirm air vs sea battery shipping surcharge.",
    },
    {
        "sku": "MOD-RACK-HD20",
        "name": "Heavy-Duty Boltless Warehouse Shelving 2000kg",
        "category": "Industrial Storage & Fixtures",
        "moq": "100 units (approx. 1x20GP)",
        "lead_time_days": "18-22 days",
        "sample_lead_time_days": "6 days (1x display section)",
        "incoterms_supported": "EXW, FOB Qingdao, CIF",
        "certifications": "ISO 9001, FEM 10.2.02 load report, SGS powder-coat test",
        "key_specs": "2000x600x2000mm, 1.5mm cold-rolled steel uprights, 4 tiers, 500kg/tier UDL, electrostatic epoxy coat",
        "reference_price": "",
        "notes": "Synthetic demo SKU. Confirm palletized vs loose container loading.",
    },
]


def seed_demo_data(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Dict[str, int]:
    """Populate database with 3 synthetic export SKUs and 8 synthetic leads across all radar buckets."""
    ref_now = now or utc_now()

    set_setting(conn, "is_demo", "true", now=ref_now)
    set_setting(conn, "company_name", "HarborLine Export Demo Co.", now=ref_now)
    set_setting(conn, "sender_name", "Alex Chen", now=ref_now)
    set_setting(conn, "sender_title", "Export Account Manager", now=ref_now)
    conn.commit()

    for prod in DEMO_PRODUCTS:
        upsert_product(conn, prod, now=ref_now)

    # Helper to shift timestamps cleanly relative to ref_now
    def ago(days: float = 0, hours: float = 0) -> str:
        return format_iso(ref_now - timedelta(days=days, hours=hours)) or ""

    def ahead(days: float = 0, hours: float = 0) -> str:
        return format_iso(ref_now + timedelta(days=days, hours=hours)) or ""

    demo_leads: List[Dict[str, Any]] = [
        # 1. RED (>24h critical overdue first reply)
        {
            "buyer_name": "Erik Lindqvist",
            "company": "Nordic Modular Supply AB",
            "email": "erik.lindqvist@nordicmodular.example.com",
            "whatsapp": "+46 555-0101",
            "country": "Sweden",
            "timezone": "Europe/Stockholm",
            "channel": "web_form",
            "stage": "new",
            "product_sku": "ALU-PERG-400",
            "product_interest": "Motorized Aluminum Louvered Pergola 4x3m",
            "quantity": "15 sets",
            "incoterm": "",
            "destination_port": "Gothenburg",
            "target_delivery": "",
            "specs_summary": "RAL 7016, 230V",
            "raw_inquiry": (
                "Hi team, we are sourcing 15 sets of 4x3m motorized aluminum pergolas in RAL 7016 (230V) "
                "for our spring showroom rollout in Gothenburg. Could you share unit pricing and wind load specs? "
                "Best regards, Erik Lindqvist, Nordic Modular Supply AB"
            ),
            "created_at": ago(hours=29),
            "last_contact_at": ago(hours=29),
            "last_inbound_at": ago(hours=29),
            "events": [],
        },
        # 2. RED (>12h urgent overdue first reply)
        {
            "buyer_name": "Hannah Gallagher",
            "company": "Solstice Outdoor Living Pty",
            "email": "hannah.g@solstice-living.example.com",
            "whatsapp": "+61 491-570-110",
            "country": "Australia",
            "timezone": "Australia/Sydney",
            "channel": "whatsapp",
            "stage": "new",
            "product_sku": "SOL-LIGHT-60W",
            "product_interest": "All-in-One Commercial Solar Street Light 60W",
            "quantity": "",
            "incoterm": "CIF",
            "destination_port": "Sydney",
            "target_delivery": "by Q2",
            "specs_summary": "IP66",
            "raw_inquiry": (
                "[09:40] Hannah Gallagher: Hi! Saw your 60W commercial solar street lights online. "
                "Do you ship CIF Sydney with IP66 & battery transport docs? Need samples before Q2 tender."
            ),
            "created_at": ago(hours=16),
            "last_contact_at": ago(hours=16),
            "last_inbound_at": ago(hours=16),
            "events": [],
        },
        # 3. ORANGE (Day-3 Quote Check — quoted 4.2 days ago)
        {
            "buyer_name": "Marcus Vance",
            "company": "Pacific Rim Hardware LLC",
            "email": "m.vance@pacificrim-hw.example.com",
            "whatsapp": "+1 555-0142",
            "country": "United States",
            "timezone": "America/New_York",
            "channel": "email",
            "stage": "quoted",
            "product_sku": "MOD-RACK-HD20",
            "product_interest": "Heavy-Duty Boltless Warehouse Shelving 2000kg",
            "quantity": "1x40HQ (220 units)",
            "incoterm": "DDP",
            "destination_port": "Los Angeles",
            "target_delivery": "within 45 days",
            "specs_summary": "2000x600x2000mm, powder-coated charcoal",
            "quote_amount": 28600,
            "quote_currency": "USD",
            "raw_inquiry": (
                "Subject: 1x40HQ Warehouse Shelving Quote DDP Los Angeles\n"
                "Looking for 220 units of 2000kg boltless steel racks in charcoal finish, delivered DDP Los Angeles within 45 days."
            ),
            "created_at": ago(days=7),
            "last_contact_at": ago(days=4, hours=5),
            "last_inbound_at": ago(days=6),
            "next_follow_up_at": ago(hours=6),
            "events": [
                {
                    "event_type": "quote_sent",
                    "channel": "email",
                    "summary": "Sent formal DDP Los Angeles quote for 220 units (1x40HQ)",
                    "body": "Quoted USD 28,600 DDP LA including palletized container loading and SGS coating report.",
                    "quote_amount": 28600,
                    "quote_currency": "USD",
                    "at": ago(days=4, hours=5),
                }
            ],
        },
        # 4. ORANGE (Day-3 Quote Check — quoted 3.5 days ago, Germany)
        {
            "buyer_name": "Lukas Weber",
            "company": "Bavaria EcoPack GmbH",
            "email": "l.weber@bavaria-ecopack.example.com",
            "whatsapp": "+49 555-0193",
            "country": "Germany",
            "timezone": "Europe/Berlin",
            "channel": "trade_show",
            "stage": "quoted",
            "product_sku": "SOL-LIGHT-60W",
            "product_interest": "All-in-One Commercial Solar Street Light 60W",
            "quantity": "120 pcs",
            "incoterm": "CIF",
            "destination_port": "Hamburg",
            "target_delivery": "before April",
            "specs_summary": "CE, RoHS, IP66, 60W",
            "quote_amount": 14880,
            "quote_currency": "EUR",
            "raw_inquiry": (
                "Met at industrial expo booth. Needs 120 pcs 60W solar lights CIF Hamburg for logistics park retrofit, CE + UN38.3 required."
            ),
            "created_at": ago(days=6),
            "last_contact_at": ago(days=3, hours=12),
            "last_inbound_at": ago(days=5),
            "events": [
                {
                    "event_type": "quote_sent",
                    "channel": "email",
                    "summary": "Sent EUR 14,880 CIF Hamburg quotation + UN38.3 certificate",
                    "body": "Included sea freight estimate to Hamburg and 15-18 day production schedule.",
                    "quote_amount": 14880,
                    "quote_currency": "EUR",
                    "at": ago(days=3, hours=12),
                }
            ],
        },
        # 5. YELLOW (Day-7 Value Follow-up — silent 9 days, Spain)
        {
            "buyer_name": "Carlos Vega",
            "company": "Vega Retail Fixtures S.L.",
            "email": "carlos.vega@vegafixtures.example.com",
            "whatsapp": "+34 555-0168",
            "country": "Spain",
            "timezone": "Europe/Madrid",
            "channel": "email",
            "stage": "quoted",
            "product_sku": "ALU-PERG-400",
            "product_interest": "Motorized Aluminum Louvered Pergola 4x3m",
            "quantity": "12 sets",
            "incoterm": "FOB",
            "destination_port": "Valencia",
            "target_delivery": "Spring 2027",
            "specs_summary": "CE, RAL 9016 white, 220V",
            "quote_amount": 19200,
            "quote_currency": "USD",
            "raw_inquiry": (
                "Hola, we distribute hospitality terrace fixtures in Valencia. Interested in 12 sets of 4x3m white motorized pergolas FOB Ningbo."
            ),
            "created_at": ago(days=13),
            "last_contact_at": ago(days=9, hours=2),
            "last_inbound_at": ago(days=11),
            "events": [
                {
                    "event_type": "quote_sent",
                    "channel": "email",
                    "summary": "Quoted USD 19,200 FOB Ningbo for 12 sets in RAL 9016",
                    "body": "Shared EN 13561 wind-load test sheet and 20-25 day lead time.",
                    "quote_amount": 19200,
                    "quote_currency": "USD",
                    "at": ago(days=9, hours=2),
                }
            ],
        },
        # 6. GRAY (14+ Day Keep-Warm — silent 17 days, UAE)
        {
            "buyer_name": "Tariq Al-Mansoor",
            "company": "Al-Noor Commercial Trading",
            "email": "tariq@alnoor-trading.example.com",
            "whatsapp": "+971 555-0174",
            "country": "United Arab Emirates",
            "timezone": "Asia/Dubai",
            "channel": "web_form",
            "stage": "clarifying",
            "product_sku": "SOL-LIGHT-60W",
            "product_interest": "All-in-One Commercial Solar Street Light 60W",
            "quantity": "300 pcs",
            "incoterm": "CIF",
            "destination_port": "Jebel Ali",
            "target_delivery": "",
            "specs_summary": "60W, IP66",
            "raw_inquiry": (
                "Requesting catalog and CIF Jebel Ali indication for 300 pcs 60W commercial solar lights for warehouse perimeter project."
            ),
            "created_at": ago(days=20),
            "last_contact_at": ago(days=17, hours=3),
            "last_inbound_at": ago(days=19),
            "events": [
                {
                    "event_type": "outbound_email",
                    "channel": "email",
                    "summary": "Sent spec sheet & asked for pole height and project delivery window",
                    "body": "Shared IP66 & LiFePO4 battery specs; waiting on target delivery month.",
                    "at": ago(days=17, hours=3),
                }
            ],
        },
        # 7. ON TRACK (Sample stage — active 1 day ago, Canada)
        {
            "buyer_name": "Claire Tremblay",
            "company": "Maple Leaf Patio Inc.",
            "email": "ctremblay@mapleleafpatio.example.com",
            "whatsapp": "+1 555-0188",
            "country": "Canada",
            "timezone": "America/Toronto",
            "channel": "email",
            "stage": "sample",
            "product_sku": "ALU-PERG-400",
            "product_interest": "Motorized Aluminum Louvered Pergola 4x3m",
            "quantity": "20 sets",
            "incoterm": "FOB",
            "destination_port": "Montreal",
            "target_delivery": "by May 1",
            "specs_summary": "110V motor, RAL 7016, custom logo",
            "quote_amount": 31800,
            "quote_currency": "USD",
            "raw_inquiry": (
                "Looking for 20 sets of 110V motorized pergolas for Quebec residential dealers. Testing corner-joint sample kit first."
            ),
            "created_at": ago(days=10),
            "last_contact_at": ago(days=1, hours=4),
            "last_inbound_at": ago(days=2),
            "next_follow_up_at": ahead(days=3),
            "events": [
                {
                    "event_type": "sample_sent",
                    "channel": "email",
                    "summary": "Dispatched corner joint & louver sample kit via express courier",
                    "body": "Tracking shared; follow up after buyer inspects powder coat finish.",
                    "at": ago(days=1, hours=4),
                }
            ],
        },
        # 8. CLOSED / WON (Japan)
        {
            "buyer_name": "Kenji Sato",
            "company": "Kanto Precision Tools KK",
            "email": "k.sato@kantotools.example.com",
            "whatsapp": "+81 555-0129",
            "country": "Japan",
            "timezone": "Asia/Tokyo",
            "channel": "email",
            "stage": "won",
            "product_sku": "MOD-RACK-HD20",
            "product_interest": "Heavy-Duty Boltless Warehouse Shelving 2000kg",
            "quantity": "150 units",
            "incoterm": "CIF",
            "destination_port": "Yokohama",
            "target_delivery": "February",
            "specs_summary": "2000x600x2000mm, ISO 9001",
            "quote_amount": 17250,
            "quote_currency": "USD",
            "raw_inquiry": (
                "Need 150 units boltless heavy shelving CIF Yokohama with Japanese instruction insert."
            ),
            "created_at": ago(days=18),
            "last_contact_at": ago(days=2),
            "last_inbound_at": ago(days=2),
            "events": [
                {
                    "event_type": "note",
                    "channel": "email",
                    "summary": "30% deposit received — PI #DEMO-2026-08 confirmed",
                    "body": "Production slot booked for 18-day run; inspection scheduled before vessel cutoff.",
                    "quote_amount": 17250,
                    "quote_currency": "USD",
                    "at": ago(days=2),
                }
            ],
        },
    ]

    created_count = 0
    for item in demo_leads:
        events = item.pop("events", [])
        item["missing_specs"] = compute_missing_specs(item)
        lead = create_lead(
            conn,
            item,
            now=ref_now,
            initial_event_summary=f"Synthetic demo inquiry ({item['channel']})",
        )
        for ev in events:
            conn.execute(
                """
                INSERT INTO timeline_events (
                    lead_id, event_type, channel, summary, body, quote_amount, quote_currency, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead["id"],
                    ev["event_type"],
                    ev.get("channel", ""),
                    ev["summary"],
                    ev.get("body", ""),
                    ev.get("quote_amount"),
                    ev.get("quote_currency", ""),
                    ev["at"],
                ),
            )
        conn.commit()
        created_count += 1

    return {"products": len(DEMO_PRODUCTS), "leads": created_count}
