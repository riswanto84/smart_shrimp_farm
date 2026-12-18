from datetime import date
from decimal import Decimal
from tempfile import NamedTemporaryFile

from django.test import TestCase
from openpyxl import Workbook

from ponds.models import Pond
from operations.excel_import import parse_parameter


class ParameterImportDoMappingTest(TestCase):
    def setUp(self):
        self.pond = Pond.objects.create(code="K1", name="Kolam 1")

    def test_reads_do_morning_and_night_from_app_template_headers(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Parameter Harian"
        ws.append([
            "Tanggal", "Kolam", "DOC", "Tinggi Air P/S", "pH P/S",
            "Salinitas", "Warna Air P/S", "Kecerahan P/S", "Suhu",
            "DO Pagi", "DO Malam", "Alkalinitas", "Catatan",
        ])
        ws.append([
            date(2026, 12, 17), "K1", 32, "92/91", "7.9/8.0",
            41, "C/C", "35/30", None, 5.5, 5.88, None, "",
        ])

        with NamedTemporaryFile(suffix=".xlsx") as fh:
            wb.save(fh.name)
            rows = parse_parameter(fh.name)

        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["valid"], rows[0].get("error"))
        self.assertEqual(rows[0]["data"]["do_morning"], "5.5")
        self.assertEqual(rows[0]["data"]["do_night"], "5.88")

    def test_reads_do_columns_named_p_and_m(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Parameter Harian"
        ws.append([
            "Tanggal", "Kolam", "DOC", "Tinggi Air", "pH",
            "Salinitas", "Warna Air", "Kecerahan", "DO P", "DO M",
        ])
        ws.append([
            date(2026, 12, 17), "K1", 32, "92/91", "7.9/8.0",
            41, "C/C", "35/30", 5.4, 5.88,
        ])

        with NamedTemporaryFile(suffix=".xlsx") as fh:
            wb.save(fh.name)
            rows = parse_parameter(fh.name)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["data"]["do_morning"], "5.4")
        self.assertEqual(rows[0]["data"]["do_night"], "5.88")

    def test_invalid_do_is_not_silently_converted_to_blank(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Parameter Harian"
        ws.append([
            "Tanggal", "Kolam", "DOC", "Tinggi Air P/S", "pH P/S",
            "Salinitas", "Warna Air P/S", "Kecerahan P/S", "Suhu",
            "DO Pagi", "DO Malam", "Alkalinitas", "Catatan",
        ])
        ws.append([
            date(2026, 12, 17), "K1", 32, "92/91", "7.9/8.0",
            41, "C/C", "35/30", None, None, "lima koma delapan", None, "",
        ])

        with NamedTemporaryFile(suffix=".xlsx") as fh:
            wb.save(fh.name)
            rows = parse_parameter(fh.name)

        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["valid"])
        self.assertIn("DO Malam harus berupa angka", rows[0]["error"])
