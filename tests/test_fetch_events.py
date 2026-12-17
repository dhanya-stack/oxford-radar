import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_events  # noqa: E402


class TestFetchEvents(unittest.TestCase):
    def test_parse_jsonld_extracts_and_classifies_oxford_events(self):
        sample_html = """
        <html><head>
        <script type="application/ld+json">
        [
          {
            "@type": "Event",
            "name": "Autonomous Robotics & AI Lecture",
            "startDate": "2027-01-20T18:00:00Z",
            "endDate": "2027-01-20T19:30:00Z",
            "description": "Free public seminar at Headington campus.",
            "location": {"@type": "Place", "name": "Oxford Brookes, Headington"},
            "offers": {"@type": "Offer", "price": "0"},
            "url": "https://example.org/robotics"
          },
          {
            "@type": "Event",
            "name": "Toddler Rhymetime Session",
            "startDate": "2027-01-21T10:00:00Z",
            "description": "For under 5s.",
            "location": {"@type": "Place", "name": "Headington Library"}
          },
          {
            "@type": "Event",
            "name": "AI Networking in London",
            "startDate": "2027-01-22T18:00:00Z",
            "description": "Mixer in central London.",
            "location": {"@type": "Place", "name": "The Refinery, Regent's Place, London"}
          }
        ]
        </script>
        </head><body></body></html>
        """
        spec = fetch_events.SourceSpec(
            id="test",
            name="Test Source",
            url="https://example.org",
            default_category="art",
            default_area="city",
            parser="jsonld",
        )
        events = fetch_events.parse_jsonld_events(sample_html, spec, today=date(2027, 1, 1))
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev["category"], "tech")
        self.assertEqual(ev["cost_tier"], "free")
        self.assertEqual(ev["area"], "headington")
        self.assertEqual(ev["time_label"], "18:00–19:30")

    def test_deduplicate_prefers_live_over_recurring(self):
        recurring = {
            "id": "r1",
            "title": "Headington Library — Adult Craft Club",
            "start_date": "2027-01-14",
            "kind": "recurring",
        }
        live = {
            "id": "l1",
            "title": "Headington Library: Adult Craft Club",
            "start_date": "2027-01-14",
            "kind": "live",
        }
        merged = fetch_events.deduplicate_events([recurring, live])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["id"], "l1")

    def test_build_ics_feed_contains_vcalendar_and_vevent(self):
        ics = fetch_events.build_ics_feed(
            [
                {
                    "id": "ev-1",
                    "title": "Oxford Pottery Workshop, Social",
                    "start_date": "2027-01-25",
                    "end_date": "2027-01-25",
                    "venue": "Makespace Oxford",
                    "plan_tip": "Beginner wheel throwing",
                    "cost_label": "£15",
                    "travel_from_headington": "15 min bus",
                    "source_url": "https://example.org/pottery",
                }
            ],
            generated_utc=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        )
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("BEGIN:VEVENT", ics)
        self.assertIn("SUMMARY:Oxford Pottery Workshop\\, Social", ics)
        self.assertIn("DTSTART;VALUE=DATE:20270125", ics)
        self.assertIn("END:VCALENDAR", ics)

    def test_offline_pipeline_generates_valid_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with (
                mock.patch.object(fetch_events, "DATA_DIR", tmp_dir),
                mock.patch.object(fetch_events, "EVENTS_OUT_PATH", tmp_dir / "events.json"),
                mock.patch.object(fetch_events, "ICS_OUT_PATH", tmp_dir / "oxford-radar.ics"),
                mock.patch.object(fetch_events, "HEALTH_OUT_PATH", tmp_dir / "feed-health.json"),
            ):
                payload = fetch_events.run_pipeline(offline=True, reference_date=date(2026, 12, 17))
                self.assertGreaterEqual(payload["stats"]["total_events"], 20)
                self.assertTrue((tmp_dir / "events.json").exists())
                self.assertTrue((tmp_dir / "oxford-radar.ics").exists())
                loaded = json.loads((tmp_dir / "events.json").read_text(encoding="utf-8"))
                self.assertEqual(len(loaded["events"]), payload["stats"]["total_events"])

    def test_parse_oxmartin_and_old_fire_station_html(self):
        oxmartin_html = """
        <div class="row event-row">
          <div class="col col2of3">
            <h4><a href="https://www.oxfordmartin.ox.ac.uk/events/ai-safety">AI Governance Panel</a></h4>
            <div class="details"><p><strong><a href="https://www.oxfordmartin.ox.ac.uk/events/ai-safety">
              <svg></svg> 10th February 2027: 5:00pm
            </a></strong></p></div>
          </div>
        </div>
        """
        ox_spec = fetch_events.SourceSpec("oxm", "Oxford Martin School", "https://www.oxfordmartin.ox.ac.uk/events/", "tech", "central", "oxmartin")
        ox_events = fetch_events.parse_oxmartin_events(oxmartin_html, ox_spec, today=date(2027, 1, 1))
        self.assertEqual(len(ox_events), 1)
        self.assertEqual(ox_events[0]["start_date"], "2027-02-10")
        self.assertEqual(ox_events[0]["category"], "tech")
        self.assertEqual(ox_events[0]["cost_tier"], "free")

        ofs_html = """
        <article class="index-item show">
          <div class="index-info">
            <h3>Community Printmaking Exhibition</h3>
            <p class="date-location"><time datetime="">Thursday 14 &amp; Friday 15 January 2027</time>
            <span class="term">Exhibition</span></p>
          </div>
          <a href="https://oldfirestation.org.uk/whats-on/printmaking/" class="hot-spot"></a>
        </article>
        """
        ofs_spec = fetch_events.SourceSpec("ofs", "Arts at the Old Fire Station", "https://oldfirestation.org.uk/whats-on/", "art", "central", "ofs")
        ofs_events = fetch_events.parse_old_fire_station_events(ofs_html, ofs_spec, today=date(2027, 1, 1))
        self.assertEqual(len(ofs_events), 1)
        self.assertEqual(ofs_events[0]["start_date"], "2027-01-14")
        self.assertEqual(ofs_events[0]["cost_tier"], "free")


if __name__ == "__main__":
    unittest.main()
