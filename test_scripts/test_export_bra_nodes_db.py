"""export_bra_nodes.py を外部実行するBRA用DB統合テスト。

実行方法:
    source ../bra_db_profile.sh
    .venv_bra_db/bin/python test_scripts/test_export_bra_nodes_db.py --dbname bra_db_v4_6

認証情報を引数で指定する場合:
    .venv_bra_db/bin/python test_scripts/test_export_bra_nodes_db.py \
        --dbname bra_db_v4_6 --user USER --password PASSWORD

既存のCSVをDB接続なしで比較する場合:
    .venv_bra_db/bin/python test_scripts/test_export_bra_nodes_db.py \
        --import-dir ./import/bra --export-dir ./export/YT25ITcAssociativeMemory \
        --project-id YT25ITcAssociativeMemory
"""

import argparse
import csv
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation

import psycopg2
from psycopg2.extras import RealDictCursor


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import export_bra_nodes as exporter
import import_bra_project as importer


EXPORT_SCRIPT = ROOT / "export_bra_nodes.py"
FIXTURE_DIR = ROOT / "import" / "bra"
PROJECT_ID = "YT25ITcAssociativeMemory"
SUBTREE_ROOT = "R.Associative-memory"
FIXTURE_SHEETS = ("project", "references", "circuits", "connections", "frg")
BRA_SHEET_FILENAMES = {
    "project": "Project",
    "references": "References",
    "circuits": "Circuits",
    "connections": "Connections",
    "frg": "FRG",
}

BRA_SHEET_INPUT_HEADERS = {
    "references": [
        "DOI", "BibTex", "Litterature type", "Alternative URL",
        "Contributor", "Project ID",
    ],
    "circuits": [
        "Circuit ID", "Source of ID", "Names", "DHBA: graph_order",
        "Sub-Circuits", "Super Class", "Uniform", "Transmitter", "Modulation Type",
        "Size", "Output Semantics (0)", "Physiological Data", "Comments",
        "Contributor", "Project ID",
    ],
    "connections": [
        "Sender Circuit ID (sCID)", "sCID relation", "Notation of sCID in Literature",
        "Receiver Circuit ID (rCID)", "rCID relation", "Notation of rCID in Literature",
        "Size", "Comments", "Reference ID", "Taxon", "Measurement method",
        "Pointers on literature", "Pointers on figure", "In-depth literature",
        "Contributor", "Project ID",
    ],
    "frg": [
        "Node ID", "Subnodes", "Circuit ID", "Projected Circuits",
        "Capability&Mechanism", "Implementation of Uniform Circuit",
        "Requirements Realization by Interface", "Requirements", "Output Semantics",
        "Comments",
    ],
}

class IntegrationFailure(RuntimeError):
    """統合テストを開始できない場合のエラー。"""


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="BRA出力をDB統合テスト、または既存CSVの比較で検証する"
    )
    parser.add_argument("--import-dir", type=Path, help="比較元のインポートCSVディレクトリ")
    parser.add_argument("--export-dir", type=Path, help="比較先のbra_sheets CSVディレクトリ")
    parser.add_argument("--project-id", help="CSV比較対象のプロジェクトID")
    parser.add_argument("--project-kind", choices=("bra", "bif"),
                        help="CSV比較対象のプロジェクト種別（既定: bra）")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--dbname", default="bra_db_v4_5")
    parser.add_argument("--user", default=os.environ.get("BRA_DB_USER"))
    parser.add_argument("--password", default=os.environ.get("BRA_DB_PASSWORD"))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=ROOT / "test_logs" / "export_bra_nodes",
    )
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(argv)
    file_args = (args.import_dir, args.export_dir, args.project_id)
    if any(arg is not None for arg in (*file_args, args.project_kind)) and not all(file_args):
        parser.error("CSV比較には --import-dir、--export-dir、--project-id が必要です")
    return args


def db_config(args):
    return {
        "host": args.host,
        "port": args.port,
        "dbname": args.dbname,
        "user": args.user,
        "password": args.password,
    }


def redact_command(command):
    redacted = list(command)
    if "--password" in redacted:
        index = redacted.index("--password")
        if index + 1 < len(redacted):
            redacted[index + 1] = "********"
    return redacted


def command_text(command):
    return " ".join(subprocess.list2cmdline([part]) for part in command)


def format_result_text(result):
    return json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            return [
                [cell.replace("\r\n", "\n").replace("\r", "\n") for cell in row]
                for row in reader
            ]
        except (csv.Error, UnicodeDecodeError) as exc:
            raise IntegrationFailure(f"CSVを読み込めません: {path}:{reader.line_num}: {exc}") from exc


def read_dict_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def compare_values(expected, actual, path=""):
    """JSON互換値を順序込みで比較し、全差分を返す。"""
    differences = []
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}" if path else str(key)
            if key not in expected:
                differences.append({"path": child, "expected": None, "actual": actual[key]})
            elif key not in actual:
                differences.append({"path": child, "expected": expected[key], "actual": None})
            else:
                differences.extend(compare_values(expected[key], actual[key], child))
        return differences
    if isinstance(expected, list) and isinstance(actual, list):
        for index in range(max(len(expected), len(actual))):
            child = f"{path}[{index}]"
            if index >= len(expected):
                differences.append({"path": child, "expected": None, "actual": actual[index]})
            elif index >= len(actual):
                differences.append({"path": child, "expected": expected[index], "actual": None})
            else:
                differences.extend(compare_values(expected[index], actual[index], child))
        return differences
    if expected != actual:
        differences.append({"path": path, "expected": expected, "actual": actual})
    return differences


def normalize_bra_sheet_value(sheet, field, value, *, source=False):
    value = value.strip()
    if sheet == "circuits" and field == "Source of ID":
        return importer._normalize_source_of_id(value) if source else value
    if sheet == "connections" and field == "Taxon":
        return importer._blank_if_placeholder(value, keep_no_description=True) or ""
    if sheet == "circuits" and field == "Uniform":
        return "1" if value.lower() in ("1", "1.0", "true", "yes") else "0"
    if sheet == "circuits" and field == "DHBA: graph_order":
        try:
            return Decimal(value) if value else None
        except InvalidOperation:
            return None if source else value
    if (sheet, field) in {
        ("circuits", "Sub-Circuits"), ("frg", "Subnodes"), ("frg", "Projected Circuits")
    }:
        values = importer._split_enumerated(value)
        return sorted(values) if field == "Projected Circuits" else values
    if sheet == "frg" and field == "Capability&Mechanism":
        return importer._split_capability_mechanism(value)
    if sheet == "connections" and field in ("sCID relation", "rCID relation"):
        return importer._normalize_relation(value)
    if (sheet, field) in {
        ("references", "DOI"), ("references", "Litterature type"),
        ("references", "Alternative URL"), ("circuits", "Transmitter"),
        ("circuits", "Modulation Type"), ("circuits", "Size"),
        ("circuits", "Output Semantics (0)"), ("circuits", "Physiological Data"),
        ("circuits", "Comments"), ("connections", "Notation of sCID in Literature"),
        ("connections", "Notation of rCID in Literature"), ("connections", "Size"),
        ("connections", "Reference ID"),
        ("connections", "In-depth literature"),
    }:
        return importer._blank_if_placeholder(value) or ""
    return value


def compare_bra_sheets(expected_dir, actual_dir, project_id=PROJECT_ID, *, project_kind="bra"):
    """原本の入力列と出力を比較し、数式列・元値を復元できない項目を除外する。"""
    project_path = expected_dir / f"{project_id}_Project.csv"
    project_rows = read_csv(project_path)
    if not project_rows or not any(cell.strip() for cell in project_rows[0]):
        raise IntegrationFailure(f"入力CSVにヘッダーがありません: {project_path}")
    meta = importer._load_project_meta_csv(project_path)
    actual_prefix = exporter._safe_name(project_id)
    differences = []
    stats = {"sheets": 0, "cells": 0, "skipped_unrecoverable_cells": 0,
             "difference_count": 0}
    for sheet in FIXTURE_SHEETS:
        suffix = BRA_SHEET_FILENAMES[sheet]
        expected_path = expected_dir / f"{project_id}_{suffix}.csv"
        actual_path = actual_dir / f"{actual_prefix}_{suffix}.csv"
        if sheet == "frg" and project_kind == "bif":
            if actual_path.exists():
                differences.append({
                    "sheet": sheet, "row": 0, "column": 0,
                    "expected": None, "actual": str(actual_path),
                    "reason": "BIFではFRGを出力しません",
                })
            continue
        expected = project_rows if sheet == "project" else read_csv(expected_path)
        if not expected or not any(cell.strip() for cell in expected[0]):
            raise IntegrationFailure(f"入力CSVにヘッダーがありません: {expected_path}")
        if not actual_path.is_file():
            differences.append({
                "sheet": sheet, "row": 0, "column": 0,
                "expected": str(actual_path), "actual": None,
                "reason": "出力ファイルがありません",
            })
            continue
        if sheet != "project":
            expected = expected[:getattr(meta, f"{sheet}_review_endline")]
            indices = exporter._sheet_input_indices(sheet, {"columns": expected[0]})
            selected = []
            if sheet == "references":
                reference_id = next(
                    (i for i, name in enumerate(expected[0])
                     if name.strip().casefold() == "reference id"),
                    None,
                )
                if reference_id is None:
                    raise IntegrationFailure(f"Reference IDヘッダーがありません: {expected_path}")
            else:
                key_columns = (0, 3) if sheet == "connections" else (0,)
                missing_keys = [BRA_SHEET_INPUT_HEADERS[sheet][i]
                                for i in key_columns if indices[i] is None]
                if missing_keys:
                    raise IntegrationFailure(
                        f"行の識別に必要なヘッダーがありません: {expected_path}: "
                        + ", ".join(missing_keys)
                    )
            for row in expected[1:]:
                values = [row[i] if i is not None and i < len(row) else ""
                          for i in indices]
                if sheet == "references":
                    include = reference_id < len(row) and row[reference_id].strip()
                elif sheet == "connections":
                    include = values[0].strip() and values[3].strip()
                else:
                    include = values[0].strip()
                if include:
                    selected.append(values)
            expected = [BRA_SHEET_INPUT_HEADERS[sheet], *selected]
        actual = read_csv(actual_path)
        stats["sheets"] += 1
        for row_index in range(max(len(expected), len(actual))):
            expected_row = expected[row_index] if row_index < len(expected) else []
            actual_row = actual[row_index] if row_index < len(actual) else []
            if not (expected_row or actual_row) and row_index >= min(len(expected), len(actual)):
                differences.append({
                    "sheet": sheet, "row": row_index + 1, "column": 0,
                    "expected": [] if row_index < len(expected) else None,
                    "actual": [] if row_index < len(actual) else None,
                    "reason": "空行の有無が異なります",
                })
            for column_index in range(max(len(expected_row), len(actual_row))):
                expected_cell = expected_row[column_index] if column_index < len(expected_row) else None
                actual_cell = actual_row[column_index] if column_index < len(actual_row) else None
                stats["cells"] += 1
                header = expected[0][column_index] if (
                    expected and column_index < len(expected[0])
                ) else ""
                if sheet != "project" and row_index > 0 and expected_cell is not None \
                        and actual_cell is not None:
                    # 空欄の Contributor は取り込み実行者で補われるため元に戻せない
                    if sheet in ("circuits", "connections") \
                            and header == "Contributor" and not expected_cell.strip():
                        stats["skipped_unrecoverable_cells"] += 1
                        continue
                    if column_index < len(indices) and indices[column_index] is None:
                        expected_value, actual_value = expected_cell, actual_cell
                    else:
                        expected_value = normalize_bra_sheet_value(
                            sheet, header, expected_cell, source=True
                        )
                        actual_value = normalize_bra_sheet_value(sheet, header, actual_cell)
                else:
                    expected_value, actual_value = expected_cell, actual_cell
                if expected_value != actual_value:
                    differences.append({
                        "sheet": sheet,
                        "row": row_index + 1,
                        "column": column_index + 1,
                        "header": header,
                        "expected": expected_cell,
                        "actual": actual_cell,
                    })
    stats["difference_count"] = len(differences)
    counts_by_sheet = dict.fromkeys(FIXTURE_SHEETS, 0)
    for difference in differences:
        counts_by_sheet[difference["sheet"]] += 1
    stats["difference_count_by_sheet"] = counts_by_sheet
    return not differences, {"stats": stats, "differences": differences}


def _age_value(value):
    if value is None:
        return None
    text = str(value)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text.strip('"')


def fetch_expectations(args):
    with psycopg2.connect(**db_config(args)) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SET search_path = ag_catalog, "$user", public')
            cursor.execute(
                """
                SELECT p.project_key, p.project_id, p.project_kind, p.roi_label,
                       p.tlf_description, p.sheet_headers, p.sheet_meta
                FROM bradb_projects p WHERE p.project_id = %s
                """,
                (PROJECT_ID,),
            )
            project = cursor.fetchone()
            if project is None:
                raise IntegrationFailure(
                    f"project_id={PROJECT_ID} が未投入です。先にimport統合テストを実行してください"
                )
            project = dict(project)
            project_key = project["project_key"]
            cursor.execute(
                """
                SELECT n.node_id, p.project_id, n.node_role, n.capability,
                       n.requirements, n.circuit_id
                FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
                WHERE p.project_key = %s
                ORDER BY n.source_row_no NULLS LAST, n.node_id
                """,
                (project_key,),
            )
            nodes = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT sender_circuit_id, receiver_circuit_id, connection_key
                FROM bradb_connections WHERE project_key = %s
                ORDER BY source_row_no NULLS LAST, connection_key
                """,
                (project_key,),
            )
            connections = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT circuit_id FROM bradb_local_circuits
                WHERE origin_project_key = %s ORDER BY circuit_id
                """,
                (project_key,),
            )
            owned_circuits = [row["circuit_id"] for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT g.graphid, n.oid
                FROM ag_catalog.ag_graph g
                LEFT JOIN pg_namespace n ON n.nspname = g.namespace::text
                WHERE g.name = 'bradb_graph'
                """
            )
            graph_oids = cursor.fetchone()
            if graph_oids is None or graph_oids["graphid"] != graph_oids["oid"]:
                raise IntegrationFailure("Apache AGE bradb_graph のカタログが不整合です")
            literal = PROJECT_ID.replace("\\", "\\\\").replace("'", "\\'")
            cursor.execute(f"""
                SELECT * FROM cypher('bradb_graph', $$
                    MATCH (a:BRANode {{project_id: '{literal}'}})-[e]->(b)
                    RETURN label(e), a.node_id, b.node_id, b.circuit_id
                $$) AS (edge_type agtype, from_id agtype, to_node agtype, to_circuit agtype)
            """)
            edges = []
            for row in cursor.fetchall():
                edges.append((
                    _age_value(row["edge_type"]),
                    _age_value(row["from_id"]),
                    _age_value(row["to_node"]) or _age_value(row["to_circuit"]),
                ))
            root_literal = SUBTREE_ROOT.replace("'", "\\'")
            cursor.execute(f"""
                SELECT * FROM cypher('bradb_graph', $$
                    MATCH (root:BRANode {{project_id: '{literal}', node_id: '{root_literal}'}})
                    OPTIONAL MATCH (root)-[:SUBNODE*0..]->(n:BRANode)
                    RETURN n.node_id
                $$) AS (node_id agtype)
            """)
            subtree_ids = {
                _age_value(row["node_id"]) for row in cursor.fetchall()
                if _age_value(row["node_id"])
            }
    if not nodes:
        raise IntegrationFailure(f"project_id={PROJECT_ID} にBRANodeがありません")
    return {
        "project": project,
        "nodes": nodes,
        "node_ids": {row["node_id"] for row in nodes},
        "roles": {role: {row["node_id"] for row in nodes if row["node_role"] == role}
                  for role in ("Requirement", "Capability", "Uniform", "Assembly")},
        "connections": connections,
        "connection_pairs": {
            (row["sender_circuit_id"], row["receiver_circuit_id"])
            for row in connections
        },
        "owned_circuits": set(owned_circuits),
        "export_circuit_ids": {
            edge[2] for edge in edges
            if edge[0] in {"MAPS_TO_BIF", "MAPS_TO_LOCAL"} and edge[2]
        },
        "edges": set(edges),
        "subtree_ids": subtree_ids,
    }


def preflight(args):
    if not args.user or not args.password:
        raise IntegrationFailure(
            "DB認証情報がありません。BRA_DB_USER/BRA_DB_PASSWORDを設定するか、"
            "--user/--passwordを指定してください"
        )
    if not EXPORT_SCRIPT.is_file():
        raise IntegrationFailure(f"エクスポートスクリプトがありません: {EXPORT_SCRIPT}")
    python_path = shutil.which(args.python)
    if python_path is None:
        raise IntegrationFailure(f"Python実行ファイルが見つかりません: {args.python}")
    for sheet in FIXTURE_SHEETS:
        path = FIXTURE_DIR / f"{PROJECT_ID}_{BRA_SHEET_FILENAMES[sheet]}.csv"
        if not path.is_file():
            raise IntegrationFailure(f"比較用CSVがありません: {path}")
    try:
        expected = fetch_expectations(args)
    except IntegrationFailure:
        raise
    except Exception as exc:
        raise IntegrationFailure(f"DB事前検査に失敗しました: {exc}") from exc
    return python_path, expected


def base_command(args, python_path, out_dir):
    return [
        python_path,
        str(EXPORT_SCRIPT),
        "--out", str(out_dir),
        "--host", args.host,
        "--port", str(args.port),
        "--dbname", args.dbname,
        "--user", args.user,
        "--password", args.password,
    ]


def check_completeness(path, expected, scope="project"):
    if not path.is_file():
        return False, {"error": f"完備性ファイルがありません: {path}"}
    report = json.loads(path.read_text(encoding="utf-8"))
    differences = {}
    expected_values = {
        "project_id": PROJECT_ID,
        "project_kind": "bra",
        "scope": scope,
        "node_count_exported": len(expected["nodes"]) if scope == "project" else len(expected["subtree_ids"]),
        "projects_edge_count": len(expected["connections"]) if scope == "project" else 0,
    }
    for key, value in expected_values.items():
        if report.get(key) != value:
            differences[key] = {"expected": value, "actual": report.get(key)}
    if scope == "project" and report.get("node_count_match") is not True:
        differences["node_count_match"] = {"expected": True, "actual": report.get("node_count_match")}
    return not differences, {"report": report, "differences": differences}


def _validate_list_project_rows(rows, expected):
    row = next((item for item in rows if item.get("project_id") == PROJECT_ID), None)
    ok = row is not None and row.get("project_kind") == "bra" and int(row.get("node_count", -1)) == len(expected["nodes"])
    return ok, {"target": row, "expected_node_count": len(expected["nodes"])}


def validate_list_projects_csv(out_dir, expected):
    path = out_dir / "list_projects.csv"
    if not path.is_file():
        return False, {"error": "list_projects.csvがありません"}
    return _validate_list_project_rows(read_dict_csv(path), expected)


def validate_list_projects_json(out_dir, expected):
    path = out_dir / "list_projects.json"
    if not path.is_file():
        return False, {"error": "list_projects.jsonがありません"}
    rows = json.loads(path.read_text(encoding="utf-8"))
    return _validate_list_project_rows(rows, expected)


def _validate_node_rows(rows, expected_ids, expected):
    actual_ids = {row["node_id"] for row in rows}
    differences = {
        "missing": sorted(expected_ids - actual_ids),
        "extra": sorted(actual_ids - expected_ids),
    }
    db_by_id = {row["node_id"]: row for row in expected["nodes"]}
    attribute_differences = []
    for row in rows:
        db_row = db_by_id.get(row["node_id"])
        if db_row and row["node_role"] != db_row["node_role"]:
            attribute_differences.append({
                "node_id": row["node_id"],
                "expected_role": db_row["node_role"],
                "actual_role": row["node_role"],
            })
    differences["attributes"] = attribute_differences
    return not any(differences.values()), differences


def validate_node_list_csv(out_dir, expected_ids, expected):
    path = out_dir / "list_nodes.csv"
    if not path.is_file():
        return False, {"error": "list_nodes.csvがありません"}
    return _validate_node_rows(read_dict_csv(path), expected_ids, expected)


def validate_node_list_json(out_dir, expected_ids, expected):
    path = out_dir / "list_nodes.json"
    if not path.is_file():
        return False, {"error": "list_nodes.jsonがありません"}
    rows = json.loads(path.read_text(encoding="utf-8"))
    return _validate_node_rows(rows, expected_ids, expected)


def validate_csv_export(out_dir, expected):
    prefix = out_dir / PROJECT_ID
    required = [
        Path(f"{prefix}_nodes.csv"), Path(f"{prefix}_edges.csv"),
        Path(f"{prefix}_circuits.csv"), Path(f"{prefix}_connections.csv"),
        Path(f"{prefix}_completeness.json"),
    ]
    missing_files = [str(path.name) for path in required if not path.is_file()]
    if missing_files:
        return False, {"missing_files": missing_files}
    nodes = read_dict_csv(required[0])
    edges = read_dict_csv(required[1])
    circuits = read_dict_csv(required[2])
    connections = read_dict_csv(required[3])
    actual_node_ids = {row["node_id"] for row in nodes}
    actual_edges = {(row["edge_type"], row["from"], row["to"]) for row in edges}
    actual_circuit_ids = {row["circuit_id"] for row in circuits}
    actual_pairs = {(row["from"], row["to"]) for row in connections}
    report_ok, report_result = check_completeness(required[4], expected)
    result = {
        "node_missing": sorted(expected["node_ids"] - actual_node_ids),
        "node_extra": sorted(actual_node_ids - expected["node_ids"]),
        "edge_missing": sorted(expected["edges"] - actual_edges),
        "edge_extra": sorted(actual_edges - expected["edges"]),
        "circuit_missing": sorted(expected["export_circuit_ids"] - actual_circuit_ids),
        "circuit_extra": sorted(actual_circuit_ids - expected["export_circuit_ids"]),
        "connection_missing": sorted(expected["connection_pairs"] - actual_pairs),
        "connection_extra": sorted(actual_pairs - expected["connection_pairs"]),
        "completeness": report_result,
    }
    ok = report_ok and not any(result[key] for key in result if key != "completeness")
    return ok, result


def validate_json_export(out_dir, expected):
    export_path = out_dir / f"{PROJECT_ID}_export.json"
    report_path = out_dir / f"{PROJECT_ID}_completeness.json"
    if not export_path.is_file():
        return False, {"error": f"{export_path.name}がありません"}
    data = json.loads(export_path.read_text(encoding="utf-8"))
    node_ids = {row["node_id"] for row in data.get("nodes", [])}
    edges = {(row["edge_type"], row["from"], row["to"]) for row in data.get("edges", [])}
    circuit_ids = {row["circuit_id"] for row in data.get("circuits", [])}
    pairs = {(row["from"], row["to"]) for row in data.get("connections", [])}
    report_ok, report_result = check_completeness(report_path, expected)
    result = {
        "node_missing": sorted(expected["node_ids"] - node_ids),
        "node_extra": sorted(node_ids - expected["node_ids"]),
        "edge_missing": sorted(expected["edges"] - edges),
        "edge_extra": sorted(edges - expected["edges"]),
        "circuit_missing": sorted(expected["export_circuit_ids"] - circuit_ids),
        "circuit_extra": sorted(circuit_ids - expected["export_circuit_ids"]),
        "connection_missing": sorted(expected["connection_pairs"] - pairs),
        "connection_extra": sorted(pairs - expected["connection_pairs"]),
        "completeness": report_result,
    }
    ok = report_ok and not any(result[key] for key in result if key != "completeness")
    return ok, result


def _validate_subtree_data(node_ids, from_ids, connections_count, report_path, expected):
    report_ok, report_result = check_completeness(report_path, expected, scope="subtree")
    result = {
        "node_missing": sorted(expected["subtree_ids"] - node_ids),
        "node_extra": sorted(node_ids - expected["subtree_ids"]),
        "edge_from_outside": sorted(from_ids - expected["subtree_ids"]),
        "connections_count": connections_count,
        "completeness": report_result,
    }
    ok = report_ok and not result["node_missing"] and not result["node_extra"] \
        and not result["edge_from_outside"] and result["connections_count"] == 0
    return ok, result


def validate_subtree_csv(out_dir, expected):
    tag = f"{PROJECT_ID}__{SUBTREE_ROOT}"
    nodes_path = out_dir / f"{tag}_nodes.csv"
    edges_path = out_dir / f"{tag}_edges.csv"
    connections_path = out_dir / f"{tag}_connections.csv"
    report_path = out_dir / f"{tag}_completeness.json"
    missing = [
        path.name for path in (nodes_path, edges_path, report_path)
        if not path.is_file()
    ]
    if missing:
        return False, {"missing_files": missing}
    nodes = read_dict_csv(nodes_path)
    edges = read_dict_csv(edges_path)
    connections_count = len(read_dict_csv(connections_path)) \
        if connections_path.is_file() else 0
    return _validate_subtree_data(
        {row["node_id"] for row in nodes},
        {row["from"] for row in edges},
        connections_count,
        report_path,
        expected,
    )


def validate_subtree_json(out_dir, expected):
    tag = f"{PROJECT_ID}__{SUBTREE_ROOT}"
    export_path = out_dir / f"{tag}_export.json"
    report_path = out_dir / f"{tag}_completeness.json"
    if not export_path.is_file():
        return False, {"error": f"{export_path.name}がありません"}
    data = json.loads(export_path.read_text(encoding="utf-8"))
    node_ids = {row["node_id"] for row in data.get("nodes", [])}
    from_ids = {row["from"] for row in data.get("edges", [])}
    return _validate_subtree_data(
        node_ids,
        from_ids,
        len(data.get("connections", [])),
        report_path,
        expected,
    )


def validate_verify_only(out_dir, expected):
    files = [path.name for path in out_dir.iterdir()] if out_dir.exists() else []
    return not files, {"unexpected_files": files, "expected_nodes": len(expected["nodes"])}


def validate_bra_sheets(out_dir, expected):
    del expected
    actual_dir = out_dir / PROJECT_ID
    return compare_bra_sheets(FIXTURE_DIR, actual_dir)


def validate_no_outputs(out_dir, expected):
    del expected
    files = [str(path.relative_to(out_dir)) for path in out_dir.rglob("*") if path.is_file()]
    return not files, {"unexpected_files": files}


def run_case(args, run_dir, expected, number, name, command, expected_exit=0,
             expected_text=None, validator=None):
    out_dir = run_dir / f"{number:02d}_{name}"
    out_dir.mkdir(parents=True, exist_ok=False)
    log_path = run_dir / f"{number:02d}_{name}.log"
    started = datetime.now().astimezone()
    start = time.monotonic()
    return_code = None
    timed_out = False
    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"case: {name}\nstarted_at: {started.isoformat()}\n")
        log.write(f"cwd: {ROOT}\nexpected_exit_code: {expected_exit}\n")
        log.write(f"command: {command_text(redact_command(command))}\n")
        log.write("\n===== process output =====\n")
        log.flush()
        try:
            completed = subprocess.run(
                command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                text=True, timeout=args.timeout, check=False,
            )
            return_code = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            log.write(f"\nTIMEOUT: {args.timeout}秒を超えました\n")
    output = log_path.read_text(encoding="utf-8")
    exit_ok = not timed_out and return_code == expected_exit
    text_ok = expected_text is None or expected_text in output
    validation_ok = True
    validation = None
    if validator is not None and exit_ok and text_ok:
        try:
            validation_ok, validation = validator(out_dir, expected)
        except Exception as exc:
            validation_ok = False
            validation = {"error": f"生成物検証失敗: {exc}"}
    passed = exit_ok and text_ok and validation_ok
    duration = round(time.monotonic() - start, 3)
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n===== test result =====\n")
        log.write(f"actual_exit_code: {return_code}\nexit_code_ok: {exit_ok}\n")
        log.write(f"expected_text: {expected_text!r}\nexpected_text_ok: {text_ok}\n")
        log.write(f"validation_ok: {validation_ok}\n")
        if validation is not None:
            log.write("validation: " + json.dumps(validation, ensure_ascii=False, default=str) + "\n")
        log.write(f"duration_seconds: {duration}\nstatus: {'PASS' if passed else 'FAIL'}\n")
    return {
        "name": name,
        "status": "PASS" if passed else "FAIL",
        "expected_exit_code": expected_exit,
        "actual_exit_code": return_code,
        "expected_text_ok": text_ok,
        "validation_ok": validation_ok,
        "validation": validation,
        "duration_seconds": duration,
        "log": log_path.name,
        "output_dir": out_dir.name,
    }


def run_csv_and_json_case(
    args, run_dir, expected, number, python_path, name, switches,
    validators, expected_text,
):
    out_dir = run_dir / f"{number:02d}_{name}"
    out_dir.mkdir(parents=True, exist_ok=False)
    log_path = run_dir / f"{number:02d}_{name}.log"
    started = datetime.now().astimezone()
    start = time.monotonic()
    format_results = {}

    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"case: {name}\nstarted_at: {started.isoformat()}\n")
        log.write(f"cwd: {ROOT}\nformats: csv, json\n")
        for format_name, validator in validators:
            format_out = out_dir / format_name
            command = [
                *base_command(args, python_path, format_out),
                *switches,
                "--format", format_name,
            ]
            log.write(f"\n===== {format_name} command =====\n")
            log.write(f"command: {command_text(redact_command(command))}\n")
            log.write(f"\n===== {format_name} process output =====\n")
            log.flush()
            timed_out = False
            return_code = None
            try:
                completed = subprocess.run(
                    command,
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=args.timeout,
                    check=False,
                )
                return_code = completed.returncode
                process_output = completed.stdout or ""
                log.write(process_output)
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                process_output = exc.stdout or ""
                if isinstance(process_output, bytes):
                    process_output = process_output.decode(errors="replace")
                log.write(process_output)
                log.write(f"\nTIMEOUT: {args.timeout}秒を超えました\n")

            exit_ok = not timed_out and return_code == 0
            text_ok = expected_text in process_output
            validation_ok = True
            validation = None
            if exit_ok and text_ok:
                try:
                    validation_ok, validation = validator(format_out, expected)
                except Exception as exc:
                    validation_ok = False
                    validation = {"error": f"生成物検証失敗: {exc}"}
            passed = exit_ok and text_ok and validation_ok
            format_results[format_name] = {
                "status": "PASS" if passed else "FAIL",
                "actual_exit_code": return_code,
                "exit_code_ok": exit_ok,
                "expected_text_ok": text_ok,
                "validation_ok": validation_ok,
                "validation": validation,
                "output_dir": str(format_out.relative_to(run_dir)),
            }
            log.write(f"\n===== {format_name} result =====\n")
            log.write(format_result_text(format_results[format_name]))

    passed = all(result["status"] == "PASS" for result in format_results.values())
    duration = round(time.monotonic() - start, 3)
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n===== combined test result =====\n")
        log.write(f"duration_seconds: {duration}\n")
        log.write(f"status: {'PASS' if passed else 'FAIL'}\n")
    return {
        "name": name,
        "status": "PASS" if passed else "FAIL",
        "formats": format_results,
        "duration_seconds": duration,
        "log": log_path.name,
        "output_dir": out_dir.name,
    }


def main(argv=None):
    args = parse_args(argv)
    if args.import_dir is not None:
        logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s", force=True)
        try:
            ok, result = compare_bra_sheets(
                args.import_dir, args.export_dir, args.project_id,
                project_kind=args.project_kind or "bra",
            )
        except (IntegrationFailure, OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        print(format_result_text({"status": "PASS" if ok else "FAIL", **result}), end="")
        return 0 if ok else 1
    try:
        python_path, expected = preflight(args)
    except IntegrationFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    run_dir = args.log_dir.resolve() / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=False)
    print(f"対象DB: {args.host}:{args.port}/{args.dbname}")
    print(f"対象project_id: {PROJECT_ID}")
    print(f"ログ: {run_dir}")

    results = []

    def execute(number, name, switches, **kwargs):
        out_dir = run_dir / f"{number:02d}_{name}"
        command = [*base_command(args, python_path, out_dir), *switches]
        result = run_case(
            args, run_dir, expected, number, name, command, **kwargs
        )
        results.append(result)

    execute(1, "help", ["--help"], expected_text="--format {csv,json,bra_sheets}")
    results.append(run_csv_and_json_case(
        args, run_dir, expected, 2, python_path,
        "list_projects_csv_and_json",
        ["--list", "projects"],
        (
            ("csv", validate_list_projects_csv),
            ("json", validate_list_projects_json),
        ),
        "Project一覧",
    ))
    results.append(run_csv_and_json_case(
        args, run_dir, expected, 3, python_path,
        "list_nodes_csv_and_json",
        ["--list", "nodes", "--project_id", PROJECT_ID],
        (
            ("csv", lambda out, exp: validate_node_list_csv(
                out, exp["node_ids"], exp
            )),
            ("json", lambda out, exp: validate_node_list_json(
                out, exp["node_ids"], exp
            )),
        ),
        "ノード一覧",
    ))
    results.append(run_csv_and_json_case(
        args, run_dir, expected, 4, python_path,
        "list_nodes_requirement_csv_and_json",
        [
            "--list", "nodes",
            "--project_id", PROJECT_ID,
            "--role", "Requirement",
        ],
        (
            ("csv", lambda out, exp: validate_node_list_csv(
                out, exp["roles"]["Requirement"], exp
            )),
            ("json", lambda out, exp: validate_node_list_json(
                out, exp["roles"]["Requirement"], exp
            )),
        ),
        "ノード一覧",
    ))
    results.append(run_csv_and_json_case(
        args, run_dir, expected, 5, python_path,
        "export_csv_and_json",
        ["--project_id", PROJECT_ID],
        (
            ("csv", validate_csv_export),
            ("json", validate_json_export),
        ),
        "完備性レポート",
    ))
    results.append(run_csv_and_json_case(
        args, run_dir, expected, 6, python_path,
        "export_subtree_csv_and_json",
        ["--project_id", PROJECT_ID, "--subtree_root", SUBTREE_ROOT],
        (
            ("csv", validate_subtree_csv),
            ("json", validate_subtree_json),
        ),
        "scope=subtree",
    ))
    execute(7, "verify_only", ["--project_id", PROJECT_ID, "--verify_only"],
            expected_text="完備性レポート", validator=validate_verify_only)
    execute(8, "bra_sheets_roundtrip", ["--project_id", PROJECT_ID,
            "--format", "bra_sheets"], expected_text="BRAシート再構成",
            validator=validate_bra_sheets)
    execute(9, "invalid_subtree", ["--project_id", PROJECT_ID,
            "--subtree_root", "NONEXISTENT_NODE"],
            expected_text="subtree起点が見つかりません", validator=validate_no_outputs)
    execute(10, "subtree_without_project", ["--subtree_root", SUBTREE_ROOT],
            expected_exit=2, expected_text="--subtree_root は --project_id と併用してください",
            validator=validate_no_outputs)
    execute(11, "missing_selector", [], expected_exit=2,
            expected_text="エクスポートは --project_id / --all / --subtree_root",
            validator=validate_no_outputs)

    summary = {
        "started_at": datetime.now().astimezone().isoformat(),
        "database": {
            "host": args.host, "port": args.port,
            "dbname": args.dbname, "user": args.user,
        },
        "project_id": PROJECT_ID,
        "results": results,
        "passed": sum(result["status"] == "PASS" for result in results),
        "failed": sum(result["status"] == "FAIL" for result in results),
    }
    summary_path = run_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print("\n結果:")
    for result in results:
        print(f"  {result['status']:4}  {result['name']:<28} {result['log']}")
    print(f"合計: PASS={summary['passed']} FAIL={summary['failed']}")
    print(f"サマリー: {summary_path}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
