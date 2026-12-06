import unittest
from datetime import date

from patient_explainer import explain, to_html
from patient_explainer.explainer import load_locale, load_vaccines
from patient_explainer.qr import encode, to_svg

TODAY = date(2026, 12, 5)
SOURCE = [{"doc": "Schweizerischer Impfplan 2026", "version": "Stand Februar 2026"}]


def res(**kw):
    base = {"vaccine": "influenza", "status": "BOOSTER_DUE", "pharmacy_allowed": "YES", "sources": SOURCE}
    base.update(kw)
    return base


class Encoder(unittest.TestCase):
    """Structure checks. Decoding was checked with OpenCV for versions 1-10 and all 8 masks."""

    def test_size_grows_with_text(self):
        self.assertEqual(len(encode("hi")), 21)                    # version 1
        url = load_vaccines()["rsv"]["infovac"]["de"]               # the longest Infovac address
        self.assertEqual(len(encode(url)), 41)                     # version 6
        self.assertTrue(all(len(row) == len(encode(url)) for row in encode(url)))

    def test_finder_patterns_and_dark_module(self):
        m = encode("https://www.infovac.ch")
        n = len(m)
        for x0, y0 in ((0, 0), (n - 7, 0), (0, n - 7)):
            self.assertTrue(all(m[y0][x0 + i] and m[y0 + 6][x0 + i] for i in range(7)))
            self.assertFalse(m[y0 + 1][x0 + 1])
            self.assertTrue(m[y0 + 3][x0 + 3])
        self.assertTrue(m[n - 8][8])

    def test_too_long(self):
        with self.assertRaises(ValueError):
            encode("x" * 214)

    def test_svg_is_self_contained(self):
        svg = to_svg("https://www.infovac.ch", "a <title>")
        self.assertTrue(svg.startswith("<svg") and svg.endswith("</svg>"))
        self.assertIn("&lt;title&gt;", svg)


class OnTheHandout(unittest.TestCase):
    def test_due_not_given_gets_qr(self):
        exp = explain([res()], "de", TODAY)
        it = exp.items()[0]
        self.assertEqual(it.info_url, load_vaccines()["influenza"]["infovac"]["de"])
        html = to_html(exp)
        self.assertIn('class="qr"', html)
        self.assertIn(load_locale("de")["qr_why"], html)

    def test_doctor_needed_and_due_gets_qr(self):
        exp = explain([res(pharmacy_allowed="NO_DOCTOR_NEEDED")], "fr", TODAY)
        self.assertEqual(exp.items()[0].info_url, load_vaccines()["influenza"]["infovac"]["fr"])

    def test_no_qr_when_given_today_or_not_due(self):
        for r in (res(given_today=True, status="UP_TO_DATE", next_dose_date="2027-10-01"),
                  res(status="UP_TO_DATE", next_dose_date="2027-10-01"),
                  res(status="INFO_MISSING")):
            exp = explain([r], "de", TODAY)
            self.assertIsNone(exp.items()[0].info_url, r)
            self.assertNotIn('class="qr"', to_html(exp))

    def test_languages_without_own_page_use_infovac_home(self):
        self.assertEqual(explain([res()], "en", TODAY).items()[0].info_url, "https://www.infovac.ch")


if __name__ == "__main__":
    unittest.main()
