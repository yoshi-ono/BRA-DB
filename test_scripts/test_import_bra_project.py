"""import_bra_project.py の全CLIスイッチをモックで検証する副作用なしテスト。

実行方法:
    python3 -m unittest -v test_import_bra_project.py

実DBへ接続して外部プロセスとして検証する場合:
    source ../bra_db_profile.sh
    python3 test_import_bra_project_db.py --dbname bra_db_v4_5
"""

import argparse
import contextlib
import csv
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

import import_bra_project as target
import test_import_bra_project_db as db_test


class CLITestCase(unittest.TestCase):
    """main() を実DBへ接続せず実行するための共通ヘルパー。"""

    MINIMAL_BRA_ARGS = [
        "--dir", "/tmp/csv",
        "--project_id", "TEST_BRA",
        "--roi_circuit_id", "ROI",
        "--tlf", "Test function",
        "--contributor", "Test Contributor",
        "--user", "test_user",
        "--password", "test_password",
    ]

    def run_cli(self, arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(sys, "argv", ["import_bra_project.py", *arguments]), \
                patch.object(target, "import_project") as import_mock, \
                contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            try:
                target.main()
            except SystemExit as exc:
                return exc.code, import_mock, stdout.getvalue(), stderr.getvalue()
        return 0, import_mock, stdout.getvalue(), stderr.getvalue()

    def assert_cli_error(self, arguments):
        code, import_mock, _, stderr = self.run_cli(arguments)
        self.assertEqual(2, code)
        import_mock.assert_not_called()
        self.assertIn("error:", stderr)


class TestCLIParsing(CLITestCase):
    """argparseの必須値、既定値、全スイッチの伝播を検証する。"""

    def test_minimal_bra_uses_all_defaults(self):
        code, import_mock, _, _ = self.run_cli(self.MINIMAL_BRA_ARGS)

        self.assertEqual(0, code)
        import_mock.assert_called_once()
        args, db_config = import_mock.call_args.args
        self.assertEqual("/tmp/csv", args.dir)
        self.assertEqual("TEST_BRA", args.project_id)
        self.assertEqual("ROI", args.roi_circuit_id)
        self.assertEqual("Test function", args.tlf)
        self.assertEqual("Test Contributor", args.contributor)
        self.assertEqual("bra", args.project_kind)
        self.assertEqual("none", args.id_format)
        self.assertFalse(args.replace)
        self.assertFalse(args.allow_shrink)
        self.assertFalse(args.cobrac_generated)
        self.assertIsNone(args.roi_label)
        self.assertIsNone(args.tlf_label)
        self.assertIsNone(args.cultivate_source)
        self.assertEqual({
            "host": "localhost",
            "port": 5432,
            "dbname": "bradb",
            "user": "test_user",
            "password": "test_password",
        }, db_config)

    def test_all_switches_are_parsed_and_forwarded(self):
        arguments = [
            "--dir", "/data/import",
            "--project_id", "TEST_BIF",
            "--roi_circuit_id", "Neocortex",
            "--tlf", "Optional BIF function",
            "--project_kind", "bif",
            "--replace",
            "--allow_shrink",
            "--id_format", "layer_first",
            "--contributor", "Full Options User",
            "--roi_label", "Neocortex label",
            "--tlf_label", "Short TLF",
            "--cobrac_generated",
            "--cultivate_source", "HARVEST",
            "--host", "db.example.test",
            "--port", "5544",
            "--dbname", "bra_test",
            "--user", "bra_user",
            "--password", "secret",
        ]

        code, import_mock, _, _ = self.run_cli(arguments)

        self.assertEqual(0, code)
        args, db_config = import_mock.call_args.args
        self.assertEqual("/data/import", args.dir)
        self.assertEqual("TEST_BIF", args.project_id)
        self.assertEqual("Neocortex", args.roi_circuit_id)
        self.assertEqual("Optional BIF function", args.tlf)
        self.assertEqual("bif", args.project_kind)
        self.assertTrue(args.replace)
        self.assertTrue(args.allow_shrink)
        self.assertEqual("layer_first", args.id_format)
        self.assertEqual("Full Options User", args.contributor)
        self.assertEqual("Neocortex label", args.roi_label)
        self.assertEqual("Short TLF", args.tlf_label)
        self.assertTrue(args.cobrac_generated)
        self.assertEqual("HARVEST", args.cultivate_source)
        self.assertEqual({
            "host": "db.example.test",
            "port": 5544,
            "dbname": "bra_test",
            "user": "bra_user",
            "password": "secret",
        }, db_config)

    def test_bif_allows_tlf_to_be_omitted(self):
        arguments = [
            "--dir", "/tmp/csv",
            "--project_id", "TEST_BIF",
            "--roi_circuit_id", "ROI",
            "--project_kind", "bif",
            "--contributor", "Test Contributor",
            "--user", "test_user",
            "--password", "test_password",
        ]

        code, import_mock, _, _ = self.run_cli(arguments)

        self.assertEqual(0, code)
        args, _ = import_mock.call_args.args
        self.assertIsNone(args.tlf)
        self.assertEqual("bif", args.project_kind)

    def test_bra_requires_tlf(self):
        arguments = [arg for pair in zip(
            self.MINIMAL_BRA_ARGS[::2], self.MINIMAL_BRA_ARGS[1::2]
        ) if pair[0] != "--tlf" for arg in pair]
        self.assert_cli_error(arguments)

    def test_required_switches_are_enforced_individually(self):
        required = {
            "--dir", "--project_id", "--roi_circuit_id",
            "--contributor", "--user", "--password",
        }
        for missing in sorted(required):
            with self.subTest(missing=missing):
                arguments = [arg for pair in zip(
                    self.MINIMAL_BRA_ARGS[::2], self.MINIMAL_BRA_ARGS[1::2]
                ) if pair[0] != missing for arg in pair]
                self.assert_cli_error(arguments)

    def test_each_choice_value_is_accepted(self):
        cases = [
            ("--project_kind", "bra"),
            ("--project_kind", "bif"),
            ("--id_format", "none"),
            ("--id_format", "layer_first"),
            ("--cultivate_source", "HARVEST"),
            ("--cultivate_source", "GRAFT"),
        ]
        for switch, value in cases:
            with self.subTest(switch=switch, value=value):
                code, import_mock, _, _ = self.run_cli(
                    [*self.MINIMAL_BRA_ARGS, switch, value]
                )
                self.assertEqual(0, code)
                args, _ = import_mock.call_args.args
                self.assertEqual(value, getattr(args, switch.removeprefix("--")))

    def test_boolean_switch_combinations_are_accepted(self):
        combinations = [
            ([], False, False),
            (["--replace"], True, False),
            (["--allow_shrink"], False, True),
            (["--replace", "--allow_shrink"], True, True),
        ]
        for switches, replace, allow_shrink in combinations:
            with self.subTest(switches=switches):
                code, import_mock, _, _ = self.run_cli(
                    [*self.MINIMAL_BRA_ARGS, *switches]
                )
                self.assertEqual(0, code)
                args, _ = import_mock.call_args.args
                self.assertEqual(replace, args.replace)
                self.assertEqual(allow_shrink, args.allow_shrink)

    def test_invalid_choice_values_are_rejected(self):
        for switch, value in [
            ("--project_kind", "other"),
            ("--id_format", "region_first"),
            ("--cultivate_source", "UNKNOWN"),
        ]:
            with self.subTest(switch=switch):
                self.assert_cli_error([*self.MINIMAL_BRA_ARGS, switch, value])

    def test_non_integer_port_is_rejected(self):
        self.assert_cli_error([*self.MINIMAL_BRA_ARGS, "--port", "not-a-port"])

    def test_help_lists_every_switch(self):
        code, import_mock, stdout, _ = self.run_cli(["--help"])

        self.assertEqual(0, code)
        import_mock.assert_not_called()
        expected_switches = [
            "--dir", "--project_id", "--roi_circuit_id", "--tlf",
            "--project_kind", "--replace", "--allow_shrink", "--id_format",
            "--contributor", "--roi_label", "--tlf_label",
            "--cobrac_generated", "--cultivate_source", "--host", "--port",
            "--dbname", "--user", "--password", "--help",
        ]
        for switch in expected_switches:
            with self.subTest(switch=switch):
                self.assertIn(switch, stdout)


class ImportProjectTestCase(unittest.TestCase):
    """import_project() の外部I/Oをすべてモックする共通基盤。"""

    def make_args(self, **overrides):
        values = {
            "dir": "/data/import",
            "project_id": "TEST_PROJECT",
            "roi_circuit_id": "ROI",
            "tlf": "Test function",
            "contributor": "Test Contributor",
            "roi_label": "ROI label",
            "tlf_label": "TLF label",
            "cobrac_generated": True,
            "cultivate_source": "GRAFT",
            "project_kind": "bra",
            "id_format": "layer_first",
            "replace": False,
            "allow_shrink": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def make_bundle(self, circuit_count=0, connection_count=0):
        project = target.ProjectData(
            project_id="TEST_PROJECT",
            roi_circuit_id="ROI",
            tlf_description="Test function",
            contributor="Test Contributor",
        )
        circuits = [
            target.LocalCircuitData(f"Circuit-{index}", "makeshift")
            for index in range(circuit_count)
        ]
        connections = [
            target.ConnectionData(f"Sender-{index}", f"Receiver-{index}")
            for index in range(connection_count)
        ]
        return target.ProjectBundle(
            project=project,
            local_circuits=circuits,
            connections=connections,
        )

    @contextlib.contextmanager
    def mocked_import(self, bundle=None, existing_project=None):
        bundle = bundle or self.make_bundle()
        connection = MagicMock(name="connection")
        cursor = MagicMock(name="cursor")
        connection.cursor.return_value.__enter__.return_value = cursor
        patches = {
            "load": patch.object(target, "load_project_data", return_value=bundle),
            "classify": patch.object(target, "classify_circuits"),
            "validate": patch.object(target, "validate"),
            "connect": patch.object(target.psycopg2, "connect", return_value=connection),
            "existing": patch.object(
                target, "_existing_project_key", return_value=existing_project
            ),
            "replace": patch.object(target, "replace_project_data"),
            "write_sql": patch.object(target, "write_to_sql", return_value=101),
            "write_age": patch.object(target, "write_to_age"),
            "history": patch.object(target, "write_history"),
            "log": patch.object(target, "write_import_log"),
            "integrity": patch.object(target, "check_integrity", return_value=True),
        }
        started = {name: patcher.start() for name, patcher in patches.items()}
        try:
            yield started, connection, cursor, bundle
        finally:
            for patcher in reversed(list(patches.values())):
                patcher.stop()


class TestImportProjectSwitchBehavior(ImportProjectTestCase):
    """CLI値が読込み・接続・置換処理へ届くことを検証する。"""

    def test_metadata_and_format_switches_reach_loader(self):
        args = self.make_args()
        db_config = {
            "host": "db.example.test", "port": 5544, "dbname": "bra_test",
            "user": "test_user", "password": "test_password",
        }

        with self.mocked_import() as (mocks, _, _, _):
            target.import_project(args, db_config)

        mocks["load"].assert_called_once_with(
            source="/data/import",
            project_id="TEST_PROJECT",
            roi_circuit_id="ROI",
            tlf_description="Test function",
            contributor="Test Contributor",
            roi_label="ROI label",
            tlf_label="TLF label",
            cobrac_generated=True,
            cultivate_source="GRAFT",
            project_kind="bra",
            id_format="layer_first",
        )
        mocks["classify"].assert_called_once_with(
            mocks["load"].return_value, db_config
        )
        mocks["connect"].assert_called_once_with(**db_config)

    def test_existing_project_requires_replace(self):
        args = self.make_args(replace=False)

        with self.mocked_import(existing_project=42) as (mocks, connection, _, _):
            with self.assertRaisesRegex(RuntimeError, "--replace"):
                target.import_project(args, {})

        mocks["replace"].assert_not_called()
        mocks["write_sql"].assert_not_called()
        connection.close.assert_called_once_with()

    def test_replace_forwards_allow_shrink(self):
        for allow_shrink in (False, True):
            with self.subTest(allow_shrink=allow_shrink):
                args = self.make_args(replace=True, allow_shrink=allow_shrink)
                with self.mocked_import(existing_project=42) as (
                    mocks, _, cursor, bundle
                ):
                    target.import_project(args, {})

                mocks["existing"].assert_not_called()
                mocks["replace"].assert_called_once_with(
                    cursor, bundle, allow_shrink=allow_shrink
                )
                self.assertIs(mocks["log"].call_args.kwargs["replaced"], True)

    def test_import_log_notes_record_version_replace_and_sheet_counts(self):
        bundle = self.make_bundle()
        bundle.project.project_kind = "bif"
        bundle.sheet_stats = {
            "Circuits": {"loaded": 3517, "skipped": 1},
            "Connections": {"loaded": 742, "skipped": 4},
        }
        cursor = MagicMock()

        target.write_import_log(cursor, bundle, 7, source_path="/d",
                                records_inserted=0, replaced=True)

        notes = cursor.execute.call_args.args[1][-1]
        self.assertIn(f"import_bra_project.py {target.SCRIPT_VERSION} ", notes)
        self.assertIn("(project_kind=bif, replace=yes); sheets: Circuits loaded=3517 skipped=1, "
                      "Connections loaded=742 skipped=4", notes)
        self.assertNotRegex(notes, r"\d{4}-\d{2}-\d{2}T")

    def test_successful_import_runs_all_write_stages(self):
        args = self.make_args(replace=False)

        with self.mocked_import() as (mocks, connection, cursor, bundle):
            target.import_project(args, {})

        cursor.execute.assert_any_call('SET search_path = ag_catalog, "$user", public')
        mocks["validate"].assert_called_once_with(bundle)
        mocks["write_sql"].assert_called_once_with(cursor, bundle)
        mocks["write_age"].assert_called_once_with(cursor, bundle)
        mocks["history"].assert_called_once_with(cursor, bundle, 101)
        mocks["log"].assert_called_once_with(
            cursor, bundle, 101, source_path="/data/import", records_inserted=0,
            replaced=False,
        )
        mocks["integrity"].assert_called_once_with(
            cursor, "TEST_PROJECT", bundle
        )
        connection.close.assert_called_once_with()


class TestReplaceSafety(ImportProjectTestCase):
    """--allow_shrink が置換時の件数減少だけを解除することを検証する。"""

    def test_shrink_is_rejected_without_allow_shrink(self):
        bundle = self.make_bundle(circuit_count=1, connection_count=1)
        cursor = MagicMock()

        with patch.object(target, "_existing_project_key", return_value=42), \
                patch.object(target, "_count_existing", return_value=(2, 2)):
            with self.assertRaisesRegex(RuntimeError, "--allow_shrink"):
                target.replace_project_data(cursor, bundle, allow_shrink=False)

        cursor.execute.assert_not_called()

    def test_allow_shrink_proceeds_with_replacement(self):
        bundle = self.make_bundle(circuit_count=1, connection_count=1)
        cursor = MagicMock()
        cursor.fetchone.return_value = {"cnt": 0}

        with patch.object(target, "_existing_project_key", return_value=42), \
                patch.object(target, "_count_existing", return_value=(2, 2)):
            target.replace_project_data(cursor, bundle, allow_shrink=True)

        sql_texts = [entry.args[0] for entry in cursor.execute.call_args_list]
        self.assertTrue(any("bradb_review_comments" in sql for sql in sql_texts))
        self.assertIn(
            call("DELETE FROM bradb_connections WHERE project_key = %s", (42,)),
            cursor.execute.call_args_list,
        )
        # プロジェクト行とインポートログは削除しない（ログは常に追記）
        self.assertFalse(any("DELETE FROM bradb_projects" in sql for sql in sql_texts))
        self.assertFalse(any("DELETE FROM bradb_import_log" in sql for sql in sql_texts))


class TestReviewEndLineWarnings(unittest.TestCase):
    """Review End Line までの行を取り込めなかった場合に WARNING を出すことを検証する。"""

    HEADER = (
        "Sender Circuit ID,SCID Relation,Notation of SCID,Receiver Circuit ID,"
        "RCID Relation,Notation of RCID,Size,Comments,Reference ID,Taxon,"
        "Measurement method,Pointers on literature,Pointers on figure,"
        "In-depth literature,Contributor\n"
    )

    def load_connections(self, body: str, review_endline):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Connections.csv"
            path.write_text(self.HEADER + body, encoding="utf-8")
            with self.assertLogs(target.logger, level="INFO") as logs:
                connections = target._load_connections_csv(str(path), "c", review_endline)
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        return connections, warnings

    def test_skipped_rows_within_range_are_warned(self):
        body = "A,,,B\n,,,\nC,,,\nD,,,E\nF,,,G\n"
        connections, warnings = self.load_connections(body, review_endline=5)

        self.assertEqual(len(connections), 2)
        self.assertTrue(any("2件" in w and "4件" in w for w in warnings))
        self.assertTrue(any("空行" in w and "シート行: 3" in w for w in warnings))
        self.assertTrue(any("読み飛ばしました" in w and "シート行: 4" in w for w in warnings))
        self.assertEqual(target._SHEET_STATS["Connections"], {"loaded": 2, "skipped": 2})

    def test_csv_shorter_than_review_end_line_is_warned(self):
        _, warnings = self.load_connections("A,,,B\n", review_endline=4)

        self.assertTrue(any("達していません" in w for w in warnings))

    def test_no_warning_when_all_rows_loaded(self):
        _, warnings = self.load_connections("A,,,B\nC,,,D\n,,,\n", review_endline=3)

        self.assertEqual(warnings, [])


class TestDedicatedInputColumns(unittest.TestCase):
    """v3.17: 専用列を持たなかった入力列を、extra ではなく専用列に読み込む。"""

    @staticmethod
    def write_csv(directory, name, rows):
        path = Path(directory) / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)
        return str(path)

    def test_frg_columns_are_loaded_into_node_fields(self):
        raw = (f"cap\n{target.CAPABILITY_MECHANISM_DELIMITER}\nmech\n"
               f"{target.CODING_SCHEME_DELIMITER}\ncoding")
        body = {
            "Node ID": "R.root", "Subnodes": "C.b;\nC.a;", "Circuit ID": "",
            "Projected Circuits": "c2;\nc1;", "Region Category": "", "Interface": "",
            "Implementation": "", "Capability&Mechanism": raw,
            "Implementation of Uniform Circuit": "uniform-implementation",
            "Requirements Realization by Interface Review (LLM)": "llm",
            "Requirements Realization by Interface": "interface-realization",
            "Requirements": "req", "Output Semantics": "out", "Comments": "",
        }
        header = [f"pre{i}" for i in range(target.FRG_BODY_START)] + list(body)
        row = [""] * target.FRG_BODY_START + list(body.values())
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "frg.csv", [header, row])
            nodes, edges, _ = target._load_frg_csv(path, "project")

        node = nodes[0]
        self.assertEqual(["C.b", "C.a"], node.subnodes)
        self.assertEqual(["c2", "c1"], node.projected_circuits)
        self.assertEqual(raw, node.capability_mechanism)
        self.assertEqual(("cap", "mech"), (node.capability, node.mechanism))
        self.assertEqual("uniform-implementation", node.implementation_of_uniform_circuit)
        self.assertEqual("interface-realization", node.requirements_realization_by_interface)
        self.assertEqual(
            {"Requirements Realization by Interface Review (LLM)": "llm"}, node.extra)
        self.assertEqual(
            [("SUBNODE", "C.b", 1), ("SUBNODE", "C.a", 2),
             ("PROJECTS_TO", "c2", None), ("PROJECTS_TO", "c1", None)],
            [(e.edge_type, e.to_node_id, e.order) for e in edges],
        )

    def test_frg_rejects_unknown_or_malformed_node_id_prefix(self):
        prefix_columns = [f"pre{i}" for i in range(target.FRG_BODY_START)]
        header = [*prefix_columns, "Node ID"]
        padding = [""] * len(prefix_columns)
        valid_rows = [[*padding, node_id] for node_id in ("R.root", "C.cap", "U.unit", "A.group")]
        with tempfile.TemporaryDirectory() as directory:
            for node_id in ("X.unknown", "Ccap", "r.lower"):
                with self.subTest(node_id=node_id):
                    path = self.write_csv(directory, "frg.csv", [
                        header, *valid_rows, [*padding, node_id],
                    ])
                    with self.assertRaisesRegex(ValueError, r"FRGシート 6行目.*接頭辞が不正") as error:
                        target._load_frg_csv(path, "project")
                    self.assertIn(repr(node_id), str(error.exception))
            nodes, _, _ = target._load_frg_csv(path, "project", review_endline=5)
            self.assertEqual(["Requirement", "Capability", "Uniform", "Assembly"],
                             [node.node_role for node in nodes])

    def test_connection_project_id_is_loaded_into_dedicated_field(self):
        header = [
            "Sender Circuit ID (sCID)", "sCID relation", "Notation of sCID in Literature",
            "Receiver Circuit ID (rCID)", "rCID relation", "Notation of rCID in Literature",
            "Size", "Comments", "Reference ID", "Taxon", "Measurement method",
            "Pointers on literature", "Pointers on figure", "In-depth literature",
            "Contributor", "Project ID", "Status",
        ]
        row = ["s", "=", "", "r", "=", "", "", "", "", "", "", "", "", "",
               "someone", "sheet-project", "done"]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "connections.csv", [header, row])
            connections = target._load_connections_csv(path, "fallback")

        self.assertEqual("sheet-project", connections[0].sheet_project_id)
        self.assertEqual({"Status": "done"}, connections[0].extra)

    def test_taxon_keeps_no_description_but_other_placeholders_stay_null(self):
        header = ["Sender Circuit ID (sCID)", "Receiver Circuit ID (rCID)",
                  "Reference ID", "Taxon"]
        values = ["(No description)", "", "n/a", "Mus musculus"]
        rows = [["s", "r", "(No description)", value] for value in values]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "connections.csv", [header, *rows])
            connections = target._load_connections_csv(path, "fallback")

        self.assertEqual(["(No description)", None, None, "Mus musculus"],
                         [connection.taxon for connection in connections])
        self.assertTrue(all(connection.reference_id is None for connection in connections))

    def test_circuits_csv_rejects_unsupported_source_of_id(self):
        header = ["Circuit ID", "Source of ID", "DHBA: graph_order", "Uniform"]
        with tempfile.TemporaryDirectory() as directory:
            for value in ("unknown", " ReFeReNcE ", "[Amit, 1994"):
                with self.subTest(value=value):
                    rows = [["c1", "[Amit, 1994]", "", "TRUE"], ["c2", value, "", "TRUE"]]
                    path = self.write_csv(directory, "circuits.csv", [header, *rows])
                    with self.assertRaisesRegex(
                        ValueError, r"3行目 .*Circuit ID=c2.*Source of ID: "
                    ) as error:
                        target._load_circuits_csv(path, "project")
                    self.assertIn(repr(value.strip()), str(error.exception))

    def test_circuits_csv_rejects_blank_or_missing_source_value(self):
        header = ["Circuit ID", "Source of ID", "DHBA: graph_order", "Uniform"]
        with tempfile.TemporaryDirectory() as directory:
            for row in (["c1", ""], ["c1", " \t "], ["c1"]):
                with self.subTest(row=row):
                    path = self.write_csv(directory, "circuits.csv", [header, row])
                    with self.assertRaisesRegex(
                        ValueError, r"2行目 .*Circuit ID=c1.*Source of ID: 必須項目が空欄"
                    ):
                        target._load_circuits_csv(path, "project")

    def test_circuits_csv_cannot_use_another_column_as_source_of_id(self):
        with tempfile.TemporaryDirectory() as directory:
            for column in ("Names", "[WS] Source of ID", "Source of ID Review (LLM)"):
                with self.subTest(column=column):
                    path = self.write_csv(directory, "circuits.csv", [
                        ["Circuit ID", column], ["c1", "collection"],
                    ])
                    with self.assertRaisesRegex(ValueError, r"必須列 'Source of ID'"):
                        target._load_circuits_csv(path, "project")

    def test_classification_logs_sheet_matches_separately_from_frg_references(self):
        for frg_ids in ([], ["frg-only"]):
            with self.subTest(frg_ids=frg_ids):
                bundle = target.ProjectBundle(
                    project=target.ProjectData(
                        project_id="project", roi_circuit_id="c00", tlf_description="TLF",
                        contributor="someone", project_kind="bra"),
                    local_circuits=[
                        target.LocalCircuitData(circuit_id=cid, source_of_id="collection")
                        for cid in ("sheet-match", "sheet-local")
                    ],
                    bif_circuit_ids=frg_ids,
                )
                with patch.object(target.psycopg2, "connect") as connect:
                    cursor = connect.return_value.cursor.return_value.__enter__.return_value
                    cursor.fetchall.return_value = [
                        (cid,) for cid in ["sheet-match", *frg_ids]
                    ]
                    with self.assertLogs(target.logger, level="INFO") as logs:
                        target.classify_circuits(bundle, {"host": "local", "dbname": "test"})

                self.assertIn(
                    f"Circuitsシートと承認済みBIFの一致=1件, BIF（FRG参照）={len(frg_ids)}件",
                    "\n".join(logs.output),
                )
                self.assertEqual(frg_ids, bundle.bif_circuit_ids)
                self.assertEqual(["sheet-local"], [c.circuit_id for c in bundle.local_circuits])

    def test_missing_ontology_circuits_are_warned_per_source_of_id(self):
        bundle = target.ProjectBundle(
            project=target.ProjectData(
                project_id="project", roi_circuit_id="c00", tlf_description="TLF",
                contributor="someone", project_kind="bra"),
            local_circuits=[
                target.LocalCircuitData(circuit_id=f"{source.lower()}-{i}", source_of_id=source)
                for source, count in (("BNA", 6), ("DHBA", 5), ("makeshift", 1))
                for i in range(1, count + 1)
            ],
        )
        with patch.object(target.psycopg2, "connect") as connect:
            cursor = connect.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = []
            with self.assertLogs(target.logger, level="WARNING") as logs:
                target.classify_circuits(
                    bundle, {"host": "local", "dbname": "test"}
                )

        ontology_warnings = [
            record.getMessage()
            for record in logs.records
            if "オントロジー由来 Source of ID=" in record.getMessage()
        ]
        self.assertEqual(2, len(ontology_warnings))
        bna_warning, dhba_warning = ontology_warnings
        self.assertIn("Source of ID=BNA ", bna_warning)
        self.assertIn("6件（例: bna-1, bna-2, bna-3, bna-4, bna-5 …）", bna_warning)
        self.assertIn("Source of ID=DHBA ", dhba_warning)
        self.assertIn("5件（例: dhba-1, dhba-2, dhba-3, dhba-4, dhba-5）", dhba_warning)

    def test_classification_preserves_sources_and_uppercases_ontology_codes(self):
        sources = {
            "collection": "collection", "makeshift": "makeshift", "DHBA": "DHBA",
            "mba": "MBA", "uBeRoN": "UBERON", "bna": "BNA", "homba": "HOMBA",
            "[Amit and Another Author, 1994]": "[Amit and Another Author, 1994]",
            "dhba": "DHBA",
        }
        header = ["Circuit ID", "Source of ID", "Uniform"]
        rows = [
            [f"c{i:02d}", source, "TRUE"]
            for i, source in enumerate(sources)
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "circuits.csv", [header, *rows])
            with patch.object(target.psycopg2, "connect") as connect:
                cursor = connect.return_value.cursor.return_value.__enter__.return_value
                cursor.fetchall.return_value = []
                for project_kind in ("bra", "bif"):
                    with self.subTest(project_kind=project_kind):
                        bundle = target.ProjectBundle(
                            project=target.ProjectData(
                                project_id="project", roi_circuit_id="c00", tlf_description="TLF",
                                contributor="someone", project_kind=project_kind),
                            local_circuits=target._load_circuits_csv(path, "project"),
                        )
                        target.classify_circuits(bundle, {"host": "local", "dbname": "test"})
                        target.validate(bundle)
                        self.assertEqual(list(sources.values()),
                                         [circuit.source_of_id for circuit in bundle.local_circuits])

    def test_reference_contributor_and_project_id_are_loaded(self):
        header = ["Reference ID", "Doc. Link", "BibTex link", "DOI", "BibTex",
                  "Litterature type", "Type", "Authors", "Title", "Journal names",
                  "Alternative URL", "Contributor", "Project ID"]
        rows = [
            ["ref1", "", "", "", "", "", "", "", "", "", "", "sheet-person", "sheet-project"],
            ["ref2", "", "", "", "", "", "", "", "", "", "", "", ""],
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "references.csv", [header, *rows])
            literatures = target._load_references_csv(path, "importer")

        self.assertEqual(
            [("importer", "sheet-person", "sheet-project"), ("importer", None, None)],
            [(lit.contributor, lit.sheet_contributor, lit.sheet_project_id)
             for lit in literatures],
        )
        self.assertIsNone(literatures[0].extra)

    def test_circuit_super_class_and_project_id_are_loaded(self):
        header = ["Circuit ID", "Source of ID", "Names", "DHBA: graph_order",
                  "Sub-Circuits", "Super Class", "Uniform", "Transmitter",
                  "Modulation Type", "Size", "Output Semantics (0)",
                  "Physiological Data", "Comments", "Contributor", "Project ID"]
        row = ["c1", "makeshift", "", "", "", "NCx; Junction", "", "", "", "", "",
               "", "", "someone", "sheet-project"]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_csv(directory, "circuits.csv", [header, row])
            circuits = target._load_circuits_csv(path, "project")

        self.assertEqual("NCx; Junction", circuits[0].super_class)
        self.assertEqual("sheet-project", circuits[0].sheet_project_id)
        self.assertIsNone(circuits[0].extra)

    def test_write_to_sql_stores_new_columns(self):
        bundle = target.ProjectBundle(
            project=target.ProjectData(
                project_id="project", roi_circuit_id="roi", tlf_description=None,
                contributor="someone"),
            nodes=[target.BRANode(
                node_id="R.root", project_id="project", node_role="Requirement",
                subnodes=["C.b", "C.a"], projected_circuits=["c2"],
                capability_mechanism="raw", implementation_of_uniform_circuit="impl",
                requirements_realization_by_interface="realization")],
            connections=[target.ConnectionData(
                sender_circuit_id="s", receiver_circuit_id="r",
                sheet_project_id="sheet-project")],
            local_circuits=[target.LocalCircuitData(
                circuit_id="c1", source_of_id="makeshift",
                super_class="NCx; Junction", sheet_project_id="circuit-project")],
            literatures=[target.LiteratureData(
                literature_id="ref1", contributor="importer",
                sheet_contributor="sheet-person", sheet_project_id="reference-project")],
        )
        cursor = MagicMock()
        cursor.fetchone.return_value = {
            "project_key": 1, "version": 1, "was_inserted": True, "connection_key": 7,
        }
        target.write_to_sql(cursor, bundle)

        statements = {
            sql.split("INSERT INTO ")[1].split()[0]: params
            for sql, params in (c.args for c in cursor.execute.call_args_list)
            if "INSERT INTO" in sql
        }
        node_params = statements["bradb_bra_nodes"]
        self.assertIn('["C.b", "C.a"]', node_params)
        self.assertIn('["c2"]', node_params)
        for value in ("raw", "impl", "realization"):
            self.assertIn(value, node_params)
        self.assertIn("sheet-project", statements["bradb_connections"])
        self.assertIn("NCx; Junction", statements["bradb_local_circuits"])
        self.assertIn("circuit-project", statements["bradb_local_circuits"])
        self.assertIn("sheet-person", statements["bradb_literature"])
        self.assertIn("reference-project", statements["bradb_literature"])


class TestFullCsvAuditHelpers(unittest.TestCase):
    """DB統合テストの全CSVセル監査で使う正規化と差分検出を検証する。"""

    def test_region_category_matches_v46_constraint_spelling(self):
        cases = {
            "ROI": "ROI",
            "inroi": "inROI",
            "input": "Input",
            "output": "Output",
            "input/output": "Input/Output",
            "outROI": "outROI",
            "(No description)": None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(expected, target._normalize_region_category(raw))

    def test_source_kind_preserves_citation_and_uppercases_ontology(self):
        self.assertEqual("[Amit, 1994]", db_test._source_kind("[Amit, 1994]"))
        self.assertEqual("DHBA", db_test._source_kind("dhba"))
        self.assertEqual("HOMBA", db_test._source_kind("Homba"))
        with self.assertRaisesRegex(ValueError, "必須項目"):
            db_test._source_kind("")
        with self.assertRaisesRegex(ValueError, "'unknown'"):
            db_test._source_kind("unknown")

    def test_connection_placeholder_is_normalized_to_null(self):
        self.assertIsNone(db_test._connection_value("(No description)", placeholder=True))
        self.assertEqual("=", db_test._connection_value("'=", relation=True))

    def test_edge_targets_support_csv_semicolon_lists(self):
        self.assertEqual(
            ["U.ITC-ex", "U.ITC-in"],
            db_test._edge_targets("U.ITC-ex;\nU.ITC-in;"),
        )

    def test_edge_comparison_reports_missing_and_extra_edges(self):
        failures = []
        db_test._compare_edges(
            failures,
            "SUBNODE",
            [("R.Root", "U.Expected", 1)],
            [("R.Root", "U.Unexpected", 1)],
        )
        self.assertEqual(2, len(failures))
        self.assertTrue(any("不足" in failure["reason"] for failure in failures))
        self.assertTrue(any("対応しない" in failure["reason"] for failure in failures))

    def baseline_result(self, **overrides):
        result = {
            "status": "FAIL",
            "actual_exit_code": 0,
            "expected_exit_code": 0,
            "expected_text_ok": True,
            "db_ok": True,
            "audit_ok": False,
            "audit_result": {"stats": {"failure_count": 3}},
        }
        result.update(overrides)
        return result

    def test_audit_failure_continues_when_user_answers_yes(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "baseline.log"
            log_path.touch()
            with patch("builtins.input", return_value="yes"):
                self.assertTrue(db_test.should_continue_after_audit_failure(
                    self.baseline_result(), log_path
                ))
            self.assertIn(
                "continue_after_audit_failure: True",
                log_path.read_text(encoding="utf-8"),
            )

    def test_audit_failure_defaults_to_not_continue(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "baseline.log"
            log_path.touch()
            with patch("builtins.input", return_value=""):
                self.assertFalse(db_test.should_continue_after_audit_failure(
                    self.baseline_result(), log_path
                ))

    def test_non_audit_failure_does_not_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "baseline.log"
            log_path.touch()
            with patch("builtins.input") as input_mock:
                self.assertFalse(db_test.should_continue_after_audit_failure(
                    self.baseline_result(actual_exit_code=1), log_path
                ))
            input_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
