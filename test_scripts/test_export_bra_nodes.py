"""BRAシート出力と統合テストヘルパーのDB不要ユニットテスト。

実行方法:
    .venv_bra_db/bin/python -m unittest discover -s test_scripts -p 'test_export_bra_nodes.py' -v
"""

import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import export_bra_nodes as exporter
import test_export_bra_nodes_db as target


class TestBraSheetInputExport(unittest.TestCase):
    HEADERS = target.BRA_SHEET_INPUT_HEADERS

    @staticmethod
    def sheet_spec(columns, logical_names, start=0):
        return {
            "columns": columns,
            "mapped": {
                str(index): logical_names[name.strip()]
                for index, name in enumerate(columns)
                if index >= start and name.strip() in logical_names
            },
        }

    def test_exports_only_input_columns_and_recovers_saved_values(self):
        references = [
            "Reference ID", "Doc. Link", "DOI", "BibTex ", "Litterature type",
            "Title", "Alternative URL", "Contributor", "Project ID", "Status",
        ]
        circuits = [
            "Circuit ID", "Source of ID", "Names", "DHBA: graph_order",
            "DHBA: name", "Sub-Circuits", "Super Class ", "Uniform",
            "Transmitter", "Modulation Type", "Size", "Output Semantics (0)",
            "Physiological Data", "Comments", "Contributor", "Project ID", "Status",
        ]
        connections = [
            *self.HEADERS["connections"][:-2], "Doc. Link", "Contributor",
            "Project ID", "Review comments",
        ]
        frg = [
            "Node ID", "Circuit ID", "Output Semantics (0)",
            "Node ID", "Subnodes", "Circuit ID", "Projected Circuits",
            "Projected Circuits Validation", "Capability&Mechanism",
            "Implementation of Uniform Circuit",
            "Requirements Realization by Interface Review (LLM)",
            "Requirements Realization by Interface", "Requirements Review (LLM)",
            "Requirements", "Output Semantics Review (LLM)", "Output Semantics",
            "Comments", "Review comments",
        ]
        sheet_headers = {
            "references": self.sheet_spec(references, {
                "Reference ID": "literature_id", "DOI": "doi", "BibTex": "bibtex",
                "Litterature type": "literature_type", "Alternative URL": "alt_url",
                "Contributor": "contributor", "Project ID": "project_id",
            }),
            "circuits": self.sheet_spec(circuits, {
                "Circuit ID": "circuit_id", "Source of ID": "source_of_id",
                "Names": "names", "DHBA: graph_order": "graph_order",
                "Sub-Circuits": "sub_circuits", "Super Class": "super_class",
                "Uniform": "uniform", "Transmitter": "transmitter",
                "Modulation Type": "modulation_type", "Size": "size",
                "Output Semantics (0)": "output_semantics_0",
                "Physiological Data": "physiological_data", "Comments": "comments",
                "Contributor": "contributor", "Project ID": "project_id",
            }),
            "connections": self.sheet_spec(connections, {
                "Sender Circuit ID (sCID)": "sender", "sCID relation": "s_relation",
                "Notation of sCID in Literature": "s_notation",
                "Receiver Circuit ID (rCID)": "receiver", "rCID relation": "r_relation",
                "Notation of rCID in Literature": "r_notation", "Size": "size",
                "Comments": "comments", "Reference ID": "reference_id",
                "Taxon": "taxon", "Measurement method": "measurement",
                "Pointers on literature": "pointers_lit",
                "Pointers on figure": "pointers_fig", "In-depth literature": "in_depth",
                "Contributor": "contributor",
            }),
            "frg": self.sheet_spec(frg, {
                "Node ID": "node_id", "Subnodes": "subnodes",
                "Circuit ID": "circuit_id", "Projected Circuits": "projected",
                "Capability&Mechanism": "capability", "Requirements": "requirements",
                "Output Semantics": "output_semantics", "Comments": "comments",
            }, start=3),
        }
        project_rows = [["Sheet Name", "Review End Line"], ["FRG", "2"], []]
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42, "sheet_headers": sheet_headers, "sheet_meta": project_rows,
        }
        cursor.fetchall.side_effect = [
            [{
                "literature_id": "computed-reference", "doi": "doi-1",
                "bibtex": "bibtex-1", "literature_type": "article", "url": "url-1",
                "contributor": "importer", "sheet_contributor": "ref-contributor",
                "sheet_project_id": "ref-project",
                "extra": '{"Status": "computed"}',
            }],
            [{
                "circuit_id": "c1", "source_of_id": "[Amit and Another Author, 1994]",
                "names": "circuit name",
                "graph_order": 12.5, "sub_circuit_ids": ["child-b", "child-a"],
                "is_uniform": True, "transmitter": "GABA", "modulation_type": "type-1",
                "size": "size-1", "output_semantics_0": "output-0",
                "physiological_data": "phys-1", "comments": "circuit comment",
                "contributor": "circuit-contributor", "super_class": "parent;",
                "sheet_project_id": "circuit-project", "extra": {},
            }],
            [{
                "sender_circuit_id": "sender", "sender_relation": "=",
                "sender_notation": "sender notation", "receiver_circuit_id": "receiver",
                "receiver_relation": ">", "receiver_notation": "receiver notation",
                "size": "size-2", "comments": "connection comment", "reference_id": "ref",
                "taxon": "(No description)", "measurement_method": "method-1",
                "pointers_on_literature": "literature-1", "pointers_on_figure": "figure-1",
                "in_depth_literature": "in-depth-1", "contributor": "connection-contributor",
                "extra": {"Project ID": "connection-project", "Doc. Link": "computed"},
            }],
            [{
                "node_id": "R.root", "circuit_id": "c1", "capability": "capability-1",
                "mechanism": "mechanism-1", "requirements": "requirement-1",
                "output_semantics": "output-1", "comments": "node comment",
                "extra": {
                    "Node ID": "computed-node", "Circuit ID": "computed-circuit",
                    "Implementation of Uniform Circuit": "uniform-implementation",
                    "Requirements Realization by Interface": "interface-realization",
                    "Review comments": "computed",
                },
            }],
        ]
        edges = [
            {"edge_type": "SUBNODE", "from": "R.root", "to": "U.second", "prop": 2},
            {"edge_type": "SUBNODE", "from": "R.root", "to": "U.first", "prop": 1},
            {"edge_type": "PROJECTS_TO", "from": "R.root", "to": "c2", "prop": None},
            {"edge_type": "MAPS_TO_LOCAL", "from": "R.root", "to": "c1", "prop": None},
        ]

        sheets = exporter.export_bra_sheets_data(cursor, "project", edges=edges)
        with tempfile.TemporaryDirectory() as directory:
            exporter.write_bra_sheets(directory, "project", sheets)
            for sheet, header in self.HEADERS.items():
                suffix = target.BRA_SHEET_FILENAMES[sheet]
                with (Path(directory) / f"project_{suffix}.csv").open(
                    encoding="utf-8", newline=""
                ) as stream:
                    rows = list(csv.reader(stream))
                self.assertEqual(header, rows[0], sheet)
                self.assertEqual(1, len(rows) - 1, sheet)
                if sheet == "references":
                    self.assertEqual([
                        "doi-1", "bibtex-1", "article", "url-1",
                        "ref-contributor", "ref-project",
                    ], rows[1])
                elif sheet == "circuits":
                    self.assertEqual([
                        "c1", "[Amit and Another Author, 1994]", "circuit name",
                        "12.5", "child-b;\nchild-a;",
                        "parent;", "TRUE", "GABA", "type-1", "size-1", "output-0",
                        "phys-1", "circuit comment", "circuit-contributor",
                        "circuit-project",
                    ], rows[1])
                elif sheet == "connections":
                    self.assertEqual([
                        "sender", "=", "sender notation", "receiver", ">",
                        "receiver notation", "size-2", "connection comment", "ref",
                        "(No description)", "method-1", "literature-1", "figure-1", "in-depth-1",
                        "connection-contributor", "connection-project",
                    ], rows[1])
                else:
                    self.assertEqual([
                        "R.root", "U.first;\nU.second;", "c1", "c2;",
                        "capability-1\n<<mechanism to realize the capability>>\nmechanism-1",
                        "uniform-implementation", "interface-realization", "requirement-1",
                        "output-1", "node comment",
                    ], rows[1])
            with (Path(directory) / "project_Project.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                self.assertEqual(project_rows, list(csv.reader(stream)))

    def test_missing_input_headers_are_reported_and_left_blank(self):
        sheets = {"circuits": {
            "columns": ["Circuit ID", "Super Class ", "Review comments"],
            "rows": [["c1", "parent;", "computed"]],
        }}
        with tempfile.TemporaryDirectory() as directory, \
                self.assertLogs(exporter.logger, level="WARNING") as logs:
            exporter.write_bra_sheets(directory, "project", sheets)
            with (Path(directory) / "project_Circuits.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(self.HEADERS["circuits"], rows[0])
        self.assertEqual("c1", rows[1][0])
        self.assertEqual("parent;", rows[1][5])
        self.assertTrue(all(not cell for i, cell in enumerate(rows[1]) if i not in (0, 5)))
        self.assertIn("Source of ID", "\n".join(logs.output))

    def test_frg_duplicate_names_use_body_without_mapping(self):
        columns = [
            "Node ID", "Circuit ID", "Node ID", "Subnodes", "Circuit ID",
            "Projected Circuits", *self.HEADERS["frg"][4:],
        ]
        row = ["computed-node", "computed-circuit", "R.root", "U.child;", "c1",
               "c2;", "capability", "implementation", "realization",
               "requirements", "output", "comments"]
        sheets = {"frg": {"columns": columns, "rows": [row]}}
        with tempfile.TemporaryDirectory() as directory:
            exporter.write_bra_sheets(directory, "project", sheets)
            with (Path(directory) / "project_FRG.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(self.HEADERS["frg"], rows[0])
        self.assertEqual("R.root", rows[1][0])
        self.assertEqual("c1", rows[1][2])

    def test_header_aliases_are_exported_using_the_requested_names(self):
        sheets = {"references": {
            "columns": [
                " DOI ", "BibTex ", "Literature type", "Alternative URL",
                "Contributor", "Project ID", "Title",
            ],
            "rows": [["doi", "bib", "article", "url", "person", "p", "computed"]],
        }}
        with tempfile.TemporaryDirectory() as directory:
            exporter.write_bra_sheets(directory, "project", sheets)
            with (Path(directory) / "project_References.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(self.HEADERS["references"], rows[0])
        self.assertEqual(["doi", "bib", "article", "url", "person", "p"], rows[1])

    def test_ambiguous_frg_columns_fail_instead_of_selecting_a_copy(self):
        sheets = {"frg": {
            "columns": ["Node ID", "Circuit ID", "Node ID", "Circuit ID"],
            "rows": [["copy", "copy", "node", "circuit"]],
        }}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Node ID"):
                exporter.write_bra_sheets(directory, "project", sheets)
            self.assertFalse((Path(directory) / "project_FRG.csv").exists())

    def test_frg_copy_is_not_used_when_the_mapped_input_column_is_missing(self):
        entry = {
            "columns": ["Node ID", "Circuit ID", "Subnodes"],
            "mapped": {"28": "node_id", "29": "subnodes", "30": "circuit_id"},
            "rows": [["computed-node", "computed-circuit", "children"]],
        }
        with self.assertLogs(exporter.logger, level="WARNING") as logs:
            indices = exporter._sheet_input_indices("frg", entry)
        self.assertIsNone(indices[0])
        self.assertIsNone(indices[2])
        self.assertIn("Node ID", "\n".join(logs.output))
        self.assertIn("Circuit ID", "\n".join(logs.output))

    def test_invalid_enumerated_database_value_is_reported(self):
        with self.assertRaisesRegex(ValueError, "文字列のリスト"):
            exporter._sheet_enumerated({"not": "a list"})

    def test_uniform_values_use_spreadsheet_booleans(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {"circuits": {
                "columns": ["Uniform"], "mapped": {"0": "uniform"},
            }},
            "sheet_meta": None,
        }
        cursor.fetchall.return_value = [
            {"is_uniform": True}, {"is_uniform": False}, {"is_uniform": None},
        ]
        sheets = exporter.export_bra_sheets_data(cursor, "project", edges=[])
        self.assertEqual([["TRUE"], ["FALSE"], [""]], sheets["circuits"]["rows"])

    def test_unstored_input_values_are_not_fabricated_from_project_id(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {
                "references": {
                    "columns": ["DOI", "Project ID"],
                    "mapped": {"0": "doi", "1": "project_id"},
                },
                "circuits": {
                    "columns": ["Circuit ID", "Super Class", "Project ID"],
                    "mapped": {"0": "circuit_id", "1": "super_class", "2": "project_id"},
                },
            },
            "sheet_meta": None,
        }
        cursor.fetchall.side_effect = [
            [{"doi": "doi", "extra": {}}],
            [{"circuit_id": "c1", "extra": {}}],
        ]
        sheets = exporter.export_bra_sheets_data(cursor, "project", edges=[])
        self.assertEqual([["doi", ""]], sheets["references"]["rows"])
        self.assertEqual([["c1", "", ""]], sheets["circuits"]["rows"])

    def test_reference_and_circuit_values_are_exported_from_dedicated_columns(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {
                "references": {
                    "columns": ["DOI", "Contributor", "Project ID"],
                    "mapped": {"0": "doi", "1": "contributor", "2": "project_id"},
                },
                "circuits": {
                    "columns": ["Circuit ID", "Super Class", "Contributor", "Project ID"],
                    "mapped": {"0": "circuit_id", "1": "super_class",
                               "2": "contributor", "3": "project_id"},
                },
            },
            "sheet_meta": None,
        }
        cursor.fetchall.side_effect = [
            [
                {"doi": "doi", "contributor": "importer", "sheet_contributor": "sheet-person",
                 "sheet_project_id": "reference-project", "extra": {}},
                # シートの Contributor が空欄なら、取り込み実行者で補わない
                {"doi": "doi2", "contributor": "importer", "sheet_contributor": None,
                 "sheet_project_id": None, "extra": {}},
            ],
            [{"circuit_id": "c1", "super_class": "gyrus;\nlobe", "contributor": "someone",
              "sheet_project_id": "circuit-project", "extra": {}}],
        ]
        sheets = exporter.export_bra_sheets_data(cursor, "project", edges=[])
        self.assertEqual([["doi", "sheet-person", "reference-project"], ["doi2", "", ""]],
                         sheets["references"]["rows"])
        self.assertEqual([["c1", "gyrus;\nlobe", "someone", "circuit-project"]],
                         sheets["circuits"]["rows"])

    def test_direct_sheet_export_loads_frg_edges_if_not_supplied(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {"frg": {
                "columns": ["Node ID", "Subnodes", "Projected Circuits"],
                "mapped": {"0": "node_id", "1": "subnodes", "2": "projected"},
            }},
            "sheet_meta": None,
        }
        cursor.fetchall.return_value = [{"node_id": "R.root"}]
        edges = [
            {"edge_type": "SUBNODE", "from": "R.root", "to": "U.child", "prop": 1},
            {"edge_type": "PROJECTS_TO", "from": "R.root", "to": "c1", "prop": None},
        ]
        with patch.object(exporter, "export_edges", return_value=edges) as export_edges:
            sheets = exporter.export_bra_sheets_data(cursor, "project")
        export_edges.assert_called_once_with(cursor, "project")
        self.assertEqual([["R.root", "U.child;", "c1;"]], sheets["frg"]["rows"])

    def test_frg_and_connection_values_are_exported_from_dedicated_columns(self):
        delimiter = exporter.CAPABILITY_MECHANISM_DELIMITER
        coding = "<<mechanism realized by grainest coding scheme>>"
        raw = f"cap\n{delimiter}\nmech\n{coding}\ncoding"
        frg_columns = [
            "Node ID", "Subnodes", "Projected Circuits", "Capability&Mechanism",
            "Implementation of Uniform Circuit", "Requirements Realization by Interface",
        ]
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {
                "connections": {
                    "columns": ["Project ID"], "mapped": {"0": "project_id"},
                },
                "frg": {
                    "columns": frg_columns,
                    "mapped": {
                        "0": "node_id", "1": "subnodes", "2": "projected",
                        "3": "capability", "4": "implementation_of_uniform_circuit",
                        "5": "requirements_realization_by_interface",
                    },
                },
            },
            "sheet_meta": None,
        }
        node = {
            "subnodes": ["U.b", "U.a"], "projected_circuits": ["c2", "c1"],
            "capability": "cap", "mechanism": "mech", "capability_mechanism": raw,
            "implementation_of_uniform_circuit": "uniform-implementation",
            "requirements_realization_by_interface": "interface-realization",
            "extra": None,
        }
        cursor.fetchall.side_effect = [
            [{"sheet_project_id": "connection-project", "extra": None}],
            [
                {"node_id": "R.saved", **node},
                # エッジや分割値が編集された行は、保存済みの原文ではなく正から組み立てる
                {"node_id": "R.edited", **node, "capability": "edited"},
            ],
        ]
        edges = []
        for node_id, extra_edge in (("R.saved", None), ("R.edited", "c3")):
            edges += [
                {"edge_type": "SUBNODE", "from": node_id, "to": "U.a", "prop": 1},
                {"edge_type": "SUBNODE", "from": node_id, "to": "U.b", "prop": 2},
                {"edge_type": "PROJECTS_TO", "from": node_id, "to": "c1", "prop": None},
                {"edge_type": "PROJECTS_TO", "from": node_id, "to": "c2", "prop": None},
            ]
            if extra_edge:
                edges.append({"edge_type": "PROJECTS_TO", "from": node_id,
                              "to": extra_edge, "prop": None})

        sheets = exporter.export_bra_sheets_data(cursor, "project", edges=edges)

        self.assertEqual([["connection-project"]], sheets["connections"]["rows"])
        self.assertEqual([
            ["R.saved", "U.b;\nU.a;", "c2;\nc1;", raw,
             "uniform-implementation", "interface-realization"],
            ["R.edited", "U.b;\nU.a;", "c1;\nc2;\nc3;",
             f"edited\n{delimiter}\nmech",
             "uniform-implementation", "interface-realization"],
        ], sheets["frg"]["rows"])

    def test_report_only_does_not_render_invalid_enumerated_values(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 42,
            "sheet_headers": {"circuits": {
                "columns": ["Sub-Circuits"], "mapped": {"0": "sub_circuits"},
            }},
            "sheet_meta": None,
        }
        cursor.fetchall.return_value = [{"sub_circuit_ids": {"invalid": "value"}}]
        sheets = exporter.export_bra_sheets_data(cursor, "project", render_input=False)
        self.assertEqual(1, len(sheets["circuits"]["rows"]))
        with self.assertRaisesRegex(ValueError, "文字列のリスト"):
            exporter.export_bra_sheets_data(cursor, "project")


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

    def test_comparison_does_not_hide_invalid_exported_values(self):
        source = target.normalize_bra_sheet_value(
            "circuits", "Source of ID", "makeshift", source=True
        )
        actual = target.normalize_bra_sheet_value("circuits", "Source of ID", "unknown")
        self.assertNotEqual(source, actual)
        source = target.normalize_bra_sheet_value(
            "circuits", "DHBA: graph_order", "invalid", source=True
        )
        actual = target.normalize_bra_sheet_value("circuits", "DHBA: graph_order", "invalid")
        self.assertNotEqual(source, actual)

    def test_compare_bra_sheets_detects_cell_difference(self):
        with tempfile.TemporaryDirectory() as expected_name, \
                tempfile.TemporaryDirectory() as actual_name:
            expected = Path(expected_name)
            actual = Path(actual_name)
            self.write_sheet_pair(expected, actual)
            path = actual / f"{target.PROJECT_ID}_Circuits.csv"
            rows = target.read_csv(path)
            rows[1][rows[0].index("Names")] = "actual"
            self.write_rows(path, rows)

            ok, result = target.compare_bra_sheets(expected, actual)

            self.assertFalse(ok)
            self.assertEqual(1, result["stats"]["difference_count"])
            self.assertEqual("circuits", result["differences"][0]["sheet"])
            self.assertEqual(2, result["differences"][0]["row"])
            self.assertEqual("Names", result["differences"][0]["header"])

    def test_comparison_detects_changed_sources_and_lost_taxon_placeholders(self):
        for sheet, field, source, expected, changed in (
            ("circuits", "Source of ID", "dhba", "DHBA", "dhba"),
            ("circuits", "Source of ID", "HOMBA", "HOMBA", "makeshift"),
            ("circuits", "Source of ID", "[Amit, 1994]", "[Amit, 1994]", "reference"),
            ("circuits", "Source of ID", "[Amit, 1994]", "[Amit, 1994]", "[amit, 1994]"),
            ("connections", "Taxon", "(No description)", "(No description)", ""),
        ):
            with self.subTest(sheet=sheet, field=field, changed=changed):
                self.assertEqual(
                    expected, target.normalize_bra_sheet_value(sheet, field, source, source=True)
                )
                self.assertEqual(expected, target.normalize_bra_sheet_value(sheet, field, expected))
                self.assertNotEqual(expected, target.normalize_bra_sheet_value(sheet, field, changed))

    def test_compare_bra_sheets_ignores_rows_after_review_end_line(self):
        with tempfile.TemporaryDirectory() as expected_name, \
                tempfile.TemporaryDirectory() as actual_name:
            expected = Path(expected_name)
            actual = Path(actual_name)
            self.write_sheet_pair(expected, actual, extra_source_row=True)
            project_name = f"{target.PROJECT_ID}_Project.csv"
            rows = [["", *row] for row in target.read_csv(expected / project_name)]
            self.write_rows(expected / project_name, rows)
            self.write_rows(actual / project_name, rows)

            ok, result = target.compare_bra_sheets(expected, actual)

            self.assertTrue(ok, result)
            self.assertEqual(0, result["stats"]["skipped_unrecoverable_cells"])

    def test_compare_bra_sheets_rejects_extra_formula_columns(self):
        with tempfile.TemporaryDirectory() as expected_name, \
                tempfile.TemporaryDirectory() as actual_name:
            expected = Path(expected_name)
            actual = Path(actual_name)
            self.write_sheet_pair(expected, actual)
            path = actual / f"{target.PROJECT_ID}_References.csv"
            rows = target.read_csv(path)
            rows[0].append("Formula")
            rows[1].append("calculated")
            self.write_rows(path, rows)

            ok, result = target.compare_bra_sheets(expected, actual)

            self.assertFalse(ok)
            self.assertEqual(2, result["stats"]["difference_count"])

    def test_file_comparison_cli_reports_match_difference_and_input_error(self):
        with tempfile.TemporaryDirectory() as directory:
            expected, actual = Path(directory) / "import", Path(directory) / "export"
            expected.mkdir()
            actual.mkdir()
            self.write_sheet_pair(expected, actual, project_id="Another BRA")
            command = [
                sys.executable, target.__file__, "--import-dir", str(expected),
                "--export-dir", str(actual), "--project-id", "Another BRA",
            ]

            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual("PASS", report["status"])
            self.assertEqual(5, report["stats"]["sheets"])

            project = actual / "Another_BRA_Project.csv"
            self.write_rows(project, [*target.read_csv(project), []])
            (actual / "Another_BRA_FRG.csv").unlink()
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(1, result.returncode, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual("FAIL", report["status"])
            self.assertEqual(2, report["stats"]["difference_count"])
            self.assertEqual(
                {"project": 1, "references": 0, "circuits": 0, "connections": 0, "frg": 1},
                report["stats"]["difference_count_by_sheet"],
            )
            self.assertEqual([("project", 6), ("frg", 0)], [
                (diff["sheet"], diff["row"]) for diff in report["differences"]
            ])

            (expected / "Another BRA_FRG.csv").unlink()
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(2, result.returncode)
            self.assertIn("Another BRA_FRG.csv", result.stderr)

    def test_bif_comparison_does_not_expect_frg(self):
        with tempfile.TemporaryDirectory() as directory:
            expected, actual = Path(directory) / "import", Path(directory) / "export"
            expected.mkdir()
            actual.mkdir()
            self.write_sheet_pair(expected, actual)
            (actual / f"{target.PROJECT_ID}_FRG.csv").unlink()
            ok, result = target.compare_bra_sheets(expected, actual, project_kind="bif")
            self.assertTrue(ok, result)
            self.assertEqual(4, result["stats"]["sheets"])

    def write_sheet_pair(self, expected, actual, extra_source_row=False, *, project_id=target.PROJECT_ID):
        project_rows = [
            ["Sheet Name", "Review End Line"],
            ["References", "2"], ["Circuits", "2"],
            ["Connections", "2"], ["FRG", "2"],
        ]
        actual_prefix = project_id.replace(" ", "_")
        self.write_rows(expected / f"{project_id}_Project.csv", project_rows)
        self.write_rows(actual / f"{actual_prefix}_Project.csv", project_rows)
        for sheet, header in target.BRA_SHEET_INPUT_HEADERS.items():
            values = [""] * len(header)
            if sheet == "references":
                values[header.index("DOI")] = "doi"
                values[header.index("Contributor")] = "source-contributor"
                values[header.index("Project ID")] = "source-project"
            elif sheet == "circuits":
                values[header.index("Circuit ID")] = "c1"
                values[header.index("Source of ID")] = "makeshift"
                values[header.index("Names")] = "expected"
                values[header.index("Super Class")] = "parent"
                values[header.index("Project ID")] = "source-project"
                values[header.index("Contributor")] = "circuit-contributor"
            elif sheet == "connections":
                values[header.index("Sender Circuit ID (sCID)")] = "c1"
                values[header.index("Receiver Circuit ID (rCID)")] = "c2"
                values[header.index("Contributor")] = "connection-contributor"
            else:
                values[header.index("Node ID")] = "R.root"
            actual_values = list(values)
            if sheet == "references":
                source_header = ["Reference ID", *header, "Formula"]
                source_row = ["ref", *values, "calculated"]
            else:
                source_header = [*header, "Formula"]
                source_row = [*values, "calculated"]
            source_rows = [source_header, source_row]
            if extra_source_row:
                source_rows.append(["outside review"])
            suffix = target.BRA_SHEET_FILENAMES[sheet]
            self.write_rows(expected / f"{project_id}_{suffix}.csv", source_rows)
            self.write_rows(actual / f"{actual_prefix}_{suffix}.csv", [header, actual_values])

    @staticmethod
    def write_rows(path, rows):
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)


if __name__ == "__main__":
    unittest.main()
