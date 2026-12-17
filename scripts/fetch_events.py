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
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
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
        id="oxford-martin",
        name="Oxford Martin School",
        url="https://www.oxfordmartin.ox.ac.uk/events/",
        default_category="tech",
        default_area="central",
        parser="oxmartin",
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
        parser="ofs",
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

WALKS_KEYWORDS = (
    "walk",
    "hike",
    "hiking",
    "rambler",
    "trail",
    "shotover",
    "port meadow",
    "cotswold",
    "countryside",
    "nature",
)

FITNESS_KEYWORDS = (
    "yoga",
    "pilates",
    "parkrun",
    "running",
    "runner",
    "gym",
    "fitness",
    "workout",
    "bouldering",
    "climbing",
    "cycling",
)

SOCIAL_KEYWORDS = (
    "book club",
    "reading",
    "board game",
    "thirsty meeples",
    "language café",
    "language cafe",
    "cinema",
    "film",
    "cooking",
    "supper",
    "music",
    "quiz",
    "comedy",
    "social",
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
    """Classify an event into tech, craft, art, walks, fitness, or social."""
    lowered = f" {text.lower()} "
    if any(k in lowered for k in CRAFT_KEYWORDS):
        return "craft"
    if any(k in lowered for k in FITNESS_KEYWORDS):
        return "fitness"
    if any(k in lowered for k in WALKS_KEYWORDS):
        return "walks"
    if any(re.search(rf"\b{re.escape(k)}\b", lowered) for k in TECH_KEYWORDS):
        return "tech"
    if any(k in lowered for k in ART_KEYWORDS):
        return "art"
    if any(k in lowered for k in SOCIAL_KEYWORDS):
        return "social"
    return default_category


def infer_time_slot(start_date_str: str, time_label: str) -> str:
    """Infer 'weekend', 'evening', or 'afternoon' for quick schedule filtering."""
    try:
        dt = date.fromisoformat(start_date_str)
        if dt.weekday() >= 5:
            return "weekend"
    except ValueError:
        pass
    tl = time_label.lower()
    if any(tok in tl for tok in ("17:", "18:", "19:", "20:", "21:", "5:00pm", "5:30pm", "6:00pm", "7:00pm", "evening")):
        return "evening"
    return "afternoon"


def infer_image_for_event(ev: dict[str, Any]) -> str:
    """Choose a verified local Oxford/activity photo matching the event."""
    if ev.get("image"):
        return str(ev["image"])
    blob = f"{ev.get('title', '')} {ev.get('venue', '')} {ev.get('source_name', '')}".lower()
    cat = ev.get("category", "art")
    if "library" in blob or "bodleian" in blob:
        return "assets/img/cat-library.jpg"
    if "pitt rivers" in blob or "fire station" in blob or "ovada" in blob:
        return "assets/img/cat-gallery.jpg"
    if "engineering" in blob or "brookes" in blob:
        return "assets/img/cat-engineering.jpg"
    if "port meadow" in blob:
        return "assets/img/cat-meadow.jpg"
    if "yoga" in blob or "boulder" in blob or "climb" in blob:
        return "assets/img/cat-yoga.jpg"
    if ev.get("kind") == "milestone":
        return "assets/img/cat-milestone.jpg"
    return {
        "tech": "assets/img/cat-tech.jpg",
        "craft": "assets/img/cat-craft.jpg",
        "art": "assets/img/cat-art.jpg",
        "walks": "assets/img/cat-walks.jpg",
        "fitness": "assets/img/cat-fitness.jpg",
        "social": "assets/img/cat-social.jpg",
    }.get(cat, "assets/img/hero-oxford.jpg")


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


def parse_human_date(text: str) -> str | None:
    """Parse UK dates like '3rd February 2027' or '14 January 2027' to YYYY-MM-DD."""
    months = {
        "january": 1, "jan": 1,
        "february": 2, "feb": 2,
        "march": 3, "mar": 3,
        "april": 4, "apr": 4,
        "may": 5,
        "june": 6, "jun": 6,
        "july": 7, "jul": 7,
        "august": 8, "aug": 8,
        "september": 9, "sep": 9, "sept": 9,
        "october": 10, "oct": 10,
        "november": 11, "nov": 11,
        "december": 12, "dec": 12,
    }
    m = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
        r"(January|February|March|April|May|June|July|August|September|October|November|December|"
        r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\s+"
        r"(202\d)\b",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    day_num = int(m.group(1))
    mon_num = months[m.group(2).lower()]
    year_num = int(m.group(3))
    try:
        return date(year_num, mon_num, day_num).isoformat()
    except ValueError:
        return None


def parse_oxmartin_events(html_text: str, spec: SourceSpec, today: date) -> list[dict[str, Any]]:
    """Parse public lectures from Oxford Martin School's events HTML."""
    events: list[dict[str, Any]] = []
    blocks = re.findall(
        r'<div class="row event-row">(.*?)</div>\s*</div>\s*</div>',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    if not blocks:
        blocks = html_text.split('<div class="row event-row">')[1:]

    for block in blocks:
        link_m = re.search(
            r'<h4[^>]*>\s*<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>\s*</h4>',
            block,
            re.IGNORECASE | re.DOTALL,
        )
        if not link_m:
            continue
        url = link_m.group(1).strip()
        title = strip_tags(link_m.group(2))
        if not title:
            continue

        # Strip inline SVG tags before extracting date & time text
        clean_block = strip_tags(re.sub(r"<svg.*?</svg>", " ", block, flags=re.IGNORECASE | re.DOTALL))
        start_d = parse_human_date(clean_block)
        if not start_d:
            continue
        try:
            if date.fromisoformat(start_d) < today - timedelta(days=1):
                continue
        except ValueError:
            continue

        time_m = re.search(r"\b(\d{1,2}:\d{2}\s*(?:am|pm)?)\b", clean_block, re.IGNORECASE)
        time_label = time_m.group(1) if time_m else "17:00"
        category = classify_category(title, spec.default_category)

        events.append(
            {
                "id": stable_id(title, start_d, spec.name),
                "title": title,
                "category": category,
                "cost_tier": "free",
                "cost_label": "Free",
                "start_date": start_d,
                "end_date": start_d,
                "time_label": time_label,
                "venue": "Oxford Martin School, 34 Broad Street",
                "area": "central",
                "travel_from_headington": "15 min bus (400 / U1) or cycle from Headington",
                "booking_required": True,
                "plan_tip": "Free public Oxford Martin School lecture/panel (register online or watch live stream).",
                "social_vibe": "Public Oxford lecture",
                "source_name": spec.name,
                "source_url": url,
                "kind": "live",
            }
        )
    return events


def parse_old_fire_station_events(html_text: str, spec: SourceSpec, today: date) -> list[dict[str, Any]]:
    """Parse exhibitions, talks, and workshops from Arts at the Old Fire Station."""
    events: list[dict[str, Any]] = []
    articles = re.findall(
        r'<article[^>]+class=["\'][^"\']*index-item[^"\']*["\'][^>]*>(.*?)</article>',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    for art_html in articles:
        title_m = re.search(r"<h3[^>]*>(.*?)</h3>", art_html, re.IGNORECASE | re.DOTALL)
        time_m = re.search(r"<time[^>]*>(.*?)</time>", art_html, re.IGNORECASE | re.DOTALL)
        url_m = re.search(r'<a[^>]+href=["\']([^"\']+)["\'][^>]+class=["\'][^"\']*hot-spot', art_html, re.IGNORECASE)
        if not url_m:
            url_m = re.search(r'<a[^>]+class=["\'][^"\']*hot-spot[^"\']*["\'][^>]+href=["\']([^"\']+)["\']', art_html, re.IGNORECASE)
        if not title_m or not time_m:
            continue

        title = strip_tags(title_m.group(1))
        date_text = strip_tags(time_m.group(1))
        url = url_m.group(1).strip() if url_m else spec.url
        tags = " ".join(strip_tags(t) for t in re.findall(r'<span class=["\']term["\']>(.*?)</span>', art_html, re.I | re.S))
        combined = f"{title} {tags}"
        if not title or should_exclude(combined):
            continue

        # Handle ranges like "Thursday 14 & Friday 15 January 2027" or "10 to 29 December 2026"
        end_d = parse_human_date(date_text)
        start_d = end_d
        tail_m = re.search(
            r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(202\d)\b",
            date_text,
            re.I,
        )
        first_day_m = re.search(r"\b(\d{1,2})\b", date_text)
        if tail_m and first_day_m and end_d:
            candidate_start = parse_human_date(f"{first_day_m.group(1)} {tail_m.group(1)} {tail_m.group(2)}")
            if candidate_start and candidate_start <= end_d:
                start_d = candidate_start
        if not start_d:
            continue
        try:
            if date.fromisoformat(start_d) < today - timedelta(days=1):
                continue
        except ValueError:
            continue

        category = classify_category(combined, "art")
        cost_tier = "free" if "exhibition" in combined.lower() or "free" in combined.lower() else "low"
        cost_label = "Free" if cost_tier == "free" else "Check OFS page"

        events.append(
            {
                "id": stable_id(title, start_d, spec.name),
                "title": title,
                "category": category,
                "cost_tier": cost_tier,
                "cost_label": cost_label,
                "start_date": start_d,
                "end_date": end_d or start_d,
                "time_label": date_text,
                "venue": "Arts at the Old Fire Station, 40 George Street",
                "area": "central",
                "travel_from_headington": "15 min bus (400 / U1) from Headington",
                "booking_required": cost_tier != "free",
                "plan_tip": f"Old Fire Station listing ({tags or 'Community & Arts'}).",
                "social_vibe": "Community arts hub",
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
                    "time_slot": item.get("time_slot") or infer_time_slot(d_str, item["time_label"]),
                    "venue": item["venue"],
                    "area": item["area"],
                    "travel_from_headington": item["travel_from_headington"],
                    "booking_required": item["booking_required"],
                    "plan_tip": item["plan_tip"],
                    "social_vibe": item["social_vibe"],
                    "source_name": item["source_name"],
                    "source_url": item["source_url"],
                    "kind": "recurring",
                    "image": item.get("image") or infer_image_for_event(item),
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
            if spec.parser == "dailyinfo":
                parsed = parse_dailyinfo_events(body, spec, today)
            elif spec.parser == "oxmartin":
                parsed = parse_oxmartin_events(body, spec, today)
            elif spec.parser == "ofs":
                parsed = parse_old_fire_station_events(body, spec, today)
            else:
                parsed = parse_jsonld_events(body, spec, today)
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
        if not ev.get("time_slot"):
            ev["time_slot"] = infer_time_slot(ev["start_date"], ev.get("time_label", ""))
        if not ev.get("image"):
            ev["image"] = infer_image_for_event(ev)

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
