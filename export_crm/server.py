"""Zero-dependency ThreadingHTTPServer JSON API, Webhook endpoint, and static Web UI."""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import sqlite3
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import __version__
from .csv_io import export_leads_to_csv, import_leads_from_csv
from .db import (
    add_timeline_event,
    compute_content_hash,
    create_lead,
    delete_lead,
    delete_product,
    find_recent_duplicate,
    format_iso,
    get_connection,
    get_lead,
    get_product_by_sku,
    get_settings,
    init_db,
    list_leads,
    list_products,
    parse_iso,
    set_setting,
    update_lead,
    upsert_product,
    utc_now,
)
from .demo_data import SYNTHETIC_DISCLAIMER
from .drafter import generate_follow_up_draft, get_ai_config
from .parser import MISSING_SPEC_LABELS, compute_missing_specs, parse_inquiry
from .radar import build_radar_report, evaluate_lead_radar

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB


class CRMHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        db_path: str,
        webhook_token_override: Optional[str] = None,
        now_provider: Optional[Any] = None,
    ) -> None:
        self.db_path = db_path
        self.webhook_token_override = webhook_token_override
        self.now_provider = now_provider
        super().__init__(server_address, CRMRequestHandler)

    def current_time(self) -> datetime:
        if callable(self.now_provider):
            return self.now_provider()
        return utc_now()


class CRMRequestHandler(BaseHTTPRequestHandler):
    server: CRMHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("EXPORT_CRM_QUIET") == "1":
            return
        super().log_message(format, *args)

    def _open_db(self) -> sqlite3.Connection:
        return get_connection(self.server.db_path)

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, content_type: str, data: bytes, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> Dict[str, Any]:
        length_raw = self.headers.get("Content-Length", "0")
        try:
            length = int(length_raw)
        except ValueError:
            raise ValueError("Invalid Content-Length")
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request body too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON payload: {exc}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _resolve_now(self, query: Dict[str, Any]) -> datetime:
        now_param = query.get("now", [None])[0]
        if now_param:
            parsed = parse_iso(now_param)
            if parsed:
                return parsed
        return self.server.current_time()

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
        if ".." in Path(rel).parts:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden path"})
            return
        web_root = WEB_DIR.resolve()
        target = (web_root / rel).resolve()
        try:
            in_root = os.path.commonpath([str(web_root), str(target)]) == str(web_root)
        except ValueError:
            in_root = False
        if not in_root or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        conn = self._open_db()
        try:
            now = self._resolve_now(query)

            if path == "/api/health":
                settings = get_settings(conn)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "version": __version__,
                        "is_demo": settings.get("is_demo") == "true",
                        "demo_disclaimer": SYNTHETIC_DISCLAIMER,
                        "ai": get_ai_config(),
                    },
                )
                return

            if path == "/api/meta":
                settings = get_settings(conn)
                # Expose webhook token only for local admin UX snippet
                token = self.server.webhook_token_override or os.environ.get("WEBHOOK_TOKEN") or settings.get("webhook_token", "")
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "version": __version__,
                        "is_demo": settings.get("is_demo") == "true",
                        "demo_disclaimer": SYNTHETIC_DISCLAIMER,
                        "settings": {
                            "company_name": settings.get("company_name", ""),
                            "sender_name": settings.get("sender_name", ""),
                            "sender_title": settings.get("sender_title", ""),
                            "default_currency": settings.get("default_currency", "USD"),
                            "dedupe_window_hours": int(settings.get("dedupe_window_hours", "24")),
                            "webhook_token": token,
                        },
                        "ai": get_ai_config(),
                        "missing_spec_labels": MISSING_SPEC_LABELS,
                    },
                )
                return

            if path == "/api/radar":
                leads = list_leads(conn)
                report = build_radar_report(leads, now=now)
                self._send_json(HTTPStatus.OK, report)
                return

            if path == "/api/leads":
                stage = query.get("stage", [None])[0]
                leads = list_leads(conn, stage=stage)
                enriched = [evaluate_lead_radar(item, now=now) for item in leads]
                self._send_json(HTTPStatus.OK, {"leads": enriched, "count": len(enriched)})
                return

            if path.startswith("/api/leads/"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 3 and parts[2].isdigit():
                    lead_id = int(parts[2])
                    lead = get_lead(conn, lead_id, include_timeline=True)
                    if not lead:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Lead not found"})
                        return
                    enriched = evaluate_lead_radar(lead, now=now)
                    self._send_json(HTTPStatus.OK, {"lead": enriched})
                    return

            if path == "/api/products":
                self._send_json(HTTPStatus.OK, {"products": list_products(conn)})
                return

            if path == "/api/export/csv":
                leads = list_leads(conn)
                evaluated = [evaluate_lead_radar(item, now=now) for item in leads]
                bom = query.get("bom", ["0"])[0] == "1"
                csv_data = export_leads_to_csv(evaluated, include_bom=bom).encode("utf-8")
                self._send_bytes(
                    HTTPStatus.OK,
                    "text/csv; charset=utf-8",
                    csv_data,
                    extra_headers={"Content-Disposition": 'attachment; filename="export-leads.csv"'},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        finally:
            conn.close()

    def do_POST(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        conn = self._open_db()
        try:
            now = self._resolve_now(query)
            body = self._read_json_body()

            # 1. Website form Webhook with X-Webhook-Token & idempotency window
            if path == "/api/webhook/inquiry":
                settings = get_settings(conn)
                expected_token = (
                    self.server.webhook_token_override
                    or os.environ.get("WEBHOOK_TOKEN")
                    or settings.get("webhook_token", "")
                )
                provided_token = (self.headers.get("X-Webhook-Token") or "").strip()
                if not expected_token or not hmac.compare_digest(
                    provided_token.encode("utf-8"), expected_token.encode("utf-8")
                ):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid or missing X-Webhook-Token"})
                    return

                raw_text = str(body.get("message") or body.get("raw_inquiry") or body.get("inquiry") or "").strip()
                if not raw_text and not body.get("email") and not body.get("buyer_name"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Inquiry message or buyer contact is required"})
                    return

                products = list_products(conn)
                parsed = parse_inquiry(raw_text, products=products, hints=body)
                if not parsed.get("channel") or parsed["channel"] == "manual":
                    parsed["channel"] = "web_form"

                dedupe_hours = int(settings.get("dedupe_window_hours", "24"))
                digest_basis = raw_text or f"{parsed['buyer_name']}|{parsed['company']}|{parsed['product_interest']}|{parsed['quantity']}"
                content_hash = compute_content_hash(parsed.get("email", ""), digest_basis)

                existing = find_recent_duplicate(
                    conn,
                    email=parsed.get("email", ""),
                    content_hash=content_hash,
                    window_hours=dedupe_hours,
                    now=now,
                )
                if existing:
                    enriched = evaluate_lead_radar(existing, now=now)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "status": "deduplicated",
                            "deduplicated": True,
                            "lead": enriched,
                        },
                    )
                    return

                parsed["content_hash"] = content_hash
                lead = create_lead(
                    conn,
                    parsed,
                    now=now,
                    initial_event_summary=f"Webhook inquiry captured ({parsed['channel']})",
                )
                enriched = evaluate_lead_radar(lead, now=now)
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "status": "created",
                        "deduplicated": False,
                        "lead": enriched,
                    },
                )
                return

            # 2. Parse raw text preview (Paste-to-Lead)
            if path == "/api/parse":
                raw_text = str(body.get("raw_text") or body.get("text") or "").strip()
                if not raw_text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "raw_text is required"})
                    return
                products = list_products(conn)
                parsed = parse_inquiry(raw_text, products=products, hints=body.get("hints") or {})
                self._send_json(HTTPStatus.OK, {"parsed": parsed})
                return

            # 3. Create Lead directly (from Paste-to-Lead or Manual entry)
            if path == "/api/leads":
                products = list_products(conn)
                raw_text = str(body.get("raw_inquiry") or "").strip()
                if body.get("auto_parse") and raw_text:
                    parsed = parse_inquiry(raw_text, products=products, hints=body)
                    payload = dict(parsed)
                    for k, v in body.items():
                        if v not in (None, "") and k != "auto_parse":
                            payload[k] = v
                else:
                    payload = dict(body)
                if "missing_specs" not in payload:
                    payload["missing_specs"] = compute_missing_specs(payload)
                lead = create_lead(conn, payload, now=now)
                self._send_json(HTTPStatus.CREATED, {"lead": evaluate_lead_radar(lead, now=now)})
                return

            # 4. Lead sub-actions: timeline event, mark followed up, generate draft
            if path.startswith("/api/leads/"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[2].isdigit():
                    lead_id = int(parts[2])
                    action = parts[3]

                    if action == "events":
                        summary = str(body.get("summary") or "").strip()
                        if not summary:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Event summary is required"})
                            return
                        next_due = body.get("next_follow_up_at")
                        if not next_due and body.get("remind_in_days"):
                            days = float(body["remind_in_days"])
                            next_due = format_iso(now + timedelta(days=days))
                        event, updated = add_timeline_event(
                            conn,
                            lead_id=lead_id,
                            event_type=str(body.get("event_type") or "note"),
                            summary=summary,
                            body=str(body.get("body") or ""),
                            channel=str(body.get("channel") or ""),
                            quote_amount=body.get("quote_amount"),
                            quote_currency=str(body.get("quote_currency") or ""),
                            next_follow_up_at=next_due,
                            advance_stage=body.get("advance_stage"),
                            update_last_contact=bool(body.get("update_last_contact", True)),
                            now=now,
                        )
                        self._send_json(
                            HTTPStatus.CREATED,
                            {"event": event, "lead": evaluate_lead_radar(updated, now=now)},
                        )
                        return

                    if action == "draft":
                        lead = get_lead(conn, lead_id, include_timeline=True)
                        if not lead:
                            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Lead not found"})
                            return
                        sku = str(body.get("product_sku") or lead.get("product_sku") or "").strip()
                        product = get_product_by_sku(conn, sku) if sku else None
                        settings = get_settings(conn)
                        evaluated = evaluate_lead_radar(lead, now=now)
                        draft = generate_follow_up_draft(
                            evaluated,
                            product=product,
                            settings=settings,
                            channel=str(body.get("channel") or "email"),
                            language=str(body.get("language") or "en"),
                            use_ai=bool(body.get("use_ai", False)),
                        )
                        self._send_json(HTTPStatus.OK, {"draft": draft})
                        return

                    if action == "mark-followed-up":
                        lead = get_lead(conn, lead_id)
                        if not lead:
                            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Lead not found"})
                            return
                        chan = str(body.get("channel") or "email").lower()
                        ev_type = "outbound_whatsapp" if chan == "whatsapp" else "outbound_email"
                        remind_days = float(body.get("remind_in_days", 3))
                        next_due = body.get("next_follow_up_at") or format_iso(now + timedelta(days=remind_days))
                        summary = str(body.get("summary") or f"Sent {chan} follow-up").strip()
                        event, updated = add_timeline_event(
                            conn,
                            lead_id=lead_id,
                            event_type=ev_type,
                            summary=summary,
                            body=str(body.get("body") or ""),
                            channel=chan,
                            next_follow_up_at=next_due,
                            advance_stage=body.get("advance_stage"),
                            update_last_contact=True,
                            now=now,
                        )
                        self._send_json(
                            HTTPStatus.OK,
                            {"event": event, "lead": evaluate_lead_radar(updated, now=now)},
                        )
                        return

            # 5. Products upsert
            if path == "/api/products":
                prod = upsert_product(conn, body, now=now)
                self._send_json(HTTPStatus.CREATED, {"product": prod})
                return

            # 6. CSV batch import
            if path == "/api/import/csv":
                csv_text = str(body.get("csv_text") or "")
                if not csv_text.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "csv_text is required"})
                    return
                settings = get_settings(conn)
                window = int(settings.get("dedupe_window_hours", "24"))
                result = import_leads_from_csv(conn, csv_text, dedupe_window_hours=window, now=now)
                self._send_json(HTTPStatus.OK, result)
                return

            # 7. Update settings
            if path == "/api/settings":
                editable = ("company_name", "sender_name", "sender_title", "default_currency", "dedupe_window_hours")
                for key in editable:
                    if key in body and body[key] is not None:
                        val = str(body[key]).strip()
                        if key == "dedupe_window_hours":
                            hours = int(val)
                            if hours < 1 or hours > 720:
                                raise ValueError("dedupe_window_hours must be between 1 and 720")
                            val = str(hours)
                        set_setting(conn, key, val, now=now)
                conn.commit()
                self._send_json(HTTPStatus.OK, {"settings": get_settings(conn)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        finally:
            conn.close()

    def do_PATCH(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        conn = self._open_db()
        try:
            now = self._resolve_now(query)
            body = self._read_json_body()
            parts = [p for p in path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "leads" and parts[2].isdigit():
                lead_id = int(parts[2])
                existing = get_lead(conn, lead_id)
                if not existing:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Lead not found"})
                    return
                if "missing_specs" not in body:
                    merged = dict(existing)
                    merged.update(body)
                    body["missing_specs"] = compute_missing_specs(merged)
                updated = update_lead(conn, lead_id, body, now=now)
                assert updated is not None
                self._send_json(HTTPStatus.OK, {"lead": evaluate_lead_radar(updated, now=now)})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        finally:
            conn.close()

    def do_DELETE(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        conn = self._open_db()
        try:
            parts = [p for p in path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "leads" and parts[2].isdigit():
                ok = delete_lead(conn, int(parts[2]))
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND, {"deleted": ok})
                return
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "products" and parts[2].isdigit():
                ok = delete_product(conn, int(parts[2]))
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND, {"deleted": ok})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})
        finally:
            conn.close()


def create_server(
    host: str = "127.0.0.1",
    port: int = 8788,
    db_path: Optional[str] = None,
    webhook_token: Optional[str] = None,
    now_provider: Optional[Any] = None,
) -> CRMHTTPServer:
    resolved = str(init_db(db_path))
    return CRMHTTPServer(
        (host, port),
        db_path=resolved,
        webhook_token_override=webhook_token,
        now_provider=now_provider,
    )
