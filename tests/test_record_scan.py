"""Optional vaccination-record scanning (scanner/record_scan.py). No OCR engine needed: the page corners and
the X marks are tested on drawn pictures, the fields on given text pieces, the second reader is a stand-in."""
import io
import sys
import unittest
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))

import booklet_scanner as bs  # noqa: E402

try:
    import cv2  # noqa: F401
    import record_scan as rs
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False

TODAY = date(2026, 12, 5)


def line(text, score=0.95):
    return {"text": text, "score": score, "x1": 0, "x2": 100, "y1": 0, "y2": 20}


@unittest.skipUnless(HAVE_CV2, "needs opencv-python")
class Fields(unittest.TestCase):
    def test_name_lot_manufacturer(self):
        name, maker, lot, notes = rs.name_fields([line("Boostrix"), line("GSK"), line("Ch. AC37B572BC")])
        self.assertEqual((name, maker, lot, notes), ("Boostrix", "GSK", "AC37B572BC", []))

    def test_lot_without_prefix_and_description_line(self):
        name, maker, lot, _ = rs.name_fields([line("Infanrix hexa"), line("DTPa-IPV-HepB+Hib"), line("A20CB118A")])
        self.assertEqual((name, maker, lot), ("Infanrix hexa", None, "A20CB118A"))

    def test_empty_printed_lot_field(self):
        self.assertIsNone(rs.name_fields([line("ProQuad"), line("Lot-Nr.:")])[2])

    def test_unreadable_is_null_unsure_is_flagged(self):
        name, _, _, notes = rs.name_fields([line("Prevenar13", 0.4)])
        self.assertIsNone(name)
        self.assertTrue(notes)
        name, _, _, notes = rs.name_fields([line("Prevenar13", 0.7)])
        self.assertEqual(name, "Prevenar13")
        self.assertTrue(notes)


@unittest.skipUnless(HAVE_CV2, "needs opencv-python")
class Dates(unittest.TestCase):
    def iso(self, text, score=0.95, second=None):
        reader = bs.FixedReader([second or text])
        return rs.iso_date(text, score, None, reader, TODAY)

    def test_clear_date_both_readers_agree(self):
        self.assertEqual(self.iso("14.05.2021"), ("2021-05-14", None))
        self.assertEqual(self.iso("02.JUNI1996", second="02.06.1996")[0], "1996-06-02")

    def test_not_normalised(self):
        self.assertIsNone(self.iso("14.05.2021", second="14.05.2027")[0])   # readers disagree
        self.assertIsNone(self.iso("14.05.2021", score=0.7)[0])             # first reader unsure
        self.assertIsNone(self.iso("1996")[0])                              # only a year
        self.assertIsNone(self.iso("140521")[0])                            # no separators: not clear
        self.assertIsNone(self.iso("14.05.2031")[0])                        # in the future
        self.assertIsNone(rs.iso_date("14.05.2021", 0.95, None, None, TODAY)[0])   # not checked twice

    def test_written_date_kept_without_glued_mark(self):
        self.assertEqual(rs._clean_date_text("02.JUNI1996X"), "02.JUNI1996")
        self.assertEqual(rs._clean_date_text("14.6.01"), "14.6.01")


def page_photo(corners, size=(900, 1200)):
    """A light page with a table-like pattern on a dark background."""
    import cv2
    img = np.full((size[1], size[0], 3), 40, np.uint8)
    cv2.fillPoly(img, [np.array(corners, np.int32)], (235, 235, 230))
    return img


@unittest.skipUnless(HAVE_CV2, "needs opencv-python")
class Corners(unittest.TestCase):
    def test_tilted_page_found(self):
        corners = [(180, 100), (760, 130), (720, 1100), (130, 1060)]
        quad, why = rs.find_corners(page_photo(corners))
        self.assertIsNone(why)
        self.assertLess(np.abs(quad - np.array(corners)).max(), 12)

    def test_page_cut_off_is_reported(self):
        quad, why = rs.find_corners(page_photo([(180, 100), (760, 130), (780, 1199), (130, 1199)]))
        self.assertIsNone(quad)
        self.assertIn("corners", why)

    def test_no_result_without_corners(self):
        from PIL import Image
        photo = io.BytesIO()
        Image.fromarray(page_photo([(0, 0), (899, 0), (899, 1199), (0, 1199)])).save(photo, "PNG")
        photo.seek(0)
        scan = rs.scan_record(photo, TODAY, second_reader=None)["vaccination_record_scan"]
        self.assertEqual(scan["rows"], [])
        self.assertFalse(scan["document_rectified"])
        self.assertTrue(any("corners" in w for w in scan["warnings"]))

    def test_rectified_copy_is_upright(self):
        img = page_photo([(180, 100), (760, 130), (720, 1100), (130, 1060)])
        quad, _ = rs.find_corners(img)
        page = rs.rectify(img, quad)
        self.assertGreater(page.height, page.width)
        self.assertEqual(max(page.size), rs.OUT_EDGE)


# A drawn table row for row_marks: 11 columns of 30 px from x = 100, row lines at y = 50 and 100
FIRST, WIDTH, TOP, BOTTOM = 100.0, 30.0, 50.0, 100.0
GRID = (FIRST, WIDTH, 0.0, 75.0)


def ink_row(marks=(), value=150):
    """ink map with printed lines and X marks: marks = [(x centre, y centre)]"""
    import cv2
    ink = np.zeros((150, 500), np.uint8)
    for k in range(12):
        x = int(FIRST + k * WIDTH)
        ink[:, x] = 120                                   # printed column lines
    ink[int(TOP)], ink[int(BOTTOM)] = 120, 120            # printed row lines
    for x, y in marks:
        cv2.line(ink, (x - 7, y - 8), (x + 7, y + 8), value, 2)
        cv2.line(ink, (x - 7, y + 8), (x + 7, y - 8), value, 2)
    return ink


@unittest.skipUnless(HAVE_CV2, "needs opencv-python")
class Marks(unittest.TestCase):
    def marks(self, ink):
        return rs.row_marks(ink, GRID, (TOP, BOTTOM), 25, [])

    def test_x_in_its_cells(self):
        marked, unsure = self.marks(ink_row([(115, 75), (175, 75)]))
        self.assertEqual((marked, unsure), ([0, 2], []))

    def test_no_marks_only_printed_lines(self):
        self.assertEqual(self.marks(ink_row()), ([], []))

    def test_mark_on_a_column_border_is_not_guessed(self):
        marked, unsure = self.marks(ink_row([(190, 75)]))   # border between columns 3 and 4 (index 2, 3)
        self.assertEqual(marked, [])
        self.assertEqual(unsure, [([2, 3], "cell boundary")])

    def test_faint_mark_is_flagged(self):
        marked, unsure = self.marks(ink_row([(235, 75)], value=60))
        self.assertEqual(marked, [])
        self.assertEqual(unsure, [([4], "faint mark")])

    def test_written_date_in_the_first_column_is_not_a_mark(self):
        ink = ink_row([(115, 75)])
        marked, _ = rs.row_marks(ink, GRID, (TOP, BOTTOM), 25, [(60, 60, 125, 90)])
        self.assertEqual(marked, [])


class ExistingScannerUnchanged(unittest.TestCase):
    def test_add_on_is_a_separate_endpoint(self):
        import inspect
        sys.path.insert(0, str(ROOT / "UI"))
        import server
        source = inspect.getsource(server.Handler.do_POST)
        self.assertIn('"/api/scan": scan,', source)
        self.assertIn('"/api/scan-record": scan_record', source)
        self.assertNotIn("record_scan", inspect.getsource(server.scan))
        with self.assertRaises(ValueError):
            server.scan_record({"image": "not a picture"})


if __name__ == "__main__":
    unittest.main()
