"""Match upcoming events to cached articles without sharing calendar data."""
from datetime import date, datetime, timedelta
import re

# Scheduling language, common venues and virtual meeting providers are weak signals.
_IGNORE = set("""
about after agenda annual appointment before board breakfast call catch check
city committee conference daily dinner discussion event family flight from
google home hotel join lunch meeting microsoft monthly office online planning
project reminder review room session standup sync team teams their this time
travel trip update visit weekly with work workshop zoom center street road
avenue suite building main downtown airport virtual personal staff group
into your business public special regular prep preparation follow recurring
phone video remote link return train drive party birthday
take taking bring pick pickup drop dropoff make send leave collect
early late morning afternoon evening night weekend next last first every
monday tuesday wednesday thursday friday saturday sunday today tomorrow
national international state united states america american district local
council directors advisory members association general
""".split())
_TOPICS = (
    {"health", "healthcare", "medicaid", "medicare", "hospital", "hospitals", "aca", "cms"},
    {"education", "school", "schools", "teachers", "students", "tuition"},
    {"housing", "rent", "renters", "zoning", "mortgages"},
    {"transit", "transportation", "rail", "buses", "subway"},
    {"climate", "emissions", "decarbonization", "carbon"},
)
_POLICY = set("""
bill bills policy policies law legislation legislative funding budget rule rules
regulation regulations reform coverage reimbursement cuts proposal mandate insurance premiums
""".split())


def _words(text: str) -> set[str]:
    text = re.sub(r"https?://\S+", "", text.casefold())
    text = re.sub(r"\bhealth[ -]+care\b", "healthcare", text)
    return set(re.findall(r"[^\W\d_]+", text))


def _terms(words):
    return {word for word in words if len(word) >= 4 and word not in _POLICY}


def _score(terms, places, topics, headline, body):
    words = headline | body
    direct = terms & words
    location = places & words

    # A summary can corroborate a headline or name an explicit destination.
    # One stray word from a longer event title is too little evidence.
    title_match = bool(direct & headline) and (len(terms) == 1 or len(direct) >= 2)
    place_match = bool(location) and (len(places) == 1 or len(location) >= 2)
    related = any(topic & words for topic in topics)
    related_headline = any(topic & headline for topic in topics)
    policy_match = related and bool(words & _POLICY) and (related_headline or bool(headline & _POLICY))
    if not (title_match or place_match or policy_match):
        return 0

    matches = direct | location
    score = 2 * len(matches) + len(matches & headline)
    if related:
        score += 1 + 2 * related_headline
        if policy_match:
            score += 6
    return score


def _upcoming(calendar, now):
    def local(value):
        dt = datetime.fromisoformat(value)
        return dt.astimezone(now.tzinfo) if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)

    today = now.date()
    fetched = calendar.get("fetched_at")
    try:
        first = local(fetched).date() if fetched else today
    except (TypeError, ValueError):
        return
    for offset, bucket in enumerate(("today", "tomorrow", "lookahead")):
        for event in calendar.get(bucket, []):
            try:
                day = (date.fromisoformat(event["_look_day"]) if bucket == "lookahead"
                       else first + timedelta(days=offset))
                stop = event.get("end") or event.get("start")
                if stop and local(stop) <= now:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            if not today <= day <= today + timedelta(days=7):
                continue
            days_ahead = (day - today).days
            label = {0: "Today", 1: "Tomorrow"}.get(days_ahead, day.strftime("%a, %b %d"))
            yield label, event


def calendar_picks(calendar: dict | None, stories: list[dict], now: datetime) -> list[dict]:
    """Choose one distinct story per event, in calendar order, up to three."""
    if not calendar or not stories:
        return []
    articles = [
        (s, _words(s["headline"]), _words(s.get("lede") or "") | _words(s.get("summary_brief") or ""))
        for s in stories
        if s.get("headline") and (s.get("url") or "").startswith(("http://", "https://"))
    ]
    picks = []
    seen_events = set()
    seen_urls = set()
    seen_titles = set()
    for day, event in _upcoming(calendar, now):
        title = event.get("summary") or ""
        location = event.get("location") or ""
        key = (title.casefold(), location.casefold())
        if key in seen_events:
            continue
        seen_events.add(key)
        words = _words(title) - _IGNORE
        terms = _terms(words)
        places = _terms(_words(location) - _IGNORE)
        topics = [topic for topic in _TOPICS if topic & words]
        if not terms and not places and not topics:
            continue
        best, best_score = None, 0
        for story, headline, body in articles:
            if story["url"] in seen_urls or story["headline"].casefold() in seen_titles:
                continue
            score = _score(terms, places, topics, headline, body)
            if score > best_score:
                best, best_score = story, score
        if best:
            picks.append({"day": day, "event": title or location, "story": best})
            seen_urls.add(best["url"])
            seen_titles.add(best["headline"].casefold())
            if len(picks) == 3:
                break
    return picks
