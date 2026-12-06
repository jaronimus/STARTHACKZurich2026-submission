import sys
import unittest
from pathlib import Path

from patient_explainer import LANGS, explain, to_html, to_text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI"))

PAYLOAD = {"reference_date": "2026-12-05", "results": [
    {"vaccine": "tbe", "status": "BOOSTER_DUE", "pharmacy_allowed": "YES",
     "sources": [{"doc": "Schweizerischer Impfplan 2026"}]}]}


class Pharmacist(unittest.TestCase):
    def test_name_printed_in_every_language(self):
        for lang in LANGS:
            exp = explain(PAYLOAD, lang, pharmacist="  Anna   Muster ")
            self.assertEqual(exp.pharmacist, "Anna Muster")
            self.assertIn("<strong>Anna Muster</strong>", to_html(exp))
            self.assertIn("Anna Muster", to_text(exp))

    def test_name_is_escaped(self):
        html = to_html(explain(PAYLOAD, "de", pharmacist="<b>X</b>"))
        self.assertNotIn("<b>X</b>", html)
        self.assertIn("&lt;b&gt;X&lt;/b&gt;", html)

    def test_no_name_no_line(self):
        self.assertNotIn('class="pharmacist"', to_html(explain(PAYLOAD, "de")))

    def test_too_long(self):
        with self.assertRaises(ValueError):
            explain(PAYLOAD, "de", pharmacist="x" * 81)

    def test_server_requires_name(self):
        try:
            from server import handout
        except Exception as error:   # the UI server needs the database
            self.skipTest(f"UI server not importable: {error}")
        for name in (None, "", "   "):
            with self.assertRaises(ValueError):
                handout({"patient": PAYLOAD, "langs": ["de"], "pharmacist": name,
                         "pharmacy": "Apotheke am See"})
            with self.assertRaises(ValueError):
                handout({"patient": PAYLOAD, "langs": ["de"], "pharmacist": "Anna Muster",
                         "pharmacy": name})
        html = handout({"patient": PAYLOAD, "langs": ["de", "fr"], "pharmacist": "Anna Muster",
                        "pharmacy": "Apotheke am See"})["html"]
        self.assertIn("Anna Muster", html)
        self.assertEqual(html.count("Apotheke am See"), 2)   # on both pages

    def test_pharmacy_printed_in_every_language(self):
        for lang in LANGS:
            exp = explain(PAYLOAD, lang, pharmacy="  Apotheke   am See ")
            self.assertEqual(exp.pharmacy, "Apotheke am See")
            self.assertIn('<p class="pharmacy">Apotheke am See</p>', to_html(exp))
            self.assertIn("Apotheke am See", to_text(exp))

    def test_pharmacy_is_escaped_and_limited(self):
        self.assertIn("&lt;b&gt;", to_html(explain(PAYLOAD, "de", pharmacy="<b>X</b>")))
        self.assertNotIn('class="pharmacy"', to_html(explain(PAYLOAD, "de")))
        with self.assertRaises(ValueError):
            explain(PAYLOAD, "de", pharmacy="x" * 121)

    def test_patient_name_and_birth_date_are_optional(self):
        self.assertNotIn('class="patient"', to_html(explain(PAYLOAD, "de")))
        for lang in LANGS:
            exp = explain(PAYLOAD, lang, patient_name=" <b>Max</b>  Muster ", birth_date="1956-05-01")
            self.assertIn("&lt;b&gt;Max&lt;/b&gt; Muster", to_html(exp))
            self.assertIn("01.05.1956", to_html(exp))
            self.assertIn("01.05.1956", to_text(exp))
        self.assertNotIn("Muster", explain(PAYLOAD, "de", birth_date="1956-05-01").patient_text)
        with self.assertRaises(ValueError):
            explain(PAYLOAD, "de", patient_name="x" * 81)


if __name__ == "__main__":
    unittest.main()
