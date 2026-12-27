"""Fetch and parse calendar events from iCal (.ics) feeds."""
import asyncio
from datetime import date, datetime, timedelta
import httpx
from icalendar import Calendar
from dateutil.rrule import rrule, WEEKLY, DAILY, MONTHLY, YEARLY

from src.config import DATA_DIR
from src.app_settings import get_calendars, get_timezone


def normalize_dt(dt) -> datetime:
    """Convert an icalendar date/datetime to a timezone-aware datetime in local time."""
    if isinstance(dt, date) and not isinstance(dt, datetime):
        return datetime(dt.year, dt.month, dt.day, tzinfo=get_timezone())
    if dt is None:
        return datetime.min.replace(tzinfo=get_timezone())
    if dt.tzinfo is None:
        return dt.replace(tzinfo=get_timezone())
    # Convert to local timezone
    return dt.astimezone(get_timezone())


def _parse_exdates(component) -> set:
    """Extract exception dates from EXDATE properties."""
    exdates = set()
    raw = component.get("exdate")
    if raw is None:
        return exdates
    # EXDATE can be a single value or a list
    items = raw if isinstance(raw, list) else [raw]
    for item in items:
        # Each item is a vDDDLists containing one or more vDDDTypes
        for dt_obj in item.dts if hasattr(item, "dts") else [item]:
            val = dt_obj.dt
            if isinstance(val, datetime):
                exdates.add(val.date())
            elif isinstance(val, date):
                exdates.add(val)
    return exdates


def _expand_rrule(component, start: datetime, end: datetime | None) -> list[tuple[datetime, datetime | None]]:
    """Expand a recurring VEVENT into (start, end) instances within the requested range.

    Returns occurrences from start-7 days to end+7 days to catch events that
    span into the viewing window.
    """
    dtstart = component.get("dtstart")
    if not dtstart:
        return []

    dtstart_val = dtstart.dt
    rrule_prop = component.get("rrule")
    if not rrule_prop:
        # Non-recurring — handled separately
        return []

    # Parse dtstart timezone-aware
    if isinstance(dtstart_val, date) and not isinstance(dtstart_val, datetime):
        dtstart_naive = datetime(dtstart_val.year, dtstart_val.month, dtstart_val.day)
    else:
        dtstart_naive = dtstart_val

    # Ensure it's timezone-aware
    if isinstance(dtstart_naive, datetime):
        if dtstart_naive.tzinfo is None:
            dtstart_aware = dtstart_naive.replace(tzinfo=get_timezone())
        else:
            dtstart_aware = dtstart_naive.astimezone(get_timezone())
    else:
        dtstart_aware = datetime(
            dtstart_naive.year, dtstart_naive.month, dtstart_naive.day, tzinfo=get_timezone()
        )

    # Map FREQ strings to dateutil constants
    freq_map = {
        "DAILY": DAILY,
        "WEEKLY": WEEKLY,
        "MONTHLY": MONTHLY,
        "YEARLY": YEARLY,
    }
    freq = freq_map.get(str(rrule_prop.get("FREQ", ["DAILY"])[0]).upper(), WEEKLY)

    # Parse UNTIL if present
    until = None
    until_vals = rrule_prop.get("UNTIL")
    if until_vals:
        until = until_vals[0]
        if isinstance(until, datetime):
            if until.tzinfo is None:
                until = until.replace(tzinfo=get_timezone())
            else:
                until = until.astimezone(get_timezone())
        elif isinstance(until, date):
            until = datetime(until.year, until.month, until.day, tzinfo=get_timezone())

    # Parse BYDAY / BYWEEKDAY
    byweekday = None
    byday = rrule_prop.get("BYDAY")
    if byday:
        # Convert BYDAY like SA, MO+1 to dateutil weekday constants
        from dateutil.rrule import MO, TU, WE, TH, FR, SA, SU

        weekday_map = {"MO": MO, "TU": TU, "WE": WE, "TH": TH, "FR": FR, "SA": SA, "SU": SU}
        days = []
        for d in byday:
            day_str = str(d)
            # Strip optional +/-n suffix like 1SU or MO
            base = ""
            for c in day_str:
                if c.isalpha():
                    base += c
            if base in weekday_map:
                days.append(weekday_map[base])
        if days:
            byweekday = days

    interval = rrule_prop.get("INTERVAL", [1])[0]
    count = rrule_prop.get("COUNT", [None])[0]

    # Build dateutil rrule — search window is expanded to catch multi-day events
    window_start = (start - timedelta(days=7)).replace(tzinfo=get_timezone())
    window_end = (end + timedelta(days=7)).replace(tzinfo=get_timezone()) if end else None
    if window_end is None:
        window_end = (start + timedelta(days=30)).replace(tzinfo=get_timezone())

    # Apply UNTIL bound
    if until and (window_end is None or until < window_end):
        window_end = until

    kwargs = {
        "freq": freq,
        "dtstart": dtstart_aware,
        "interval": interval,
    }
    if byweekday:
        kwargs["byweekday"] = byweekday
    if count:
        kwargs["count"] = count
    elif window_end:
        kwargs["until"] = window_end

    try:
        rule = rrule(**kwargs)
    except Exception:
        # If rrule construction fails, fall back to just dtstart
        return [(dtstart_aware, None)]

    # Get EXDATEs
    exdates = _parse_exdates(component)

    # Calculate duration from original dtstart/dtend
    duration = None
    dtend = component.get("dtend")
    if dtend:
        dtend_val = dtend.dt
        if isinstance(dtend_val, date) and not isinstance(dtend_val, datetime):
            dtend_aware = datetime(dtend_val.year, dtend_val.month, dtend_val.day, tzinfo=get_timezone())
        elif isinstance(dtend_val, datetime):
            if dtend_val.tzinfo is None:
                dtend_aware = dtend_val.replace(tzinfo=get_timezone())
            else:
                dtend_aware = dtend_val.astimezone(get_timezone())
        else:
            dtend_aware = None
        if dtend_aware:
            duration = dtend_aware - dtstart_aware
    else:
        duration = None

    # Generate occurrences within window
    occurrences = []
    for occ_start in rule.between(window_start, window_end, inc=True):
        # Skip exception dates
        if occ_start.date() in exdates:
            continue
        occ_end = (occ_start + duration) if duration else None
        occurrences.append((occ_start, occ_end))

    return occurrences


def extract_events(ical_text: str, target_date: date) -> list[dict]:
    """Extract events for one day using the same rules as the dashboard."""
    return _events_by_day(ical_text, target_date, 1)[0]


def _events_by_day(ical_text: str, first: date, days: int) -> list[list[dict]]:
    """Parse the feed and expand each recurrence once for the entire window."""
    buckets = [[] for _ in range(days)]
    window_start = normalize_dt(first)
    window_end = window_start + timedelta(days=days)
    for component in Calendar.from_ical(ical_text).walk("VEVENT"):
        dtstart = component.get("dtstart")
        if not dtstart:
            continue
        all_day = isinstance(dtstart.dt, date) and not isinstance(dtstart.dt, datetime)
        if component.get("rrule"):
            occurrences = _expand_rrule(component, window_start, window_end)
        else:
            dtend = component.get("dtend")
            occurrences = [(normalize_dt(dtstart.dt), normalize_dt(dtend.dt) if dtend else None)]

        for start, end in occurrences:
            # All-day DTEND is exclusive. Preserve inclusive timed end dates.
            first_index = (start.date() - first).days
            last_index = first_index
            if end:
                last_index = max(first_index, (end.date() - first).days - int(all_day))
            for index in range(max(0, first_index), min(days, last_index + 1)):
                buckets[index].append({
                    "summary": str(component.get("summary", "")),
                    "location": str(component.get("location", "")),
                    "description": str(component.get("description", "")),
                    "start": None if all_day else start,
                    "end": None if all_day else end,
                    "all_day": all_day,
                    "all_day_date": str(start.date()) if all_day else None,
                })

    for events in buckets:
        events.sort(key=lambda event: (not event["all_day"], event["start"]))
    return buckets


async def fetch_calendar(url: str) -> str:
    """Fetch an .ics feed from a URL."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.text


def effective_calendars() -> list[dict]:
    """Calendars as [{"label", "url"}]: settings.json overrides env vars.

    Env fallback: any variable ending in _CALENDAR_URL (e.g.
    PERSONAL_CALENDAR_URL, WORK_CALENDAR_URL) is included, with the
    variable prefix as the label.
    """
    settings_calendars = get_calendars()
    if settings_calendars is not None:
        return settings_calendars
    import os
    return [
        {
            "label": k.removesuffix("_CALENDAR_URL").replace("_", " ").title(),
            "url": v,
        }
        for k, v in sorted(os.environ.items())
        if k.endswith("_CALENDAR_URL") and v and not v.startswith("TODO")
    ]


def load_calendar_urls() -> list[str]:
    """Load calendar URLs from settings, falling back to env vars."""
    return [c["url"] for c in effective_calendars()]


async def fetch_all_calendars() -> dict:
    """Fetch events from all configured calendars for today and upcoming days."""
    urls = load_calendar_urls()
    now = datetime.now(get_timezone())
    today = now.date()
    all_today = []
    all_tomorrow = []
    all_lookahead = []
    limit = asyncio.Semaphore(4)

    async def load_feed(url):
        async with limit:
            text = await fetch_calendar(url)
            return await asyncio.to_thread(_events_by_day, text, today, 8)

    feeds = await asyncio.gather(*(load_feed(url) for url in urls), return_exceptions=True)
    for index, buckets in enumerate(feeds):
        if isinstance(buckets, Exception):
            # Calendar URLs and exception messages may contain private tokens.
            print(f"Calendar {index + 1} failed: {type(buckets).__name__}")
            continue
        all_today.extend(buckets[0])
        all_tomorrow.extend(buckets[1])
        for offset, events in enumerate(buckets[2:], start=2):
            look_date = today + timedelta(days=offset)
            for event in events:
                event["_look_day"] = look_date
                event["_look_day_name"] = look_date.strftime("%A")
            all_lookahead.extend(events)

    # Sort: all-day events first, then timed events by start time
    all_today.sort(key=lambda e: (0 if e["all_day"] else 1, e["start"].isoformat() if e["start"] else ""))
    all_tomorrow.sort(key=lambda e: (0 if e["all_day"] else 1, e["start"].isoformat() if e["start"] else ""))
    all_lookahead.sort(key=lambda e: (e["_look_day"], 0 if e["all_day"] else 1, e["start"].isoformat() if e["start"] else ""))

    return {
        "today": all_today,
        "tomorrow": all_tomorrow,
        "lookahead": all_lookahead,
        "fetched_at": now.astimezone().isoformat(),
    }


async def refresh_calendar() -> dict:
    """Fetch fresh calendar data and save to disk."""
    data = await fetch_all_calendars()
    cal_file = DATA_DIR / "calendar.json"
    import json

    cal_file.write_text(json.dumps(data, indent=2, default=str))
    return data


def load_calendar() -> dict | None:
    """Load cached calendar data from disk."""
    import json

    cal_file = DATA_DIR / "calendar.json"
    if not cal_file.exists():
        return None
    try:
        return json.loads(cal_file.read_text())
    except (json.JSONDecodeError, OSError):
        return None
