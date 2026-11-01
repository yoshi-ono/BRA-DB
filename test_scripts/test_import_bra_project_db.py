"""import_bra_project.py を外部実行するBRA用DB統合テスト。

このテストは指定したDBの YT25ITcAssociativeMemory を置換する。
実行例:
    source ../bra_db_profile.sh
    python3 test_import_bra_project_db.py --dbname bra_db_v4_5
"""

import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime

import psycopg2
from psycopg2.extras import RealDictCursor


ROOT = Path(__file__).resolve().parent
IMPORT_SCRIPT = ROOT / "import_bra_project.py"
FIXTURE_DIR = ROOT / "import"
PROJECT_ID = "YT25ITcAssociativeMemory"
ROI_CIRCUIT_ID = "ROI_of_YT25ITcAssociativeMemory"
CONTRIBUTOR = "Yoshimasa Tawatsuji"
TLF = "Associative memory test import"
FIXTURE_SUFFIXES = (
    "Project.csv",
    "References.csv",
    "Circuits.csv",
    "Connections.csv",
    "FRG.csv",
)


class IntegrationFailure(RuntimeError):
    """統合テストを開始または継続できない場合のエラー。"""


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "import_bra_project.pyを外部実行し、bra_db_v4_5でBRA取り込みを検証する"
        )
    )
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--dbname", default="bra_db_v4_5")
    parser.add_argument("--user", default=os.environ.get("BRA_DB_USER"))
    parser.add_argument("--password", default=os.environ.get("BRA_DB_PASSWORD"))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=ROOT / "test_logs" / "import_bra_project",
    )
    parser.add_argument("--timeout", type=int, default=300)
    return parser.parse_args()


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


def preflight(args):
    if not args.user or not args.password:
        raise IntegrationFailure(
            "DB認証情報がありません。BRA_DB_USER/BRA_DB_PASSWORDを設定するか、"
            "--user/--passwordを指定してください"
        )
    if not IMPORT_SCRIPT.is_file():
        raise IntegrationFailure(f"インポートスクリプトがありません: {IMPORT_SCRIPT}")
    python_path = shutil.which(args.python)
    if python_path is None:
        raise IntegrationFailure(f"Python実行ファイルが見つかりません: {args.python}")
    missing = [
        FIXTURE_DIR / f"{PROJECT_ID}_{suffix}"
        for suffix in FIXTURE_SUFFIXES
        if not (FIXTURE_DIR / f"{PROJECT_ID}_{suffix}").is_file()
    ]
    if missing:
        raise IntegrationFailure(
            "BRAテストデータが不足しています: " + ", ".join(map(str, missing))
        )

    required_columns = {
        "project_kind",
        "roi_label",
        "tlf_label",
        "cobrac_generated",
        "cultivate_source",
    }
    try:
        with psycopg2.connect(**db_config(args)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'bradb_projects'
                    """
                )
                columns = {row[0] for row in cursor.fetchall()}
                cursor.execute("SELECT to_regclass('public.bradb_connections')")
                connections_table = cursor.fetchone()[0]
                cursor.execute(
                    """
                    SELECT g.graphid, n.oid
                    FROM ag_catalog.ag_graph g
                    LEFT JOIN pg_namespace n ON n.nspname = g.namespace::text
                    WHERE g.name = 'bradb_graph'
                    """
                )
                graph_oids = cursor.fetchone()
    except Exception as exc:
        raise IntegrationFailure(
            f"DB事前接続に失敗しました: {args.host}:{args.port}/{args.dbname}: {exc}"
        ) from exc

    missing_columns = sorted(required_columns - columns)
    if missing_columns or connections_table is None:
        details = []
        if missing_columns:
            details.append("bradb_projects不足列=" + ",".join(missing_columns))
        if connections_table is None:
            details.append("bradb_connectionsが存在しない")
        raise IntegrationFailure("DBスキーマが統合テスト要件を満たしません: " + "; ".join(details))
    if graph_oids is None:
        raise IntegrationFailure(
            "Apache AGEグラフ bradb_graph がありません。DDLのcreate_graphを適用してください"
        )
    graph_id, namespace_oid = graph_oids
    if namespace_oid is None or graph_id != namespace_oid:
        raise IntegrationFailure(
            "Apache AGEカタログが不整合です: "
            f"ag_graph.graphid={graph_id}, bradb_graph schema OID={namespace_oid}。"
            "DB管理者権限でAGEグラフカタログを修復してから再実行してください"
        )

    return python_path


def verify_history_triggers(args):
    """v4.6tr履歴トリガーをSAVEPOINT内で検証し、DBを変更せず終了する。"""
    suffix = uuid.uuid4().hex[:12]
    update_project_id = f"HISTORY_UPDATE_{suffix}"
    delete_project_id = f"HISTORY_DELETE_{suffix}"
    try:
        with psycopg2.connect(**db_config(args)) as connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SAVEPOINT verify_node_history_triggers")
                try:
                    cursor.execute(
                        """
                        INSERT INTO bradb_projects (
                            project_id, roi_circuit_id, contributor, project_kind
                        ) VALUES (%s, %s, %s, 'bif')
                        RETURNING project_key
                        """,
                        (update_project_id, "HISTORY_TEST_ROI", "History Test"),
                    )
                    update_project_key = cursor.fetchone()["project_key"]
                    cursor.execute(
                        """
                        INSERT INTO bradb_bra_nodes (
                            project_key, node_id, node_role, capability, comments
                        ) VALUES (%s, %s, 'Capability', 'before', 'old comments')
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    cursor.execute(
                        """
                        INSERT INTO bradb_bra_node_history (
                            node_id, project_key, version, node_role, capability,
                            change_type, changed_by, change_note
                        ) VALUES (%s, %s, 1, 'Capability', 'before', 'import', %s, 'initial')
                        """,
                        ("C.HISTORY_UPDATE", update_project_key, "History Test"),
                    )
                    cursor.execute(
                        """
                        SELECT set_config('bradb.changed_by', 'History Test Editor', true),
                               set_config('bradb.change_type', 'ai_revision', true),
                               set_config('bradb.change_note', 'trigger test', true)
                        """
                    )
                    cursor.execute(
                        """
                        UPDATE bradb_bra_nodes
                        SET capability = 'after', comments = 'new comments'
                        WHERE project_key = %s AND node_id = %s
                        RETURNING current_version
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    if cursor.fetchone()["current_version"] != 2:
                        raise IntegrationFailure("UPDATE時にcurrent_versionが1だけ増えません")
                    cursor.execute(
                        """
                        SELECT version, capability, changed_by, change_type, change_note,
                               node_snapshot
                        FROM bradb_bra_node_history
                        WHERE project_key = %s AND node_id = %s
                          AND change_type = 'ai_revision'
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    update_history = cursor.fetchone()
                    snapshot = update_history["node_snapshot"]
                    if (update_history["version"] != 1
                            or update_history["capability"] != "before"
                            or update_history["changed_by"] != "History Test Editor"
                            or update_history["change_note"] != (
                                'trigger test\nchanged_columns: ["capability", "comments"]'
                            )
                            or snapshot["comments"] != "old comments"
                            or snapshot["current_version"] != 1):
                        raise IntegrationFailure("UPDATE履歴がOLD行を正しく保存していません")

                    cursor.execute(
                        """
                        UPDATE bradb_bra_nodes SET comments = comments
                        WHERE project_key = %s AND node_id = %s
                        RETURNING current_version
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    if cursor.fetchone()["current_version"] != 3:
                        raise IntegrationFailure("同値UPDATE時にcurrent_versionが1だけ増えません")
                    cursor.execute(
                        """
                        SELECT change_note FROM bradb_bra_node_history
                        WHERE project_key = %s AND node_id = %s
                          AND version = 2 AND change_type = 'ai_revision'
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    if cursor.fetchone()["change_note"] != "trigger test\nchanged_columns: []":
                        raise IntegrationFailure("同値UPDATE時の変更メモが正しく保存されていません")

                    cursor.execute(
                        "DELETE FROM bradb_bra_nodes WHERE project_key = %s AND node_id = %s",
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    cursor.execute(
                        """
                        SELECT version, capability, change_type, change_note, node_snapshot
                        FROM bradb_bra_node_history
                        WHERE project_key = %s AND node_id = %s AND change_type = 'delete'
                        """,
                        (update_project_key, "C.HISTORY_UPDATE"),
                    )
                    delete_history = cursor.fetchone()
                    if (delete_history["version"] != 3
                            or delete_history["capability"] != "after"
                            or delete_history["change_note"] != "trigger test"
                            or delete_history["node_snapshot"]["current_version"] != 3):
                        raise IntegrationFailure("DELETE履歴がOLD行を正しく保存していません")

                    cursor.execute(
                        """
                        INSERT INTO bradb_projects (
                            project_id, roi_circuit_id, contributor, project_kind
                        ) VALUES (%s, %s, %s, 'bif')
                        RETURNING project_key
                        """,
                        (delete_project_id, "HISTORY_TEST_ROI", "History Test"),
                    )
                    delete_project_key = cursor.fetchone()["project_key"]
                    cursor.execute(
                        """
                        INSERT INTO bradb_bra_nodes (
                            project_key, node_id, node_role, capability
                        ) VALUES (%s, %s, 'Capability', 'cascade snapshot')
                        """,
                        (delete_project_key, "C.HISTORY_CASCADE"),
                    )
                    cursor.execute(
                        "DELETE FROM bradb_projects WHERE project_key = %s",
                        (delete_project_key,),
                    )
                    cursor.execute(
                        """
                        SELECT project_key, node_snapshot
                        FROM bradb_bra_node_history
                        WHERE node_id = %s AND change_type = 'delete'
                        """,
                        ("C.HISTORY_CASCADE",),
                    )
                    cascade_history = cursor.fetchone()
                    if (cascade_history["project_key"] != delete_project_key
                            or cascade_history["node_snapshot"]["project_key"] != delete_project_key
                            or cascade_history["node_snapshot"]["capability"] != "cascade snapshot"):
                        raise IntegrationFailure("親削除後のカスケード履歴が保持されません")

                    cursor.execute(
                        """
                        SELECT set_config('bradb.change_type', '', true),
                               set_config('bradb.change_note', '', true)
                        """
                    )
                    cursor.execute(
                        """
                        INSERT INTO bradb_bra_nodes (
                            project_key, node_id, node_role, capability
                        ) VALUES (%s, %s, 'Capability', 'no note')
                        """,
                        (update_project_key, "C.HISTORY_NO_NOTE"),
                    )
                    cursor.execute(
                        """
                        UPDATE bradb_bra_nodes
                        SET comments = 'new comments', extra = '{"key": "value"}'::jsonb
                        WHERE project_key = %s AND node_id = %s
                        """,
                        (update_project_key, "C.HISTORY_NO_NOTE"),
                    )
                    cursor.execute(
                        """
                        UPDATE bradb_bra_nodes SET comments = comments
                        WHERE project_key = %s AND node_id = %s
                        """,
                        (update_project_key, "C.HISTORY_NO_NOTE"),
                    )
                    cursor.execute(
                        """
                        UPDATE bradb_bra_nodes SET comments = NULL
                        WHERE project_key = %s AND node_id = %s
                        """,
                        (update_project_key, "C.HISTORY_NO_NOTE"),
                    )
                    cursor.execute(
                        """
                        SELECT version, change_note
                        FROM bradb_bra_node_history
                        WHERE project_key = %s AND node_id = %s AND change_type = 'update'
                        ORDER BY version
                        """,
                        (update_project_key, "C.HISTORY_NO_NOTE"),
                    )
                    no_note_history = cursor.fetchall()
                    if ([row["version"] for row in no_note_history] != [1, 2, 3]
                            or [row["change_note"] for row in no_note_history] != [
                                'changed_columns: ["comments", "extra"]',
                                'changed_columns: []',
                                'changed_columns: ["comments"]',
                            ]):
                        raise IntegrationFailure(
                            "メモ未設定時、同値UPDATE、またはNULLへの変更を正しく記録していません"
                        )
                finally:
                    cursor.execute("ROLLBACK TO SAVEPOINT verify_node_history_triggers")
                    cursor.execute("RELEASE SAVEPOINT verify_node_history_triggers")
    except IntegrationFailure:
        raise
    except Exception as exc:
        raise IntegrationFailure(f"ノード履歴トリガー検証に失敗しました: {exc}") from exc


def create_shrink_fixture(destination):
    for suffix in FIXTURE_SUFFIXES:
        source = FIXTURE_DIR / f"{PROJECT_ID}_{suffix}"
        shutil.copy2(source, destination / source.name)

    project_file = destination / f"{PROJECT_ID}_Project.csv"
    with project_file.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))

    changed = False
    for row in rows:
        if row and row[0].strip() == "Connections":
            while len(row) < 2:
                row.append("")
            if row[1].strip() != "4":
                raise IntegrationFailure(
                    f"想定外のConnections Review End Lineです: {row[1]!r}"
                )
            row[1] = "3"
            changed = True
            break
    if not changed:
        raise IntegrationFailure("Project CSVにConnections行がありません")

    with project_file.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(rows)


def base_import_command(args, python_path, source_dir):
    return [
        python_path,
        str(IMPORT_SCRIPT),
        "--dir", str(source_dir),
        "--project_id", PROJECT_ID,
        "--roi_circuit_id", ROI_CIRCUIT_ID,
        "--tlf", TLF,
        "--project_kind", "bra",
        "--contributor", CONTRIBUTOR,
        "--host", args.host,
        "--port", str(args.port),
        "--dbname", args.dbname,
        "--user", args.user,
        "--password", args.password,
    ]


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return [
            [value.replace("\r\n", "\n").replace("\r", "\n") for value in row]
            for row in csv.reader(stream)
        ]


def _review_end_lines(project_rows):
    result = {}
    for row in project_rows:
        if len(row) >= 2 and row[0].strip() in {
            "References", "Circuits", "Connections", "FRG"
        }:
            result[row[0].strip().lower()] = int(row[1].strip())
    missing = {"references", "circuits", "connections", "frg"} - result.keys()
    if missing:
        raise IntegrationFailure(
            "Project CSVにReview End Lineがありません: " + ", ".join(sorted(missing))
        )
    return result


def _json_value(value):
    if value is None or isinstance(value, (dict, list, bool, int, float)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _normalized_text(value):
    return "" if value is None else str(value).strip()


def _split_list(value, delimiter=","):
    return [item.strip() for item in value.split(delimiter) if item.strip()]


def _source_kind(value):
    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        return "reference"
    lowered = text.lower()
    valid = {"makeshift", "collection", "reference", "dhba", "mba", "uberon", "bna"}
    return lowered if lowered in valid else "makeshift"


def _connection_value(value, placeholder=False, relation=False):
    text = value.strip()
    if relation:
        return text.lstrip("'") or None
    if placeholder and text.lower() in {
        "", "(no description)", "n/a", "na", "-", "#error: reference id"
    }:
        return None
    return text or None


def _audit_failure(failures, sheet, row_no, column_no, header, source, target, actual, reason):
    failures.append({
        "sheet": sheet,
        "csv_row": row_no,
        "csv_column": column_no,
        "header": header,
        "source": source,
        "target": target,
        "actual": actual,
        "reason": reason,
    })


def _compare_cell(failures, sheet, row_no, column_no, header, source, target, actual, expected):
    if actual != expected:
        _audit_failure(
            failures, sheet, row_no, column_no, header, source, target,
            actual, f"expected={expected!r}",
        )


def _fetch_audit_rows(args):
    with psycopg2.connect(**db_config(args)) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT project_key, project_id, contributor, contributors, description,
                       bra_version, public_comment, sheet_headers, sheet_meta
                FROM bradb_projects WHERE project_id = %s
                """,
                (PROJECT_ID,),
            )
            project = cursor.fetchone()
            if project is None:
                raise IntegrationFailure(f"監査対象project_id={PROJECT_ID}がありません")
            project = dict(project)
            project_key = project["project_key"]

            cursor.execute(
                """
                SELECT l.*
                FROM bradb_literature l
                JOIN bradb_project_literature pl USING (literature_key)
                WHERE pl.project_key = %s
                ORDER BY l.source_row_no, l.literature_id
                """,
                (project_key,),
            )
            references = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT * FROM bradb_local_circuits
                WHERE origin_project_key = %s ORDER BY source_row_no, circuit_id
                """,
                (project_key,),
            )
            circuits = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT * FROM bradb_connections
                WHERE project_key = %s ORDER BY source_row_no, connection_key
                """,
                (project_key,),
            )
            connections = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT * FROM bradb_bra_nodes
                WHERE project_key = %s ORDER BY source_row_no, node_id
                """,
                (project_key,),
            )
            nodes = [dict(row) for row in cursor.fetchall()]
    for rows in (references, circuits, connections, nodes):
        for row in rows:
            row["extra"] = _json_value(row.get("extra")) or {}
    project["sheet_headers"] = _json_value(project.get("sheet_headers")) or {}
    project["sheet_meta"] = _json_value(project.get("sheet_meta")) or []
    return project, references, circuits, connections, nodes


def _row_by_source(rows):
    result = {}
    for row in rows:
        source_row_no = row.get("source_row_no")
        if source_row_no is None:
            continue
        if source_row_no in result:
            raise IntegrationFailure(f"source_row_no={source_row_no}が重複しています")
        result[source_row_no] = row
    return result


def _audit_extra_cell(failures, sheet, row_no, column_no, header, source, db_row):
    key = header.strip() or f"__col{column_no}"
    actual = db_row.get("extra", {}).get(key)
    _compare_cell(
        failures, sheet, row_no, column_no, header, source,
        f"extra[{key!r}]", actual, source,
    )


def _audit_tabular_sheet(
    sheet, rows, db_rows, mapped, failures, stats, key_column=None, db_key=None
):
    header = rows[0]
    by_source = _row_by_source(db_rows)
    by_key = {
        _normalized_text(row.get(db_key)): row for row in db_rows
    } if key_column is not None else {}
    for data_index, row in enumerate(rows[1:], start=1):
        db_row = by_source.get(data_index)
        if db_row is None and key_column is not None and key_column < len(row):
            db_row = by_key.get(row[key_column].strip())
        nonempty = [(index, value) for index, value in enumerate(row) if value.strip()]
        stats["nonempty_cells"] += len(nonempty)
        if not nonempty:
            continue
        if db_row is None:
            for index, value in nonempty:
                _audit_failure(
                    failures, sheet, data_index + 1, index + 1,
                    header[index] if index < len(header) else "", value,
                    "DB row", None, "source_row_noに対応するDB行がありません",
                )
            continue
        stats["rows"] += 1
        for index, source in nonempty:
            column_header = header[index] if index < len(header) else ""
            handler = mapped.get(column_header.strip())
            if handler is None:
                _audit_extra_cell(
                    failures, sheet, data_index + 1, index + 1,
                    column_header, source, db_row,
                )
                stats["extra_cells"] += 1
                continue
            target, expected = handler(source, db_row)
            if target != "__AGE__":
                _compare_cell(
                    failures, sheet, data_index + 1, index + 1, column_header,
                    source, target, db_row.get(target), expected,
                )
            stats["mapped_cells"] += 1


def _age_scalar(value):
    if value is None:
        return None
    text = str(value)
    for suffix in ("::edge", "::vertex"):
        if text.endswith(suffix):
            text = text[:-len(suffix)]
            break
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text.strip('"')


def _age_property(edge, name):
    if isinstance(edge, dict):
        return edge.get("properties", {}).get(name)
    return None


def _age_edges(args, pattern, returns, columns):
    query = (
        "SELECT * FROM cypher('bradb_graph', $$ " + pattern + " RETURN "
        + returns + " $$) AS ("
        + ", ".join(f"{column} agtype" for column in columns) + ")"
    )
    with psycopg2.connect(**db_config(args)) as connection:
        with connection.cursor() as cursor:
            cursor.execute('SET search_path = ag_catalog, "$user", public')
            cursor.execute(query)
            return [tuple(_age_scalar(value) for value in row) for row in cursor.fetchall()]


def _edge_targets(value):
    return [item.strip() for item in re.split(r"[,;]", value) if item.strip()]


def _compare_edges(failures, edge_type, expected, actual):
    expected_counts = Counter(expected)
    actual_counts = Counter(actual)
    for edge, count in sorted((expected_counts - actual_counts).items(), key=str):
        _audit_failure(
            failures, "AGE", 0, 0, edge_type, edge,
            f"bradb_graph.{edge_type}", None,
            f"期待する辺が{count}件不足しています",
        )
    for edge, count in sorted((actual_counts - expected_counts).items(), key=str):
        _audit_failure(
            failures, "AGE", 0, 0, edge_type, None,
            f"bradb_graph.{edge_type}", edge,
            f"CSVに対応しない辺が{count}件あります",
        )


def _audit_age(args, frg_rows, connection_rows, db_connections, failures, stats):
    expected_subnodes = []
    expected_projects_to = []
    expected_maps = []
    for row in frg_rows[1:]:
        node_id = row[28].strip() if len(row) > 28 else ""
        if not node_id:
            continue
        subnodes = _edge_targets(row[29]) if len(row) > 29 else []
        expected_subnodes.extend(
            (node_id, target, order)
            for order, target in enumerate(subnodes, start=1)
        )
        projected = _edge_targets(row[31]) if len(row) > 31 else []
        expected_projects_to.extend((node_id, target) for target in projected)
        circuit_id = row[30].strip() if len(row) > 30 else ""
        if node_id.startswith("U.") and circuit_id:
            expected_maps.append((node_id, circuit_id))
    stats["age_cells"] += sum(
        bool(row[index].strip())
        for row in frg_rows[1:]
        for index in (29, 30, 31)
        if index < len(row)
    )

    project_literal = PROJECT_ID.replace("\\", "\\\\").replace("'", "\\'")
    actual_subnodes = _age_edges(
        args,
        "MATCH (a:BRANode)-[e:SUBNODE]->(b:BRANode) "
        f"WHERE a.project_id = '{project_literal}'",
        "a.node_id, b.node_id, e",
        ("from_id", "to_id", "edge_value"),
    )
    actual_subnodes = [
        (edge[0], edge[1], _age_property(edge[2], "order"))
        for edge in actual_subnodes
    ]
    actual_projects_to = _age_edges(
        args,
        "MATCH (a:BRANode)-[:PROJECTS_TO]->(b) "
        f"WHERE a.project_id = '{project_literal}'",
        "a.node_id, b.node_id",
        ("from_id", "to_id"),
    )
    actual_maps = []
    for label, relation in (
        ("LocalCircuit", "MAPS_TO_LOCAL"),
        ("BIFCircuit", "MAPS_TO_BIF"),
    ):
        actual_maps.extend(_age_edges(
            args,
            f"MATCH (a:BRANode)-[:{relation}]->(b:{label}) "
            f"WHERE a.project_id = '{project_literal}'",
            "a.node_id, b.circuit_id",
            ("from_id", "to_id"),
        ))

    expected_projects = []
    for row in connection_rows[1:]:
        if len(row) > 3 and row[0].strip() and row[3].strip():
            expected_projects.append((row[0].strip(), row[3].strip()))
    actual_projects_full = _age_edges(
        args,
        "MATCH (a)-[e:PROJECTS]->(b) "
        f"WHERE e.project_id = '{project_literal}'",
        "a.circuit_id, b.circuit_id, e",
        ("from_id", "to_id", "edge_value"),
    )
    actual_projects = [(edge[0], edge[1]) for edge in actual_projects_full]
    expected_connection_keys = {
        int(row["connection_key"]) for row in db_connections
    }
    actual_connection_keys = {
        int(_age_property(edge[2], "connection_key"))
        for edge in actual_projects_full
        if _age_property(edge[2], "connection_key") is not None
    }

    _compare_edges(failures, "SUBNODE", expected_subnodes, actual_subnodes)
    _compare_edges(failures, "PROJECTS_TO", expected_projects_to, actual_projects_to)
    _compare_edges(failures, "MAPS_TO", expected_maps, actual_maps)
    _compare_edges(failures, "PROJECTS", expected_projects, actual_projects)
    if expected_connection_keys != actual_connection_keys:
        _audit_failure(
            failures, "AGE", 0, 0, "PROJECTS.connection_key",
            sorted(expected_connection_keys), "bradb_graph.PROJECTS.connection_key",
            sorted(actual_connection_keys), "SQL connection_key集合と一致しません",
        )


def audit_csv_to_sql(args, fixture_dir):
    project_rows = _read_csv(fixture_dir / f"{PROJECT_ID}_Project.csv")
    review_lines = _review_end_lines(project_rows)
    file_suffixes = {
        "references": "References",
        "circuits": "Circuits",
        "connections": "Connections",
        "frg": "FRG",
    }
    sheets = {
        name: _read_csv(
            fixture_dir / f"{PROJECT_ID}_{file_suffixes[name]}.csv"
        )[:review_lines[name]]
        for name in review_lines
    }
    project, references, circuits, connections, nodes = _fetch_audit_rows(args)
    failures = []
    stats = {
        "rows": 0,
        "nonempty_cells": 0,
        "mapped_cells": 0,
        "extra_cells": 0,
        "project_cells": 0,
        "age_cells": 0,
    }

    if project["sheet_meta"] != project_rows:
        _audit_failure(
            failures, "project", 0, 0, "sheet_meta", "Project CSV全行",
            "bradb_projects.sheet_meta", project["sheet_meta"],
            "Project CSV原本と一致しません",
        )
    stats["project_cells"] = sum(
        bool(value.strip()) for row in project_rows for value in row
    )
    stats["nonempty_cells"] += stats["project_cells"]
    for name, rows in sheets.items():
        stored_header = project["sheet_headers"].get(name, {}).get("columns")
        if stored_header != rows[0]:
            _audit_failure(
                failures, name, 1, 0, "header", rows[0],
                f"sheet_headers.{name}.columns", stored_header,
                "CSVヘッダーと一致しません",
            )

    references_map = {
        "Reference ID": lambda value, row: ("literature_id", value.strip()),
        "DOI": lambda value, row: ("doi", value.strip()),
        "Alternative URL": lambda value, row: ("url", value.strip()),
        "Litterature type": lambda value, row: ("literature_type", value.strip()),
        "BibTex": lambda value, row: ("bibtex", value.strip()),
        "BibTex ": lambda value, row: ("bibtex", value.strip()),
    }
    _audit_tabular_sheet(
        "references", sheets["references"], references, references_map,
        failures, stats, key_column=0, db_key="literature_id",
    )

    circuits_map = {
        "Circuit ID": lambda value, row: ("circuit_id", value.strip()),
        "Source of ID": lambda value, row: ("source_of_id", _source_kind(value)),
        "Names": lambda value, row: ("names", value.strip()),
        "DHBA: graph_order": lambda value, row: ("graph_order", float(value.strip())),
        "Sub-Circuits": lambda value, row: (
            "sub_circuit_ids", _split_list(value)
        ),
        "Uniform": lambda value, row: (
            "is_uniform", value.strip().lower() in {"1", "1.0", "true", "yes"}
        ),
        "Transmitter": lambda value, row: ("transmitter", value.strip()),
        "Modulation Type": lambda value, row: ("modulation_type", value.strip()),
        "Contributor": lambda value, row: ("contributor", value.strip()),
        "Project ID": lambda value, row: ("__project_id__", PROJECT_ID),
    }
    for row in circuits:
        row["sub_circuit_ids"] = _json_value(row.get("sub_circuit_ids"))
        row["__project_id__"] = PROJECT_ID
        if row.get("graph_order") is not None:
            row["graph_order"] = float(row["graph_order"])
    _audit_tabular_sheet(
        "circuits", sheets["circuits"], circuits, circuits_map,
        failures, stats,
    )

    connections_map = {
        "Sender Circuit ID (sCID)": lambda value, row: ("sender_circuit_id", value.strip()),
        "sCID relation": lambda value, row: (
            "sender_relation", _connection_value(value, relation=True)
        ),
        "Notation of sCID in Literature": lambda value, row: (
            "sender_notation", _connection_value(value, placeholder=True)
        ),
        "Receiver Circuit ID (rCID)": lambda value, row: ("receiver_circuit_id", value.strip()),
        "rCID relation": lambda value, row: (
            "receiver_relation", _connection_value(value, relation=True)
        ),
        "Notation of rCID in Literature": lambda value, row: (
            "receiver_notation", _connection_value(value, placeholder=True)
        ),
        "Size": lambda value, row: ("size", _connection_value(value, placeholder=True)),
        "Comments": lambda value, row: ("comments", value.strip()),
        "Reference ID": lambda value, row: (
            "reference_id", _connection_value(value, placeholder=True)
        ),
        "Taxon": lambda value, row: ("taxon", _connection_value(value, placeholder=True)),
        "Measurement method": lambda value, row: ("measurement_method", value.strip()),
        "Pointers on literature": lambda value, row: ("pointers_on_literature", value.strip()),
        "Pointers on figure": lambda value, row: ("pointers_on_figure", value.strip()),
        "In-depth literature": lambda value, row: (
            "in_depth_literature", _connection_value(value, placeholder=True)
        ),
        "Contributor": lambda value, row: ("contributor", value.strip()),
    }
    _audit_tabular_sheet(
        "connections", sheets["connections"], connections, connections_map,
        failures, stats,
    )

    def capability(value, row):
        delimiter = "<<mechanism to realize the capability>>"
        expected = value.split(delimiter, 1)[0].strip() if delimiter in value else value.strip()
        return "capability", expected or None

    def implementation(value, row):
        delimiter = "<<mechanism to realize the capability>>"
        expected = value.split(delimiter, 1)[1].strip() if delimiter in value else None
        return "implementation", expected or None

    frg_map = {
        "Node ID": lambda value, row: ("node_id", value.strip()),
        "Circuit ID": lambda value, row: ("circuit_id", value.strip()),
        "Projected Circuits": lambda value, row: ("interface", value.strip()),
        "Capability&Mechanism": capability,
        "Requirements": lambda value, row: ("requirements", value.strip()),
        "Output Semantics": lambda value, row: ("output_semantics", value.strip()),
        "Comments": lambda value, row: ("comments", value.strip()),
    }
    # FRGには同名のNode ID/Circuit IDが前半にもあるため、解釈対象の列だけを正規列扱いする。
    frg_header = sheets["frg"][0]
    mapped_by_index = {28, 29, 30, 31, 52, 60, 62, 64}
    frg_mapped = {}
    for index in mapped_by_index:
        if index == 29:
            frg_mapped[(index, frg_header[index].strip())] = (
                lambda value, row: ("__AGE__", None)
            )
        else:
            frg_mapped[(index, frg_header[index].strip())] = frg_map[frg_header[index].strip()]
    original_header = sheets["frg"][0]
    synthetic_header = [
        f"__mapped_{index}__{name}" if (index, name.strip()) in frg_mapped else name
        for index, name in enumerate(original_header)
    ]
    frg_rows = [synthetic_header, *sheets["frg"][1:]]
    synthetic_map = {
        synthetic_header[index]: frg_mapped[(index, original_header[index].strip())]
        for index in mapped_by_index
    }
    _audit_tabular_sheet(
        "frg", frg_rows, nodes, synthetic_map, failures, stats,
    )

    _audit_age(
        args, sheets["frg"], sheets["connections"], connections,
        failures, stats,
    )

    stats["failure_count"] = len(failures)
    return not failures, {"stats": stats, "failures": failures}


def query_project(args):
    with psycopg2.connect(**db_config(args)) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT p.project_id, p.project_kind, p.roi_circuit_id,
                       p.tlf_description, p.roi_label, p.tlf_label,
                       p.cobrac_generated, p.cultivate_source,
                       COUNT(c.connection_key) AS connection_count
                FROM bradb_projects p
                LEFT JOIN bradb_connections c USING (project_key)
                WHERE p.project_id = %s
                GROUP BY p.project_key
                """,
                (PROJECT_ID,),
            )
            row = cursor.fetchone()
    return dict(row) if row else None


def verify_project(args, expected):
    actual = query_project(args)
    if actual is None:
        return False, {"error": f"project_id={PROJECT_ID} がDBにありません"}

    differences = {}
    for key, expected_value in expected.items():
        actual_value = actual.get(key)
        if key == "connection_count":
            actual_value = int(actual_value)
        if actual_value != expected_value:
            differences[key] = {"expected": expected_value, "actual": actual_value}
    return not differences, {"actual": actual, "differences": differences}


def run_case(
    args,
    run_dir,
    number,
    name,
    command,
    expected_exit,
    expected_text,
    db_expected=None,
    audit=None,
):
    log_path = run_dir / f"{number:02d}_{name}.log"
    started_at = datetime.now().astimezone()
    start = time.monotonic()
    return_code = None
    timed_out = False

    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"case: {name}\n")
        log.write(f"started_at: {started_at.isoformat()}\n")
        log.write(f"cwd: {ROOT}\n")
        log.write(f"expected_exit_code: {expected_exit}\n")
        log.write(f"command: {command_text(redact_command(command))}\n")
        log.write("\n===== process output =====\n")
        log.flush()
        try:
            completed = subprocess.run(
                command,
                cwd=ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=args.timeout,
                check=False,
            )
            return_code = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            log.write(f"\nTIMEOUT: {args.timeout}秒を超えました\n")

    output = log_path.read_text(encoding="utf-8")
    text_ok = expected_text is None or expected_text in output
    exit_ok = not timed_out and return_code == expected_exit
    db_ok = True
    db_result = None
    if db_expected is not None and exit_ok:
        try:
            db_ok, db_result = verify_project(args, db_expected)
        except Exception as exc:
            db_ok = False
            db_result = {"error": f"DB検証失敗: {exc}"}

    audit_ok = True
    audit_result = None
    if audit is not None and exit_ok and text_ok and db_ok:
        try:
            audit_ok, audit_result = audit()
        except Exception as exc:
            audit_ok = False
            audit_result = {"error": f"完全監査失敗: {exc}"}

    duration = round(time.monotonic() - start, 3)
    passed = exit_ok and text_ok and db_ok and audit_ok
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n===== test result =====\n")
        log.write(f"actual_exit_code: {return_code}\n")
        log.write(f"exit_code_ok: {exit_ok}\n")
        log.write(f"expected_text: {expected_text!r}\n")
        log.write(f"expected_text_ok: {text_ok}\n")
        log.write(f"db_ok: {db_ok}\n")
        if db_result is not None:
            log.write("db_result: " + json.dumps(db_result, ensure_ascii=False, default=str) + "\n")
        log.write(f"audit_ok: {audit_ok}\n")
        if audit_result is not None:
            log.write("\n===== full CSV audit =====\n")
            log.write(
                "audit_stats: "
                + json.dumps(audit_result.get("stats", {}), ensure_ascii=False, default=str)
                + "\n"
            )
            for failure in audit_result.get("failures", []):
                log.write(
                    "AUDIT FAILURE: "
                    + json.dumps(failure, ensure_ascii=False, default=str)
                    + "\n"
                )
            if audit_result.get("error"):
                log.write(f"AUDIT ERROR: {audit_result['error']}\n")
        log.write(f"duration_seconds: {duration}\n")
        log.write(f"status: {'PASS' if passed else 'FAIL'}\n")

    return {
        "name": name,
        "status": "PASS" if passed else "FAIL",
        "expected_exit_code": expected_exit,
        "actual_exit_code": return_code,
        "expected_text": expected_text,
        "expected_text_ok": text_ok,
        "db_ok": db_ok,
        "db_result": db_result,
        "audit_ok": audit_ok,
        "audit_result": audit_result,
        "duration_seconds": duration,
        "log": log_path.name,
    }


def skipped_case(run_dir, number, name, reason):
    log_path = run_dir / f"{number:02d}_{name}.log"
    log_path.write_text(f"case: {name}\nstatus: SKIP\nreason: {reason}\n", encoding="utf-8")
    return {
        "name": name,
        "status": "SKIP",
        "reason": reason,
        "log": log_path.name,
    }


def should_continue_after_audit_failure(baseline, log_path):
    import_succeeded = (
        baseline["actual_exit_code"] == baseline["expected_exit_code"]
        and baseline["expected_text_ok"]
        and baseline["db_ok"]
    )
    if not import_succeeded or baseline["audit_ok"]:
        return baseline["status"] == "PASS"

    failure_count = (
        (baseline.get("audit_result") or {}).get("stats", {}).get("failure_count", 0)
    )
    prompt = (
        f"full CSV audit がFAILしました（不一致 {failure_count}件）。"
        "後続のテストを実施しますか？ [y/N]: "
    )
    try:
        answer = input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        answer = ""
    should_continue = answer in {"y", "yes"}
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n===== continuation decision =====\n")
        log.write(f"answer: {answer or '(default)'}\n")
        log.write(f"continue_after_audit_failure: {should_continue}\n")
    return should_continue


def main():
    args = parse_args()
    try:
        python_path = preflight(args)
        verify_history_triggers(args)
    except IntegrationFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    run_dir = args.log_dir.resolve() / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=False)
    print(f"対象DB: {args.host}:{args.port}/{args.dbname}")
    print(f"対象project_id: {PROJECT_ID}（既存データを置換します）")
    print(f"ログ: {run_dir}")

    results = []
    state_ready = True
    with tempfile.TemporaryDirectory(prefix="bra_import_shrink_") as temp_dir_name:
        shrink_dir = Path(temp_dir_name)
        try:
            create_shrink_fixture(shrink_dir)
        except IntegrationFailure as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

        help_command = [python_path, str(IMPORT_SCRIPT), "--help"]
        results.append(run_case(
            args, run_dir, 1, "help", help_command, 0, "--project_kind"
        ))

        full_base = base_import_command(args, python_path, FIXTURE_DIR)
        baseline_command = [
            *full_base,
            "--replace", "--allow_shrink",
            "--id_format", "none",
            "--roi_label", "Integration Test ROI",
            "--tlf_label", "Integration Test TLF",
            "--cobrac_generated",
            "--cultivate_source", "HARVEST",
        ]
        baseline_expected = {
            "project_id": PROJECT_ID,
            "project_kind": "bra",
            "roi_circuit_id": ROI_CIRCUIT_ID,
            "tlf_description": TLF,
            "roi_label": "Integration Test ROI",
            "tlf_label": "Integration Test TLF",
            "cobrac_generated": True,
            "cultivate_source": "HARVEST",
            "connection_count": 3,
        }
        baseline = run_case(
            args, run_dir, 2, "baseline_full", baseline_command, 0,
            "インポート完了", baseline_expected,
            audit=lambda: audit_csv_to_sql(args, FIXTURE_DIR),
        )
        results.append(baseline)
        state_ready = should_continue_after_audit_failure(
            baseline, run_dir / baseline["log"]
        )

        duplicate_command = [*full_base, "--id_format", "none"]
        if state_ready:
            results.append(run_case(
                args, run_dir, 3, "duplicate_without_replace",
                duplicate_command, 1, "--replace を付けてください",
            ))
        else:
            results.append(skipped_case(
                run_dir, 3, "duplicate_without_replace", "baseline_fullが失敗したため"
            ))

        replace_command = [
            *full_base,
            "--replace",
            "--id_format", "layer_first",
            "--roi_label", "Replacement ROI",
            "--tlf_label", "Replacement TLF",
            "--cultivate_source", "GRAFT",
        ]
        replace_expected = {
            "project_id": PROJECT_ID,
            "project_kind": "bra",
            "roi_circuit_id": ROI_CIRCUIT_ID,
            "tlf_description": TLF,
            "roi_label": "Replacement ROI",
            "tlf_label": "Replacement TLF",
            "cobrac_generated": False,
            "cultivate_source": "GRAFT",
            "connection_count": 3,
        }
        if state_ready:
            replacement = run_case(
                args, run_dir, 4, "replace_full", replace_command, 0,
                "インポート完了", replace_expected,
            )
            results.append(replacement)
            state_ready = replacement["status"] == "PASS"
        else:
            results.append(skipped_case(
                run_dir, 4, "replace_full", "baseline_fullが失敗したため"
            ))

        shrink_base = base_import_command(args, python_path, shrink_dir)
        shrink_guard_command = [*shrink_base, "--replace", "--id_format", "none"]
        if state_ready:
            results.append(run_case(
                args, run_dir, 5, "shrink_guard", shrink_guard_command, 1,
                "--allow_shrink を付けてください",
            ))
        else:
            results.append(skipped_case(
                run_dir, 5, "shrink_guard", "replace_fullが失敗したため"
            ))

        allow_shrink_command = [
            *shrink_base,
            "--replace", "--allow_shrink",
            "--id_format", "none",
            "--cultivate_source", "HARVEST",
        ]
        shrink_expected = {
            "project_id": PROJECT_ID,
            "project_kind": "bra",
            "roi_circuit_id": ROI_CIRCUIT_ID,
            "tlf_description": TLF,
            "roi_label": None,
            "tlf_label": None,
            "cobrac_generated": False,
            "cultivate_source": "HARVEST",
            "connection_count": 2,
        }
        if state_ready:
            shrink = run_case(
                args, run_dir, 6, "allow_shrink", allow_shrink_command, 0,
                "インポート完了", shrink_expected,
            )
            results.append(shrink)
            state_ready = shrink["status"] == "PASS"
        else:
            results.append(skipped_case(
                run_dir, 6, "allow_shrink", "replace_fullが失敗したため"
            ))

        restore_command = [
            *full_base,
            "--replace",
            "--id_format", "none",
            "--roi_label", "Restored Test ROI",
            "--tlf_label", "Restored Test TLF",
            "--cultivate_source", "GRAFT",
        ]
        restore_expected = {
            "project_id": PROJECT_ID,
            "project_kind": "bra",
            "roi_circuit_id": ROI_CIRCUIT_ID,
            "tlf_description": TLF,
            "roi_label": "Restored Test ROI",
            "tlf_label": "Restored Test TLF",
            "cobrac_generated": False,
            "cultivate_source": "GRAFT",
            "connection_count": 3,
        }
        if state_ready:
            restored = run_case(
                args, run_dir, 7, "restore_full", restore_command, 0,
                "インポート完了", restore_expected,
            )
            results.append(restored)
            state_ready = restored["status"] == "PASS"
        else:
            results.append(skipped_case(
                run_dir, 7, "restore_full", "allow_shrinkが失敗したため"
            ))

        missing_tlf_command = [
            python_path,
            str(IMPORT_SCRIPT),
            "--dir", str(FIXTURE_DIR),
            "--project_id", PROJECT_ID,
            "--roi_circuit_id", ROI_CIRCUIT_ID,
            "--project_kind", "bra",
            "--contributor", CONTRIBUTOR,
            "--host", args.host,
            "--port", str(args.port),
            "--dbname", args.dbname,
            "--user", args.user,
            "--password", args.password,
        ]
        results.append(run_case(
            args, run_dir, 8, "missing_tlf", missing_tlf_command, 2,
            "--project_kind bra では --tlf が必須です",
        ))

    summary = {
        "started_at": datetime.now().astimezone().isoformat(),
        "database": {
            "host": args.host,
            "port": args.port,
            "dbname": args.dbname,
            "user": args.user,
        },
        "project_id": PROJECT_ID,
        "fixture": str(FIXTURE_DIR),
        "results": results,
        "passed": sum(result["status"] == "PASS" for result in results),
        "failed": sum(result["status"] == "FAIL" for result in results),
        "skipped": sum(result["status"] == "SKIP" for result in results),
    }
    summary_path = run_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )

    print("\n結果:")
    for result in results:
        print(f"  {result['status']:4}  {result['name']:<28} {result['log']}")
    print(
        f"合計: PASS={summary['passed']} FAIL={summary['failed']} "
        f"SKIP={summary['skipped']}"
    )
    print(f"サマリー: {summary_path}")
    return 0 if summary["failed"] == 0 and summary["skipped"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
