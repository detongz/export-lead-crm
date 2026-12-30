#!/usr/bin/env python3
"""export-lead-crm CLI: init, serve, radar, export, import-csv, parse, doctor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from export_crm import __version__
from export_crm.csv_io import export_leads_to_csv, import_leads_from_csv
from export_crm.db import (
    get_connection,
    get_settings,
    init_db,
    list_leads,
    list_products,
    parse_iso,
    resolve_db_path,
    utc_now,
)
from export_crm.demo_data import SYNTHETIC_DISCLAIMER, seed_demo_data
from export_crm.drafter import get_ai_config
from export_crm.parser import parse_inquiry
from export_crm.radar import BUCKET_META, build_radar_report, evaluate_lead_radar
from export_crm.server import create_server

BUCKET_ICONS = {
    "overdue_first_reply": "[RED   ]",
    "day3_quote_check": "[ORANGE]",
    "day7_value_followup": "[YELLOW]",
    "day14_keep_warm": "[GRAY  ]",
    "due_soon": "[DUE   ]",
    "on_track": "[OK    ]",
    "closed": "[CLOSED]",
}


def cmd_init(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    if args.force and db_path.exists():
        db_path.unlink()
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(db_path) + suffix)
            if sidecar.exists():
                sidecar.unlink()

    now = parse_iso(args.now) if args.now else utc_now()
    init_db(str(db_path), now=now)
    print(f"Initialized SQLite WAL database: {db_path}")

    if args.demo:
        conn = get_connection(str(db_path))
        try:
            existing = list_leads(conn)
            if existing and not args.force:
                print(
                    f"Database already has {len(existing)} leads. Use --force to reset demo data."
                )
                return 0
            counts = seed_demo_data(conn, now=now)
            settings = get_settings(conn)
            print(f"[{SYNTHETIC_DISCLAIMER}]")
            print(
                f"Seeded {counts['products']} synthetic products and {counts['leads']} synthetic export leads."
            )
            print(f"Webhook token: {settings.get('webhook_token')}")
        finally:
            conn.close()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        init_db(str(db_path))
    server = create_server(
        host=args.host,
        port=args.port,
        db_path=str(db_path),
        webhook_token=args.webhook_token,
    )
    url = f"http://{args.host}:{server.server_port}"
    print(f"export-lead-crm v{__version__} listening on {url}")
    print(f"Database (WAL): {db_path}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
    return 0


def cmd_radar(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        print(f"Database not found at {db_path}. Run `python3 crm.py init --demo` first.", file=sys.stderr)
        return 1

    now = parse_iso(args.now) if args.now else utc_now()
    conn = get_connection(str(db_path))
    try:
        leads = list_leads(conn)
        settings = get_settings(conn)
    finally:
        conn.close()

    report = build_radar_report(leads, now=now)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if settings.get("is_demo") == "true":
        print(f"*** {SYNTHETIC_DISCLAIMER} ***")
    print(f"Silence Radar @ {report['as_of']}  |  Rescue needed: {report['rescue_count']} / {report['total_leads']} leads")
    print("-" * 92)
    counts = report["bucket_counts"]
    print(
        f"  RED Overdue First Reply (>12h): {counts['overdue_first_reply']}   "
        f"ORANGE Day-3 Quote Check: {counts['day3_quote_check']}   "
        f"YELLOW Day-7 Follow-up: {counts['day7_value_followup']}   "
        f"GRAY Day-14 Keep-Warm: {counts['day14_keep_warm']}"
    )
    print("-" * 92)

    items = report["leads"] if args.all else report["rescue_leads"]
    if not items:
        print("All active leads are within healthy follow-up cadence.")
        return 0

    for item in items:
        icon = BUCKET_ICONS.get(item["radar_bucket"], "[INFO  ]")
        silence = (
            f"{item['silence_hours']:.0f}h"
            if item["silence_hours"] < 48
            else f"{item['silence_days']:.1f}d"
        )
        lc = item["local_clock"]
        clock_flag = "OK" if lc["ok_to_ping"] else "NIGHT"
        quote = f"{item['quote_currency']} {item['quote_amount']:,.0f}" if item.get("quote_amount") else "-"
        print(
            f"{icon} #{item['id']:<3} {item['buyer_name']} ({item['company'] or item['country'] or '-'}) | "
            f"Stage: {item['stage']:<11} | Silent: {silence:<5} | Quote: {quote:<11} | "
            f"Local: {lc['local_time']} {lc['tz_abbr']} [{clock_flag}]"
        )
        action = BUCKET_META[item["radar_bucket"]]["action_en"]
        missing_count = len(item.get("missing_specs") or [])
        missing_note = f" | Missing specs: {missing_count}" if missing_count else ""
        print(f"         Product: {item['product_interest'] or item['product_sku'] or '-'} | Next: {action}{missing_note}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        print(f"Database not found at {db_path}.", file=sys.stderr)
        return 1
    now = parse_iso(args.now) if args.now else utc_now()
    conn = get_connection(str(db_path))
    try:
        leads = [evaluate_lead_radar(lead, now=now) for lead in list_leads(conn)]
    finally:
        conn.close()

    if args.format == "json":
        payload = json.dumps(leads, ensure_ascii=False, indent=2)
    else:
        payload = export_leads_to_csv(leads, include_bom=args.bom)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
        print(f"Exported {len(leads)} leads to {out_path}")
    else:
        sys.stdout.write(payload)
    return 0


def cmd_import_csv(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    init_db(str(db_path))
    csv_text = Path(args.file).read_text(encoding="utf-8")
    now = parse_iso(args.now) if args.now else utc_now()
    conn = get_connection(str(db_path))
    try:
        res = import_leads_from_csv(conn, csv_text, now=now)
    finally:
        conn.close()
    print(
        f"Imported {res['created_count']} leads, skipped {res['skipped_duplicates']} duplicates, {res['error_count']} errors."
    )
    for err in res["errors"]:
        print(f"  - {err}", file=sys.stderr)
    return 0


def cmd_parse(args: argparse.Namespace) -> int:
    raw_text = args.text if args.text else sys.stdin.read()
    products = []
    db_path = resolve_db_path(args.db)
    if db_path.exists():
        conn = get_connection(str(db_path))
        try:
            products = list_products(conn)
        finally:
            conn.close()
    parsed = parse_inquiry(raw_text, products=products)
    print(json.dumps(parsed, ensure_ascii=False, indent=2))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(args.db)
    checks = {
        "version": __version__,
        "python": sys.version.split()[0],
        "db_path": str(db_path),
        "db_exists": db_path.exists(),
        "ai": get_ai_config(),
    }
    if db_path.exists():
        conn = get_connection(str(db_path))
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            checks["journal_mode"] = mode
            checks["products_count"] = len(list_products(conn))
            checks["leads_count"] = len(list_leads(conn))
            checks["is_demo"] = get_settings(conn).get("is_demo") == "true"
        finally:
            conn.close()
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="crm.py",
        description="export-lead-crm — Minimal open-source AI anti-silence CRM for export teams.",
    )
    parser.add_argument("--db", default=None, help="Path to SQLite database (default: data/export_lead_crm.sqlite3)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize database (add --demo for synthetic sample leads & products)")
    p_init.add_argument("--demo", action="store_true", help="Seed 100%% synthetic demo leads & products")
    p_init.add_argument("--force", action="store_true", help="Reset existing database file before initializing")
    p_init.add_argument("--now", default=None, help="Optional UTC ISO-8601 timestamp for deterministic seeding")
    p_init.set_defaults(func=cmd_init)

    p_serve = sub.add_parser("serve", help="Run local Web workbench and Webhook JSON API")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8788, help="Bind port (default: 8788)")
    p_serve.add_argument("--webhook-token", default=None, help="Override X-Webhook-Token for POST /api/webhook/inquiry")
    p_serve.set_defaults(func=cmd_serve)

    p_radar = sub.add_parser("radar", help="Print Silence Radar rescue queue in terminal")
    p_radar.add_argument("--now", default=None, help="Optional UTC ISO-8601 timestamp for deterministic testing")
    p_radar.add_argument("--all", action="store_true", help="Include on-track and closed leads")
    p_radar.add_argument("--json", action="store_true", help="Output JSON report")
    p_radar.set_defaults(func=cmd_radar)

    p_export = sub.add_parser("export", help="Export leads as CSV or JSON")
    p_export.add_argument("--format", choices=("csv", "json"), default="csv", help="Output format (default: csv)")
    p_export.add_argument("--output", "-o", default=None, help="Output file path (default: stdout)")
    p_export.add_argument("--bom", action="store_true", help="Include UTF-8 BOM for Excel CSV compatibility")
    p_export.add_argument("--now", default=None, help="Optional UTC ISO-8601 timestamp")
    p_export.set_defaults(func=cmd_export)

    p_imp = sub.add_parser("import-csv", help="Batch import leads from a CSV spreadsheet")
    p_imp.add_argument("file", help="Path to CSV file")
    p_imp.add_argument("--now", default=None, help="Optional UTC ISO-8601 timestamp")
    p_imp.set_defaults(func=cmd_import_csv)

    p_parse = sub.add_parser("parse", help="Test offline inquiry parser on raw text")
    p_parse.add_argument("--text", default=None, help="Raw inquiry text (reads stdin if omitted)")
    p_parse.set_defaults(func=cmd_parse)

    p_doc = sub.add_parser("doctor", help="Self-check SQLite WAL database and optional AI configuration")
    p_doc.set_defaults(func=cmd_doctor)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
