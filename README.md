# export-lead-crm

**A minimal, zero-dependency, open-source AI anti-silence CRM built for export websites and B2B foreign trade teams.**

[简体中文文档 (README.zh-CN.md)](./README.zh-CN.md)

> **SYNTHETIC DEMO — Fictional buyers, SKUs & quotes only.**
> All built-in demo leads (`@example.com`), buyer companies, phone numbers, SKUs, and quotes are 100% fictional and synthesized for testing and demonstration. No real customer or production data is included in this repository.

---

## Why export-lead-crm?

Export teams running independent websites often lose their highest-intent inquiries in messy spreadsheets and buried email threads—while enterprise CRMs (Salesforce, HubSpot) drown small teams in bloated fields.

`export-lead-crm` focuses on one high-leverage job: **preventing overseas inquiries from going silent after contact or quotation**.

- **Zero dependency hell**: Runs on pure Python 3.8+/3.9+ standard library (`sqlite3` WAL + `ThreadingHTTPServer`) and vanilla HTML5/CSS3/ES6. **No `pip install`, no npm build step, no external CDN.** Uses `<20 MB` RAM and backs up by copying a single `.sqlite3` file.
- **Bilingual Workbench (中文 / English)**: Instant one-click UI toggle, responsive on desktop and mobile.
- **Offline-first + Optional BYOK AI**: Works out of the box with no API keys using a high-precision local inquiry parser and fact-grounded follow-up engine; optionally plug in any OpenAI-compatible model (`OpenAI`, `DeepSeek`, `OpenRouter`, local `vLLM`, etc.) via environment variables. **Never auto-sends messages.**

---

## Interface Preview

### 1. Silence Radar (`防沉默雷达`)
![Silence Radar Preview](./docs/preview-radar.png)

### 2. Lead Workspace: Grounded Drafter & Timeline
![Lead Drawer Preview](./docs/preview-drawer.png)

---

## 30-Second Quick Start

```bash
# 1. Initialize a synthetic demo database (3 fictional SKUs + 8 fictional leads)
python3 crm.py init --demo

# 2. Launch the local web workbench & Webhook API
python3 crm.py serve --port 8788
# Open http://127.0.0.1:8788 in your browser

# 3. Check Silence Radar directly in your terminal (great for daily cron / bot alerts)
python3 crm.py radar

# 4. Export leads to Excel-friendly CSV
python3 crm.py export --format csv --bom -o leads.csv
```

For a **clean production database** (no synthetic demo data):

```bash
python3 crm.py init --db data/prod.sqlite3
WEBHOOK_TOKEN="your-secret-token" python3 crm.py serve --db data/prod.sqlite3 --port 8788
```

---

## 5 Core Capabilities

### 1. Multi-Channel Inquiry Capture (Webhook + Paste-to-Lead + CSV)
- **Idempotent Website Form Webhook** (`POST /api/webhook/inquiry`): Secured with `X-Webhook-Token` and automatic 24-hour email + content digest deduplication.
- **Paste-to-Lead**: Paste messy English/mixed email threads or WhatsApp messages to extract buyer name, company, country, timezone, email/WhatsApp, matched SKU, quantity, Incoterms (`EXW/FOB/CIF/DDP`), destination port, target delivery, and a **Missing Specs Before Quoting** checklist.
- **CSV Batch Import & Export**: Tolerant English & Chinese column header mapping to import and revive legacy Excel/CSV inquiry sheets in 10 seconds.

#### Website Form Webhook Example (`curl`)

```bash
curl -X POST http://127.0.0.1:8788/api/webhook/inquiry \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: YOUR_WEBHOOK_TOKEN" \
  -d '{
    "name": "Sofia Lind",
    "company": "Baltic Patio AB",
    "email": "sofia@balticpatio.example.com",
    "country": "Sweden",
    "message": "Need 15 sets ALU-PERG-400 CIF Gothenburg by May, 230V RAL 7016"
  }'
```

### 2. Silence Radar (`防沉默雷达`)
A lean 7-stage export funnel (`New → Clarifying → Quoted → Sample → Negotiating → Won / Paused`) paired with automatic silence tracking and **live buyer local-time windows** (so reps never ping WhatsApp at 2 AM buyer time):

| Priority | Bucket | Trigger Rule | Recommended Action |
| :--- | :--- | :--- | :--- |
| 🔴 **P1** | **Overdue First Reply** | `stage = new` & silent `>= 12h` (`>24h` critical) | Send grounded first reply & ask only missing specs |
| 🟠 **P2** | **Day-3 Quote Check** | Active post-reply lead silent `3–7 days` | Diagnose gap: spec fit, freight term (FOB/CIF/DDP), or target price |
| 🟡 **P3** | **Day-7 Value Follow-up** | Active lead silent `7–14 days` | Share production lead time or sample option—zero nagging |
| ⚪ **P4** | **14+ Day Keep-Warm** | Active lead silent `>= 14 days` | Polite close-the-loop check if project shifted quarters |

### 3. Zero-Hallucination Drafter Bound to Product Fact Sheets
- Maintain verified **Product Fact Sheets** (SKU, MOQ, bulk lead time, sample lead time, supported Incoterms, certifications, specs).
- Generate concise, cliché-free (no *"I hope this email finds you well"*) **Email** or **WhatsApp** drafts in **English, Spanish, or Chinese**.
- **Anti-hallucination guardrail**: Every MOQ, lead time, and certification comes strictly from the linked Product Fact Sheet. Unconfirmed prices render explicitly as `[Confirm Price]` with a human-review checkpoint list.
- Click **Copy Draft** then **Mark Followed Up (+3d)** to log the touchpoint, reset `last_contact_at`, advance `new → clarifying`, and schedule the next reminder.

### 4. Single-Lead Timeline & 3-Second Quick Log
Open any lead to inspect the original inquiry, full communication timeline, and recorded quotes, or log a note/quote with `+1d / +3d / +7d` reminder chips in 3 seconds.

### 5. CLI & Self-Check (`crm.py`)
- `python3 crm.py init [--demo] [--force]`
- `python3 crm.py serve [--host 127.0.0.1] [--port 8788] [--webhook-token ...]`
- `python3 crm.py radar [--now 2026-12-30T12:00:00Z] [--all] [--json]`
- `python3 crm.py export --format csv [--bom] [-o leads.csv]`
- `python3 crm.py import-csv old_leads.csv`
- `python3 crm.py doctor`

---

## Optional BYOK AI Configuration

No API key is required. To optionally enable LLM-enhanced drafting (OpenAI, DeepSeek, OpenRouter, local vLLM, or any OpenAI-compatible `/v1/chat/completions` endpoint):

```bash
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_API_KEY="sk-..."
export OPENAI_MODEL="gpt-4o-mini"
python3 crm.py serve --port 8788
```

Even when AI mode is toggled on in the drawer, drafts still pass through the Product Fact Sheet prompt constraints, cliché stripper, and `[Confirm Price]` post-check—and are **never sent automatically**.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Security & Privacy Defaults

- `.gitignore` excludes `data/`, `*.sqlite3*`, `.env`, and exported `*.csv` files so real buyer inquiries and credentials are never accidentally committed.
- Always run behind HTTPS (e.g. Caddy or Nginx reverse proxy) with a strong `WEBHOOK_TOKEN` when exposing `/api/webhook/inquiry` to a public website form.

---

## License

[MIT](./LICENSE)
