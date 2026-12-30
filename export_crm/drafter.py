"""Zero-hallucination follow-up drafter grounded in Product Fact Sheets (offline + optional BYOK LLM)."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

from .radar import evaluate_lead_radar

BANNED_CLICHES = (
    "i hope this email finds you well",
    "i hope this message finds you well",
    "hope this finds you well",
    "just checking in",
    "touching base",
    "per my last email",
    "please do not hesitate to contact",
    "looking forward to hearing from you soon",
)

MISSING_SPEC_QUESTIONS: Dict[str, Dict[str, str]] = {
    "missing_quantity": {
        "en": "Estimated order quantity (or container volume, e.g. 20GP/40HQ)",
        "es": "Cantidad estimada del pedido (o volumen de contenedor, ej. 20GP/40HQ)",
        "zh": "预计采购数量（或柜型，如 20GP/40HQ）",
    },
    "missing_incoterm": {
        "en": "Preferred trade term (EXW, FOB, CIF, or DDP)",
        "es": "Incoterm preferido (EXW, FOB, CIF o DDP)",
        "zh": "期望贸易条款（EXW / FOB / CIF / DDP）",
    },
    "missing_destination_port": {
        "en": "Destination port or delivery city for freight calculation",
        "es": "Puerto de destino o ciudad de entrega para calcular el flete",
        "zh": "目的港或收货城市（便于核算运费）",
    },
    "missing_specs_or_cert": {
        "en": "Required dimensions, voltage/finish, or market certifications",
        "es": "Dimensiones, voltaje/acabado o certificaciones requeridas",
        "zh": "具体尺寸、电压/表面工艺或目标市场认证要求",
    },
    "missing_target_delivery": {
        "en": "Target delivery date or project schedule",
        "es": "Fecha estimada de entrega o calendario del proyecto",
        "zh": "目标交期或项目排期",
    },
    "missing_contact_channel": {
        "en": "Best email or WhatsApp number for sending the quote sheet",
        "es": "Mejor correo o WhatsApp para enviar la cotización",
        "zh": "便于接收正式报价单的邮箱或 WhatsApp",
    },
}


def get_ai_config() -> Dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    base_url = (os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1") or "").strip().rstrip("/")
    model = (os.environ.get("OPENAI_MODEL", "gpt-4o-mini") or "").strip()
    return {
        "configured": bool(api_key),
        "base_url": base_url,
        "model": model,
    }


def _first_name(buyer_name: str) -> str:
    cleaned = (buyer_name or "").strip()
    if not cleaned or cleaned.lower() in ("unknown buyer", "inbound buyer"):
        return "there"
    return cleaned.split()[0]


def _format_quote(lead: Dict[str, Any]) -> Optional[str]:
    amt = lead.get("quote_amount")
    if amt in (None, ""):
        return None
    cur = (lead.get("quote_currency") or "USD").upper()
    try:
        num = float(amt)
        if num == int(num):
            return f"{cur} {int(num):,}"
        return f"{cur} {num:,.2f}"
    except (TypeError, ValueError):
        return None


def _collect_grounded_facts(product: Optional[Dict[str, Any]]) -> List[str]:
    if not product:
        return []
    facts: List[str] = [f"SKU: {product['sku']} ({product['name']})"]
    if product.get("moq"):
        facts.append(f"MOQ: {product['moq']}")
    if product.get("lead_time_days"):
        facts.append(f"Bulk lead time: {product['lead_time_days']}")
    if product.get("sample_lead_time_days"):
        facts.append(f"Sample lead time: {product['sample_lead_time_days']}")
    if product.get("incoterms_supported"):
        facts.append(f"Supported terms: {product['incoterms_supported']}")
    if product.get("certifications"):
        facts.append(f"Certifications: {product['certifications']}")
    if product.get("key_specs"):
        facts.append(f"Specs: {product['key_specs']}")
    return facts


def _fact_summary_sentence(product: Optional[Dict[str, Any]], lang: str) -> str:
    if not product:
        return ""
    bits: List[str] = []
    if lang == "zh":
        if product.get("moq"):
            bits.append(f"起订量 {product['moq']}")
        if product.get("lead_time_days"):
            bits.append(f"常规交期 {product['lead_time_days']}")
        if product.get("certifications"):
            bits.append(f"认证 {product['certifications']}")
        if product.get("incoterms_supported"):
            bits.append(f"支持 {product['incoterms_supported']}")
        return "；".join(bits)
    if lang == "es":
        if product.get("moq"):
            bits.append(f"MOQ {product['moq']}")
        if product.get("lead_time_days"):
            bits.append(f"plazo de producción {product['lead_time_days']}")
        if product.get("certifications"):
            bits.append(f"certificaciones {product['certifications']}")
        if product.get("incoterms_supported"):
            bits.append(f"términos {product['incoterms_supported']}")
        return ", ".join(bits)

    if product.get("moq"):
        bits.append(f"MOQ {product['moq']}")
    if product.get("lead_time_days"):
        bits.append(f"standard lead time {product['lead_time_days']}")
    if product.get("certifications"):
        bits.append(f"certifications: {product['certifications']}")
    if product.get("incoterms_supported"):
        bits.append(f"terms: {product['incoterms_supported']}")
    return " | ".join(bits)


def _missing_bullets(missing_specs: Sequence[str], lang: str, limit: int = 3) -> List[str]:
    out: List[str] = []
    for code in missing_specs:
        if code == "missing_contact_channel":
            continue
        q = MISSING_SPEC_QUESTIONS.get(code, {}).get(lang) or MISSING_SPEC_QUESTIONS.get(code, {}).get("en")
        if q:
            out.append(q)
        if len(out) >= limit:
            break
    return out


def _offline_draft(
    lead: Dict[str, Any],
    product: Optional[Dict[str, Any]],
    settings: Dict[str, str],
    channel: str,
    lang: str,
) -> Dict[str, str]:
    name = _first_name(lead.get("buyer_name", ""))
    product_label = (
        (product["name"] if product else "")
        or lead.get("product_interest")
        or lead.get("product_sku")
        or ("your inquiry" if lang == "en" else "su consulta" if lang == "es" else "您咨询的产品")
    )
    qty = (lead.get("quantity") or "").strip()
    incoterm = (lead.get("incoterm") or "").strip()
    dest = (lead.get("destination_port") or "").strip()
    quote_str = _format_quote(lead)
    price_token = quote_str if quote_str else "[Confirm Price]"
    bucket = lead.get("radar_bucket") or "on_track"
    stage = (lead.get("stage") or "new").lower()
    fact_line = _fact_summary_sentence(product, lang)
    sample_time = (product.get("sample_lead_time_days") or "").strip() if product else ""
    lead_time = (product.get("lead_time_days") or "").strip() if product else ""
    missing_qs = _missing_bullets(lead.get("missing_specs") or [], lang, limit=3)

    sender_name = settings.get("sender_name") or "Sales Desk"
    company_name = settings.get("company_name") or "Export Team"

    # Build localized drafts tailored by stage & silence bucket
    if lang == "zh":
        greeting = f"{name} 您好，"
        qty_bit = f"（{qty}）" if qty else ""
        if bucket == "overdue_first_reply" or stage == "new":
            subject = f"关于 {product_label}{qty_bit} 的规格确认与报价"
            lines = [greeting, "", f"收到您关于 {product_label}{qty_bit} 的询盘。"]
            if fact_line:
                lines.append(f"该款产品的基础出口参数供您参考：{fact_line}。")
            if missing_qs:
                lines.append("为了给您出具准确的正式报价（待核定单价：[Confirm Price]），请协助确认以下信息：")
                for idx, q in enumerate(missing_qs, 1):
                    lines.append(f"{idx}. {q}")
            else:
                lines.append(f"目前信息已基本齐备，我们核算后的报价为 {price_token}（确认后可立即发正式报价单）。")
        elif bucket == "day14_keep_warm":
            subject = f"{product_label} 项目进度简短确认"
            lines = [
                greeting,
                "",
                f"此前我们沟通了 {product_label}{qty_bit}（参考报价：{price_token}）。",
                "简短确认一下：这个采购项目是否已调整到下个季度，或已敲定其他供应商？如果暂时搁置，您回复一句即可，我后续不再打扰，需要时随时联系。",
            ]
        elif bucket == "day7_value_followup":
            subject = f"{product_label} 排产与寄样参考"
            schedule_note = f"当前大货常规交期为 {lead_time}" if lead_time else "近期产线排期相对紧凑"
            sample_note = f"，如需先测样，样品周期为 {sample_time}" if sample_time else ""
            lines = [
                greeting,
                "",
                f"跟进一下您之前评估的 {product_label}{qty_bit}（报价：{price_token}）。",
                f"同步一个实用信息：{schedule_note}{sample_note}。如果您这边需要调整贸易条款或分批出货方案，我可以按新口径重新核算一份。",
            ]
        elif bucket == "day3_quote_check" or stage == "quoted":
            subject = f"关于 {product_label} 报价（{price_token}）的简短核对"
            term_hint = f"（当前口径：{incoterm} {dest}）".strip() if (incoterm or dest) else ""
            lines = [
                greeting,
                "",
                f"前几天发给您的 {product_label}{qty_bit} 报价为 {price_token}{term_hint}。",
                "想直接确认一下卡点在哪里，方便我针对性调整：",
                "1. 产品规格或认证与项目要求有出入？",
                "2. 需要换算成其他贸易条款（如 FOB / CIF / DDP）？",
                "3. 目标单价与预算有差距？",
            ]
        elif stage == "sample":
            subject = f"{product_label} 样品测试进展确认"
            lt = f"确认后大货交期为 {lead_time}。" if lead_time else ""
            lines = [
                greeting,
                "",
                f"确认一下 {product_label} 样品目前是否已收到并开始测试？如有任何尺寸、包装或参数需要微调，直接告诉我即可。{lt}",
            ]
        else:
            subject = f"{product_label} 跟进确认（{price_token}）"
            lines = [greeting, "", f"关于 {product_label}{qty_bit}（参考金额：{price_token}），目前只需确认以下细节即可推进下一步："]
            if missing_qs:
                for idx, q in enumerate(missing_qs, 1):
                    lines.append(f"{idx}. {q}")
            elif fact_line:
                lines.append(f"产品核心参数确认：{fact_line}。")

        if channel == "whatsapp":
            wa_body = "\n".join(line for line in lines if line != "").replace(f"{greeting}\n", f"{greeting} ")
            return {"subject": "", "body": f"{wa_body}\n— {sender_name}, {company_name}"}
        lines.extend(["", f"顺祝商祺，\n{sender_name}\n{company_name}"])
        return {"subject": subject, "body": "\n".join(lines)}

    if lang == "es":
        greeting = f"Hola {name},"
        qty_bit = f" ({qty})" if qty else ""
        if bucket == "overdue_first_reply" or stage == "new":
            subject = f"Detalles para cotizar {product_label}{qty_bit}"
            lines = [greeting, "", f"Gracias por su consulta sobre {product_label}{qty_bit}."]
            if fact_line:
                lines.append(f"Datos confirmados de fábrica: {fact_line}.")
            if missing_qs:
                lines.append(f"Para enviarle una cotización exacta ({price_token}), solo necesitamos confirmar:")
                for q in missing_qs:
                    lines.append(f"- {q}")
            else:
                lines.append(f"Con los datos actuales podemos avanzar con la cotización ({price_token}) en cuanto confirme si requiere embalaje o logotipo personalizado.")
        elif bucket == "day14_keep_warm":
            subject = f"¿Sigue activo el proyecto de {product_label}?"
            lines = [
                greeting,
                "",
                f"Una consulta breve sobre {product_label}{qty_bit} ({price_token}): ¿este proyecto se movió a otro trimestre o ya cerraron proveedor?",
                "Si está en pausa, respóndame con una línea para no saturar su bandeja y retomamos cuando lo necesite.",
            ]
        elif bucket == "day7_value_followup":
            subject = f"Plazo de producción y muestra — {product_label}"
            lt = f"Nuestro plazo actual de producción es {lead_time}" if lead_time else "Estamos programando la siguiente ventana de producción"
            sp = f" (muestra lista en {sample_time})" if sample_time else ""
            lines = [
                greeting,
                "",
                f"Respecto a {product_label}{qty_bit} ({price_token}): {lt}{sp}.",
                "Si necesita recalcular bajo otro Incoterm o evaluar primero una muestra, dígame y se lo preparo hoy mismo.",
            ]
        elif bucket == "day3_quote_check" or stage == "quoted":
            subject = f"Revisión rápida de cotización — {product_label}"
            lines = [
                greeting,
                "",
                f"Sobre la cotización enviada para {product_label}{qty_bit} ({price_token}), ¿qué punto conviene ajustar?",
                "- Especificaciones técnicas o certificaciones",
                "- Base de flete / Incoterm (FOB, CIF o DDP)",
                "- Precio objetivo para su presupuesto",
            ]
        else:
            subject = f"Siguiente paso — {product_label}"
            lines = [greeting, "", f"Sobre {product_label}{qty_bit} ({price_token}), confirmemos el siguiente paso."]
            if fact_line:
                lines.append(f"Referencia de fábrica: {fact_line}.")
            for q in missing_qs:
                lines.append(f"- {q}")

        if channel == "whatsapp":
            compact = "\n".join(line for line in lines if line != "")
            return {"subject": "", "body": f"{compact}\n— {sender_name} ({company_name})"}
        lines.extend(["", f"Saludos,\n{sender_name}\n{company_name}"])
        return {"subject": subject, "body": "\n".join(lines)}

    # Default: English (direct, concise B2B export tone, zero fluff)
    greeting = f"Hi {name},"
    qty_bit = f" ({qty})" if qty else ""
    dest_bit = f" to {dest}" if dest else ""
    term_bit = f"{incoterm}{dest_bit}" if incoterm else dest

    if bucket == "overdue_first_reply" or stage == "new":
        subject = f"{product_label}{qty_bit} — specs & quote details"
        lines = [greeting, "", f"Thanks for reaching out about {product_label}{qty_bit}."]
        if fact_line:
            lines.append(f"Quick factory baseline: {fact_line}.")
        if missing_qs:
            lines.append(f"To send an exact quote ({price_token}) without guesswork, could you confirm:")
            for q in missing_qs:
                lines.append(f"- {q}")
        else:
            lines.append(f"We have your core requirements on file and can send the formal sheet at {price_token}—let me know if you need custom packaging or sample photos first.")
    elif bucket == "day14_keep_warm":
        subject = f"Closing the loop on {product_label}?"
        lines = [
            greeting,
            "",
            f"Quick check on your {product_label}{qty_bit} inquiry ({price_token}): has this project shifted to a later quarter, or did you move ahead with another option?",
            "A one-line reply is plenty—if it is on hold, I will pause follow-ups until you are ready.",
        ]
    elif bucket == "day7_value_followup":
        subject = f"Production lead time & sample option — {product_label}"
        lt = f"Current bulk lead time is {lead_time}" if lead_time else "We are locking in next month's production schedule"
        sp = f", and a pre-production sample takes {sample_time}" if sample_time else ""
        lines = [
            greeting,
            "",
            f"Following up on {product_label}{qty_bit} ({price_token}) with a practical update: {lt}{sp}.",
            "If you want us to re-run numbers on a different Incoterm or start with a sample unit first, reply with your preferred term and I will send the updated breakdown.",
        ]
    elif bucket == "day3_quote_check" or stage == "quoted":
        subject = f"Quick question on the {product_label} quote"
        basis = f" ({term_bit})" if term_bit else ""
        lines = [
            greeting,
            "",
            f"On the {price_token}{basis} quote for {product_label}{qty_bit}—which part needs adjustment on your side?",
            "- Spec or certification fit",
            "- Freight basis (e.g., switching between EXW / FOB / CIF / DDP)",
            "- Target unit price vs. budget",
            "Tell me which one is the gap and I will revise the sheet directly.",
        ]
    elif stage == "sample":
        subject = f"Sample feedback — {product_label}"
        lt = f" Once approved, bulk production takes {lead_time}." if lead_time else ""
        lines = [
            greeting,
            "",
            f"Has the {product_label} sample arrived for testing? Let me know if any dimension, finish, or packing detail needs tweaking before bulk pricing ({price_token}).{lt}",
        ]
    elif stage == "negotiating":
        subject = f"Next step on {product_label} PI & schedule"
        lt = f"Standard lead time is {lead_time} from deposit." if lead_time else ""
        lines = [
            greeting,
            "",
            f"Ready to finalize the {product_label}{qty_bit} order at {price_token}. {lt}".strip(),
            "Let me know if you need any wording update on the Proforma Invoice or shipping marks.",
        ]
    else:
        subject = f"Clarifying {product_label}{qty_bit} before quoting"
        lines = [greeting, "", f"To finalize the {product_label}{qty_bit} quote ({price_token}), we only need:"]
        if missing_qs:
            for q in missing_qs:
                lines.append(f"- {q}")
        elif fact_line:
            lines.append(f"Confirmed factory baseline: {fact_line}.")

    if channel == "whatsapp":
        # Ultra-scannable short WhatsApp message
        compact_lines = [ln for ln in lines if ln != ""]
        if len(compact_lines) > 5:
            compact_lines = compact_lines[:5]
        return {"subject": "", "body": "\n".join(compact_lines) + f"\n— {sender_name}, {company_name}"}

    lines.extend(["", f"Best,\n{sender_name}\n{company_name}"])
    return {"subject": subject, "body": "\n".join(lines)}


def _call_byok_openai(
    lead: Dict[str, Any],
    product: Optional[Dict[str, Any]],
    settings: Dict[str, str],
    channel: str,
    lang: str,
    grounded_facts: Sequence[str],
) -> Dict[str, str]:
    cfg = get_ai_config()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    quote_str = _format_quote(lead) or "[Confirm Price]"
    missing_qs = _missing_bullets(lead.get("missing_specs") or [], lang, limit=3)

    system_prompt = (
        "You are an experienced export sales manager drafting a short, human B2B follow-up. "
        "STRICT RULES:\n"
        "1. NEVER use clichés like 'I hope this email finds you well', 'Just checking in', 'Touching base', or 'Per my last email'.\n"
        "2. ZERO HALLUCINATION: Only cite MOQ, lead time, incoterms, certifications, or specs present in the provided Product Fact Sheet. "
        "NEVER invent prices, discounts, certifications, or stock counts.\n"
        "3. If quote_value is '[Confirm Price]', keep the literal placeholder '[Confirm Price]' wherever a price is mentioned.\n"
        "4. Return valid JSON with keys 'subject' (empty string for whatsapp) and 'body'."
    )
    user_payload = {
        "channel": channel,
        "language": lang,
        "radar_bucket": lead.get("radar_bucket"),
        "stage": lead.get("stage"),
        "buyer": {
            "name": lead.get("buyer_name"),
            "company": lead.get("company"),
            "country": lead.get("country"),
            "quantity": lead.get("quantity"),
            "incoterm": lead.get("incoterm"),
            "destination_port": lead.get("destination_port"),
            "quote_value": quote_str,
        },
        "missing_specs_to_ask": missing_qs,
        "product_fact_sheet": list(grounded_facts),
        "sender": {
            "name": settings.get("sender_name") or "Sales Desk",
            "company": settings.get("company_name") or "Export Team",
        },
    }

    req_body = json.dumps(
        {
            "model": cfg["model"],
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        }
    ).encode("utf-8")

    endpoint = f"{cfg['base_url']}/chat/completions"
    req = urllib.request.Request(
        endpoint,
        data=req_body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    content = raw["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    return {
        "subject": str(parsed.get("subject") or "").strip(),
        "body": str(parsed.get("body") or "").strip(),
    }


def _strip_cliches(text: str) -> str:
    cleaned = text
    for phrase in BANNED_CLICHES:
        cleaned = re.sub(re.escape(phrase) + r"[.,!]?\s*", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def generate_follow_up_draft(
    lead: Dict[str, Any],
    product: Optional[Dict[str, Any]] = None,
    settings: Optional[Dict[str, str]] = None,
    channel: str = "email",
    language: str = "en",
    use_ai: bool = False,
) -> Dict[str, Any]:
    """Generate a fact-sheet grounded follow-up draft with anti-hallucination guardrails."""
    settings = settings or {}
    chan = "whatsapp" if str(channel).lower() == "whatsapp" else "email"
    lang = str(language).lower()
    if lang not in ("en", "es", "zh"):
        lang = "en"

    evaluated = lead if "radar_bucket" in lead else evaluate_lead_radar(lead)
    grounded_facts = _collect_grounded_facts(product)

    engine = "offline-grounded"
    ai_note = ""
    draft: Optional[Dict[str, str]] = None

    if use_ai:
        if get_ai_config()["configured"]:
            try:
                draft = _call_byok_openai(evaluated, product, settings, chan, lang, grounded_facts)
                draft["body"] = _strip_cliches(draft["body"])
                # Anti-hallucination check: if lead has no recorded quote_amount, ensure [Confirm Price] is preserved if price/quote is discussed
                if evaluated.get("quote_amount") in (None, "") and "[Confirm Price]" not in draft["body"]:
                    if re.search(r"\b(price|quote|pricing|usd|\$|eur|€|报价|cotización)\b", draft["body"], re.IGNORECASE):
                        draft["body"] += "\n\n[Confirm Price]"
                engine = "byok-openai"
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError, RuntimeError) as exc:
                ai_note = f"AI fallback to offline engine ({exc.__class__.__name__})"
                draft = None
        else:
            ai_note = "OPENAI_API_KEY not set; using offline grounded engine"

    if not draft or not draft.get("body"):
        draft = _offline_draft(evaluated, product, settings, chan, lang)

    placeholders = sorted(set(re.findall(r"\[[A-Za-z0-9 _/\-]+\]", f"{draft['subject']} {draft['body']}")))
    warnings: List[str] = []
    if not product:
        warnings.append("No Product Fact Sheet linked—link a SKU to ground MOQ, lead time, and certifications.")
    if placeholders:
        warnings.append(f"Manual check required before sending: {', '.join(placeholders)}")
    if not evaluated.get("local_clock", {}).get("ok_to_ping", True):
        lc = evaluated["local_clock"]
        warnings.append(
            f"Buyer local time is {lc.get('local_time')} ({lc.get('tz_abbr')}, {lc.get('local_weekday')}) — consider scheduling for business hours."
        )
    if ai_note:
        warnings.append(ai_note)

    return {
        "engine": engine,
        "channel": chan,
        "language": lang,
        "subject": draft["subject"] if chan == "email" else "",
        "body": draft["body"],
        "grounded_facts": grounded_facts,
        "placeholders_to_verify": placeholders,
        "needs_human_review": True,
        "warnings": warnings,
    }
