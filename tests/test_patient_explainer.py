import json
import re
import string
import unittest
from datetime import date
from pathlib import Path

from patient_explainer import (LANGS, ContractError, NeutralityError, assert_neutral, explain,
                               explain_all, patient_text, to_html, to_text)
from patient_explainer.explainer import load_locale, load_vaccines

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("*.json"))
TODAY = date(2026, 12, 5)


def load(p):
    return json.loads(Path(p).read_text("utf-8"))


def res(**kw):
    base = {"vaccine": "influenza", "status": "BOOSTER_DUE", "pharmacy_allowed": "YES",
            "sources": [{"doc": "Schweizerischer Impfplan 2026", "version": "Stand Februar 2026"}]}
    base.update(kw)
    return base


def placeholders(s):
    return {f for _, f, _, _ in string.Formatter().parse(s) if f}


class TemplateParity(unittest.TestCase):
    def test_all_locales_have_same_keys_and_placeholders(self):
        de = load_locale("de")
        for lang in LANGS:
            loc = load_locale(lang)
            self.assertEqual(set(loc), set(de), lang)
            for k in de:
                self.assertEqual(placeholders(loc[k]), placeholders(de[k]), f"{lang}:{k}")
                self.assertTrue(loc[k].strip(), f"{lang}:{k} empty")

    def test_every_vaccine_has_every_language(self):
        for vid, v in load_vaccines().items():
            for lang in LANGS:
                self.assertTrue(v["name"][lang].strip(), f"{vid} name {lang}")
                self.assertTrue(v["about"][lang].strip(), f"{vid} about {lang}")

    def test_handout_says_what_is_possible_not_what_is_recommended(self):
        recommend = re.compile(r"recommended|empfohlen|recommandé|raccomandat", re.I)
        for lang in LANGS:
            for key, text in load_locale(lang).items():
                self.assertNotRegex(text, recommend, f"{lang}:{key}")

    def test_templates_and_registry_are_neutral(self):
        for lang in LANGS:
            assert_neutral("\n".join(load_locale(lang).values()))
        assert_neutral(json.dumps(load_vaccines(), ensure_ascii=False))


class LanguageParity(unittest.TestCase):
    """R6 / §9.6: same input -> identical content in every language."""

    def test_examples_identical_structure_across_languages(self):
        self.assertTrue(EXAMPLES)
        for ex in EXAMPLES:
            exps = explain_all(load(ex), today=TODAY)
            def facts(e):
                return [(i.vaccine, i.category, i.status, i.next_dose_date,
                         i.next_text is None, i.where_text is None, i.cost_text is None, i.help_text is None)
                        for i in e.items()]
            ref = facts(exps["de"])
            for lang, e in exps.items():
                self.assertEqual(facts(e), ref, f"{ex.name} {lang}")
                self.assertEqual(e.sources, exps["de"].sources)
                self.assertEqual(e.warnings, exps["de"].warnings)

    def test_dates_appear_identically_in_every_language(self):
        exps = explain_all(load(ROOT / "examples/senior_zh.json"), today=TODAY)
        date_re = re.compile(r"\d{2}\.\d{2}\.\d{4}")
        ref = sorted(date_re.findall(patient_text(exps["de"])))
        for lang, e in exps.items():
            self.assertEqual(sorted(date_re.findall(patient_text(e))), ref, lang)


class Categorisation(unittest.TestCase):
    def cat(self, **kw):
        return explain([res(**kw)], "de", TODAY).items()[0]

    def test_due_and_allowed_is_action_in_pharmacy(self):
        it = self.cat()
        self.assertEqual(it.category, "action")
        self.assertEqual(it.where_text, load_locale("de")["where_YES"])

    def test_doctor_needed(self):
        it = self.cat(pharmacy_allowed="NO_DOCTOR_NEEDED")
        self.assertEqual(it.category, "doctor")
        # Insurance pays the same at the doctor's, so the patient learns it here too
        self.assertEqual(it.cost_text, load_locale("de")["cost_UNKNOWN"])

    def test_insurance_from_a_later_birthday(self):
        it = self.cat(status="UP_TO_DATE", insurance="NOT_COVERED", insurance_from="2030-03-10")
        self.assertEqual(it.cost_text, load_locale("de")["cost_FROM"].format(date="10.03.2030"))
        # An open question could make it covered earlier: no date then
        it = self.cat(insurance="UNKNOWN", insurance_from="2030-03-10")
        self.assertEqual(it.cost_text, load_locale("de")["cost_UNKNOWN"])

    def test_insurance_until(self):
        t = load_locale("en")
        it = explain([res(insurance="COVERED", insurance_until="2030-05-19")], "en", TODAY).items()[0]
        self.assertEqual(it.cost_text, t["cost_COVERED"] + " " + t["cost_UNTIL"].format(date="19.05.2030"))

    def test_rejects_bad_insurance_date(self):
        with self.assertRaises(ContractError):
            explain([res(insurance_from="soon")], "de", TODAY)

    def test_doctor_approved_is_possible_here(self):
        t = load_locale("de")
        it = self.cat(pharmacy_allowed="NO_DOCTOR_NEEDED", doctor_approved=True)
        self.assertEqual(it.category, "action")
        self.assertEqual(it.where_text, t["where_APPROVED"])
        self.assertIsNotNone(it.cost_text)

    def test_doctor_approved_not_due_stays_as_it_was(self):
        it = self.cat(status="UP_TO_DATE", pharmacy_allowed="NO_DOCTOR_NEEDED", doctor_approved=True)
        self.assertEqual(it.category, "doctor")

    def test_doctor_approved_and_given_today_says_so(self):
        it = self.cat(status="UP_TO_DATE", pharmacy_allowed="NO_DOCTOR_NEEDED",
                      doctor_approved=True, given_today=True)
        self.assertEqual(it.category, "given")
        self.assertEqual(it.help_text, load_locale("de")["given_APPROVED"])

    def test_rejects_non_boolean_doctor_approved(self):
        with self.assertRaises(ContractError):
            explain([res(doctor_approved="yes")], "de", TODAY)

    def test_flag_overrides_yes_conservatively_and_warns(self):
        e = explain([res(doctor_needed_flags=["pregnancy"])], "de", TODAY)
        self.assertEqual(e.items()[0].category, "doctor")
        self.assertTrue(any("pregnancy" in w for w in e.warnings))

    def test_flag_name_not_printed_for_patient(self):
        e = explain([res(doctor_needed_flags=["immunodeficiency"])], "en", TODAY)
        self.assertNotIn("immunodeficiency", patient_text(e))

    def test_info_missing_says_so_and_where_to_check(self):
        it = self.cat(status="INFO_MISSING", pharmacy_allowed="UNKNOWN")
        self.assertEqual(it.category, "missing")
        self.assertEqual(it.help_text, load_locale("de")["missing_help"])
        self.assertIsNone(it.next_text)

    def test_unknown_permission_never_claims_pharmacy(self):
        it = self.cat(pharmacy_allowed="UNKNOWN")
        self.assertEqual(it.category, "missing")   # not under 'possible here'
        self.assertEqual(it.where_text, load_locale("de")["where_UNKNOWN"])
        self.assertIsNotNone(it.cost_text)

    def test_up_to_date_shows_next_date(self):
        it = self.cat(status="UP_TO_DATE", next_dose_date="2030-01-01")
        self.assertEqual(it.category, "ok")
        self.assertIn("01.01.2030", it.next_text)

    def test_past_due_date_reads_now(self):
        it = self.cat(next_dose_date="2026-01-01")
        self.assertEqual(it.next_text, load_locale("de")["next_now"])

    def test_future_due_date(self):
        it = self.cat(next_dose_date="2027-03-01")
        self.assertIn("01.03.2027", it.next_text)

    def test_section_order_action_first(self):
        e = explain([res(vaccine="tbe", status="UP_TO_DATE"),
                     res(vaccine="covid19", status="INFO_MISSING"),
                     res(vaccine="shingles", pharmacy_allowed="NO_DOCTOR_NEEDED"),
                     res(vaccine="influenza")], "fr", TODAY)
        self.assertEqual([s["category"] for s in e.sections], ["action", "doctor", "missing", "ok"])

    def test_given_today_comes_first_with_next_date(self):
        e = explain([res(vaccine="tbe"),
                     res(status="UP_TO_DATE", next_dose_date="2027-10-15", given_today=True)], "de", TODAY)
        self.assertEqual(e.sections[0]["category"], "given")
        it = e.sections[0]["items"][0]
        self.assertEqual(it.status_text, load_locale("de")["status_GIVEN_TODAY"])
        self.assertIn("15.10.2027", it.next_text)
        self.assertIsNone(it.where_text)
        self.assertFalse(e.warnings)

    def test_observation_box_only_when_vaccinated_today(self):
        t = load_locale("en")
        given = explain([res(status="UP_TO_DATE", given_today=True)], "en", TODAY)
        self.assertIn('class="observe"', to_html(given))
        self.assertIn(t["observation_reaction"], to_html(given))
        self.assertIn(t["observation_ok"], to_text(given))
        none_given = explain([res()], "en", TODAY)
        self.assertNotIn('class="observe"', to_html(none_given))
        self.assertNotIn(t["observation_heading"], to_text(none_given))

    def test_given_today_without_further_dose(self):
        it = self.cat(status="UP_TO_DATE", given_today=True)
        self.assertEqual(it.next_text, load_locale("de")["next_none"])

    def test_given_today_but_still_due_prints_no_date_and_warns(self):
        e = explain([res(next_dose_date="2026-12-05", given_today=True)], "de", TODAY)
        self.assertIsNone(e.items()[0].next_text)
        self.assertTrue(any("given today" in w for w in e.warnings))

    def test_missing_source_is_warned(self):
        e = explain([res(sources=[])], "de", TODAY)
        self.assertTrue(any("R1" in w for w in e.warnings))


class Contract(unittest.TestCase):
    def test_rejects_unknown_status(self):
        with self.assertRaises(ContractError):
            explain([res(status="MAYBE")], "de", TODAY)

    def test_rejects_unknown_permission(self):
        with self.assertRaises(ContractError):
            explain([res(pharmacy_allowed="PROBABLY")], "de", TODAY)

    def test_rejects_bad_date(self):
        with self.assertRaises(ContractError):
            explain([res(next_dose_date="01.03.2027")], "de", TODAY)

    def test_rejects_non_boolean_given_today(self):
        with self.assertRaises(ContractError):
            explain([res(given_today="yes")], "de", TODAY)

    def test_rejects_duplicates(self):
        with self.assertRaises(ContractError):
            explain([res(), res()], "de", TODAY)

    def test_rejects_unknown_vaccine(self):
        with self.assertRaises(ValueError):
            explain([res(vaccine="mystery")], "de", TODAY)

    def test_rejects_unknown_language(self):
        with self.assertRaises(ValueError):
            explain([res()], "es", TODAY)


class Neutrality(unittest.TestCase):
    def test_brand_in_source_title_is_blocked(self):
        with self.assertRaises(NeutralityError):
            explain([res(sources=[{"doc": "Shingrix product leaflet"}])], "de", TODAY)

    def test_ordinary_words_pass(self):
        assert_neutral("Bestätigung der Impfung. Bestimmung. Messdaten.")


class Rendering(unittest.TestCase):
    def test_text_and_html_render_all_examples(self):
        for ex in EXAMPLES:
            exps = list(explain_all(load(ex), today=TODAY).values())
            for e in exps:
                self.assertIn(e.title.upper(), to_text(e))
            html = to_html(*exps)
            self.assertTrue(html.startswith("<!DOCTYPE html>"))
            self.assertEqual(html.count('<article class="sheet"'), len(LANGS))

    def test_html_escapes_input(self):
        e = explain([res(sources=[{"doc": "<script>x</script>"}])], "de", TODAY)
        self.assertNotIn("<script>", to_html(e))


if __name__ == "__main__":
    unittest.main()
