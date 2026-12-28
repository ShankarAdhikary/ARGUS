"""Pure calendar bucketing and trend rules for pattern timelines."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

# Pattern timeline: when the activity behind each pattern type actually happened
# ---------------------------------------------------------------------------

# Pattern types whose evidence is dated. central_network_hub is structural (a graph property), so it has no time series.
TIMELINE_TYPES = ("phone_cluster_hub", "financial_structuring", "repeat_offender_recurrence", "co_accused_cluster")
_MAX_TIMELINE_WEEKS = 520


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())          # ISO weeks: Monday


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _next_period(start: date, bucket: str) -> date:
    if bucket == "month":
        return (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start + timedelta(days=7)


def _period_start(day: date, bucket: str) -> date:
    return _month_start(day) if bucket == "month" else _week_start(day)


def _parse_day(value) -> Optional[date]:
    """The calendar day of a stored ISO date or timestamp, or None when it is missing or unparseable."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")).date()
    except ValueError:
        return None


TREND_MIN_EVENTS = 5          # fewer events than this across the two periods: too little to call a direction
TREND_THRESHOLD = 0.20        # +/-20 percent counts as rising / falling


def trend_of(points: list[dict], bucket: str, as_of: Optional[date] = None) -> dict:
    """Rising / falling / stable, from the last two COMPLETE periods before `as_of` (the current period is still filling up, so it is ignored).

    `points` are the zero-filled buckets from bucket_timeline. direction is one of: rising, falling, stable, new (activity where there was none),
    insufficient_data (fewer than TREND_MIN_EVENTS across both periods)."""
    as_of = as_of or datetime.now(timezone.utc).date()
    current = _period_start(as_of, bucket)
    last_start = _period_start(current - timedelta(days=1), bucket)
    prev_start = _period_start(last_start - timedelta(days=1), bucket)
    count = {p["date"]: p["count"] for p in points}
    last, prev = count.get(last_start.isoformat(), 0), count.get(prev_start.isoformat(), 0)
    base = {"last_period": last_start.isoformat(), "last_count": last, "previous_period": prev_start.isoformat(), "previous_count": prev, "change_pct": None}
    if last + prev < TREND_MIN_EVENTS:
        return {**base, "direction": "insufficient_data"}
    if prev == 0:
        return {**base, "direction": "new"}
    change = (last - prev) / prev
    return {**base, "change_pct": round(change * 100), "direction": "rising" if change >= TREND_THRESHOLD else "falling" if change <= -TREND_THRESHOLD else "stable"}


def bucket_timeline(events: list[tuple[str, Optional[date]]], confidence: dict[str, float], start: Optional[date], end: Optional[date], bucket: str = "week") -> dict:
    """Counts of dated events per week (default) or calendar month. events: (pattern_id, day). Periods with no events inside the span are kept as
    zero so the chart shows quiet periods. `confidence_avg` is the mean confidence of the patterns that had activity in that period."""
    counts: dict[date, int] = {}
    pats: dict[date, set[str]] = {}
    undated = 0
    for pattern_id, day in events:
        if day is None:
            undated += 1
            continue
        if (start and day < start) or (end and day > end):
            continue
        period = _period_start(day, bucket)
        counts[period] = counts.get(period, 0) + 1
        pats.setdefault(period, set()).add(pattern_id)
    data = []
    if counts:
        first, last = min(counts), max(counts)
        period = first
        while period <= last and len(data) < _MAX_TIMELINE_WEEKS:
            ids = pats.get(period, set())
            data.append({
                "date": period.isoformat(),
                "count": counts.get(period, 0),
                "patterns": len(ids),
                "confidence_avg": round(sum(confidence[i] for i in ids) / len(ids), 2) if ids else None,
            })
            period = _next_period(period, bucket)
    return {"data": data, "undated_events": undated}


