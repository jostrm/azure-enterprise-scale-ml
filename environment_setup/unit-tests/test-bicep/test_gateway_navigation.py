"""Keep the public FinOps fragment reachable without opening a disclosure."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[3]
GATEWAYS = ROOT / "environment_setup" / "aigateway"


class GatewayNavigationTests(unittest.TestCase):
    def test_finops_heading_is_outside_collapsed_details(self):
        depth = 0
        headings = 0
        for line in (GATEWAYS / "readme.md").read_text(encoding="utf-8").splitlines():
            if line == "<details>":
                depth += 1
            elif line == "</details>":
                depth -= 1
            elif line.lstrip("# ") == "AI gateway FinOps workbook":
                headings += 1
                self.assertEqual(depth, 0, "GitHub does not open a collapsed ancestor for this fragment")
            self.assertGreaterEqual(depth, 0)
        self.assertEqual(headings, 1)
        self.assertEqual(depth, 0)

    def test_visible_entry_links_to_reference_not_itself(self):
        text = (GATEWAYS / "readme.md").read_text(encoding="utf-8")
        overview = text.split("AI gateway FinOps workbook", 1)[1].split("<details>", 1)[0]
        self.assertIn("automation/coreteam/finops/readme.md", overview)
        self.assertNotIn("readme.md#ai-gateway-finops-workbook", overview)
        self.assertIn("images/foundry-project-and-gateway-architecture.png", text)
        self.assertIn("../readme.md#ai-gateway-finops-workbook",
                      (GATEWAYS / "apim" / "readme.md").read_text(encoding="utf-8"))
