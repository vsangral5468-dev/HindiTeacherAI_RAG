
import tempfile
import unittest
from pathlib import Path

from src.ingestion_v3.streaming import (
    SourceChangedError,
    iter_csv_records,
    iter_xlsx_records,
    source_guard,
)


class CsvStreamingTests(unittest.TestCase):

    def test_csv_yields_cells_with_header_and_locator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            path.write_text(
                "Name,City\nAsha,Jammu\n",
                encoding="utf-8",
            )

            records = list(iter_csv_records(path))

            self.assertEqual(
                [record.text for record in records],
                ["Asha", "Jammu"],
            )
            self.assertEqual(records[0].column_name, "Name")
            self.assertEqual(
                records[0].locator,
                "csv:row=2:column=1",
            )

    def test_csv_generator_is_lazy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            path.write_text(
                "A\none\ntwo\n",
                encoding="utf-8",
            )

            iterator = iter_csv_records(path)

            try:
                self.assertEqual(next(iterator).text, "one")
                self.assertEqual(next(iterator).text, "two")
            finally:
                iterator.close()

    def test_csv_unicode_and_no_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            path.write_text(
                "हिन्दी,اردو\n",
                encoding="utf-8",
            )

            records = list(
                iter_csv_records(path, has_header=False)
            )

            self.assertEqual(
                [record.text for record in records],
                ["हिन्दी", "اردو"],
            )

    def test_source_guard_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.txt"
            path.write_text("stable", encoding="utf-8")

            with source_guard(path) as before:
                self.assertEqual(len(before), 64)

    def test_source_guard_detects_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.txt"
            path.write_text("before", encoding="utf-8")

            with self.assertRaises(SourceChangedError):
                with source_guard(path):
                    path.write_text("after", encoding="utf-8")

    def test_invalid_delimiter_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.csv"
            path.write_text("a", encoding="utf-8")

            with self.assertRaises(ValueError):
                list(
                    iter_csv_records(path, delimiter="||")
                )


class XlsxStreamingTests(unittest.TestCase):

    def test_xlsx_cell_provenance_and_formula(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.xlsx"

            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Records"

            sheet["A1"] = "जम्मू"
            sheet["B1"] = "=1+2"

            workbook.save(path)
            workbook.close()

            records = list(iter_xlsx_records(path))
            by_coordinate = {
                record.coordinate: record
                for record in records
            }

            self.assertEqual(by_coordinate["A1"].text, "जम्मू")
            self.assertEqual(
                by_coordinate["A1"].sheet_name,
                "Records",
            )
            self.assertEqual(
                by_coordinate["B1"].text,
                "=1+2",
            )
            self.assertEqual(
                by_coordinate["B1"].data_type,
                "f",
            )

    def test_unknown_sheet_rejected(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.xlsx"

            workbook = Workbook()
            workbook.save(path)
            workbook.close()

            with self.assertRaises(ValueError):
                list(
                    iter_xlsx_records(
                        path,
                        sheet_names=["missing"],
                    )
                )


if __name__ == "__main__":
    unittest.main()
