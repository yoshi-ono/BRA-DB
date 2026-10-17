"""DB-free tests: python -m unittest discover -s test_scripts -p test_compare_bra_db.py"""

import contextlib
from datetime import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import psycopg2

import compare_bra_db as target


def snapshot(rows=(), primary_key=("id",), columns=None):
    if columns is None:
        columns = [
            {"name": "id", "type": "integer", "not_null": True},
            {"name": "value", "type": "text", "not_null": False},
        ]
    return {"columns": columns, "primary_key": list(primary_key), "rows": list(rows)}


class ComparisonTests(unittest.TestCase):
    def compare(self, before, after):
        return target.compare_table(("public", "example"), before, after)

    def test_row_order_is_irrelevant(self):
        rows = [{"id": "1", "value": None}, {"id": "2", "value": ""}]
        result = self.compare(snapshot(rows), snapshot(reversed(rows)))
        self.assertEqual("equal", result["status"])

    def test_reports_changed_columns_added_and_removed_rows(self):
        result = self.compare(
            snapshot([{"id": "1", "value": "old"}, {"id": "2", "value": "deleted"}]),
            snapshot([{"id": "1", "value": "new"}, {"id": "3", "value": "added"}]),
        )
        self.assertEqual((1, 1, 1), target.row_counts(result))
        self.assertEqual({"id": "1"}, result["changed"][0]["key"])
        self.assertEqual("old", result["changed"][0]["columns"]["value"]["before"])
        self.assertEqual("new", result["changed"][0]["columns"]["value"]["after"])

    def test_composite_primary_key(self):
        before = snapshot([{"id": "1", "value": "a", "count": "1"}], ("id", "value"))
        after = snapshot([{"id": "1", "value": "a", "count": "2"}], ("id", "value"))
        result = self.compare(before, after)
        self.assertEqual({"id": "1", "value": "a"}, result["changed"][0]["key"])

    def test_null_and_empty_string_differ(self):
        result = self.compare(
            snapshot([{"id": "1", "value": None}]),
            snapshot([{"id": "1", "value": ""}]),
        )
        self.assertEqual((0, 0, 1), target.row_counts(result))

    def test_no_primary_key_preserves_duplicate_multiplicity(self):
        row = {"id": "1", "value": "same"}
        result = self.compare(snapshot([row, row, row], ()), snapshot([row], ()))
        self.assertEqual("row_multiset", result["comparison"])
        self.assertEqual([{"row": row, "count": 2}], result["removed"])
        self.assertEqual((2, 0, 0), target.row_counts(result))

    def test_id_and_timestamp_changes_are_not_ignored(self):
        result = self.compare(
            snapshot([{"id": "1", "updated_at": "2026-10-16"}]),
            snapshot([{"id": "2", "updated_at": "2026-10-17"}]),
        )
        self.assertEqual((1, 1, 0), target.row_counts(result))

    def test_precision_is_not_lost(self):
        result = self.compare(
            snapshot([{"id": "1", "value": "0.123456789012345678901"}]),
            snapshot([{"id": "1", "value": "0.123456789012345678902"}]),
        )
        self.assertEqual(1, len(result["changed"]))

    def test_missing_column_is_distinct_from_null(self):
        before = snapshot([{"id": "1"}], columns=[
            {"name": "id", "type": "integer", "not_null": True},
        ])
        result = self.compare(before, snapshot([{"id": "1", "value": None}]))
        self.assertTrue(result["definition_changed"])
        change = result["changed"][0]["columns"]["value"]
        self.assertFalse(change["before_present"])
        self.assertTrue(change["after_present"])

    def test_column_type_change_on_empty_tables_is_reported(self):
        after = snapshot()
        after["columns"][1]["type"] = "integer"
        result = self.compare(snapshot(), after)
        self.assertEqual("different", result["status"])
        self.assertTrue(result["definition_changed"])

    def test_primary_key_change_falls_back_to_multiset(self):
        row = {"id": "1", "value": "a"}
        result = self.compare(snapshot([row]), snapshot([row], ("value",)))
        self.assertTrue(result["definition_changed"])
        self.assertEqual("row_multiset", result["comparison"])

    def test_missing_empty_table_is_reported(self):
        self.assertEqual("table_added", self.compare(None, snapshot())["status"])
        self.assertEqual("table_removed", self.compare(snapshot(), None)["status"])

    def test_missing_table_includes_all_rows(self):
        row = {"id": "1", "value": "a"}
        result = self.compare(None, snapshot([row, row], ()))
        self.assertEqual([{"row": row, "count": 2}], result["added"])
        self.assertIsNone(result["before_count"])

    def test_duplicate_primary_key_is_an_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "Duplicate primary key"):
            target.index_rows([{"id": "1"}, {"id": "1"}], ["id"])


class DatabaseAccessTests(unittest.TestCase):
    def test_connection_is_readonly_and_uses_repeatable_read(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("bradb", "17")
        info = target.prepare_connection(connection)
        connection.set_session.assert_called_once_with(
            isolation_level="REPEATABLE READ", readonly=True
        )
        statements = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertIn("SET LOCAL row_security = off", statements)
        self.assertEqual("bradb", info["database"])

    def test_discovery_includes_age_and_excludes_system_schemas(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [
            ("bradb_graph", "PROJECTS"),
            ("ag_catalog", "ag_graph"),
            ("ag_catalog", "ag_label"),
            ("ag_catalog", "_ag_label_edge"),
            ("ag_catalog", "_ag_label_vertex"),
            ("bradb_graph", "_ag_label_edge"),
            ("bradb_graph", "_ag_label_vertex"),
            ("ag_catalog", "_ag_label_vertex"),
        ]
        self.assertEqual(
            {
                ("bradb_graph", "PROJECTS"),
                ("ag_catalog", "_ag_label_edge"),
                ("ag_catalog", "_ag_label_vertex"),
            },
            target.discover_tables(connection),
        )
        query, parameters = cursor.execute.call_args.args
        self.assertIn("c.relkind IN ('r', 'p')", query)
        self.assertIn("n.nspname !~ '^pg_'", query)
        self.assertEqual((None, None), parameters)

    def test_reads_only_physical_rows_as_text_with_quoted_identifiers(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [
            [("Odd Column", "numeric", False)], [("Odd Column",)],
        ]
        cursor.__iter__.return_value = iter([("123456789012345678901.01",)])
        result = target.read_table(connection, ('odd"schema', "MixedCase"))
        self.assertEqual([{"Odd Column": "123456789012345678901.01"}], result["rows"])
        query = cursor.execute.call_args.args[0]
        with patch("psycopg2.extensions.quote_ident", side_effect=lambda name, _: (
            '"' + name.replace('"', '""') + '"'
        )):
            statement = query.as_string(connection)
        self.assertEqual(
            'SELECT "Odd Column"::pg_catalog.text FROM ONLY "odd""schema"."MixedCase"',
            statement,
        )

    def test_compares_union_of_tables(self):
        before, after = object(), object()
        with patch.object(target, "discover_tables", side_effect=[
            {("public", "old")}, {("public", "new")},
        ]), patch.object(target, "read_table", return_value=snapshot()) as reader:
            results = target.compare_databases(before, after)
        self.assertEqual(["table_added", "table_removed"], [r["status"] for r in results])
        self.assertEqual(2, reader.call_count)

    def test_empty_scope_and_misspelled_schema_are_errors(self):
        with patch.object(target, "discover_tables", return_value=set()):
            with self.assertRaisesRegex(ValueError, "No tables found"):
                target.compare_databases(object(), object())
            with self.assertRaisesRegex(ValueError, "requested schema"):
                target.compare_databases(object(), object(), ["typo"])


class CLITests(unittest.TestCase):
    def test_default_output_uses_local_timestamp(self):
        with patch.object(target, "datetime") as clock:
            clock.now.return_value = datetime(2026, 10, 17, 21, 16, 41)
            args = target.parse_args(["--before-db", "clone", "--after-db", "imported"])
        self.assertEqual(Path("compare/report_20261017.211641"), args.out)
        clock.now.assert_called_once_with()

    def test_explicit_output_is_preserved(self):
        args = target.parse_args([
            "--before-db", "clone", "--after-db", "imported", "--out", "custom/report",
        ])
        self.assertEqual(Path("custom/report"), args.out)

    def run_main(self, output, results=None, error=None):
        connections = [MagicMock(), MagicMock()]
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(target.psycopg2, "connect", side_effect=connections), \
                patch.object(target, "prepare_connection",
                             return_value={"database": "example", "server_version": "17"}), \
                patch.object(target, "compare_databases",
                             return_value=results, side_effect=error), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            argv = ["--before-db", "clone", "--after-db", "imported"]
            if output is not None:
                argv.extend(["--out", str(output)])
            code = target.main(argv)
        return code, connections, stdout.getvalue(), stderr.getvalue()

    def test_omitted_output_writes_timestamped_report(self):
        result = target.compare_table(("public", "example"), snapshot(), snapshot())
        write_report = target.write_report
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(target, "datetime") as clock, \
                    patch.object(target, "write_report", side_effect=lambda output, report: (
                        write_report(Path(directory) / output, report)
                    )) as writer:
                clock.now.return_value = datetime(2026, 10, 17, 21, 16, 41)
                code, _, stdout, _ = self.run_main(None, [result])
            output = Path("compare/report_20261017.211641")
            self.assertEqual(output, writer.call_args.args[0])
            self.assertTrue((Path(directory) / output / "report.md").is_file())
            self.assertTrue((Path(directory) / output / "report.json").is_file())
        self.assertEqual(0, code)
        self.assertIn(f"report: {output}/report.md", stdout)

    def test_persists_full_diff_and_returns_one(self):
        result = target.compare_table(
            ("public", "example"),
            snapshot([{"id": "1", "value": "before"}]),
            snapshot([{"id": "1", "value": "after"}]),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report"
            code, connections, stdout, _ = self.run_main(output, [result])
            report = json.loads((output / "report.json").read_text(encoding="utf-8"))
            markdown = (output / "report.md").read_text(encoding="utf-8")
        self.assertEqual(1, code)
        self.assertEqual(1, report["different_tables"])
        self.assertEqual("before", report["tables"][0]["changed"][0]["columns"]["value"]["before"])
        self.assertIn("| public | example | different | 1 | 1 | 0 | 0 | 1 |", markdown)
        self.assertIn("## 表の見方", markdown)
        self.assertIn("Different tables: 1/1", stdout)
        for connection in connections:
            connection.close.assert_called_once()

    def test_equal_returns_zero(self):
        result = target.compare_table(("public", "example"), snapshot(), snapshot())
        with tempfile.TemporaryDirectory() as directory:
            code, _, _, _ = self.run_main(Path(directory) / "report", [result])
        self.assertEqual(0, code)

    def test_database_error_closes_connections_and_returns_two_without_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report"
            code, connections, _, stderr = self.run_main(
                output, error=psycopg2.ProgrammingError("permission denied")
            )
            self.assertFalse(output.exists())
        self.assertEqual(2, code)
        self.assertIn("permission denied", stderr)
        for connection in connections:
            connection.close.assert_called_once()

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            code, _, _, stderr = self.run_main(output)
        self.assertEqual(2, code)
        self.assertIn("already exists", stderr)


if __name__ == "__main__":
    unittest.main()
