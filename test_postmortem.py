import json
from pathlib import Path
import subprocess
import sys
import unittest

from postmortem import markdown, prepare

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "queue-delay.json"


class PostmortemTest(unittest.TestCase):
    def setUp(self):
        self.d = json.loads(DEMO.read_text())

    def test_utc_order_durations_and_actions(self):
        out = prepare(self.d)
        self.assertEqual(out["milestones"]["started"], "2026-12-14T00:00:00Z")
        self.assertEqual(out["duration_seconds"], {"time_to_detect":240,"detect_to_mitigate":360,"time_to_resolve":900})
        self.assertEqual(out["actions"][0]["id"], "ACT-002")
        self.assertEqual(out["events"][0]["at"], "2026-12-14T00:04:00Z")

    def test_rejects_invalid_milestone_order_and_naive_time(self):
        self.d["milestones"]["detected"] = "2026-12-13T23:59:00Z"
        with self.assertRaisesRegex(ValueError, "milestones must follow"):
            prepare(self.d)
        self.d["milestones"]["detected"] = "2026-12-14T00:01:00"
        with self.assertRaisesRegex(ValueError, "explicit UTC offset"):
            prepare(self.d)

    def test_requires_evidence_ownership_and_verification(self):
        del self.d["analysis"]["evidence"]
        with self.assertRaisesRegex(ValueError, "evidence"):
            prepare(self.d)
        self.d["analysis"]["confidence"] = "suspected"
        self.d["actions"][0]["owner"] = "TBD"
        with self.assertRaisesRegex(ValueError, "accountable"):
            prepare(self.d)
        self.d["actions"][0]["owner"] = "Team A"
        del self.d["actions"][1]["verification"]
        with self.assertRaisesRegex(ValueError, "verification"):
            prepare(self.d)

    def test_avoids_rendering_input_markup(self):
        self.d["actions"][0]["action"] = "<script>unused</script> | keep text"
        out = markdown(prepare(self.d))
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn("<script>", out)
        self.assertIn("\\| keep text", out)

    def test_cli_smoke(self):
        base = [sys.executable, str(ROOT/"postmortem.py"), str(DEMO)]
        proc = subprocess.run(base, text=True, capture_output=True, check=True)
        self.assertIn("Follow-up actions", proc.stdout)
        proc = subprocess.run(base+["--format", "json"], text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(proc.stdout)["severity"], "medium")
