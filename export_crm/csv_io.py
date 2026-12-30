"""CSV batch import (tolerant EN/ZH headers) and CSV export for export-lead-crm."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from .db import (
    STAGES,
    compute_content_hash,
    create_lead,
    find_recent_duplicate,
    list_products,
    utc_now,
)
from .parser import compute_missing_specs, lookup_country_info, parse_inquiry

HEADER_ALIASES: Dict[str, str] = {
    "buyer_name": "buyer_name",
    "name": "buyer_name",
    "contact": "buyer_name",
    "buyer": "buyer_name",
    "联系人": "buyer_name",
    "姓名": "buyer_name",
    "客户姓名": "buyer_name",
    "company": "company",
    "organization": "company",
    "company_name": "company",
    "公司": "company",
    "公司名称": "company",
    "email": "email",
    "mail": "email",
    "e-mail": "email",
    "邮箱": "email",
    "whatsapp": "whatsapp",
    "phone": "whatsapp",
    "tel": "whatsapp",
    "mobile": "whatsapp",
    "电话": "whatsapp",
    "手机": "whatsapp",
    "country": "country",
    "nation": "country",
    "国家": "country",
    "国家/地区": "country",
    "timezone": "timezone",
    "tz": "timezone",
    "时区": "timezone",
    "channel": "channel",
    "source": "channel",
    "渠道": "channel",
    "来源": "channel",
    "stage": "stage",
    "status": "stage",
    "阶段": "stage",
    "状态": "stage",
    "product_sku": "product_sku",
    "sku": "product_sku",
    "产品编号": "product_sku",
    "product_interest": "product_interest",
    "product": "product_interest",
    "item": "product_interest",
    "产品": "product_interest",
    "意向产品": "product_interest",
    "quantity": "quantity",
    "qty": "quantity",
    "数量": "quantity",
    "采购量": "quantity",
    "incoterm": "incoterm",
    "incoterms": "incoterm",
    "trade_term": "incoterm",
    "贸易条款": "incoterm",
    "destination_port": "destination_port",
    "port": "destination_port",
    "目的港": "destination_port",
    "target_delivery": "target_delivery",
    "delivery": "target_delivery",
    "目标交期": "target_delivery",
    "specs_summary": "specs_summary",
    "specs": "specs_summary",
    "规格": "specs_summary",
    "quote_amount": "quote_amount",
    "quote": "quote_amount",
    "amount": "quote_amount",
    "报价金额": "quote_amount",
    "quote_currency": "quote_currency",
    "currency": "quote_currency",
    "币种": "quote_currency",
    "raw_inquiry": "raw_inquiry",
    "inquiry": "raw_inquiry",
    "message": "raw_inquiry",
    "notes": "raw_inquiry",
    "询盘原文": "raw_inquiry",
    "备注": "raw_inquiry",
    "last_contact_at": "last_contact_at",
    "上次联系时间": "last_contact_at",
    "next_follow_up_at": "next_follow_up_at",
    "下次提醒时间": "next_follow_up_at",
}

EXPORT_COLUMNS = (
    "id",
    "buyer_name",
    "company",
    "email",
    "whatsapp",
    "country",
    "timezone",
    "channel",
    "stage",
    "radar_bucket",
    "silence_hours",
    "product_sku",
    "product_interest",
    "quantity",
    "incoterm",
    "destination_port",
    "target_delivery",
    "specs_summary",
    "missing_specs",
    "quote_amount",
    "quote_currency",
    "last_contact_at",
    "next_follow_up_at",
    "created_at",
    "raw_inquiry",
)


CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection (CWE-1236) in exported string cells."""
    if not isinstance(value, str) or not value:
        return value
    stripped = value.lstrip(" \t\r\n")
    if value[0] in CSV_FORMULA_PREFIXES or (stripped and stripped[0] in ("=", "+", "-", "@")):
        return f"'{value}"
    return value


def export_leads_to_csv(leads: Sequence[Dict[str, Any]], include_bom: bool = False) -> str:
    buf = io.StringIO()
    if include_bom:
        buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=list(EXPORT_COLUMNS), extrasaction="ignore")
    writer.writeheader()
    for lead in leads:
        row: Dict[str, Any] = {}
        for col in EXPORT_COLUMNS:
            val = lead.get(col)
            if col == "missing_specs" and isinstance(val, list):
                val = ";".join(val)
            row[col] = sanitize_csv_cell(val)
        writer.writerow(row)
    return buf.getvalue()


def import_leads_from_csv(
    conn: sqlite3.Connection,
    csv_text: str,
    dedupe_window_hours: int = 24,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    ref_now = now or utc_now()
    cleaned = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row")

    products = list_products(conn)
    created: List[Dict[str, Any]] = []
    skipped_duplicates = 0
    errors: List[str] = []

    for row_num, raw_row in enumerate(reader, start=2):
        mapped: Dict[str, Any] = {}
        for key, value in raw_row.items():
            if key is None:
                continue
            norm_key = key.strip().lower().replace(" ", "_")
            canonical = HEADER_ALIASES.get(norm_key) or HEADER_ALIASES.get(key.strip())
            if canonical and value is not None and value.strip():
                mapped[canonical] = value.strip()

        if not any(mapped.get(k) for k in ("buyer_name", "email", "whatsapp", "company", "raw_inquiry")):
            continue

        raw_inquiry = mapped.get("raw_inquiry") or ""
        if raw_inquiry:
            parsed = parse_inquiry(raw_inquiry, products=products, hints=mapped)
            for k, v in parsed.items():
                if k not in ("missing_specs_detail",) and not mapped.get(k) and v:
                    mapped[k] = v
        else:
            if mapped.get("country") and not mapped.get("timezone"):
                info = lookup_country_info(mapped["country"])
                if info:
                    mapped["country"] = info["country"]
                    mapped["timezone"] = info["timezone"]
            mapped["missing_specs"] = compute_missing_specs(mapped)

        if not mapped.get("channel"):
            mapped["channel"] = "csv_import"

        stage_val = (mapped.get("stage") or "new").strip().lower()
        if stage_val not in STAGES:
            mapped["stage"] = "new"

        if "quote_amount" in mapped:
            try:
                mapped["quote_amount"] = float(str(mapped["quote_amount"]).replace(",", ""))
            except ValueError:
                errors.append(f"Row {row_num}: invalid quote_amount '{mapped['quote_amount']}'")
                mapped.pop("quote_amount", None)

        digest_source = raw_inquiry or f"{mapped.get('buyer_name', '')}|{mapped.get('company', '')}|{mapped.get('product_interest', '')}|{mapped.get('quantity', '')}"
        content_hash = compute_content_hash(mapped.get("email", ""), digest_source)
        dup = find_recent_duplicate(
            conn,
            email=mapped.get("email", ""),
            content_hash=content_hash,
            window_hours=dedupe_window_hours,
            now=ref_now,
        )
        if dup:
            skipped_duplicates += 1
            continue

        mapped["content_hash"] = content_hash
        try:
            lead = create_lead(
                conn,
                mapped,
                now=ref_now,
                initial_event_summary="Imported from CSV batch",
            )
            created.append(lead)
        except Exception as exc:
            errors.append(f"Row {row_num}: {exc}")

    return {
        "created_count": len(created),
        "skipped_duplicates": skipped_duplicates,
        "error_count": len(errors),
        "errors": errors,
        "created_ids": [lead["id"] for lead in created],
    }
