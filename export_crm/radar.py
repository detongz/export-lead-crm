"""Silence Radar engine: deterministic silence buckets, priority scoring, and buyer local-time hints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except ImportError:  # pragma: no cover - Python 3.8 fallback
    ZoneInfo = None  # type: ignore

from .db import ACTIVE_STAGES, parse_iso, utc_now
from .parser import lookup_timezone_offset

BUCKET_META: Dict[str, Dict[str, Any]] = {
    "overdue_first_reply": {
        "priority": 1,
        "color": "red",
        "en": "Overdue First Reply (>12h)",
        "zh": "超时未首回 (>12h)",
        "action_en": "Send grounded first reply & ask only missing specs",
        "action_zh": "立即首回并确认报价缺项规格",
    },
    "day3_quote_check": {
        "priority": 2,
        "color": "orange",
        "en": "Day-3 Quote Check",
        "zh": "报价后 3 天沉默",
        "action_en": "Check spec fit, freight term (FOB/CIF/DDP), or target price gap",
        "action_zh": "问清是规格不符、运费口径还是目标价差距",
    },
    "day7_value_followup": {
        "priority": 3,
        "color": "yellow",
        "en": "Day-7 Value Follow-up",
        "zh": "7 天沉默唤醒",
        "action_en": "Share production slot or sample reference—zero nagging",
        "action_zh": "结合排产交期或寄样参考做无打扰二次触达",
    },
    "day14_keep_warm": {
        "priority": 4,
        "color": "gray",
        "en": "14+ Day Keep-Warm",
        "zh": "14天+ 礼貌收口盘活",
        "action_en": "Confirm if project shifted quarters and keep door open",
        "action_zh": "礼貌确认项目是否延期，避免死缠烂打",
    },
    "due_soon": {
        "priority": 5,
        "color": "blue",
        "en": "Follow-up Due",
        "zh": "今日待跟进",
        "action_en": "Scheduled reminder is due now",
        "action_zh": "已到设定跟进提醒时间",
    },
    "on_track": {
        "priority": 6,
        "color": "green",
        "en": "On Track",
        "zh": "正常推进中",
        "action_en": "Within healthy response cadence",
        "action_zh": "跟进节奏正常",
    },
    "closed": {
        "priority": 7,
        "color": "slate",
        "en": "Closed / Paused",
        "zh": "已成交 / 暂缓",
        "action_en": "No active follow-up required",
        "action_zh": "当前无需主动跟进",
    },
}

RESCUE_BUCKETS = (
    "overdue_first_reply",
    "day3_quote_check",
    "day7_value_followup",
    "day14_keep_warm",
)


def compute_buyer_local_time(tz_name: str, now_utc: datetime) -> Dict[str, Any]:
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)

    tz_label = tz_name or "UTC"
    local_dt: Optional[datetime] = None
    tz_abbr = ""

    if ZoneInfo is not None and tz_label and tz_label != "UTC":
        try:
            zi = ZoneInfo(tz_label)
            local_dt = now_utc.astimezone(zi)
            tz_abbr = local_dt.tzname() or tz_label
        except Exception:
            local_dt = None

    if local_dt is None:
        offset_hours = lookup_timezone_offset(tz_label)
        fixed_tz = timezone(timedelta(hours=offset_hours))
        local_dt = now_utc.astimezone(fixed_tz)
        sign = "+" if offset_hours >= 0 else "-"
        abs_h = abs(offset_hours)
        whole = int(abs_h)
        mins = int(round((abs_h - whole) * 60))
        tz_abbr = f"UTC{sign}{whole:02d}:{mins:02d}" if offset_hours != 0 else "UTC"

    hour = local_dt.hour
    weekday = local_dt.weekday()  # 0=Mon, 6=Sun
    is_weekend = weekday >= 5
    if not is_weekend and 9 <= hour < 18:
        window = "business_hours"
        ok_to_ping = True
    elif 7 <= hour < 9 or 18 <= hour < 21:
        window = "shoulder_hours"
        ok_to_ping = not is_weekend
    else:
        window = "after_hours"
        ok_to_ping = False

    return {
        "timezone": tz_label,
        "local_time": local_dt.strftime("%H:%M"),
        "local_weekday": local_dt.strftime("%a"),
        "tz_abbr": tz_abbr,
        "local_hour": hour,
        "is_weekend": is_weekend,
        "is_business_hours": window == "business_hours",
        "contact_window": window,
        "ok_to_ping": ok_to_ping,
    }


def evaluate_lead_radar(lead: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    ref_now = now or utc_now()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    else:
        ref_now = ref_now.astimezone(timezone.utc)

    stage = (lead.get("stage") or "new").lower()
    last_contact_dt = parse_iso(lead.get("last_contact_at")) or parse_iso(lead.get("created_at")) or ref_now
    silence_seconds = max(0.0, (ref_now - last_contact_dt).total_seconds())
    silence_hours = round(silence_seconds / 3600.0, 1)
    silence_days = round(silence_seconds / 86400.0, 2)

    next_due_dt = parse_iso(lead.get("next_follow_up_at"))
    is_reminder_due = bool(next_due_dt and next_due_dt <= ref_now and stage in ACTIVE_STAGES)

    severity = "normal"
    if stage not in ACTIVE_STAGES:
        bucket = "closed"
    elif stage == "new":
        if silence_hours >= 24.0:
            bucket = "overdue_first_reply"
            severity = "critical"
        elif silence_hours >= 12.0:
            bucket = "overdue_first_reply"
            severity = "urgent"
        elif is_reminder_due:
            bucket = "due_soon"
            severity = "normal"
        else:
            bucket = "on_track"
    else:
        # Active follow-up stages: clarifying, quoted, sample, negotiating
        if silence_days >= 14.0:
            bucket = "day14_keep_warm"
            severity = "medium"
        elif silence_days >= 7.0:
            bucket = "day7_value_followup"
            severity = "high"
        elif silence_days >= 3.0:
            bucket = "day3_quote_check"
            severity = "high" if stage == "quoted" else "medium"
        elif is_reminder_due:
            bucket = "due_soon"
            severity = "normal"
        else:
            bucket = "on_track"

    local_clock = compute_buyer_local_time(lead.get("timezone") or "UTC", ref_now)
    meta = BUCKET_META[bucket]

    enriched = dict(lead)
    enriched.update(
        {
            "radar_bucket": bucket,
            "radar_priority": meta["priority"],
            "radar_color": meta["color"],
            "radar_severity": severity,
            "radar_label_en": meta["en"],
            "radar_label_zh": meta["zh"],
            "radar_action_en": meta["action_en"],
            "radar_action_zh": meta["action_zh"],
            "silence_hours": silence_hours,
            "silence_days": silence_days,
            "is_reminder_due": is_reminder_due,
            "local_clock": local_clock,
        }
    )
    return enriched


def build_radar_report(
    leads: Sequence[Dict[str, Any]], now: Optional[datetime] = None
) -> Dict[str, Any]:
    ref_now = now or utc_now()
    evaluated = [evaluate_lead_radar(lead, now=ref_now) for lead in leads]
    evaluated.sort(
        key=lambda item: (
            item["radar_priority"],
            -item["silence_hours"],
            item["id"],
        )
    )

    counts = {key: 0 for key in BUCKET_META}
    stage_counts: Dict[str, int] = {}
    rescue_leads: List[Dict[str, Any]] = []

    for item in evaluated:
        counts[item["radar_bucket"]] = counts.get(item["radar_bucket"], 0) + 1
        st = item["stage"]
        stage_counts[st] = stage_counts.get(st, 0) + 1
        if item["radar_bucket"] in RESCUE_BUCKETS:
            rescue_leads.append(item)

    return {
        "as_of": ref_now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_leads": len(evaluated),
        "rescue_count": len(rescue_leads),
        "bucket_counts": counts,
        "stage_counts": stage_counts,
        "rescue_leads": rescue_leads,
        "leads": evaluated,
    }
