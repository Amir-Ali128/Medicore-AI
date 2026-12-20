"""Synthetic native four-column lab PDF regression tests."""
import unittest

import pymupdf

from app.domain.fast_pdf_lab_parser import (
    GENERIC_TABLE_WARNING,
    _parse_four_column_table_data,
    _parse_enabiz_table_data,
    _extract_four_column_table_rows,
    try_fast_pdf_lab_case,
)

HEADER = ["Tetkik", "Sonuc", "Birim", "Referans Araligi"]


def native_pdf(rows):
    """Draw grid and selectable text; no OCR or external fixture."""
    with pymupdf.open() as doc:
        page = doc.new_page()
        xs = [40, 190, 275, 370, 550]
        y0 = 80
        for index, row in enumerate(rows):
            y = y0 + index * 26
            for col, value in enumerate(row):
                page.draw_rect(pymupdf.Rect(xs[col], y, xs[col+1], y+26), width=0.5)
                page.insert_text((xs[col]+5, y+17), value, fontsize=10)
        return doc.tobytes()


class NativeFourColumnLabTests(unittest.TestCase):
    def test_short_native_pdf_preserves_measurements_and_references(self):
        data = native_pdf([HEADER, ["CRP", "14", "mg/L", "0-5"],
                                  ["Kreatinin", "0,94", "mg/dL", "0,7-1,3"]])
        result = try_fast_pdf_lab_case(content=data, media_type="application/pdf",
                                       file_name="synthetic.pdf", source_type="file_upload")
        self.assertIsNotNone(result)
        self.assertIn(GENERIC_TABLE_WARNING, result["warnings"])
        rows = result["labs"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["raw_value"], "14")
        self.assertEqual(rows[0]["unit"], "mg/L")
        self.assertEqual(rows[0]["reference_max"], 5.0)
        self.assertEqual(rows[1]["normalized_value"], 0.94)
        self.assertEqual(rows[1]["raw_value"], "0,94")
        self.assertEqual(rows[1]["reference_min"], 0.7)
        self.assertEqual(rows[1]["reference_max"], 1.3)

    def test_incomplete_table_not_accepted_as_success(self):
        rows = [HEADER, ["CRP", "14", "mg/L", "0-5"],
                        ["Kreatinin", "", "mg/dL", "0,7-1,3"]]
        self.assertIsNone(_parse_four_column_table_data(rows, page_number=1))
        self.assertIsNone(_extract_four_column_table_rows(native_pdf(rows)))

    def test_ambiguous_value_not_invented(self):
        self.assertIsNone(_parse_four_column_table_data(
            [HEADER, ["CRP", "14 or 41", "mg/L", "0-5"]], page_number=1))

    def test_five_column_enabiz_table_unchanged(self):
        rows, _ = _parse_enabiz_table_data([
            ["Tarih", "Tahlil", "Sonuc", "Birim", "Referans"],
            ["20.12.2026", "CRP", "14", "mg/L", "0-5"]
        ], page_number=1, current_measured_at=None)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["normalized_value"], 14.0)
        self.assertEqual(rows[0]["measured_at"], "20.12.2026")
