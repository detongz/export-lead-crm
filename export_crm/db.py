"""SQLite3 (WAL mode) persistence layer and schema migrations for export-lead-crm."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

STAGES = ("new", "clarifying", "quoted", "sample", "negotiating", "won", "paused")
ACTIVE_STAGES = ("new", "clarifying", "quoted", "sample", "negotiating")
CHANNELS = ("web_form", "email", "whatsapp", "trade_show", "csv_import", "manual")
EVENT_TYPES = (
    "inbound_inquiry",
    "inbound_reply",
    "outbound_email",
    "outbound_whatsapp",
    "quote_sent",
    "sample_sent",
    "stage_change",
    "note",
)

DEFAULT_DB_PATH = Path("data/export_lead_crm.sqlite3")

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    moq TEXT NOT NULL DEFAULT '',
    lead_time_days TEXT NOT NULL DEFAULT '',
    sample_lead_time_days TEXT NOT NULL DEFAULT '',
    incoterms_supported TEXT NOT NULL DEFAULT 'EXW, FOB, CIF',
    certifications TEXT NOT NULL DEFAULT '',
    key_specs TEXT NOT NULL DEFAULT '',
    reference_price TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_name TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    whatsapp TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT 'UTC',
    channel TEXT NOT NULL DEFAULT 'web_form',
    stage TEXT NOT NULL DEFAULT 'new',
    product_sku TEXT NOT NULL DEFAULT '',
    product_interest TEXT NOT NULL DEFAULT '',
    quantity TEXT NOT NULL DEFAULT '',
    incoterm TEXT NOT NULL DEFAULT '',
    destination_port TEXT NOT NULL DEFAULT '',
    target_delivery TEXT NOT NULL DEFAULT '',
    specs_summary TEXT NOT NULL DEFAULT '',
    missing_specs_json TEXT NOT NULL DEFAULT '[]',
    quote_amount REAL,
    quote_currency TEXT NOT NULL DEFAULT 'USD',
    raw_inquiry TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    last_contact_at TEXT NOT NULL,
    last_inbound_at TEXT,
    next_follow_up_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    quote_amount REAL,
    quote_currency TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_leads_stage ON leads(stage);
CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS idx_leads_content_hash ON leads(content_hash);
CREATE INDEX IF NOT EXISTS idx_leads_last_contact ON leads(last_contact_at);
CREATE INDEX IF NOT EXISTS idx_timeline_lead ON timeline_events(lead_id, created_at);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    raw = ts.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                dt = None
        if dt is None:
            raise ValueError(f"Unsupported ISO timestamp: {ts}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_content_hash(email: str, raw_text: str) -> str:
    norm_email = (email or "").strip().lower()
    norm_text = re.sub(r"\s+", " ", (raw_text or "").strip().lower())
    payload = f"{norm_email}|{norm_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def resolve_db_path(db_path: Optional[str] = None) -> Path:
    if db_path:
        return Path(db_path)
    env_path = os.environ.get("EXPORT_CRM_DB")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(db_path: Optional[str] = None, now: Optional[datetime] = None) -> Path:
    path = resolve_db_path(db_path)
    now_iso = format_iso(now or utc_now()) or ""
    conn = get_connection(str(path))
    try:
        conn.executescript(SCHEMA_V1)
        cur = conn.execute("SELECT version FROM schema_migrations WHERE version = 1")
        if cur.fetchone() is None:
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (1, now_iso),
            )
        defaults = {
            "is_demo": "false",
            "webhook_token": os.environ.get("WEBHOOK_TOKEN", "") or f"elc_{secrets.token_hex(12)}",
            "company_name": "Your Export Team",
            "sender_name": "Sales Desk",
            "sender_title": "Export Account Manager",
            "default_currency": "USD",
            "dedupe_window_hours": "24",
        }
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, now_iso),
            )
        conn.commit()
    finally:
        conn.close()
    return path


def get_settings(conn: sqlite3.Connection) -> Dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {row["key"]: row["value"] for row in rows}


def set_setting(
    conn: sqlite3.Connection, key: str, value: str, now: Optional[datetime] = None
) -> None:
    now_iso = format_iso(now or utc_now()) or ""
    conn.execute(
        """
        INSERT INTO settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, str(value), now_iso),
    )


def _row_to_product(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


def list_products(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM products ORDER BY sku ASC").fetchall()
    return [_row_to_product(r) for r in rows]


def get_product_by_sku(conn: sqlite3.Connection, sku: str) -> Optional[Dict[str, Any]]:
    if not sku:
        return None
    row = conn.execute("SELECT * FROM products WHERE LOWER(sku) = LOWER(?)", (sku.strip(),)).fetchone()
    return _row_to_product(row) if row else None


def get_product(conn: sqlite3.Connection, product_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return _row_to_product(row) if row else None


def upsert_product(
    conn: sqlite3.Connection, data: Dict[str, Any], now: Optional[datetime] = None
) -> Dict[str, Any]:
    now_iso = format_iso(now or utc_now()) or ""
    sku = (data.get("sku") or "").strip()
    name = (data.get("name") or "").strip()
    if not sku or not name:
        raise ValueError("Product sku and name are required")

    fields = {
        "sku": sku,
        "name": name,
        "category": (data.get("category") or "").strip(),
        "moq": (data.get("moq") or "").strip(),
        "lead_time_days": (data.get("lead_time_days") or "").strip(),
        "sample_lead_time_days": (data.get("sample_lead_time_days") or "").strip(),
        "incoterms_supported": (data.get("incoterms_supported") or "EXW, FOB, CIF").strip(),
        "certifications": (data.get("certifications") or "").strip(),
        "key_specs": (data.get("key_specs") or "").strip(),
        "reference_price": (data.get("reference_price") or "").strip(),
        "notes": (data.get("notes") or "").strip(),
    }

    existing = conn.execute("SELECT id FROM products WHERE LOWER(sku) = LOWER(?)", (sku,)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE products SET
                name = ?, category = ?, moq = ?, lead_time_days = ?,
                sample_lead_time_days = ?, incoterms_supported = ?,
                certifications = ?, key_specs = ?, reference_price = ?,
                notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                fields["name"],
                fields["category"],
                fields["moq"],
                fields["lead_time_days"],
                fields["sample_lead_time_days"],
                fields["incoterms_supported"],
                fields["certifications"],
                fields["key_specs"],
                fields["reference_price"],
                fields["notes"],
                now_iso,
                existing["id"],
            ),
        )
        prod_id = int(existing["id"])
    else:
        cur = conn.execute(
            """
            INSERT INTO products (
                sku, name, category, moq, lead_time_days, sample_lead_time_days,
                incoterms_supported, certifications, key_specs, reference_price,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["sku"],
                fields["name"],
                fields["category"],
                fields["moq"],
                fields["lead_time_days"],
                fields["sample_lead_time_days"],
                fields["incoterms_supported"],
                fields["certifications"],
                fields["key_specs"],
                fields["reference_price"],
                fields["notes"],
                now_iso,
                now_iso,
            ),
        )
        prod_id = int(cur.lastrowid)
    conn.commit()
    result = get_product(conn, prod_id)
    assert result is not None
    return result


def delete_product(conn: sqlite3.Connection, product_id: int) -> bool:
    cur = conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
    conn.commit()
    return cur.rowcount > 0


def _row_to_lead(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    raw_missing = item.pop("missing_specs_json", "[]")
    try:
        parsed_missing = json.loads(raw_missing) if raw_missing else []
    except json.JSONDecodeError:
        parsed_missing = []
    item["missing_specs"] = parsed_missing if isinstance(parsed_missing, list) else []
    return item


def get_lead(conn: sqlite3.Connection, lead_id: int, include_timeline: bool = False) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if not row:
        return None
    lead = _row_to_lead(row)
    if include_timeline:
        lead["timeline"] = list_timeline(conn, lead_id)
    return lead


def list_leads(conn: sqlite3.Connection, stage: Optional[str] = None) -> List[Dict[str, Any]]:
    if stage and stage in STAGES:
        rows = conn.execute(
            "SELECT * FROM leads WHERE stage = ? ORDER BY last_contact_at ASC, id DESC",
            (stage,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM leads ORDER BY last_contact_at ASC, id DESC"
        ).fetchall()
    return [_row_to_lead(r) for r in rows]


def list_timeline(conn: sqlite3.Connection, lead_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM timeline_events WHERE lead_id = ? ORDER BY created_at DESC, id DESC",
        (lead_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def find_recent_duplicate(
    conn: sqlite3.Connection,
    email: str,
    content_hash: str,
    window_hours: int = 24,
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    if not content_hash:
        return None
    ref_now = now or utc_now()
    cutoff_iso = format_iso(ref_now - timedelta(hours=window_hours)) or ""
    norm_email = (email or "").strip().lower()
    if norm_email:
        row = conn.execute(
            """
            SELECT * FROM leads
            WHERE LOWER(email) = ? AND content_hash = ? AND created_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (norm_email, content_hash, cutoff_iso),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT * FROM leads
            WHERE content_hash = ? AND created_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (content_hash, cutoff_iso),
        ).fetchone()
    return _row_to_lead(row) if row else None


def create_lead(
    conn: sqlite3.Connection,
    data: Dict[str, Any],
    now: Optional[datetime] = None,
    initial_event_summary: Optional[str] = None,
) -> Dict[str, Any]:
    ref_now = now or utc_now()
    now_iso = format_iso(ref_now) or ""
    stage = (data.get("stage") or "new").strip().lower()
    if stage not in STAGES:
        stage = "new"
    channel = (data.get("channel") or "web_form").strip().lower()
    if channel not in CHANNELS:
        channel = "manual"

    buyer_name = (data.get("buyer_name") or "").strip() or "Unknown Buyer"
    email = (data.get("email") or "").strip()
    raw_inquiry = (data.get("raw_inquiry") or "").strip()
    content_hash = data.get("content_hash") or compute_content_hash(
        email, raw_inquiry or f"{buyer_name}|{data.get('company', '')}|{data.get('product_interest', '')}"
    )
    missing_specs = data.get("missing_specs")
    if not isinstance(missing_specs, list):
        missing_specs = []

    last_contact_at = data.get("last_contact_at") or now_iso
    last_inbound_at = data.get("last_inbound_at") or now_iso
    next_follow_up_at = data.get("next_follow_up_at")
    created_at = data.get("created_at") or now_iso

    quote_amount = data.get("quote_amount")
    if quote_amount in ("", None):
        quote_amount_val: Optional[float] = None
    else:
        quote_amount_val = float(quote_amount)

    cur = conn.execute(
        """
        INSERT INTO leads (
            buyer_name, company, email, whatsapp, country, timezone,
            channel, stage, product_sku, product_interest, quantity,
            incoterm, destination_port, target_delivery, specs_summary,
            missing_specs_json, quote_amount, quote_currency, raw_inquiry,
            content_hash, last_contact_at, last_inbound_at, next_follow_up_at,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            buyer_name,
            (data.get("company") or "").strip(),
            email,
            (data.get("whatsapp") or "").strip(),
            (data.get("country") or "").strip(),
            (data.get("timezone") or "UTC").strip() or "UTC",
            channel,
            stage,
            (data.get("product_sku") or "").strip(),
            (data.get("product_interest") or "").strip(),
            (data.get("quantity") or "").strip(),
            (data.get("incoterm") or "").strip().upper(),
            (data.get("destination_port") or "").strip(),
            (data.get("target_delivery") or "").strip(),
            (data.get("specs_summary") or "").strip(),
            json.dumps(missing_specs, ensure_ascii=False),
            quote_amount_val,
            (data.get("quote_currency") or "USD").strip().upper() or "USD",
            raw_inquiry,
            content_hash,
            last_contact_at,
            last_inbound_at,
            next_follow_up_at,
            created_at,
            now_iso,
        ),
    )
    lead_id = int(cur.lastrowid)

    if initial_event_summary is not None or raw_inquiry:
        summary = initial_event_summary or f"Inbound inquiry received via {channel}"
        conn.execute(
            """
            INSERT INTO timeline_events (
                lead_id, event_type, channel, summary, body, quote_amount, quote_currency, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lead_id,
                "inbound_inquiry",
                channel,
                summary,
                raw_inquiry,
                None,
                "",
                created_at,
            ),
        )
    conn.commit()
    lead = get_lead(conn, lead_id, include_timeline=True)
    assert lead is not None
    return lead


def update_lead(
    conn: sqlite3.Connection,
    lead_id: int,
    updates: Dict[str, Any],
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    existing = get_lead(conn, lead_id)
    if not existing:
        return None
    ref_now = now or utc_now()
    now_iso = format_iso(ref_now) or ""

    allowed_str_fields = (
        "buyer_name",
        "company",
        "email",
        "whatsapp",
        "country",
        "timezone",
        "channel",
        "product_sku",
        "product_interest",
        "quantity",
        "incoterm",
        "destination_port",
        "target_delivery",
        "specs_summary",
        "quote_currency",
        "raw_inquiry",
        "last_contact_at",
        "last_inbound_at",
        "next_follow_up_at",
    )
    sets: List[str] = []
    params: List[Any] = []

    old_stage = existing["stage"]
    new_stage = None
    if "stage" in updates and updates["stage"]:
        candidate = str(updates["stage"]).strip().lower()
        if candidate not in STAGES:
            raise ValueError(f"Invalid stage: {candidate}")
        sets.append("stage = ?")
        params.append(candidate)
        new_stage = candidate

    for field in allowed_str_fields:
        if field in updates:
            val = updates[field]
            if field in ("last_inbound_at", "next_follow_up_at") and (val is None or val == ""):
                sets.append(f"{field} = NULL")
            else:
                text_val = "" if val is None else str(val).strip()
                if field in ("incoterm", "quote_currency"):
                    text_val = text_val.upper()
                sets.append(f"{field} = ?")
                params.append(text_val)

    if "quote_amount" in updates:
        qa = updates["quote_amount"]
        if qa in ("", None):
            sets.append("quote_amount = NULL")
        else:
            sets.append("quote_amount = ?")
            params.append(float(qa))

    if "missing_specs" in updates and isinstance(updates["missing_specs"], list):
        sets.append("missing_specs_json = ?")
        params.append(json.dumps(updates["missing_specs"], ensure_ascii=False))

    if not sets:
        return get_lead(conn, lead_id, include_timeline=True)

    sets.append("updated_at = ?")
    params.append(now_iso)
    params.append(lead_id)

    conn.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id = ?", params)

    if new_stage and new_stage != old_stage:
        conn.execute(
            """
            INSERT INTO timeline_events (
                lead_id, event_type, channel, summary, body, quote_amount, quote_currency, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lead_id,
                "stage_change",
                "system",
                f"Stage changed: {old_stage} -> {new_stage}",
                "",
                None,
                "",
                now_iso,
            ),
        )
    conn.commit()
    return get_lead(conn, lead_id, include_timeline=True)


def add_timeline_event(
    conn: sqlite3.Connection,
    lead_id: int,
    event_type: str,
    summary: str,
    body: str = "",
    channel: str = "",
    quote_amount: Optional[float] = None,
    quote_currency: str = "",
    next_follow_up_at: Optional[str] = None,
    advance_stage: Optional[str] = None,
    update_last_contact: bool = True,
    now: Optional[datetime] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    lead = get_lead(conn, lead_id)
    if not lead:
        raise ValueError(f"Lead {lead_id} not found")
    ref_now = now or utc_now()
    now_iso = format_iso(ref_now) or ""
    ev_type = event_type if event_type in EVENT_TYPES else "note"

    qa_val: Optional[float] = None
    if quote_amount not in ("", None):
        qa_val = float(quote_amount)
    qc_val = (quote_currency or lead.get("quote_currency") or "USD").strip().upper()

    cur = conn.execute(
        """
        INSERT INTO timeline_events (
            lead_id, event_type, channel, summary, body, quote_amount, quote_currency, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead_id,
            ev_type,
            (channel or "").strip(),
            summary.strip(),
            (body or "").strip(),
            qa_val,
            qc_val if qa_val is not None else "",
            now_iso,
        ),
    )
    event_id = int(cur.lastrowid)

    lead_updates: List[str] = ["updated_at = ?"]
    params: List[Any] = [now_iso]

    if update_last_contact and ev_type in (
        "outbound_email",
        "outbound_whatsapp",
        "quote_sent",
        "sample_sent",
        "inbound_reply",
        "inbound_inquiry",
    ):
        lead_updates.append("last_contact_at = ?")
        params.append(now_iso)
    if ev_type in ("inbound_reply", "inbound_inquiry"):
        lead_updates.append("last_inbound_at = ?")
        params.append(now_iso)
    if qa_val is not None:
        lead_updates.append("quote_amount = ?")
        params.append(qa_val)
        lead_updates.append("quote_currency = ?")
        params.append(qc_val)
    if next_follow_up_at is not None:
        if next_follow_up_at == "":
            lead_updates.append("next_follow_up_at = NULL")
        else:
            lead_updates.append("next_follow_up_at = ?")
            params.append(next_follow_up_at)

    old_stage = lead["stage"]
    target_stage = None
    if advance_stage and advance_stage in STAGES:
        target_stage = advance_stage
    elif ev_type == "quote_sent" and old_stage in ("new", "clarifying"):
        target_stage = "quoted"
    elif ev_type == "sample_sent" and old_stage in ("new", "clarifying", "quoted"):
        target_stage = "sample"
    elif ev_type in ("outbound_email", "outbound_whatsapp") and old_stage == "new":
        target_stage = "clarifying"

    if target_stage and target_stage != old_stage:
        lead_updates.append("stage = ?")
        params.append(target_stage)

    params.append(lead_id)
    conn.execute(f"UPDATE leads SET {', '.join(lead_updates)} WHERE id = ?", params)
    conn.commit()

    ev_row = conn.execute("SELECT * FROM timeline_events WHERE id = ?", (event_id,)).fetchone()
    updated_lead = get_lead(conn, lead_id, include_timeline=True)
    assert ev_row is not None and updated_lead is not None
    return dict(ev_row), updated_lead


def delete_lead(conn: sqlite3.Connection, lead_id: int) -> bool:
    cur = conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
    conn.commit()
    return cur.rowcount > 0
