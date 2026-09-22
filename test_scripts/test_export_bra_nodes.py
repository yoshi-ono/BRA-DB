"""test_export_bra_nodes_db.py のDB不要ユニットテスト。

実行方法:
    python3 -m unittest -v test_export_bra_nodes.py
"""

import csv
from pathlib import Path
import tempfile
import unittest

import test_export_bra_nodes_db as target


class TestExportIntegrationHelpers(unittest.TestCase):
    def test_format_result_text_is_indented_across_lines(self):
        text = target.format_result_text({
            "status": "PASS",
            "validation": {"missing": []},
        })
        self.assertGreater(len(text.splitlines()), 3)
        self.assertIn('\n  "status": "PASS",\n', text)
        self.assertIn('\n  "validation": {\n', text)

    def test_redact_command_masks_password(self):
        command = ["python3", "export_bra_nodes.py", "--password", "secret"]
        self.assertEqual(
            ["python3", "export_bra_nodes.py", "--password", "********"],
            target.redact_command(command),
        )
        self.assertEqual("secret", command[-1])

    def test_compare_values_reports_nested_differences(self):
        differences = target.compare_values(
            {"nodes": [{"id": "A"}], "count": 1},
            {"nodes": [{"id": "B"}], "count": 2},
        )
        self.assertEqual({"nodes[0].id", "count"}, {
            item["path"] for item in differences
        })

    def test_review_end_lines_reads_all_sheet_limits(self):
        rows = [
            ["Sheet Name", "Review End Line"],
            ["References", "3"],
            ["Circuits", "5"],
            ["Connections", "4"],
            ["FRG", "5"],
        ]
        self.assertEqual({
            "references": 3,
            "circuits": 5,
            "connections": 4,
            "frg": 5,
        }, target.review_end_lines(rows))

    def test_compare_bra_sheets_detects_cell_difference(self):
        with tempfile.TemporaryDirectory() as expected_name, \
                tempfile.TemporaryDirectory() as actual_name:
            expected = Path(expected_name)
            actual = Path(actual_name)
            project_rows = [
                ["Sheet Name", "Review End Line"],
                ["References", "2"],
                ["Circuits", "2"],
                ["Connections", "2"],
                ["FRG", "2"],
            ]
            project_name = target.BRA_SHEET_FILENAMES["project"]
            self.write_rows(expected / f"{target.PROJECT_ID}_{project_name}.csv", project_rows)
            self.write_rows(actual / f"{target.PROJECT_ID}_{project_name}.csv", project_rows)
            for sheet in ("references", "circuits", "connections", "frg"):
                suffix = target.BRA_SHEET_FILENAMES[sheet]
                self.write_rows(
                    expected / f"{target.PROJECT_ID}_{suffix}.csv",
                    [["ID", "Value"], ["1", "expected"]],
                )
                self.write_rows(
                    actual / f"{target.PROJECT_ID}_{suffix}.csv",
                    [["ID", "Value"], ["1", "expected"]],
                )
            self.write_rows(
                actual / f"{target.PROJECT_ID}_{target.BRA_SHEET_FILENAMES['circuits']}.csv",
                [["ID", "Value"], ["1", "actual"]],
            )

            ok, result = target.compare_bra_sheets(expected, actual)

            self.assertFalse(ok)
            self.assertEqual(1, result["stats"]["difference_count"])
            self.assertEqual("circuits", result["differences"][0]["sheet"])
            self.assertEqual(2, result["differences"][0]["row"])
            self.assertEqual("Value", result["differences"][0]["header"])

    def test_compare_bra_sheets_ignores_rows_after_review_end_line(self):
        with tempfile.TemporaryDirectory() as expected_name, \
                tempfile.TemporaryDirectory() as actual_name:
            expected = Path(expected_name)
            actual = Path(actual_name)
            project_rows = [
                ["Sheet Name", "Review End Line"],
                ["References", "2"],
                ["Circuits", "2"],
                ["Connections", "2"],
                ["FRG", "2"],
            ]
            project_name = target.BRA_SHEET_FILENAMES["project"]
            self.write_rows(expected / f"{target.PROJECT_ID}_{project_name}.csv", project_rows)
            self.write_rows(actual / f"{target.PROJECT_ID}_{project_name}.csv", project_rows)
            for sheet in ("references", "circuits", "connections", "frg"):
                suffix = target.BRA_SHEET_FILENAMES[sheet]
                self.write_rows(
                    expected / f"{target.PROJECT_ID}_{suffix}.csv",
                    [["ID"], ["1"], ["outside review"]],
                )
                self.write_rows(
                    actual / f"{target.PROJECT_ID}_{suffix}.csv",
                    [["ID"], ["1"]],
                )

            ok, result = target.compare_bra_sheets(expected, actual)

            self.assertTrue(ok, result)

    @staticmethod
    def write_rows(path, rows):
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)


if __name__ == "__main__":
    unittest.main()
