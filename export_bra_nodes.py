"""
export_bra_nodes.py
BRA-DB 全BRA Node 出力・完備性検証プログラム v0.3a

目的:
    import_bra_project.py の逆向き処理。BRA-DB（PostgreSQL + Apache AGE）から
    BRA Node・エッジ・回路を読み出し、
        (1) 構造化ファイル（CSV/JSON）として出力し、
        (2) 完備性レポート（件数・SQL/AGE整合・属性網羅・既知不具合の兆候）を出す。
    あわせて、起点選択のための選択元リスト（Project ID / Node ID）を出力する。

    パブコメ列の設計（田和辻さん）を待たずに着手できる「出力の器」であり、
    後からパブコメ列を足すだけで済むよう、まず出力本体と完備性を固める。
    同時に、取り込み側（import）で失われた情報を炙り出す検査にもなる。

セレクタ（出力対象BRANodeの絞り込み）:
    - Project ID     : MATCH (n:BRANode {project_id})                       … --project_id / --all
    - FRG部分木      : MATCH (root)-[:SUBNODE*0..]->(n)（プロジェクト境界内）… --project_id + --subtree_root
    - BIF器官（単層）: 本版では未実装（別途）

リストモード（起点を選ぶためのカタログ出力）:
    - --list projects : project_id + roi_label + tlf + ノード件数
    - --list nodes    : node_id + project_id + node_role + capability（既定=Requirementのみ / --all_roles で全種）

設計メモ（import_bra_project.py v2.6 / bradb_ddl_v4.sql に準拠）:
    - AGEグラフ層がBRANodeの現在状態のSSOT。属性はBRANode頂点から読む。
    - この環境のAGEは2引数版 cypher() のみ。値はCypherリテラルとして埋め込む。
    - BRANode標準プロパティ: node_id, project_id, node_role, capability, requirements,
      output_semantics, interface, implementation, region_category, current_version, contributor
    - node_role プレフィックス: R.=Requirement / C.=Capability / U.=Unit / A.=Assembly
    - エッジ: SUBNODE / PROJECTS_TO / MAPS_TO_BIF / MAPS_TO_LOCAL（MAPS_TO_LOCALはimport v3.0で追加）
    - 回路分類（import v3.0準拠）: WholeBIF実在→BIFCircuit（ID参照）/ 未登録→LocalCircuit（属性つき実体・審査前の待機状態）
    - LocalCircuit は MAPS_TO_LOCAL 経由で当該プロジェクトに紐づくものを出力（v0.3）。
      未参照のLocal定義はプロジェクト連結列が無いため絞り込みに含まれない（レポートで明示）。

対応バージョン:
    - import_bra_project.py v3.0（WholeBIF実在ベース分類・MAPS_TO_LOCAL）を前提とする。

変更履歴:
    v0.3a (2026-08-03): Apache AGE における関係プロパティ参照の互換性修正（バグ修正）
        - SUBNODEエッジ取得時、関係プロパティ order のドット参照（r.order）が
          構文エラーとなる環境があるため、ブラケット参照（r['order']）へ変更。

スコープ外（今後の拡張）:
    - BIF器官セレクタ（SABRA ID起点）。ROSETTAによるSABRA ID正規化を前提に別途実装。
    - BRAテンプレート（5シート）への完全なラウンドトリップ復元。

使用方法:
    # プロジェクト全体を出力
    python export_bra_nodes.py --project_id YT25ITcAssociativeMemory \
        --out ./export --host localhost --dbname bradb --user onodera --password xxxxxxxx

    # FRG部分木（起点ノード配下）を出力
    python export_bra_nodes.py --project_id YT25ITcAssociativeMemory \
        --subtree_root R.Associative-memory --out ./export \
        --host localhost --dbname bradb --user onodera --password xxxxxxxx

    # 全プロジェクト
    python export_bra_nodes.py --all --out ./export \
        --host localhost --dbname bradb --user onodera --password xxxxxxxx

    # 選択元リスト（起点候補）
    python export_bra_nodes.py --list projects --out ./export --user onodera --password xxx
    python export_bra_nodes.py --list nodes --out ./export --user onodera --password xxx           # Requirementのみ
    python export_bra_nodes.py --list nodes --project_id YT25ITcAssociativeMemory --all_roles ...  # 特定Pの全role

    # 完備性レポートのみ（ファイル出力なし）
    python export_bra_nodes.py --project_id YT25ITcAssociativeMemory --verify_only --user onodera --password xxx
"""

import argparse
import csv
import json
import logging
import os
import re
import sys
from datetime import datetime

import psycopg2
from psycopg2.extras import RealDictCursor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

GRAPH_NAME = "bradb_graph"

# BRANodeの標準プロパティ（import側 write_to_age と同一）
BRANODE_PROPS = [
    "node_id", "node_role", "capability", "requirements",
    "output_semantics", "interface", "implementation",
    "region_category", "current_version", "contributor",
]

# LocalCircuit（SQL bradb_local_circuits）の主要属性
LOCAL_CIRCUIT_COLS = [
    "circuit_id", "source_of_id", "names", "graph_order",
    "is_uniform", "transmitter", "modulation_type", "sub_circuit_ids", "contributor",
]


# =============================================================================
# Cypherリテラル・agtype ヘルパー
# =============================================================================

def _cypher_string_literal(s: str) -> str:
    """文字列を Cypher の単一引用符リテラルへ。バックスラッシュと引用符をエスケープ。"""
    escaped = s.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _cypher_value(v) -> str:
    """Python値を Cypher リテラルへ（本プログラムでは主に project_id / node_id 文字列に使用）。"""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return _cypher_string_literal(str(v))


def agt(v):
    """agtype の返り値（psycopg2 は str で返す）を Python 値へ変換する。"""
    if v is None:
        return None
    s = v if isinstance(v, str) else str(v)
    s = s.strip()
    if s == "" or s.lower() == "null":
        return None
    try:
        return json.loads(s)
    except Exception:
        return s.strip('"')


def _set_age_path(cur) -> None:
    cur.execute('SET search_path = ag_catalog, "$user", public')


def _safe_name(s: str) -> str:
    """ファイル名に使える形へ（区切り文字・空白・引用符を _ に）。"""
    return re.sub(r'[\\/\s\'"]+', "_", str(s))


# =============================================================================
# 取得（AGE / SQL）
# =============================================================================

def get_all_project_ids(cur) -> list:
    cur.execute("SELECT project_id FROM bradb_projects ORDER BY project_id")
    return [r["project_id"] for r in cur.fetchall()]


def get_project_meta(cur, project_id: str) -> dict:
    cur.execute("""
        SELECT project_id, roi_circuit_id, roi_label, tlf_description, tlf_label,
               contributor, import_status, cobrac_generated, cultivate_source, version
        FROM bradb_projects WHERE project_id = %s
    """, (project_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def _node_rows(cur, cypher_body: str) -> list:
    """RETURN {BRANODE_PROPS} を返すCypherを実行し、node dictのリストへ変換する。"""
    cur.execute(cypher_body)
    nodes = []
    for r in cur.fetchall():
        nodes.append({c: agt(r[c]) for c in BRANODE_PROPS})
    return nodes


def export_nodes_by_project(cur, project_id: str) -> list:
    """AGEグラフ層から当該プロジェクトの全BRANodeを属性つきで取得する（Projectセレクタ）。"""
    lit = _cypher_value(project_id)
    ret = ", ".join(f"n.{c}" for c in BRANODE_PROPS)
    as_cols = ", ".join(f"{c} agtype" for c in BRANODE_PROPS)
    nodes = _node_rows(cur, f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (n:BRANode {{project_id: {lit}}})
            RETURN {ret}
        $$) AS ({as_cols})
    """)
    for n in nodes:
        n["project_id"] = project_id
    return nodes


def export_nodes_by_subtree(cur, project_id: str, root_node_id: str) -> list:
    """FRGのSUBNODE階層で root 配下（root含む）のBRANodeを取得（プロジェクト境界内）（FRG部分木セレクタ）。"""
    plit = _cypher_value(project_id)
    rlit = _cypher_value(root_node_id)
    ret = ", ".join(f"n.{c}" for c in BRANODE_PROPS)
    as_cols = ", ".join(f"{c} agtype" for c in BRANODE_PROPS)
    nodes = _node_rows(cur, f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (root:BRANode {{project_id: {plit}, node_id: {rlit}}})-[:SUBNODE*0..]->(n:BRANode)
            WHERE n.project_id = {plit}
            RETURN DISTINCT {ret}
        $$) AS ({as_cols})
    """)
    for n in nodes:
        n["project_id"] = project_id
    return nodes


def export_edges(cur, project_id: str) -> list:
    """SUBNODE / PROJECTS_TO / MAPS_TO_BIF / MAPS_TO_LOCAL を当該プロジェクトのBRANode起点で取得する。"""
    lit = _cypher_value(project_id)
    edges = []

    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (a:BRANode {{project_id: {lit}}})-[r:SUBNODE]->(b:BRANode)
            RETURN a.node_id, b.node_id, r['order']
        $$) AS (from_id agtype, to_id agtype, ord agtype)
    """)
    for r in cur.fetchall():
        edges.append({"edge_type": "SUBNODE", "from": agt(r["from_id"]),
                      "to": agt(r["to_id"]), "prop": agt(r["ord"])})

    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (a:BRANode {{project_id: {lit}}})-[r:PROJECTS_TO]->(b)
            RETURN a.node_id, b.node_id, b.circuit_id, r.projection_type
        $$) AS (from_id agtype, to_node agtype, to_circuit agtype, ptype agtype)
    """)
    for r in cur.fetchall():
        to_node = agt(r["to_node"])
        to_circuit = agt(r["to_circuit"])
        edges.append({"edge_type": "PROJECTS_TO", "from": agt(r["from_id"]),
                      "to": to_node if to_node is not None else to_circuit,
                      "prop": agt(r["ptype"])})

    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (a:BRANode {{project_id: {lit}}})-[r:MAPS_TO_BIF]->(b:BIFCircuit)
            RETURN a.node_id, b.circuit_id
        $$) AS (from_id agtype, to_circuit agtype)
    """)
    for r in cur.fetchall():
        edges.append({"edge_type": "MAPS_TO_BIF", "from": agt(r["from_id"]),
                      "to": agt(r["to_circuit"]), "prop": None})

    # v0.3: MAPS_TO_LOCAL（BRANode → LocalCircuit）。import v3.0で追加された辺。
    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (a:BRANode {{project_id: {lit}}})-[r:MAPS_TO_LOCAL]->(b:LocalCircuit)
            RETURN a.node_id, b.circuit_id
        $$) AS (from_id agtype, to_circuit agtype)
    """)
    for r in cur.fetchall():
        edges.append({"edge_type": "MAPS_TO_LOCAL", "from": agt(r["from_id"]),
                      "to": agt(r["to_circuit"]), "prop": None})

    return edges


def export_local_circuits(cur, circuit_ids=None) -> list:
    """SQL bradb_local_circuits から LocalCircuit を取得する。

    circuit_ids を渡すとその集合に絞る（v0.3: プロジェクトのMAPS_TO_LOCAL参照先で絞り込み）。
    None の場合は全件（グローバル）。
    """
    cols = ", ".join(LOCAL_CIRCUIT_COLS)
    if circuit_ids is not None:
        if not circuit_ids:
            return []
        cur.execute(
            f"SELECT {cols} FROM bradb_local_circuits "
            f"WHERE circuit_id = ANY(%s) ORDER BY circuit_id",
            (list(circuit_ids),),
        )
    else:
        cur.execute(f"SELECT {cols} FROM bradb_local_circuits ORDER BY circuit_id")
    out = []
    for r in cur.fetchall():
        d = {"kind": "LocalCircuit"}
        d.update({c: r[c] for c in LOCAL_CIRCUIT_COLS})
        out.append(d)
    return out


def count_age_nodes(cur, project_id: str) -> int:
    lit = _cypher_value(project_id)
    cur.execute(f"""
        SELECT cnt::text::int AS cnt FROM cypher('{GRAPH_NAME}', $$
            MATCH (n:BRANode {{project_id: {lit}}}) RETURN count(n)
        $$) AS (cnt agtype)
    """)
    return cur.fetchone()["cnt"]


def count_sql_history_nodes(cur, project_id: str) -> int:
    cur.execute("""
        SELECT COUNT(DISTINCT h.node_id) AS cnt
        FROM bradb_bra_node_history h
        JOIN bradb_projects p ON p.project_key = h.project_key
        WHERE p.project_id = %s
    """, (project_id,))
    return cur.fetchone()["cnt"]


# =============================================================================
# リストモード（選択元カタログ）
# =============================================================================

def list_projects(cur) -> list:
    cur.execute("""
        SELECT p.project_id, p.roi_label, p.tlf_description,
               COUNT(DISTINCT h.node_id) AS node_count
        FROM bradb_projects p
        LEFT JOIN bradb_bra_node_history h ON h.project_key = p.project_key
        GROUP BY p.project_id, p.roi_label, p.tlf_description
        ORDER BY p.project_id
    """)
    return [dict(r) for r in cur.fetchall()]


def list_nodes(cur, project_id=None, all_roles=False) -> list:
    conds = []
    if project_id:
        conds.append(f"n.project_id = {_cypher_value(project_id)}")
    if not all_roles:
        conds.append("n.node_role = 'Requirement'")
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    cols = ["node_id", "project_id", "node_role", "capability"]
    ret = ", ".join(f"n.{c}" for c in cols)
    as_cols = ", ".join(f"{c} agtype" for c in cols)
    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (n:BRANode)
            {where}
            RETURN {ret}
        $$) AS ({as_cols})
    """)
    return [{c: agt(r[c]) for c in cols} for r in cur.fetchall()]


# =============================================================================
# 完備性レポート
# =============================================================================

def build_completeness_report(cur, project_id, nodes, edges, bif, local,
                              scope="project", subtree_root=None) -> dict:
    edge_counts = {}
    for e in edges:
        edge_counts[e["edge_type"]] = edge_counts.get(e["edge_type"], 0) + 1

    key_attrs = ["capability", "requirements", "output_semantics", "node_role"]
    null_counts = {a: sum(1 for n in nodes if not n.get(a)) for a in key_attrs}

    report = {
        "project_id": project_id,
        "scope": scope,
        "subtree_root": subtree_root,
        "generated_at": datetime.now().isoformat(),
        "node_count_exported": len(nodes),
        "edge_counts": edge_counts,
        "bif_circuit_count": len(bif),          # WholeBIFに実在＝BIF（参照）
        "local_circuit_count": len(local),      # WholeBIF未登録＝Local（待機状態）
        "attr_null_counts": null_counts,
        "warnings": [],
    }

    if scope in ("project", "all"):
        age_cnt = count_age_nodes(cur, project_id)
        sql_cnt = count_sql_history_nodes(cur, project_id)
        report["node_count_age"] = age_cnt
        report["node_count_sql_history"] = sql_cnt
        report["node_count_match"] = (age_cnt == sql_cnt == len(nodes))
        if not report["node_count_match"]:
            report["warnings"].append(
                f"ノード件数が不一致: AGE={age_cnt}, 出力={len(nodes)}, SQL履歴={sql_cnt}。")
    else:  # subtree
        report["node_count_age"] = None
        report["node_count_sql_history"] = None
        report["node_count_match"] = None
        report["warnings"].append(
            "subtreeスコープのため全プロジェクトのAGE/SQL整合チェックは省略（Projectモードで確認可）。")

    # v0.3: MAPS_TO_LOCAL の参照先が bradb_local_circuits に実体を持つか（取り込みの完備性）。
    #       import v3.0 では Local回路は属性つきで格納されるべき。辺があるのに行が無い＝不整合。
    local_ids = {lc.get("circuit_id") for lc in local}
    dangling = sorted({e["to"] for e in edges
                       if e["edge_type"] == "MAPS_TO_LOCAL" and e["to"]
                       and e["to"] not in local_ids})
    if dangling:
        report["warnings"].append(
            f"MAPS_TO_LOCAL の参照先が bradb_local_circuits に見つかりません: {dangling}。"
            "LocalCircuitの実体（属性）が取り込まれていない可能性（要確認）。")

    # 注記: プロジェクト連結列は無いが、v3.0の MAPS_TO_LOCAL 辺経由でプロジェクトのLocalに絞り込み済み。
    #       ただし、どのノードからも参照されないLocal定義（未参照回路）は絞り込みに含まれない。
    report["warnings"].append(
        "注意: LocalCircuitは MAPS_TO_LOCAL で当該プロジェクトに紐づくもののみ出力。"
        "どのノードからも参照されない未参照Local定義は含まれない（bradb_local_circuits にプロジェクト連結列が無いため）。")
    return report


def print_report(report: dict) -> None:
    tail = f", root={report['subtree_root']}" if report.get("subtree_root") else ""
    logger.info("===== 完備性レポート: %s (scope=%s%s) =====",
                report["project_id"], report["scope"], tail)
    if report["scope"] in ("project", "all"):
        logger.info("BRANode 件数  AGE=%s / 出力=%s / SQL履歴=%s → 一致: %s",
                    report["node_count_age"], report["node_count_exported"],
                    report["node_count_sql_history"], report["node_count_match"])
    else:
        logger.info("BRANode 件数（subtree出力）=%s", report["node_count_exported"])
    logger.info("エッジ件数: %s", report["edge_counts"])
    logger.info("BIFCircuit(WholeBIF実在・参照)=%s / LocalCircuit(未登録・当該P)=%s",
                report["bif_circuit_count"], report["local_circuit_count"])
    logger.info("主要属性NULL件数: %s", report["attr_null_counts"])
    for w in report["warnings"]:
        logger.warning(w)


# =============================================================================
# 出力
# =============================================================================

def _write_csv(path, rows, fieldnames):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow(row)


def write_outputs(outdir, tag, nodes, edges, circuits, report, fmt):
    os.makedirs(outdir, exist_ok=True)
    prefix = os.path.join(outdir, _safe_name(tag))

    if fmt == "json":
        with open(f"{prefix}_export.json", "w", encoding="utf-8") as f:
            json.dump({"nodes": nodes, "edges": edges, "circuits": circuits,
                       "report": report}, f, ensure_ascii=False, indent=2)
        logger.info("出力: %s_export.json", prefix)
    else:
        _write_csv(f"{prefix}_nodes.csv", nodes,
                   ["node_id", "project_id"] + [c for c in BRANODE_PROPS if c != "node_id"])
        _write_csv(f"{prefix}_edges.csv", edges, ["edge_type", "from", "to", "prop"])
        _write_csv(f"{prefix}_circuits.csv", circuits,
                   ["kind", "circuit_id"] + [c for c in LOCAL_CIRCUIT_COLS if c != "circuit_id"])
        logger.info("出力: %s_nodes.csv / _edges.csv / _circuits.csv", prefix)

    with open(f"{prefix}_completeness.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    logger.info("出力: %s_completeness.json", prefix)


def write_list(outdir, name, rows, fieldnames, fmt):
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"list_{name}")
    if fmt == "json":
        with open(f"{path}.json", "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)
        logger.info("出力: %s.json (%d件)", path, len(rows))
    else:
        _write_csv(f"{path}.csv", rows, fieldnames)
        logger.info("出力: %s.csv (%d件)", path, len(rows))


# =============================================================================
# エクスポート1件
# =============================================================================

def export_one(cur, project_id, outdir, fmt, verify_only, subtree_root=None) -> dict:
    meta = get_project_meta(cur, project_id)
    if meta is None:
        logger.error("project_id=%s は bradb_projects に存在しません", project_id)
        return None

    if subtree_root:
        nodes = export_nodes_by_subtree(cur, project_id, subtree_root)
        if not nodes:
            logger.error("subtree起点が見つかりません: project_id=%s, node_id=%s",
                         project_id, subtree_root)
            return None
        scope = "subtree"
    else:
        nodes = export_nodes_by_project(cur, project_id)
        scope = "project"

    scope_ids = {n["node_id"] for n in nodes}
    edges = export_edges(cur, project_id)
    if subtree_root:
        edges = [e for e in edges if e["from"] in scope_ids]

    bif_ids = sorted({e["to"] for e in edges
                      if e["edge_type"] == "MAPS_TO_BIF" and e["to"]})
    bif = [{"kind": "BIFCircuit", "circuit_id": cid} for cid in bif_ids]

    # v0.3: LocalCircuitは、当該プロジェクトのノードが MAPS_TO_LOCAL で参照する回路に絞る
    #       （import v3.0で辺が張られるようになったため、グラフ経由でプロジェクトに紐づけ可能）。
    local_ref_ids = sorted({e["to"] for e in edges
                            if e["edge_type"] == "MAPS_TO_LOCAL" and e["to"]})
    local = export_local_circuits(cur, circuit_ids=local_ref_ids)
    circuits = bif + local

    report = build_completeness_report(cur, project_id, nodes, edges, bif, local,
                                       scope=scope, subtree_root=subtree_root)
    print_report(report)

    if not verify_only:
        tag = project_id if not subtree_root else f"{project_id}__{subtree_root}"
        write_outputs(outdir, tag, nodes, edges, circuits, report, fmt)
    return report


# =============================================================================
# メイン
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="BRA-DB 全BRA Node出力・完備性検証 / 選択元リスト出力")

    parser.add_argument("--list", choices=["projects", "nodes"],
                        help="リストモード: 選択元カタログを出力（projects / nodes）")

    parser.add_argument("--project_id", help="対象プロジェクトID（Projectセレクタ / スコープ指定）")
    parser.add_argument("--all", action="store_true", help="全プロジェクトを出力")
    parser.add_argument("--subtree_root",
                        help="FRG部分木セレクタの起点Node ID（--project_id と併用）")

    parser.add_argument("--all_roles", action="store_true",
                        help="[--list nodes] 全node_roleを出力（既定はRequirementのみ）")

    parser.add_argument("--out", default="./export", help="出力ディレクトリ（デフォルト: ./export）")
    parser.add_argument("--format", choices=["csv", "json"], default="csv", help="出力形式")
    parser.add_argument("--verify_only", action="store_true",
                        help="[エクスポート] 完備性レポートのみ（ファイル出力なし）")

    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", default=5432, type=int)
    parser.add_argument("--dbname", default="bradb")
    parser.add_argument("--user", required=True)
    parser.add_argument("--password", required=True)
    args = parser.parse_args()

    db_config = {"host": args.host, "port": args.port, "dbname": args.dbname,
                 "user": args.user, "password": args.password}

    # 事前バリデーション（DB接続前）
    if not args.list:
        if args.subtree_root and not args.project_id:
            parser.error("--subtree_root は --project_id と併用してください")
        if not (args.project_id or args.all or args.subtree_root):
            parser.error("エクスポートは --project_id / --all / --subtree_root、"
                         "またはリストモード --list を指定してください")

    conn = psycopg2.connect(**db_config)
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                _set_age_path(cur)

                # ---- リストモード ----
                if args.list == "projects":
                    rows = list_projects(cur)
                    logger.info("Project一覧: %d件", len(rows))
                    if not args.verify_only:
                        write_list(args.out, "projects", rows,
                                   ["project_id", "roi_label", "tlf_description", "node_count"],
                                   args.format)
                    return
                if args.list == "nodes":
                    rows = list_nodes(cur, project_id=args.project_id, all_roles=args.all_roles)
                    logger.info("Node一覧: %d件 (%s)", len(rows),
                                "全role" if args.all_roles else "Requirementのみ")
                    if not args.verify_only:
                        write_list(args.out, "nodes", rows,
                                   ["node_id", "project_id", "node_role", "capability"],
                                   args.format)
                    return

                # ---- エクスポートモード ----
                if args.subtree_root:
                    if not args.project_id:
                        parser.error("--subtree_root は --project_id と併用してください")
                    export_one(cur, args.project_id, args.out, args.format,
                               args.verify_only, subtree_root=args.subtree_root)
                    return

                if args.all:
                    targets = get_all_project_ids(cur)
                elif args.project_id:
                    targets = [args.project_id]
                else:
                    parser.error("エクスポートは --project_id / --all / --subtree_root、"
                                 "またはリストモード --list を指定してください")

                if not targets:
                    logger.warning("対象プロジェクトがありません")
                    return
                logger.info("対象プロジェクト: %d件", len(targets))
                failed = 0
                for pid in targets:
                    rep = export_one(cur, pid, args.out, args.format, args.verify_only)
                    if rep is None or rep.get("node_count_match") is False:
                        failed += 1
                if failed:
                    logger.warning("完備性チェックで注意ありのプロジェクト: %d件", failed)
    finally:
        conn.close()
        logger.info("完了")


if __name__ == "__main__":
    main()
