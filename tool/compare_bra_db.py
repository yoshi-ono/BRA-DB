"""Read-only, strict table-data comparison for a BRA-DB clone and imported DB."""

import argparse
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

import psycopg2
from psycopg2 import sql


EXCLUDED_TABLES = {
    ("ag_catalog", "ag_graph"),
    ("ag_catalog", "ag_label"),
    ("bradb_graph", "_ag_label_edge"),
    ("bradb_graph", "_ag_label_vertex"),
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare all table columns, including IDs, timestamps and AGE data."
    )
    parser.add_argument("--before-db", required=True, help="Clone made before import")
    parser.add_argument("--after-db", required=True, help="Database after --replace")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--user", default=os.environ.get("BRA_DB_USER"))
    parser.add_argument("--password", default=os.environ.get("BRA_DB_PASSWORD"),
                        help="Prefer BRA_DB_PASSWORD or .pgpass")
    parser.add_argument("--schema", action="append",
                        help="Compare only this schema; repeat to select more than one")
    parser.add_argument("--out", type=Path,
                        help="New output directory (default: compare/report_YYYYMMDD.HHMMSS "
                             "in local time; existing directories are not overwritten)")
    args = parser.parse_args(argv)
    if args.out is None:
        args.out = Path("compare") / datetime.now().strftime("report_%Y%m%d.%H%M%S")
    return args


def prepare_connection(connection):
    connection.set_session(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor() as cursor:
        # Refuse filtered reads rather than reporting equality under row-level security.
        cursor.execute("SET LOCAL row_security = off")
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL DateStyle = 'ISO, YMD'")
        cursor.execute("SET LOCAL IntervalStyle = 'postgres'")
        cursor.execute("SET LOCAL extra_float_digits = 3")
        cursor.execute("SET LOCAL bytea_output = 'hex'")
        cursor.execute("SET LOCAL search_path = pg_catalog")
        cursor.execute("SELECT current_database(), current_setting('server_version')")
        database, version = cursor.fetchone()
    return {"database": database, "server_version": version}


def discover_tables(connection, schemas=None):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT n.nspname, c.relname
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname <> 'information_schema'
              AND n.nspname !~ '^pg_'
              AND (%s::text[] IS NULL OR n.nspname = ANY(%s::text[]))
            ORDER BY n.nspname, c.relname
            """,
            (schemas, schemas),
        )
        return set(cursor.fetchall()) - EXCLUDED_TABLES


def read_table(connection, table):
    schema, name = table
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
                   a.attnotnull
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s AND c.relname = %s
              AND a.attnum > 0 AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            table,
        )
        columns = [
            {"name": column, "type": data_type, "not_null": not_null}
            for column, data_type, not_null in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT a.attname
            FROM pg_catalog.pg_constraint k
            JOIN pg_catalog.pg_class c ON c.oid = k.conrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            CROSS JOIN LATERAL unnest(k.conkey) WITH ORDINALITY AS key(attnum, position)
            JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum = key.attnum
            WHERE k.contype = 'p' AND n.nspname = %s AND c.relname = %s
            ORDER BY key.position
            """,
            table,
        )
        primary_key = [row[0] for row in cursor.fetchall()]
        if columns:
            fields = sql.SQL(", ").join(
                sql.SQL("{}::pg_catalog.text").format(sql.Identifier(column["name"]))
                for column in columns
            )
        else:
            fields = sql.SQL("1")
        # ONLY is essential: AGE label tables inherit from the base vertex/edge tables.
        cursor.execute(
            sql.SQL("SELECT {} FROM ONLY {}.{}").format(
                fields, sql.Identifier(schema), sql.Identifier(name)
            )
        )
        names = [column["name"] for column in columns]
        rows = [dict(zip(names, row)) for row in cursor]
    return {"columns": columns, "primary_key": primary_key, "rows": rows}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def index_rows(rows, primary_key):
    indexed = {}
    for row in rows:
        key = tuple(row[column] for column in primary_key)
        if key in indexed:
            raise ValueError(f"Duplicate primary key while comparing: {key!r}")
        indexed[key] = row
    return indexed


def compare_table(table, before, after):
    result = {
        "schema": table[0],
        "table": table[1],
        "status": "equal",
        "before_count": len(before["rows"]) if before is not None else None,
        "after_count": len(after["rows"]) if after is not None else None,
        "before_definition": (
            {key: before[key] for key in ("columns", "primary_key")}
            if before is not None else None
        ),
        "after_definition": (
            {key: after[key] for key in ("columns", "primary_key")}
            if after is not None else None
        ),
        "definition_changed": False,
        "comparison": "row_multiset",
        "removed": [],
        "added": [],
        "changed": [],
    }
    result["definition_changed"] = (
        result["before_definition"] != result["after_definition"]
    )
    if before is None:
        result["status"] = "table_added"
    elif after is None:
        result["status"] = "table_removed"

    before_rows = before["rows"] if before is not None else []
    after_rows = after["rows"] if after is not None else []
    if (before is not None and after is not None and before["primary_key"]
            and before["primary_key"] == after["primary_key"]):
        result["comparison"] = "primary_key"
        primary_key = before["primary_key"]
        old = index_rows(before_rows, primary_key)
        new = index_rows(after_rows, primary_key)
        for key in sorted(old.keys() | new.keys(), key=canonical):
            if key not in new:
                result["removed"].append({"row": old[key], "count": 1})
            elif key not in old:
                result["added"].append({"row": new[key], "count": 1})
            elif old[key] != new[key]:
                changes = {}
                for column in sorted(old[key].keys() | new[key].keys()):
                    old_present = column in old[key]
                    new_present = column in new[key]
                    if old_present != new_present or old[key][column] != new[key][column]:
                        changes[column] = {
                            "before_present": old_present,
                            "after_present": new_present,
                            "before": old[key].get(column),
                            "after": new[key].get(column),
                        }
                result["changed"].append({
                    "key": dict(zip(primary_key, key)),
                    "columns": changes,
                })
    else:
        old = Counter(canonical(row) for row in before_rows)
        new = Counter(canonical(row) for row in after_rows)
        for field, delta in (("removed", old - new), ("added", new - old)):
            result[field] = [
                {"row": json.loads(row), "count": delta[row]} for row in sorted(delta)
            ]
    if result["status"] == "equal" and (
        result["definition_changed"] or result["removed"] or result["added"]
        or result["changed"]
    ):
        result["status"] = "different"
    return result


def compare_databases(before_connection, after_connection, schemas=None):
    before_tables = discover_tables(before_connection, schemas)
    after_tables = discover_tables(after_connection, schemas)
    if schemas:
        found = {schema for schema, _ in before_tables | after_tables}
        missing = sorted(set(schemas) - found)
        if missing:
            raise ValueError("No tables in requested schema(s): " + ", ".join(missing))
    if not before_tables and not after_tables:
        raise ValueError("No tables found to compare")
    results = []
    for table in sorted(before_tables | after_tables):
        before = read_table(before_connection, table) if table in before_tables else None
        after = read_table(after_connection, table) if table in after_tables else None
        results.append(compare_table(table, before, after))
    return results


def row_counts(result):
    return (
        sum(item["count"] for item in result["removed"]),
        sum(item["count"] for item in result["added"]),
        len(result["changed"]),
    )


def markdown_cell(value):
    if value is None:
        return "null"
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def write_report(output, report):
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# BRA-DB strict comparison",
        "",
        f"- Before: {markdown_cell(report['before']['database'])}",
        f"- After: {markdown_cell(report['after']['database'])}",
        f"- Different tables: {report['different_tables']} / {len(report['tables'])}",
        "- Full differences: [report.json](./report.json)",
        "- All values are PostgreSQL text representations; JSON null means SQL NULL.",
        "- No ID/timestamp/log exclusions. Each physical table is read with ONLY.",
        "",
        "## 表の見方",
        "",
        "- **Schema / Table**: 比較したテーブルのスキーマ名とテーブル名です。",
        "- **Status**: `equal` はデータと定義が一致、`different` はデータまたは定義に差分ありです。"
        " `table_added` / `table_removed` はテーブル自体が片方のDBにだけ存在することを示します。",
        "- **Before rows / After rows**: 比較前後の行数です。テーブルが存在しない側は `null` です。",
        "- **Removed / Added**: Beforeにだけある行数 / Afterにだけある行数です。",
        "- **Changed**: 主キーが共通する比較で、値が変わった行の数です。変更列や前後の値は"
        " `report.json` の `changed[].columns` に記録されています。",
        "- **Definition**: 列名・型・NOT NULL・主キーの定義が前後で異なる場合は `True` です。",
        "- 主キーが両DBで共通するテーブルは主キーで行を対応付けます。共通の主キーがない場合は"
        "行全体を比較するため、変更行は `Changed` ではなく `Removed` と `Added` に数えられます。"
        "重複行がある場合はその件数も反映されます。",
        "- `different` は差分の存在を示すだけで、インポート不具合を自動判定するものではありません。"
        "詳細な行・列の差分は `report.json` を確認してください。",
        "",
        "| Schema | Table | Status | Before rows | After rows | Removed | Added | Changed | Definition |",
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for table in report["tables"]:
        removed, added, changed = row_counts(table)
        cells = [
            table["schema"], table["table"], table["status"],
            table["before_count"], table["after_count"],
            removed, added, changed, table["definition_changed"],
        ]
        lines.append("| " + " | ".join(markdown_cell(cell) for cell in cells) + " |")
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    args = parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError(f"Output directory already exists: {args.out}")
        config = {
            "host": args.host, "port": args.port,
            "connect_timeout": 10, "application_name": "compare_bra_db",
        }
        if args.user is not None:
            config["user"] = args.user
        if args.password is not None:
            config["password"] = args.password
        with ExitStack() as stack:
            before_connection = stack.enter_context(closing(
                psycopg2.connect(dbname=args.before_db, **config)
            ))
            after_connection = stack.enter_context(closing(
                psycopg2.connect(dbname=args.after_db, **config)
            ))
            before_info = prepare_connection(before_connection)
            after_info = prepare_connection(after_connection)
            tables = compare_databases(before_connection, after_connection, args.schema)
        different = sum(table["status"] != "equal" for table in tables)
        report = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "before": before_info,
            "after": after_info,
            "schemas": args.schema,
            "different_tables": different,
            "tables": tables,
        }
        write_report(args.out, report)
    except (psycopg2.Error, OSError, ValueError) as exc:
        print(f"Comparison failed: {exc}", file=sys.stderr)
        return 2
    for table in tables:
        removed, added, changed = row_counts(table)
        print(f"{table['schema']}.{table['table']}: {table['status']} "
              f"({table['before_count']} -> {table['after_count']}; "
              f"removed={removed}, added={added}, changed={changed})")
    print(f"Different tables: {different}/{len(tables)}; report: {args.out / 'report.md'}")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
