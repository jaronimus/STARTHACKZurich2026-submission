import re
import sys
import unittest
from datetime import date
from pathlib import Path

from patient_explainer import (LANGS, assert_neutral, explain, info_sheet, info_text, info_to_html,
                               info_to_text)
from patient_explainer.explainer import load_vaccines

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI"))

TODAY = date(2026, 12, 5)
SOURCE = [{"doc": "Schweizerischer Impfplan 2026", "version": "Stand Februar 2026"}]


def res(**kw):
    base = {"vaccine": "influenza", "status": "BOOSTER_DUE", "pharmacy_allowed": "YES",
            "insurance": "COVERED", "recommended_because": "age", "sources": SOURCE}
    base.update(kw)
    return base


MIXED = {"reference_date": TODAY.isoformat(), "results": [
    res(),                                                                   # possible, not given
    res(vaccine="shingles", status="CATCH_UP_NEEDED", insurance="NOT_COVERED"),  # possible, not given
    res(vaccine="covid19", given_today=True, status="UP_TO_DATE", recommended_because=None),
    res(vaccine="tbe", pharmacy_allowed="NO_DOCTOR_NEEDED"),                 # doctor needed
    res(vaccine="rsv", status="INFO_MISSING", pharmacy_allowed="UNKNOWN", recommended_because=None),
    res(vaccine="dt", status="UP_TO_DATE", next_dose_date="2030-01-01", recommended_because=None),
    res(vaccine="pneumococcal", pharmacy_allowed="NO_DOCTOR_NEEDED", doctor_approved=True),
]}


class WhichVaccinations(unittest.TestCase):
    def test_only_possible_here_and_not_given_today(self):
        sheet = info_sheet(MIXED, "en")
        self.assertEqual([it.vaccine for it in sheet.items], ["influenza", "shingles", "pneumococcal"])

    def test_same_list_as_the_handouts_possible_here_group(self):
        exp = explain(MIXED, "de")
        action = [it.vaccine for s in exp.sections if s["category"] == "action" for it in s["items"]]
        self.assertEqual([it.vaccine for it in info_sheet(MIXED, "de").items], action)

    def test_none_when_nothing_is_possible_but_not_given(self):
        payload = {"reference_date": TODAY.isoformat(), "results": [
            res(given_today=True, status="UP_TO_DATE", recommended_because=None),
            res(vaccine="tbe", pharmacy_allowed="NO_DOCTOR_NEEDED")]}
        self.assertIsNone(info_sheet(payload, "en"))

    def test_conflicting_doctor_flag_is_not_possible_here(self):
        payload = [res(doctor_needed_flags=["pregnancy"])]
        self.assertIsNone(info_sheet(payload, "en", TODAY))


class Content(unittest.TestCase):
    def test_every_item_has_disease_risk_side_effects_and_link(self):
        for lang in LANGS:
            for it in info_sheet(MIXED, lang).items:
                self.assertTrue(it.risk_text and it.side_effects_text and it.about, f"{lang}:{it.vaccine}")
                self.assertTrue(it.more_info_url.startswith("https://www.infovac.ch"))
                self.assertTrue(it.where_text and it.cost_text, f"{lang}:{it.vaccine}")

    def test_languages_agree_on_content(self):
        sheets = {lang: info_sheet(MIXED, lang) for lang in LANGS}
        ref = sheets["de"]
        for lang, sheet in sheets.items():
            self.assertEqual([it.vaccine for it in sheet.items], [it.vaccine for it in ref.items], lang)
            self.assertEqual(sheet.sources, ref.sources, lang)
            self.assertEqual(len(sheet.before), len(ref.before), lang)
            self.assertEqual([bool(it.why_text) for it in sheet.items],
                             [bool(it.why_text) for it in ref.items], lang)

    def test_registry_has_disease_risk_in_every_language(self):
        for vid, v in load_vaccines().items():
            for lang in LANGS:
                self.assertTrue(v["disease_risk"][lang].strip(), f"{vid} disease_risk {lang}")

    def test_facts_not_recommendations(self):
        recommend = re.compile(r"recommended|empfohlen|recommandé|raccomandat", re.I)
        for v in load_vaccines().values():
            for text in v["disease_risk"].values():
                self.assertNotRegex(text, recommend)
                assert_neutral(text)
        for lang in LANGS:
            assert_neutral(info_text(info_sheet(MIXED, lang)))

    def test_unchecked_disease_texts_warn_the_pharmacist(self):
        sheet = info_sheet(MIXED, "en")
        unchecked = [vid for vid in ("influenza", "shingles", "pneumococcal")
                     if not load_vaccines()[vid].get("disease_risk_verified")]
        for vid in unchecked:
            self.assertTrue(any(w.startswith(f"{vid}: the text on the consequences") for w in sheet.warnings))


class Rendering(unittest.TestCase):
    def test_html_has_every_vaccine_and_the_confirmation(self):
        sheets = [info_sheet(MIXED, "de", pharmacist="A. Muster", pharmacy="Apotheke <Test>"),
                  info_sheet(MIXED, "fr", pharmacist="A. Muster", pharmacy="Apotheke <Test>")]
        html = info_to_html(*sheets)
        self.assertEqual(html.count('class="sheet info-sheet"'), 2)
        for vid in ("influenza", "shingles", "pneumococcal"):
            self.assertIn(f'data-vaccine="{vid}"', html)
        self.assertNotIn('data-vaccine="tbe"', html)
        self.assertIn("Apotheke &lt;Test&gt;", html)
        self.assertIn(sheets[0].ack_text, html)
        self.assertIn("144", html)

    def test_text(self):
        text = info_to_text(info_sheet(MIXED, "en", patient_name="Jane Doe"))
        self.assertIn("Name: Jane Doe", text)
        self.assertIn("Possible consequences of the disease:", text)
        self.assertIn("[ ]", text)


class Server(unittest.TestCase):
    def setUp(self):
        try:
            from server import information_sheet
        except Exception as error:   # the UI needs the database and OCR modules
            self.skipTest(f"UI server not importable: {error}")
        self.information_sheet = information_sheet

    def test_returns_html_and_warnings(self):
        answer = self.information_sheet({"patient": MIXED, "langs": ["de", "de"],
                                          "pharmacist": "A. Muster", "pharmacy": "Apotheke"})
        self.assertEqual(answer["html"].count('class="sheet info-sheet"'), 1)
        self.assertIsInstance(answer["warnings"], list)

    def test_nothing_to_print(self):
        payload = [res(vaccine="tbe", pharmacy_allowed="NO_DOCTOR_NEEDED")]
        with self.assertRaisesRegex(ValueError, "no vaccination that is possible here"):
            self.information_sheet({"patient": payload, "langs": ["en"],
                                    "pharmacist": "A", "pharmacy": "B"})

    def test_needs_the_names(self):
        with self.assertRaisesRegex(ValueError, "pharmacy"):
            self.information_sheet({"patient": MIXED, "langs": ["en"], "pharmacist": "A"})


if __name__ == "__main__":
    unittest.main()
