#!/usr/bin/env python3
"""Daily event aggregator for Oxford Radar.

Fetches public Schema.org JSON-LD events and HTML listings from curated Oxford
tech, robotics, library, pottery, and art sources, merges them with verified
recurring series and 2027 annual milestones, and writes:
  - data/events.json
  - data/oxford-radar.ics
  - data/feed-health.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

LONDON_TZ = ZoneInfo("Europe/London")
USER_AGENT = (
    "OxfordRadarBot/1.0 (+https://github.com/; personal non-commercial event planner)"
)

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
ANCHORS_PATH = DATA_DIR / "anchors.json"
EVENTS_OUT_PATH = DATA_DIR / "events.json"
ICS_OUT_PATH = DATA_DIR / "oxford-radar.ics"
HEALTH_OUT_PATH = DATA_DIR / "feed-health.json"


@dataclass(frozen=True)
class SourceSpec:
    id: str
    name: str
    url: str
    default_category: str
    default_area: str
    parser: str  # "jsonld" | "dailyinfo" | "oxmartin"


SOURCES: list[SourceSpec] = [
    SourceSpec(
        id="eventbrite-oxford-ai",
        name="Eventbrite Oxford (AI & Tech)",
        url="https://www.eventbrite.co.uk/d/united-kingdom--oxford/artificial-intelligence/",
        default_category="tech",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="eventbrite-oxford-robotics",
        name="Eventbrite Oxford (Robotics & Eng)",
        url="https://www.eventbrite.co.uk/d/united-kingdom--oxford/robotics/",
        default_category="tech",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="eventbrite-oxford-pottery",
        name="Eventbrite Oxford (Pottery & Craft)",
        url="https://www.eventbrite.co.uk/d/united-kingdom--oxford/pottery/",
        default_category="craft",
        default_area="city",
        parser="jsonld",
    ),
    SourceSpec(
        id="eventbrite-oxford-art",
        name="Eventbrite Oxford (Free Art & Workshops)",
        url="https://www.eventbrite.co.uk/d/united-kingdom--oxford/free--art--events/",
        default_category="art",
        default_area="city",
        parser="jsonld",
    ),
    SourceSpec(
        id="oxford-brookes",
        name="Oxford Brookes Events (Headington)",
        url="https://www.brookes.ac.uk/news-and-events/events",
        default_category="tech",
        default_area="headington",
        parser="jsonld",
    ),
    SourceSpec(
        id="oxford-martin",
        name="Oxford Martin School",
        url="https://www.oxfordmartin.ox.ac.uk/events/",
        default_category="tech",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="modern-art-oxford",
        name="Modern Art Oxford",
        url="https://www.modernartoxford.org.uk/whats-on/",
        default_category="art",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="old-fire-station",
        name="Arts at the Old Fire Station",
        url="https://oldfirestation.org.uk/whats-on/",
        default_category="art",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="ovada",
        name="OVADA Warehouse",
        url="https://www.ovada.org.uk/",
        default_category="art",
        default_area="central",
        parser="jsonld",
    ),
    SourceSpec(
        id="daily-info",
        name="Daily Info Oxford",
        url="https://www.dailyinfo.co.uk/whats-on",
        default_category="art",
        default_area="city",
        parser="dailyinfo",
    ),
]

TECH_KEYWORDS = (
    "ai",
    "artificial intelligence",
    "machine learning",
    "robotics",
    "robot",
    "engineering",
    "mechanical",
    "electronics",
    "arduino",
    "raspberry",
    "python",
    "tech",
    "computing",
    "autonomous",
    "science",
    "lecture",
    "seminar",
    "data",
    "llm",
    "quantum",
    "innovation",
)

CRAFT_KEYWORDS = (
    "pottery",
    "ceramic",
    "clay",
    "wheel",
    "craft",
    "knit",
    "crochet",
    "sewing",
    "embroidery",
    "printmaking",
    "linocut",
    "origami",
    "making",
    "maker",
    "workshop",
    "collage",
    "textile",
)

ART_KEYWORDS = (
    "art",
    "painting",
    "drawing",
    "sketch",
    "exhibition",
    "gallery",
    "sculpture",
    "portrait",
    "life drawing",
    "watercolour",
    "watercolor",
    "museum",
    "open studio",
    "visual",
)

EXCLUDE_KEYWORDS = (
    "toddler",
    "rhymetime",
    "baby ",
    "babies",
    "under 5",
    "kids club",
    "children's",
    "soft play",
    "bottomless brunch",
    "club night",
    "rave",
    "bingo",
)

NON_OXFORD_CITIES = (
    "london",
    "cambridge",
    "birmingham",
    "bristol",
    "manchester",
    "reading",
    "milton keynes",
    "guildford",
    "brighton",
    "westminster",
    "regent's place",
    "shoreditch",
    "soho",
    "canary wharf",
)

OXFORD_GEO_HINTS = (
    "oxford",
    "oxfordshire",
    "headington",
    "botley",
    "jericho",
    "summertown",
    "cowley",
    "iffley",
    "marston",
    "abingdon",
    "kidlington",
    "witney",
    "ox1",
    "ox2",
    "ox3",
    "ox4",
    "ox5",
)


def strip_tags(raw: str) -> str:
    """Remove HTML tags and normalize whitespace."""
    cleaned = re.sub(r"<[^>]+>", " ", raw or "")
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_title_key(title: str) -> str:
    """Produce a normalized key for deduplicating similar event titles."""
    lowered = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return lowered[:90]


def stable_id(title: str, start_date: str, source_name: str) -> str:
    """Create a deterministic short ID for an event."""
    digest = hashlib.sha1(
        f"{normalize_title_key(title)}|{start_date}|{source_name}".encode("utf-8")
    ).hexdigest()[:12]
    return f"ev-{digest}"


def classify_category(text: str, default_category: str) -> str:
    """Classify an event into tech, craft, or art based on its text."""
    lowered = f" {text.lower()} "
    if any(k in lowered for k in CRAFT_KEYWORDS):
        return "craft"
    if any(re.search(rf"\b{re.escape(k)}\b", lowered) for k in TECH_KEYWORDS):
        return "tech"
    if any(k in lowered for k in ART_KEYWORDS):
        return "art"
    return default_category


def should_exclude(text: str) -> bool:
    """Filter out children-only or unrelated nightlife listings."""
    lowered = f" {text.lower()} "
    return any(k in lowered for k in EXCLUDE_KEYWORDS)


def is_in_oxford_area(location: Any, venue: str, title: str) -> bool:
    """Keep events physically in Oxford/Oxfordshire and drop London/Cambridge filler."""
    loc_blob = f"{venue} {title}".lower()
    if isinstance(location, dict):
        addr = location.get("address")
        if isinstance(addr, dict):
            loc_blob += " " + " ".join(
                str(addr.get(k, "")) for k in ("addressLocality", "addressRegion", "postalCode", "streetAddress")
            ).lower()
        elif isinstance(addr, str):
            loc_blob += " " + addr.lower()

    if any(city in loc_blob for city in NON_OXFORD_CITIES) and "oxford" not in venue.lower():
        return False
    if any(hint in loc_blob for hint in OXFORD_GEO_HINTS):
        return True
    # Keep explicitly online events only if they are Oxford-hosted
    return "oxford" in title.lower()


def infer_area_and_travel(venue: str, default_area: str) -> tuple[str, str]:
    """Map an Oxford venue/address to an area code and Headington travel note."""
    v = venue.lower()
    if any(k in v for k in ("headington", "brookes", "bury knowle", "ox3", "marston", "old road")):
        return "headington", "In Headington (walk / 5 min cycle)"
    if any(k in v for k in ("magdalen road", "cowley", "iffley", "east oxford", "ox4", "blackbird leys")):
        return "east", "10–15 min cycle / bus down Headington Hill"
    if any(k in v for k in ("botley", "west way", "osney", "ox2")):
        return "west", "20–25 min direct 400 bus across city"
    if any(
        k in v
        for k in (
            "parks road",
            "parks rd",
            "broad st",
            "pembroke",
            "george st",
            "jericho",
            "north parade",
            "walton",
            "beaumont",
            "high st",
            "cornmarket",
            "westgate",
            "ashmolean",
            "pitt rivers",
            "ox1",
        )
    ):
        return "central", "15 min bus (400 / U1) or cycle from Headington"

    area_travel = {
        "headington": "In Headington (walk / 5 min cycle)",
        "east": "10–15 min cycle / bus from Headington",
        "central": "15 min bus (400 / U1) or cycle from Headington",
        "west": "20–25 min direct 400 bus across city",
        "city": "Oxford City (bus / cycle from Headington)",
    }
    return default_area, area_travel.get(default_area, area_travel["city"])


def infer_cost(offers: Any, text: str) -> tuple[str, str]:
    """Determine cost_tier ('free'|'low'|'paid') and human-readable cost_label."""
    lowered = text.lower()
    prices: list[float] = []

    if isinstance(offers, dict):
        offers_list = [offers]
    elif isinstance(offers, list):
        offers_list = [o for o in offers if isinstance(o, dict)]
    else:
        offers_list = []

    for offer in offers_list:
        for key in ("price", "lowPrice", "highPrice"):
            val = offer.get(key)
            if val is not None:
                try:
                    prices.append(float(str(val).replace("£", "").strip()))
                except ValueError:
                    pass

    if prices:
        min_price = min(prices)
        if min_price <= 0.01:
            return "free", "Free"
        if min_price <= 12.0:
            return "low", f"£{min_price:g}"
        return "paid", f"From £{min_price:g}"

    if "free" in lowered or "no charge" in lowered:
        return "free", "Free"
    if "pay less" in lowered or "pwyc" in lowered or "donation" in lowered:
        return "low", "Low-cost / PWYC"
    return "low", "Check event page"


def parse_iso_date_and_time(raw_dt: str | None) -> tuple[str | None, str]:
    """Parse ISO-8601 date/datetime string into (YYYY-MM-DD, time_label)."""
    if not raw_dt or not isinstance(raw_dt, str):
        return None, ""
    raw_dt = raw_dt.strip()
    date_match = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?", raw_dt)
    if not date_match:
        return None, ""
    d_str = date_match.group(1)
    t_str = date_match.group(2) or ""
    return d_str, t_str


def extract_jsonld_blocks(html_text: str) -> list[Any]:
    """Extract parsed JSON objects from <script type='application/ld+json'> blocks."""
    pattern = re.compile(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        re.IGNORECASE | re.DOTALL,
    )
    results: list[Any] = []
    for match in pattern.finditer(html_text):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
            results.append(parsed)
        except json.JSONDecodeError:
            continue
    return results


def iter_event_nodes(node: Any) -> list[dict[str, Any]]:
    """Recursively collect Schema.org Event dictionaries from JSON-LD payloads."""
    found: list[dict[str, Any]] = []
    if isinstance(node, list):
        for item in node:
            found.extend(iter_event_nodes(item))
    elif isinstance(node, dict):
        node_type = node.get("@type", "")
        types = node_type if isinstance(node_type, list) else [node_type]
        if any(isinstance(t, str) and "Event" in t for t in types):
            found.append(node)
        for key in ("@graph", "itemListElement", "mainEntity", "subEvent"):
            if key in node:
                found.extend(iter_event_nodes(node[key]))
        if "item" in node and isinstance(node["item"], dict):
            found.extend(iter_event_nodes(node["item"]))
    return found


def extract_venue_name(location: Any, default_label: str) -> str:
    """Extract readable venue string from Schema.org location."""
    if isinstance(location, str):
        return strip_tags(location) or default_label
    if isinstance(location, list) and location:
        return extract_venue_name(location[0], default_label)
    if isinstance(location, dict):
        name = strip_tags(str(location.get("name", "")))
        addr = location.get("address")
        locality = ""
        if isinstance(addr, dict):
            locality = strip_tags(str(addr.get("streetAddress") or addr.get("addressLocality") or ""))
        elif isinstance(addr, str):
            locality = strip_tags(addr)
        parts = [p for p in (name, locality) if p]
        return ", ".join(parts[:2]) or default_label
    return default_label


def parse_jsonld_events(html_text: str, spec: SourceSpec, today: date) -> list[dict[str, Any]]:
    """Extract normalized events from Schema.org JSON-LD blocks on a page."""
    blocks = extract_jsonld_blocks(html_text)
    events: list[dict[str, Any]] = []
    for block in blocks:
        for item in iter_event_nodes(block):
            title = strip_tags(str(item.get("name", "")))
            if not title:
                continue
            start_d, start_t = parse_iso_date_and_time(item.get("startDate"))
            end_d, end_t = parse_iso_date_and_time(item.get("endDate"))
            if not start_d:
                continue
            try:
                start_obj = date.fromisoformat(start_d)
            except ValueError:
                continue
            if start_obj < today - timedelta(days=1):
                continue

            desc = strip_tags(str(item.get("description", "")))
            combined_text = f"{title} {desc}"
            if should_exclude(combined_text):
                continue

            venue = extract_venue_name(item.get("location"), "Oxford (check link)")
            if not is_in_oxford_area(item.get("location"), venue, title):
                continue
            area, travel = infer_area_and_travel(venue, spec.default_area)
            category = classify_category(combined_text, spec.default_category)
            cost_tier, cost_label = infer_cost(item.get("offers"), combined_text)
            url = str(item.get("url") or spec.url).strip()
            if url.startswith("/"):
                base = "/".join(spec.url.split("/")[:3])
                url = f"{base}{url}"

            time_label = start_t
            if start_t and end_t and end_t != start_t:
                time_label = f"{start_t}–{end_t}"
            elif not time_label:
                time_label = "See event page"

            events.append(
                {
                    "id": stable_id(title, start_d, spec.name),
                    "title": title,
                    "category": category,
                    "cost_tier": cost_tier,
                    "cost_label": cost_label,
                    "start_date": start_d,
                    "end_date": end_d or start_d,
                    "time_label": time_label,
                    "venue": venue,
                    "area": area,
                    "travel_from_headington": travel,
                    "booking_required": "book" in combined_text.lower() or "ticket" in combined_text.lower(),
                    "plan_tip": (desc[:170] + "…") if len(desc) > 170 else (desc or f"Listed on {spec.name}."),
                    "social_vibe": "Live listing",
                    "source_name": spec.name,
                    "source_url": url,
                    "kind": "live",
                }
            )
    return events


def parse_dailyinfo_events(html_text: str, spec: SourceSpec, today: date) -> list[dict[str, Any]]:
    """Lightweight parser for Daily Info What's On headings & links if present."""
    events = parse_jsonld_events(html_text, spec, today)
    if events:
        return events

    # Fallback: match anchor links with ISO dates or visible event titles in Daily Info HTML
    link_pattern = re.compile(
        r'<a[^>]+href=["\']([^"\']*whats-on[^"\']*)["\'][^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )
    for match in link_pattern.finditer(html_text):
        href, raw_title = match.group(1), strip_tags(match.group(2))
        if len(raw_title) < 8 or len(raw_title) > 140:
            continue
        if should_exclude(raw_title):
            continue
        date_hit = re.search(r"(202\d-\d{2}-\d{2})", href)
        if not date_hit:
            continue
        start_d = date_hit.group(1)
        try:
            if date.fromisoformat(start_d) < today:
                continue
        except ValueError:
            continue
        category = classify_category(raw_title, spec.default_category)
        if category not in ("tech", "craft", "art"):
            continue
        full_url = href if href.startswith("http") else f"https://www.dailyinfo.co.uk{href}"
        events.append(
            {
                "id": stable_id(raw_title, start_d, spec.name),
                "title": raw_title,
                "category": category,
                "cost_tier": "free" if "free" in raw_title.lower() else "low",
                "cost_label": "Free" if "free" in raw_title.lower() else "Check Daily Info",
                "start_date": start_d,
                "end_date": start_d,
                "time_label": "See Daily Info",
                "venue": "Oxford (see listing)",
                "area": "city",
                "travel_from_headington": "Oxford City (bus / cycle from Headington)",
                "booking_required": False,
                "plan_tip": "Pulled from Daily Info Oxford What's On.",
                "social_vibe": "Local Oxford listing",
                "source_name": spec.name,
                "source_url": full_url,
                "kind": "live",
            }
        )
    return events


def fetch_url(url: str, timeout: int = 12) -> str:
    """Fetch HTML text from a public URL."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-GB,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def expand_recurring_series(
    series_list: list[dict[str, Any]],
    start_from: date,
    horizon_days: int = 75,
) -> list[dict[str, Any]]:
    """Expand weekly/fortnightly recurring Oxford series across the planning window."""
    expanded: list[dict[str, Any]] = []
    end_on = start_from + timedelta(days=horizon_days)

    for item in series_list:
        target_weekday = int(item["weekday"])  # 0=Mon .. 6=Sun
        freq = item.get("frequency", "weekly")
        step_days = 14 if "fortnight" in freq else 7

        days_ahead = (target_weekday - start_from.weekday()) % 7
        current = start_from + timedelta(days=days_ahead)

        # Keep weekly/fortnightly occurrences within the horizon, capped cleanly
        max_occurrences = 5 if step_days == 14 else 8
        count = 0
        while current <= end_on and count < max_occurrences:
            d_str = current.isoformat()
            expanded.append(
                {
                    "id": f"{item['id']}-{d_str}",
                    "title": item["title"],
                    "category": item["category"],
                    "cost_tier": item["cost_tier"],
                    "cost_label": item["cost_label"],
                    "start_date": d_str,
                    "end_date": d_str,
                    "time_label": item["time_label"],
                    "venue": item["venue"],
                    "area": item["area"],
                    "travel_from_headington": item["travel_from_headington"],
                    "booking_required": item["booking_required"],
                    "plan_tip": item["plan_tip"],
                    "social_vibe": item["social_vibe"],
                    "source_name": item["source_name"],
                    "source_url": item["source_url"],
                    "kind": "recurring",
                }
            )
            current += timedelta(days=step_days)
            count += 1
    return expanded


def load_previous_first_seen(path: Path) -> dict[str, str]:
    """Load previous first_seen_at timestamps so 'New' badges stay meaningful."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    seen: dict[str, str] = {}
    for ev in data.get("events", []):
        key = f"{normalize_title_key(ev.get('title', ''))}|{ev.get('start_date', '')}"
        if ev.get("first_seen_at"):
            seen[key] = ev["first_seen_at"]
    return seen


def deduplicate_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge events, keeping live or milestone entries over duplicate recurring ones."""
    priority = {"milestone": 3, "live": 2, "curated": 2, "recurring": 1}
    chosen: dict[str, dict[str, Any]] = {}

    for ev in events:
        key = f"{normalize_title_key(ev['title'])}|{ev['start_date']}"
        existing = chosen.get(key)
        if not existing:
            chosen[key] = ev
        elif priority.get(ev.get("kind", "live"), 0) > priority.get(existing.get("kind", "live"), 0):
            chosen[key] = ev

    result = list(chosen.values())
    result.sort(key=lambda e: (e["start_date"], e.get("time_label", ""), e["title"]))
    return result


def escape_ics(text: str) -> str:
    """Escape text fields according to RFC 5545."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def build_ics_feed(events: list[dict[str, Any]], generated_utc: datetime) -> str:
    """Generate a valid iCalendar (.ics) feed for all upcoming & milestone events."""
    stamp = generated_utc.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Oxford Radar//Headington Event Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Oxford Radar (AI, Robotics, Pottery & Art)",
        "X-WR-TIMEZONE:Europe/London",
    ]

    for ev in events:
        start_d = ev["start_date"].replace("-", "")
        end_obj = date.fromisoformat(ev.get("end_date") or ev["start_date"]) + timedelta(days=1)
        end_d = end_obj.strftime("%Y%m%d")
        desc = (
            f"{ev.get('plan_tip', '')} | Cost: {ev.get('cost_label', '')} | "
            f"From Headington: {ev.get('travel_from_headington', '')} | "
            f"Link: {ev.get('source_url', '')}"
        )
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ev['id']}@oxford-radar.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{start_d}",
                f"DTEND;VALUE=DATE:{end_d}",
                f"SUMMARY:{escape_ics(ev['title'])}",
                f"LOCATION:{escape_ics(ev.get('venue', 'Oxford'))}",
                f"DESCRIPTION:{escape_ics(desc)}",
                f"URL:{ev.get('source_url', '')}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def run_pipeline(offline: bool = False, reference_date: date | None = None) -> dict[str, Any]:
    """Run full aggregation pipeline and persist JSON + ICS artifacts."""
    now_utc = datetime.now(timezone.utc)
    today = reference_date or now_utc.astimezone(LONDON_TZ).date()
    anchors = json.loads(ANCHORS_PATH.read_text(encoding="utf-8"))
    previous_seen = load_previous_first_seen(EVENTS_OUT_PATH)

    all_events: list[dict[str, Any]] = []
    source_health: list[dict[str, Any]] = []

    # 1. Include 2027 annual milestones & verified curated highlights
    for item in anchors.get("milestones_2027", []):
        all_events.append(dict(item))
    for item in anchors.get("verified_upcoming_and_series", []):
        if date.fromisoformat(item["end_date"]) >= today - timedelta(days=1):
            all_events.append(dict(item))

    # 2. Expand recurring weekly/fortnightly series starting from max(today, 2027-01-04) if before Jan 2027,
    #    or always from today across 75 days so Jan/Feb 2027 are immediately visible!
    series_start = max(today, date(2027, 1, 4)) if today < date(2027, 1, 4) else today
    all_events.extend(expand_recurring_series(anchors.get("recurring_series", []), series_start))

    # 3. Fetch live web sources unless running offline/tests
    live_count = 0
    for spec in SOURCES:
        if offline:
            source_health.append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "url": spec.url,
                    "status": "skipped_offline",
                    "fetched_count": 0,
                }
            )
            continue

        try:
            body = fetch_url(spec.url)
            parsed = (
                parse_dailyinfo_events(body, spec, today)
                if spec.parser == "dailyinfo"
                else parse_jsonld_events(body, spec, today)
            )
            live_count += len(parsed)
            all_events.extend(parsed)
            source_health.append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "url": spec.url,
                    "status": "ok" if parsed else "ok_no_jsonld",
                    "fetched_count": len(parsed),
                }
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            source_health.append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "url": spec.url,
                    "status": "unavailable",
                    "fetched_count": 0,
                    "error": str(exc)[:120],
                }
            )

    merged = deduplicate_events(all_events)
    now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    for ev in merged:
        key = f"{normalize_title_key(ev['title'])}|{ev['start_date']}"
        ev["first_seen_at"] = previous_seen.get(key, now_iso)

    payload = {
        "generated_at": now_iso,
        "today_london": today.isoformat(),
        "home_area": anchors["meta"]["home_area"],
        "stats": {
            "total_events": len(merged),
            "live_fetched": live_count,
            "milestones": sum(1 for e in merged if e.get("kind") == "milestone"),
            "free_events": sum(1 for e in merged if e.get("cost_tier") == "free"),
        },
        "events": merged,
        "hub_watchlist": anchors.get("hub_watchlist", []),
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EVENTS_OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    ICS_OUT_PATH.write_text(build_ics_feed(merged, now_utc), encoding="utf-8")
    HEALTH_OUT_PATH.write_text(
        json.dumps(
            {
                "generated_at": now_iso,
                "offline": offline,
                "sources": source_health,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh Oxford Radar event data and ICS feed.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip HTTP requests and build from curated anchors and recurring series only.",
    )
    args = parser.parse_args()
    payload = run_pipeline(offline=args.offline)
    stats = payload["stats"]
    print(
        f"Oxford Radar refreshed: {stats['total_events']} events "
        f"({stats['live_fetched']} live, {stats['milestones']} milestones, "
        f"{stats['free_events']} free)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
