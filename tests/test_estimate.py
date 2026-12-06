import unittest
from datetime import date
from decimal import Decimal

from patient_explainer import LANGS, ContractError, explain, to_html, to_text
from patient_explainer.estimate import format_chf

TODAY = date(2026, 12, 5)
SRC = [{"doc": "Schweizerischer Impfplan 2026", "version": "Stand Februar 2026"}]
BAG = {"name": "BAG Spezialitätenliste", "release": "2026-12-02"}


def payload():
    return {"reference_date": TODAY.isoformat(), "results": [
        {"vaccine": "influenza", "status": "UP_TO_DATE", "pharmacy_allowed": "YES",
         "given_today": True, "insurance": "COVERED", "next_dose_date": "2027-10-01", "sources": SRC},
        {"vaccine": "dt", "status": "UP_TO_DATE", "pharmacy_allowed": "YES",
         "given_today": True, "insurance": "COVERED", "sources": SRC},
        {"vaccine": "pertussis", "status": "UP_TO_DATE", "pharmacy_allowed": "YES",
         "given_today": True, "insurance": "NOT_COVERED", "sources": SRC},
        {"vaccine": "tbe", "status": "BOOSTER_DUE", "pharmacy_allowed": "YES", "sources": SRC},
    ]}


def estimate(**kw):
    base = {"lines": [{"vaccines": ["influenza"], "vaccine_price": "26.85", "service_fee": "15",
                       "own_price": False},
                      {"vaccines": ["dt", "pertussis"], "vaccine_price": "1000.5", "service_fee": "0",
                       "own_price": True}],
            "consultation": "15.00", "source": BAG}
    base.update(kw)
    return base


class Estimate(unittest.TestCase):
    def test_lines_total_and_wording(self):
        est = explain(payload(), "en", estimate=estimate()).estimate
        self.assertEqual([(l.vaccines, l.vaccine_price, l.service_fee, l.amount) for l in est.lines], [
            (["influenza"], "CHF 26.85", "CHF 15.00", "CHF 41.85"),
            (["dt", "pertussis"], "CHF 1'000.50 *", "CHF 0.00", "CHF 1'000.50"),
            ([], None, None, "CHF 15.00")])
        self.assertEqual(est.total, "CHF 1'057.35")
        self.assertEqual(est.note, "Estimated price – final amount at the till. Not an invoice.")
        self.assertEqual(est.source_text, "Source of vaccine prices: BAG Spezialitätenliste "
                                          "(FOPH Specialties List), release 02.12.2026.")
        self.assertIn("set by the pharmacy", est.own_text)
        # One shot for two results: both insurance texts, one line
        self.assertEqual(est.lines[1].insurance_text,
                         "Basic health insurance / Not covered by basic health insurance")

    def test_never_called_an_invoice(self):
        for lang in LANGS:
            exp = explain(payload(), lang, estimate=estimate())
            text = to_text(exp).lower()
            self.assertNotIn("paid on", text)
            self.assertNotIn("bezahlt am", text)
            self.assertIn("02.12.2026", text)

    def test_only_own_prices_needs_no_source(self):
        lines = [dict(line, own_price=True) for line in estimate()["lines"]]
        est = explain(payload(), "de", estimate=estimate(lines=lines, source=None)).estimate
        self.assertIsNone(est.source_text)
        self.assertIsNotNone(est.own_text)

    def test_list_price_needs_the_source_and_its_date(self):
        for source in (None, {"name": "BAG Spezialitätenliste"}, {"name": "", "release": "2026-12-02"},
                       {"name": "BAG", "release": "02.12.2026"}):
            with self.subTest(source=source), self.assertRaises(ContractError):
                explain(payload(), "de", estimate=estimate(source=source))

    def test_no_estimate_by_default(self):
        exp = explain(payload(), "de")
        self.assertIsNone(exp.estimate)
        self.assertNotIn('class="estimate"', to_html(exp))

    def test_same_amounts_in_every_language(self):
        totals = {lang: explain(payload(), lang, estimate=estimate()).estimate.total for lang in LANGS}
        self.assertEqual(set(totals.values()), {"CHF 1'057.35"})

    def test_rendered_in_html_and_text(self):
        exp = explain(payload(), "fr", estimate=estimate())
        html, text = to_html(exp), to_text(exp)
        for out in (html, text):
            out = out.replace("&#x27;", "'")
            self.assertIn("CHF 1'057.35", out)
            self.assertIn("Prix estimé", out)
            self.assertIn("Ceci n'est pas une facture", out)
            self.assertIn("publication du 02.12.2026", out)

    def test_cannot_price_a_vaccination_not_given_today(self):
        bad = estimate(lines=estimate()["lines"] + [
            {"vaccines": ["tbe"], "vaccine_price": "45.8", "service_fee": "15", "own_price": False}])
        with self.assertRaises(ContractError):
            explain(payload(), "de", estimate=bad)

    def test_every_vaccination_given_today_needs_a_price(self):
        with self.assertRaises(ContractError):
            explain(payload(), "de", estimate=estimate(lines=estimate()["lines"][:1]))

    def test_no_dose_today_no_estimate(self):
        p = payload()
        for r in p["results"]:
            r["given_today"] = False
        with self.assertRaises(ContractError):
            explain(p, "de", estimate=estimate(lines=[]))

    def test_rejects_bad_amounts(self):
        for amount in ("-5", "abc", "12.345", "NaN", "", None, True, "20000"):
            for field in ("vaccine_price", "service_fee"):
                lines = [dict(line) for line in estimate()["lines"]]
                lines[0][field] = amount
                with self.subTest(field=field, amount=amount), self.assertRaises(ContractError):
                    explain(payload(), "de", estimate=estimate(lines=lines))

    def test_rejects_duplicate_vaccine(self):
        lines = estimate()["lines"] + [{"vaccines": ["influenza"], "vaccine_price": "1",
                                        "service_fee": "0", "own_price": True}]
        with self.assertRaises(ContractError):
            explain(payload(), "de", estimate=estimate(lines=lines))

    def test_format_chf(self):
        self.assertEqual(format_chf(Decimal("0")), "CHF 0.00")
        self.assertEqual(format_chf(Decimal("1234567.8")), "CHF 1'234'567.80")


if __name__ == "__main__":
    unittest.main()
