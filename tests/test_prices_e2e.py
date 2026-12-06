"""End-to-end: price file from the job -> server (same origin) -> app and patient sheet.

The HTTP part always runs. The browser part needs Node 22+ and Edge or Chrome
(tests/e2e_prices.mjs); it is skipped when they are missing.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from bag_prices import job

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "UI"))
import server  # noqa: E402

SAMPLE = Path(__file__).resolve().parent / "data" / "sl_sample-20261202.ndjson"
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
CHECK = {"canton": "ZH", "birth_date": "1960-01-01", "has_record": True, "groups": {}, "allergies": None,
         "doses": [{"type": "Influenza", "date": date.today().isoformat(), "product": ""}],
         "vaccines": ["Influenza"]}
# Due and possible here, allergic to neomycin: one influenza and the live zoster vaccine unsuitable
PICKER = {"canton": "ZH", "birth_date": "1955-01-01", "has_record": True, "allergies": ["N"], "doses": [],
          "groups": {"Immunodeficiency": False, "Contraindication": False, "Autoimmune disease": False},
          "vaccines": ["Influenza", "Herpes zoster (shingles)"]}


class PricesEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cfg = job.load_config()
        cfg["paths"] = {"output": str(cls.tmp / "vaccine-prices.json"), "archive": str(cls.tmp / "archive"),
                        "report": str(cls.tmp / "last-run.json"), "alert": str(cls.tmp / "ALERT.json")}
        cfg["source"]["minBytes"] = 100
        cfg["checks"]["minBundles"] = 5
        assert job.run(cfg, file=str(SAMPLE), log=lambda _: None).status == "published"
        cls.doc = json.loads((cls.tmp / "vaccine-prices.json").read_text(encoding="utf-8"))
        cls.old_prices, server.PRICES = server.PRICES, cls.tmp / "vaccine-prices.json"
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        server.PRICES = cls.old_prices
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, body=None):
        request = urllib.request.Request(self.url + path, data=body and json.dumps(body).encode())
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read())

    def test_price_file_is_served_same_origin(self):
        self.assertEqual(self.call("/vaccine-prices.json?x=1"), self.doc)

    def test_patient_sheet_shows_price_and_source_date(self):
        result = self.call("/api/check", CHECK)
        flu = self.doc["vaccines"]["influenza"][0]["publicPriceCHF"]
        estimate = {"lines": [{"vaccines": ["influenza"], "vaccine_price": f"{flu:.2f}", "service_fee": "15.00",
                               "own_price": False}],
                    "source": {"name": self.doc["source"], "release": self.doc["releaseDate"]}}
        answer = self.call("/api/handout", {"patient": result["patient"], "langs": ["de", "en"],
                                            "estimate": estimate, "pharmacist": "A. Test", "pharmacy": "Test"})
        html = answer["html"]
        for text in ("CHF 26.85", "CHF 41.85", "BAG Spezialitätenliste, Ausgabe vom 02.12.2026",
                     "release 02.12.2026", "Not an invoice", "keine Rechnung"):
            self.assertIn(text, html)
        self.assertNotIn("Grippovax", html)   # product names never reach the patient

    @unittest.skipUnless(shutil.which("node") and any(os.path.exists(b) for b in BROWSERS),
                         "needs Node and Edge/Chrome")
    def test_app_in_browser(self):
        browser = next(b for b in BROWSERS if os.path.exists(b))
        out = subprocess.run(["node", str(ROOT / "tests" / "e2e_prices.mjs"), self.url, browser, json.dumps(CHECK),
                              json.dumps(PICKER)],
                             capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(out.returncode, 0, out.stderr)
        seen = json.loads(out.stdout.strip().splitlines()[-1])
        # Price list: source + release date; single-dose products with their BAG price, alphabetical
        self.assertIn("BAG Spezialitätenliste", seen["source"])
        self.assertIn("02.12.2026", seen["source"])
        self.assertIn("CHF 26.85 – Grippovax Inj Susp 2026/2027 – Fertspr 0.5 ml", seen["options"])
        self.assertFalse(any("10 Fertspr" in o for o in seen["options"]))
        # Brand neutral: no product is preselected, so no price until the pharmacy chooses
        self.assertEqual(seen["fluChoice"], "")
        self.assertEqual(seen["unchosen"]["price"], "")
        self.assertIn("No product chosen", seen["unchosen"]["line"])
        self.assertIn("Enter the vaccine price", seen["unchosen"]["request"])
        # After the pharmacy's choice: estimate filled from it, labelled, with the source date
        est = seen["estimate"]
        self.assertEqual(est["price"], "26.85")
        self.assertIn("02.12.2026", est["source"])
        self.assertIn("Grippovax", est["line"])   # pharmacist view shows the chosen product
        # Vaccine picker: every product listed alphabetically, none chosen, unsuitable ones disabled
        before, after = seen["picker"]["before"], seen["picker"]["after"]
        self.assertEqual([o["value"] for o in before["flu"]], ["", "Efluelda", "Fluarix Tetra", "VaxigripTetra"])
        self.assertEqual(before["value"], "")
        self.assertEqual([o["value"] for o in before["flu"] if o["disabled"]], ["VaxigripTetra"])
        self.assertEqual([o["value"] for o in before["zoster"] if o["disabled"]], ["Zostavax"])
        self.assertIn("VaxigripTetra", before["facts"])     # says which ones are not suitable
        self.assertTrue(before["button"])                    # "Vaccinated today" waits for the choice
        self.assertFalse(after["button"])
        self.assertIn("Contains: avian (egg) protein, formaldehyde", after["facts"])
        self.assertEqual(seen["picker"]["matching"], [True, True, False])
        request = json.loads(est["request"])
        self.assertEqual(request["lines"], [{"vaccines": ["influenza"], "vaccine_price": "26.85",
                                             "service_fee": "15.00", "own_price": False}])
        self.assertEqual(request["source"], {"name": "BAG Spezialitätenliste", "release": "2026-12-02"})


if __name__ == "__main__":
    unittest.main()
