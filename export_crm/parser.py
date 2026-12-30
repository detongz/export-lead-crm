"""Offline high-precision parser for unstructured export inquiries (Email / WhatsApp / Web Forms)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Country metadata: (canonical_name, iso2, iana_tz, fallback_utc_offset_hours, calling_code, keywords)
COUNTRY_CATALOG: List[Tuple[str, str, str, float, str, Tuple[str, ...]]] = [
    ("United States", "US", "America/New_York", -5.0, "+1", ("united states", "usa", "u.s.a", "u.s.", "los angeles", "long beach", "new york", "houston", "chicago", "miami", "seattle", "savannah", "california", "texas", "florida")),
    ("Canada", "CA", "America/Toronto", -5.0, "+1", ("canada", "toronto", "vancouver", "montreal", "calgary", "ontario")),
    ("United Kingdom", "GB", "Europe/London", 0.0, "+44", ("united kingdom", "uk", "england", "london", "felixstowe", "southampton", "manchester", "birmingham", "scotland")),
    ("Germany", "DE", "Europe/Berlin", 1.0, "+49", ("germany", "deutschland", "hamburg", "munich", "berlin", "frankfurt", "bavaria", "bremerhaven", "gmbh")),
    ("France", "FR", "Europe/Paris", 1.0, "+33", ("france", "paris", "le havre", "marseille", "lyon")),
    ("Spain", "ES", "Europe/Madrid", 1.0, "+34", ("spain", "espana", "españa", "madrid", "barcelona", "valencia", "bilbao", "s.l.")),
    ("Italy", "IT", "Europe/Rome", 1.0, "+39", ("italy", "italia", "milan", "rome", "genoa", "trieste", "naples")),
    ("Netherlands", "NL", "Europe/Amsterdam", 1.0, "+31", ("netherlands", "holland", "rotterdam", "amsterdam", "eindhoven", "b.v.")),
    ("Sweden", "SE", "Europe/Stockholm", 1.0, "+46", ("sweden", "stockholm", "gothenburg", "malmo", "malmö", "nordic")),
    ("Norway", "NO", "Europe/Oslo", 1.0, "+47", ("norway", "oslo", "bergen")),
    ("Denmark", "DK", "Europe/Copenhagen", 1.0, "+45", ("denmark", "copenhagen", "aarhus")),
    ("Poland", "PL", "Europe/Warsaw", 1.0, "+48", ("poland", "warsaw", "gdansk", "krakow")),
    ("Switzerland", "CH", "Europe/Zurich", 1.0, "+41", ("switzerland", "zurich", "geneva", "basel")),
    ("Belgium", "BE", "Europe/Brussels", 1.0, "+32", ("belgium", "antwerp", "brussels")),
    ("Australia", "AU", "Australia/Sydney", 10.0, "+61", ("australia", "sydney", "melbourne", "brisbane", "perth", "fremantle", "pty")),
    ("New Zealand", "NZ", "Pacific/Auckland", 12.0, "+64", ("new zealand", "auckland", "wellington")),
    ("United Arab Emirates", "AE", "Asia/Dubai", 4.0, "+971", ("uae", "u.a.e", "united arab emirates", "dubai", "jebel ali", "abu dhabi", "sharjah")),
    ("Saudi Arabia", "SA", "Asia/Riyadh", 3.0, "+966", ("saudi arabia", "riyadh", "jeddah", "dammam")),
    ("Singapore", "SG", "Asia/Singapore", 8.0, "+65", ("singapore",)),
    ("Japan", "JP", "Asia/Tokyo", 9.0, "+81", ("japan", "tokyo", "osaka", "yokohama", "nagoya", "kanto")),
    ("South Korea", "KR", "Asia/Seoul", 9.0, "+82", ("south korea", "korea", "seoul", "busan", "incheon")),
    ("Mexico", "MX", "America/Mexico_City", -6.0, "+52", ("mexico", "manzanillo", "monterrey", "guadalajara", "veracruz")),
    ("Brazil", "BR", "America/Sao_Paulo", -3.0, "+55", ("brazil", "brasil", "santos", "sao paulo", "rio de janeiro")),
    ("Chile", "CL", "America/Santiago", -4.0, "+56", ("chile", "santiago", "valparaiso", "san antonio")),
    ("India", "IN", "Asia/Kolkata", 5.5, "+91", ("india", "mumbai", "nhava sheva", "chennai", "delhi", "bangalore")),
    ("South Africa", "ZA", "Africa/Johannesburg", 2.0, "+27", ("south africa", "durban", "cape town", "johannesburg")),
    ("Malaysia", "MY", "Asia/Kuala_Lumpur", 8.0, "+60", ("malaysia", "port klang", "kuala lumpur", "penang")),
    ("Thailand", "TH", "Asia/Bangkok", 7.0, "+66", ("thailand", "bangkok", "laem chabang")),
    ("Vietnam", "VN", "Asia/Ho_Chi_Minh", 7.0, "+84", ("vietnam", "ho chi minh", "haiphong", "hanoi")),
    ("Indonesia", "ID", "Asia/Jakarta", 7.0, "+62", ("indonesia", "jakarta", "surabaya")),
    ("Turkey", "TR", "Europe/Istanbul", 3.0, "+90", ("turkey", "turkiye", "türkiye", "istanbul", "izmir", "mersin")),
    ("China", "CN", "Asia/Shanghai", 8.0, "+86", ("china", "shenzhen", "ningbo", "shanghai", "guangzhou", "qingdao", "xiamen")),
]

KNOWN_PORTS = (
    "Los Angeles", "Long Beach", "New York", "Houston", "Savannah", "Seattle", "Miami",
    "Toronto", "Vancouver", "Montreal",
    "Felixstowe", "Southampton", "London",
    "Hamburg", "Bremerhaven", "Rotterdam", "Antwerp", "Le Havre",
    "Valencia", "Barcelona", "Bilbao", "Genoa", "Gothenburg", "Stockholm", "Oslo", "Gdansk",
    "Sydney", "Melbourne", "Brisbane", "Fremantle", "Auckland",
    "Jebel Ali", "Dubai", "Jeddah", "Dammam",
    "Singapore", "Tokyo", "Yokohama", "Osaka", "Busan",
    "Manzanillo", "Santos", "Valparaiso", "Durban", "Port Klang",
    "Shenzhen", "Ningbo", "Shanghai", "Qingdao", "Guangzhou", "Xiamen",
)

TLD_COUNTRY_MAP = {
    ".de": "Germany",
    ".se": "Sweden",
    ".uk": "United Kingdom",
    ".fr": "France",
    ".es": "Spain",
    ".it": "Italy",
    ".nl": "Netherlands",
    ".au": "Australia",
    ".nz": "New Zealand",
    ".ca": "Canada",
    ".jp": "Japan",
    ".kr": "South Korea",
    ".ae": "United Arab Emirates",
    ".sa": "Saudi Arabia",
    ".sg": "Singapore",
    ".mx": "Mexico",
    ".br": "Brazil",
    ".pl": "Poland",
    ".no": "Norway",
    ".dk": "Denmark",
    ".ch": "Switzerland",
    ".be": "Belgium",
}

GENERIC_EMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com",
    "live.com", "proton.me", "protonmail.com", "qq.com", "163.com",
    "126.com", "foxmail.com", "example.com", "example.org", "example.net",
}

MISSING_SPEC_LABELS = {
    "missing_quantity": {
        "en": "Order quantity / container volume",
        "zh": "缺少采购数量/柜量",
    },
    "missing_incoterm": {
        "en": "Preferred trade term (EXW/FOB/CIF/DDP)",
        "zh": "缺少贸易条款 (EXW/FOB/CIF/DDP)",
    },
    "missing_destination_port": {
        "en": "Destination port or delivery city",
        "zh": "缺少目的港/收货城市",
    },
    "missing_specs_or_cert": {
        "en": "Dimensions, voltage, finish, or certifications",
        "zh": "缺少尺寸/电压/认证或定制规格",
    },
    "missing_target_delivery": {
        "en": "Target delivery date / project timeline",
        "zh": "缺少目标交期/项目时间",
    },
    "missing_contact_channel": {
        "en": "Direct email or WhatsApp contact",
        "zh": "缺少有效邮箱或 WhatsApp",
    },
}


def lookup_country_info(country_name: str) -> Optional[Dict[str, Any]]:
    if not country_name:
        return None
    needle = country_name.strip().lower()
    for name, iso2, tz, offset, code, keywords in COUNTRY_CATALOG:
        if needle == name.lower() or needle == iso2.lower() or needle in keywords:
            return {
                "country": name,
                "iso2": iso2,
                "timezone": tz,
                "utc_offset_hours": offset,
                "calling_code": code,
            }
    return None


def lookup_timezone_offset(tz_name: str) -> float:
    if not tz_name or tz_name.upper() == "UTC":
        return 0.0
    for _, _, tz, offset, _, _ in COUNTRY_CATALOG:
        if tz.lower() == tz_name.strip().lower():
            return offset
    m = re.match(r"^UTC([+-]\d+(?:\.\d+)?)$", tz_name.strip(), re.IGNORECASE)
    if m:
        return float(m.group(1))
    return 0.0


def _extract_email(text: str) -> str:
    m = re.search(r"([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})", text)
    return m.group(1).strip() if m else ""


def _extract_phone(text: str) -> str:
    labeled = re.search(
        r"(?:whatsapp|wa|phone|tel|mob|mobile|cell|电话|微信/whatsapp)\s*[:：#]?\s*(\+?[0-9][0-9\-\s().]{6,20}[0-9])",
        text,
        re.IGNORECASE,
    )
    if labeled:
        return re.sub(r"\s+", " ", labeled.group(1)).strip()
    intl = re.search(r"(\+\d{1,3}[\s\-]?(?:\(?\d{1,4}\)?[\s\-]?){2,4}\d{2,4})", text)
    if intl:
        return re.sub(r"\s+", " ", intl.group(1)).strip()
    return ""


def _extract_country_and_tz(text: str, email: str, phone: str) -> Tuple[str, str]:
    lowered = text.lower()
    for name, _, tz, _, _, keywords in COUNTRY_CATALOG:
        for kw in keywords:
            if len(kw) <= 3:
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", lowered):
                    return name, tz
            else:
                if kw in lowered:
                    return name, tz

    if phone.startswith("+"):
        # Sort by longer calling code first (+971 before +9)
        sorted_catalog = sorted(COUNTRY_CATALOG, key=lambda x: len(x[4]), reverse=True)
        for name, _, tz, _, code, _ in sorted_catalog:
            if phone.startswith(code):
                return name, tz

    if email and "@" in email:
        domain = email.split("@", 1)[1].lower()
        for tld, country_name in TLD_COUNTRY_MAP.items():
            if domain.endswith(tld):
                info = lookup_country_info(country_name)
                if info:
                    return info["country"], info["timezone"]
    return "", "UTC"


def _extract_incoterm(text: str) -> str:
    m = re.search(r"\b(DDP|DAP|DDU|CIF|CFR|CNF|FOB|FCA|EXW)\b", text, re.IGNORECASE)
    if not m:
        return ""
    term = m.group(1).upper()
    return "CFR" if term == "CNF" else term


def _extract_quantity(text: str) -> str:
    patterns = [
        r"\b(\d+\s*[xX×]\s*(?:20GP|40GP|40HQ|20ft|40ft|20'|40'))\b",
        r"(?:qty|quantity|order|need|require|approx\.?|around|about|采购量|数量)\s*[:：]?\s*(\d{1,3}(?:,\d{3})*|\d+)(?:\s*[-–~]\s*(\d{1,3}(?:,\d{3})*|\d+))?\s*(pcs|pieces|units|sets|kits|cartons|boxes|pallets|sqm|m2|tons|mt|kg|containers|套|台|件|个|箱)?",
        r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s*(pcs|pieces|units|sets|kits|cartons|pallets|sqm|m2|tons|mt|套|台|件|个)\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            snippet = " ".join(part.strip() for part in m.groups() if part and part.strip())
            if snippet and not re.match(r"^(19|20)\d{2}$", snippet):
                return snippet
    return ""


def _extract_destination_port(text: str) -> str:
    m = re.search(
        r"(?:destination\s+port|dest\.?\s*port|port\s+of\s+discharge|port\s+of|目的港|ship\s+to|deliver(?:y)?\s+to|cif|ddp|cfr|dap)\s*[:：]?\s*([A-Z][a-zA-Z\s\-]{2,28})",
        text,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip(" ,.;:\n\t")
        for port in KNOWN_PORTS:
            if port.lower() in candidate.lower():
                return port
        # Keep short plausible port/city phrase if not just filler
        stop_words = {"our", "the", "your", "this", "that", "asap", "pricing", "quote", "price", "terms"}
        first_word = candidate.split()[0].lower() if candidate.split() else ""
        if first_word not in stop_words and len(candidate) <= 24:
            # Trim trailing common connectors
            candidate = re.split(r"\b(?:by|before|in|with|for|and|asap)\b", candidate, flags=re.IGNORECASE)[0].strip(" ,.;:")
            if len(candidate) >= 3:
                return candidate

    lowered = text.lower()
    for port in KNOWN_PORTS:
        if re.search(rf"\b{re.escape(port.lower())}\b", lowered):
            return port
    return ""


def _extract_target_delivery(text: str) -> str:
    patterns = [
        r"(?:target\s+delivery|delivery\s+(?:date|time|timeline)|need(?:ed)?\s+by|before|deadline|交期|发货时间)\s*[:：]?\s*([A-Za-z0-9\s,/\-]{3,32})",
        r"\b(by\s+(?:end\s+of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|Q[1-4])(?:\s+\d{1,2}(?:st|nd|rd|th)?)?(?:,?\s*\d{4})?)\b",
        r"\b(within\s+\d+\s*(?:days|weeks|months))\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = re.split(r"[\n.;?!]", m.group(1).strip())[0].strip(" ,:-")
            if 3 <= len(val) <= 40:
                return val
    return ""


def _extract_specs_summary(text: str) -> str:
    hits: List[str] = []
    spec_patterns = [
        r"\b\d+(?:\.\d+)?\s*(?:x|×)\s*\d+(?:\.\d+)?(?:\s*(?:x|×)\s*\d+(?:\.\d+)?)?\s*(?:mm|cm|m|ft|inch|in)\b",
        r"\b(?:110V|120V|220V|230V|240V|12V|24V|48V|50Hz|60Hz)\b",
        r"\b(?:CE|UL|ETL|RoHS|FCC|SAA|UKCA|TUV|TÜV|IP65|IP66|IP67|IP68|ISO\s*9001|FSC)\b",
        r"\bRAL\s*\d{4}\b",
        r"\b\d+\s*(?:W|kW|lm|kg|lbs|mm|cm)\b",
        r"\b(?:OEM|ODM|custom\s+logo|private\s+label|powder[\s\-]coated|anodized|waterproof|motorized|solar)\b",
    ]
    for pat in spec_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = m.group(0).strip()
            if val not in hits:
                hits.append(val)
    return ", ".join(hits[:8])


def _extract_buyer_and_company(text: str, email: str) -> Tuple[str, str]:
    buyer_name = ""
    company = ""

    name_m = re.search(r"^(?:from|name|buyer|contact|联系人|姓名)\s*[:：]\s*([^\n<@]{2,48})", text, re.IGNORECASE | re.MULTILINE)
    if name_m:
        buyer_name = name_m.group(1).strip(" ,;-")

    comp_m = re.search(r"^(?:company|organization|firm|公司)\s*[:：]\s*([^\n]{2,64})", text, re.IGNORECASE | re.MULTILINE)
    if comp_m:
        company = comp_m.group(1).strip(" ,;-")

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # Check sign-off pattern: "Best regards,\nErik Lindqvist\nNordic Modular Supply AB"
    if not buyer_name:
        for idx, line in enumerate(lines):
            if re.match(r"^(?:best\s+regards|kind\s+regards|regards|thanks|thank\s+you|cheers|sincerely|br|best)[,!]?$", line, re.IGNORECASE):
                if idx + 1 < len(lines):
                    cand = lines[idx + 1]
                    if "@" not in cand and not re.search(r"\d{4,}", cand) and len(cand.split()) <= 4:
                        buyer_name = cand.strip(" ,;-")
                if not company and idx + 2 < len(lines):
                    cand_comp = lines[idx + 2]
                    if "@" not in cand_comp and not cand_comp.lower().startswith(("http", "tel", "mob", "whatsapp", "+")):
                        company = cand_comp.strip(" ,;-")
                break

    # WhatsApp chat prefix: "[09:12] Carlos Vega: Hi..."
    if not buyer_name:
        wa_m = re.search(r"^\[?\d{1,2}:\d{2}(?:\s?[AP]M)?\]?\s*([A-Z][a-zA-Z\s.\-]{1,32}):\s", text, re.MULTILINE)
        if wa_m:
            buyer_name = wa_m.group(1).strip()

    # Look for explicit company suffix line
    if not company:
        for line in lines:
            if "@" in line or line.lower().startswith(("subject:", "hi ", "hello ", "dear ")):
                continue
            if re.search(r"\b(LLC|Ltd\.?|Limited|GmbH|AB|Pty\.?\s*Ltd\.?|Inc\.?|Corp\.?|S\.L\.|S\.A\.|B\.V\.|KK|Trading|Supply|Fixtures|Hardware|Living|Solutions|Group)\b", line):
                if len(line) <= 64 and not re.search(r"\b(looking for|quote|need|interested|please)\b", line, re.IGNORECASE):
                    company = re.sub(r"^(?:company|from)\s*[:：]\s*", "", line, flags=re.IGNORECASE).strip(" ,;-")
                    break

    # Fallback from email local part / domain
    if not buyer_name and email and "@" in email:
        local = email.split("@", 1)[0]
        parts = [p for p in re.split(r"[._\-]+", local) if p and not p.isdigit()]
        if parts and parts[0].lower() not in ("info", "sales", "procurement", "purchasing", "hello", "contact", "admin", "orders"):
            buyer_name = " ".join(p.capitalize() for p in parts[:3])

    if not company and email and "@" in email:
        domain = email.split("@", 1)[1].lower()
        if domain not in GENERIC_EMAIL_DOMAINS:
            # Handle synthetic subdomains like buyer@nordic-modular.example.com
            if domain.endswith(".example.com") or domain.endswith(".example.org"):
                base = domain.split(".")[0]
            else:
                base = domain.split(".")[0]
            if base and base not in ("mail", "www", "example"):
                company = " ".join(w.capitalize() for w in re.split(r"[\-_]+", base))

    return buyer_name or "Inbound Buyer", company


def _match_product(
    text: str, products: Sequence[Dict[str, Any]]
) -> Tuple[str, str]:
    lowered = text.lower()
    # 1. Exact SKU match
    for prod in products:
        sku = (prod.get("sku") or "").strip()
        if sku and sku.lower() in lowered:
            return sku, prod.get("name") or sku

    # 2. Keyword overlap score against product name + category + key_specs
    best_score = 0
    best_prod: Optional[Dict[str, Any]] = None
    tokens = set(re.findall(r"[a-z0-9]{3,}", lowered))
    stop = {"the", "and", "for", "with", "from", "this", "that", "your", "our", "are", "you", "have", "please", "quote", "price", "need", "want", "looking", "inquiry", "email", "com", "example"}
    tokens -= stop

    for prod in products:
        haystack = " ".join(
            [
                prod.get("name", ""),
                prod.get("category", ""),
                prod.get("key_specs", ""),
            ]
        ).lower()
        prod_tokens = set(re.findall(r"[a-z0-9]{3,}", haystack)) - stop
        overlap = len(tokens & prod_tokens)
        if overlap > best_score:
            best_score = overlap
            best_prod = prod

    if best_prod and best_score >= 2:
        return best_prod.get("sku", ""), best_prod.get("name", "")

    # 3. Extract subject line or product phrase fallback
    subj = re.search(r"^(?:subject|re|product|item|主题|产品)\s*[:：]\s*([^\n]{3,80})", text, re.IGNORECASE | re.MULTILINE)
    if subj:
        return "", subj.group(1).strip()
    return "", ""


def compute_missing_specs(parsed: Dict[str, Any]) -> List[str]:
    missing: List[str] = []
    if not (parsed.get("quantity") or "").strip():
        missing.append("missing_quantity")
    if not (parsed.get("incoterm") or "").strip():
        missing.append("missing_incoterm")
    if not (parsed.get("destination_port") or "").strip():
        missing.append("missing_destination_port")
    if not (parsed.get("specs_summary") or "").strip():
        missing.append("missing_specs_or_cert")
    if not (parsed.get("target_delivery") or "").strip():
        missing.append("missing_target_delivery")
    if not (parsed.get("email") or "").strip() and not (parsed.get("whatsapp") or "").strip():
        missing.append("missing_contact_channel")
    return missing


def parse_inquiry(
    raw_text: str,
    products: Sequence[Dict[str, Any]] = (),
    hints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Parse raw email/WhatsApp/web-form text into structured export lead fields."""
    hints = hints or {}
    text = (raw_text or "").strip()
    email = (hints.get("email") or "").strip() or _extract_email(text)
    whatsapp = (hints.get("whatsapp") or hints.get("phone") or "").strip() or _extract_phone(text)

    hint_country = (hints.get("country") or "").strip()
    if hint_country:
        info = lookup_country_info(hint_country)
        country = info["country"] if info else hint_country
        tz = (hints.get("timezone") or "").strip() or (info["timezone"] if info else "UTC")
    else:
        country, tz = _extract_country_and_tz(text, email, whatsapp)
        if hints.get("timezone"):
            tz = str(hints["timezone"]).strip()

    buyer_name, company = _extract_buyer_and_company(text, email)
    if hints.get("buyer_name") or hints.get("name"):
        buyer_name = str(hints.get("buyer_name") or hints.get("name")).strip()
    if hints.get("company"):
        company = str(hints["company"]).strip()

    quantity = (hints.get("quantity") or "").strip() or _extract_quantity(text)
    incoterm = (hints.get("incoterm") or "").strip().upper() or _extract_incoterm(text)
    destination_port = (hints.get("destination_port") or "").strip() or _extract_destination_port(text)
    target_delivery = (hints.get("target_delivery") or "").strip() or _extract_target_delivery(text)
    specs_summary = (hints.get("specs_summary") or "").strip() or _extract_specs_summary(text)

    matched_sku, matched_name = _match_product(text, products)
    product_sku = (hints.get("product_sku") or "").strip() or matched_sku
    product_interest = (hints.get("product_interest") or hints.get("product") or "").strip() or matched_name

    # Detect channel hint if not provided
    channel = (hints.get("channel") or "").strip().lower()
    if not channel:
        if re.search(r"whatsapp|^\[\d{1,2}:\d{2}\]", text, re.IGNORECASE | re.MULTILINE):
            channel = "whatsapp"
        elif re.search(r"^(?:subject|from)\s*:", text, re.IGNORECASE | re.MULTILINE):
            channel = "email"
        else:
            channel = "web_form"

    result: Dict[str, Any] = {
        "buyer_name": buyer_name,
        "company": company,
        "email": email,
        "whatsapp": whatsapp,
        "country": country,
        "timezone": tz or "UTC",
        "channel": channel,
        "product_sku": product_sku,
        "product_interest": product_interest,
        "quantity": quantity,
        "incoterm": incoterm,
        "destination_port": destination_port,
        "target_delivery": target_delivery,
        "specs_summary": specs_summary,
        "raw_inquiry": text,
    }
    result["missing_specs"] = compute_missing_specs(result)
    result["missing_specs_detail"] = [
        {"code": code, **MISSING_SPEC_LABELS.get(code, {"en": code, "zh": code})}
        for code in result["missing_specs"]
    ]
    return result
