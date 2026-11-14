"""
export_bra_nodes.py
BRA-DB 全BRA Node 出力・完備性検証プログラム v1.1

目的:
    import_bra_project.py の逆向き処理。BRA-DB（PostgreSQL + Apache AGE）から
    BRA Node・エッジ・回路を読み出し、
        (1) 構造化ファイル（CSV/JSON）として出力し、
        (2) 完備性レポート（件数・SQL/AGE整合・属性網羅・既知不具合の兆候）を出す。
    あわせて、起点選択のための選択元リスト（Project ID / Node ID）を出力する。

    BRAシート形式では入力列のみを出力し、数式で計算される列は出力しない。
    あわせて、取り込み側（import）で失われた情報の検査にも利用できる。

セレクタ（出力対象BRANodeの絞り込み）:
    - Project ID     : MATCH (n:BRANode {project_id})                       … --project_id / --all
    - FRG部分木      : MATCH (root)-[:SUBNODE*0..]->(n)（プロジェクト境界内）… --project_id + --subtree_root
    - BIF器官（単層）: 本版では未実装（別途）

リストモード（起点を選ぶためのカタログ出力）:
    - --format bra_sheets : Projectと4データシートの入力列をCSV出力
    - --list projects : project_id + project_kind + roi_label + tlf + ノード件数
    - --list nodes    : node_id + project_id + node_role + capability + requirements + circuit_id
                        （既定=全ロール / --role で絞り込み）

設計メモ（import_bra_project.py v2.6 / bradb_ddl_v4.sql に準拠）:
    - AGEグラフ層がBRANodeの現在状態のSSOT。属性はBRANode頂点から読む。
    - この環境のAGEは2引数版 cypher() のみ。値はCypherリテラルとして埋め込む。
    - BRANode標準プロパティ: node_id, project_id, node_role, capability, requirements,
      output_semantics, interface, implementation, region_category, current_version, contributor
    - node_role プレフィックス: R.=Requirement / C.=Capability / U.=Uniform / A.=Assembly
      （オントロジー 5.1.1節。v4.1で Unit→Uniform / Action→Assembly に是正）
    - エッジ: SUBNODE / PROJECTS_TO / MAPS_TO_BIF / MAPS_TO_LOCAL
      ＋ PROJECTS（Circuit間の投射・Connectionsシート由来。import v3.1で追加）
    - 回路分類（import v3.1準拠）: 承認済みBIF正本に実在→BIFCircuit / 未登録→LocalCircuit
      v4.1でBIFCircuitも属性つき実体となり、bradb_local_circuits に circuit_kind='bif' で格納される。
    - LocalCircuit は MAPS_TO_LOCAL 経由で当該プロジェクトに紐づくものを出力（v0.3）。
      未参照のLocal定義はプロジェクト連結列が無いため絞り込みに含まれない（レポートで明示）。

対応バージョン:
    - import_bra_project.py v3.1 / bradb_ddl_v4.sql + bradb_migration_v4_to_v41.sql を前提とする。

変更履歴:
    v1.1 (2026-11-08): DDL v4.7 の新しい列に対応（import v3.17）
        - FRG の Subnodes / Projected Circuits は、保存済みの並びがAGEエッジと
          同じ要素ならシート上の順序で出力する。
        - FRG の Capability&Mechanism は、保存済みの原文を分割した結果が
          capability / mechanism と一致すれば原文を出力する。
        - Implementation of Uniform Circuit / Requirements Realization by Interface /
          Connections の Project ID を専用列から出力する。
        - References の Contributor / Project ID と Circuits の Super Class / Project ID を
          専用列から出力する。References の Contributor は取り込み実行者ではなく
          シート上の値を出力する。
    v1.0 (2026-11-08): BRAシートのデータシートは手動入力列のみ出力する。
        - ヘッダー名で列を選択し、FRGの同名転記列は出力しない。
        - 保存済みのSQL属性とAGEエッジから入力値を復元する。
    v0.9 (2026-09-22): BRAシート出力のファイル名をシート名の大文字小文字に合わせるよう変更（仕様変更）
        - {project_id}_Project.csv / References.csv / Circuits.csv /
          Connections.csv / FRG.csv の命名で出力する。
    v0.8 (2026-08-18): Circuit包含関係の出力に対応（機能追加）
        - HAS_SUBCIRCUIT エッジ（Circuit → Sub-Circuit）を出力に含める。
          import v3.8 で追加されたもので、従来はSQL層のJSONB配列としてのみ
          保持されグラフ探索できなかった。
    v0.7 (2026-08-15): --list nodes の既定と取得元を修正（不具合修正）
        - --list nodes が既定で node_role='Requirement' に絞っており、
          出力が R.XXXX だけになっていた。既定を全ロールに変更し、
          絞り込みは --role で明示指定する形にした（--all_roles は互換のため受理）。
        - 取得元を AGE から SQL層（bradb_bra_nodes）へ変更。
          import v3.4 で capability 等の属性がAGEから外れており、
          このままでは capability が常に空になっていた。
    v0.6 (2026-08-15): データ領域の一本化に追随（設計変更）
        - BRANode を SQL層（bradb_bra_nodes）から読む。
          import v3.4 で属性の正がSQLへ移り、AGEは構造探索用の最小限になった。
        - --format bra_sheets を、本体テーブルからの再構成に変更。
          v0.5 は bradb_source_rows（取り込み時点の原本）から復元していたため、
          取り込み後の編集が反映されなかった。本体テーブルの明示列と extra JSONB を
          bradb_projects.sheet_headers の列順に沿って組み直す。
    v0.5 (2026-08-05): v4.2スキーマ追随・BRAシート復元（機能追加）
        - Connection を SQL層（bradb_connections）から読む。
          v3.2 で属性の正がSQL層に移り、AGEのPROJECTSエッジは最小限になったため。
          論文上の回路名（sender_notation / receiver_notation）を出力に含む。
        - --format bra_sheets を追加。bradb_source_rows の原本行から
          取り込み元と同じ5シート構成（project/references/circuits/connections/frg）
          を復元する。取り込みが解釈しなかった列も含めて復元される。
        - 完備性レポートに原本行の保持状況を追加。
    v0.4 (2026-08-05): v4.1スキーマ追随（機能追加）
        - PROJECTS エッジ（Circuit間の投射・Connection）のエクスポートを追加。
          BIFのみプロジェクト（project_kind='bif'）では、これが出力の本体となる。
          従来はBRANode起点の辺しか出しておらず、Connectionが全く出力されなかった。
        - Circuitの出力列に circuit_kind / region / layer / 認可3列を追加。
        - BIFCircuit を circuit_id のみの参照から、属性つき実体の出力に変更。
        - project_kind を扱い、BIFのみプロジェクトではBRANode不在を正常として扱う
          （従来はノード0件で「不一致」警告が出ていた）。
        - node_role の Unit→Uniform 是正に追随（--list nodes の既定フィルタ等）。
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
    python export_bra_nodes.py --list nodes --project_id YT25ITcAssociativeMemory ...        # 特定Pの全ノード
    python export_bra_nodes.py --list nodes --role Requirement ...                          # R.ノードのみ

    # 完備性レポートのみ（ファイル出力なし）
    python export_bra_nodes.py --project_id YT25ITcAssociativeMemory --verify_only --user onodera --password xxx

BRAシート出力:
    --format bra_sheets はProjectシートをそのまま出力し、References / Circuits /
    Connections / FRGは入力項目のみを固定の列順で出力する。数式列は含まないため、
    テンプレートへ列名ごとに転記し、数式計算後のシートを再インポートする。
    現行インポーターが保存しない値（CircuitsのSuper Class、References/Circuitsの
    Project ID、Capability&Mechanismの符号化スキーム部分など）は復元できない。
    SubnodesとProjected Circuitsは保存済みAGEエッジから再構成するため、
    未作成のエッジは復元できず、Projected Circuitsの元の順序も保持されない。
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

from import_bra_project import CAPABILITY_MECHANISM_DELIMITER, _split_capability_mechanism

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

# Circuit（SQL bradb_local_circuits）の主要属性。
# v4.1で本テーブルは local / bif 双方を収容する Circuit マスタに一般化された。
CIRCUIT_COLS = [
    "circuit_id", "circuit_kind", "source_of_id", "names", "graph_order",
    "is_uniform", "transmitter", "modulation_type", "sub_circuit_ids",
    "region", "layer", "approval_status", "approval_source", "verified_at",
    "contributor",
]
# 後方互換のための別名（v0.3以前の呼称）
LOCAL_CIRCUIT_COLS = CIRCUIT_COLS

# bradb_connections の出力列（v4.2）。
CONNECTION_COLS = [
    "sender_circuit_id", "receiver_circuit_id",
    "sender_relation", "receiver_relation",
    "sender_notation", "receiver_notation",
    "reference_id", "taxon", "measurement_method",
    "pointers_on_literature", "pointers_on_figure", "in_depth_literature",
    "size", "comments", "derived_flow",
    "approval_status", "approval_source", "source_row_no",
]

# AGE の PROJECTS エッジが保持する最小限のプロパティ（構造探索用）。
# sender/receiver relation は投射の向きではなく、Circuit IDと文献記載回路名との
# 粒度関係（オントロジー 4.2.3）。向きは derived_flow（Comments列由来）に入る。
PROJECTS_EDGE_PROPS = [
    "connection_key", "derived_flow", "approval_status",
]

BRA_SHEET_INPUT_FIELDS = {
    "references": (
        "DOI", "BibTex", "Litterature type", "Alternative URL",
        "Contributor", "Project ID",
    ),
    "circuits": (
        "Circuit ID", "Source of ID", "Names", "DHBA: graph_order",
        "Sub-Circuits", "Super Class", "Uniform", "Transmitter", "Modulation Type",
        "Size", "Output Semantics (0)", "Physiological Data", "Comments",
        "Contributor", "Project ID",
    ),
    "connections": (
        "Sender Circuit ID (sCID)", "sCID relation", "Notation of sCID in Literature",
        "Receiver Circuit ID (rCID)", "rCID relation", "Notation of rCID in Literature",
        "Size", "Comments", "Reference ID", "Taxon", "Measurement method",
        "Pointers on literature", "Pointers on figure", "In-depth literature",
        "Contributor", "Project ID",
    ),
    "frg": (
        "Node ID", "Subnodes", "Circuit ID", "Projected Circuits",
        "Capability&Mechanism", "Implementation of Uniform Circuit",
        "Requirements Realization by Interface", "Requirements", "Output Semantics",
        "Comments",
    ),
}

BRA_SHEET_INPUT_ALIASES = {
    "references": {"Litterature type": ("Literature type",)},
    "circuits": {
        "DHBA: graph_order": ("DHBA: graph order", "graph_order", "graph order"),
        "Sub-Circuits": ("Sub circuits",),
        "Modulation Type": ("Functional form Type",),
    },
    "connections": {
        "Sender Circuit ID (sCID)": ("Sender Circuit ID",),
        "sCID relation": ("Sender relation",),
        "Notation of sCID in Literature": ("Notation of sender in Literature",),
        "Receiver Circuit ID (rCID)": ("Receiver Circuit ID",),
        "rCID relation": ("Receiver relation",),
        "Notation of rCID in Literature": ("Notation of receiver in Literature",),
        "In-depth literature": ("In depth literature",),
    },
    "frg": {"Capability&Mechanism": ("Capability & Mechanism",)},
}

BRA_SHEET_DB_COLUMNS = {
    "references": {
        "alt_url": "url", "contributor": "sheet_contributor",
        "project_id": "sheet_project_id",
    },
    "circuits": {
        "sub_circuits": "sub_circuit_ids", "uniform": "is_uniform",
        "project_id": "sheet_project_id",
    },
    "connections": {
        "sender": "sender_circuit_id", "s_relation": "sender_relation",
        "s_notation": "sender_notation", "receiver": "receiver_circuit_id",
        "r_relation": "receiver_relation", "r_notation": "receiver_notation",
        "measurement": "measurement_method", "pointers_lit": "pointers_on_literature",
        "pointers_fig": "pointers_on_figure", "in_depth": "in_depth_literature",
        "project_id": "sheet_project_id",
    },
    "frg": {"projected": "projected_circuits"},
}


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
               contributor, import_status, cobrac_generated, cultivate_source, version,
               project_kind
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
    """当該プロジェクトの全BRANodeを属性つきで取得する（Projectセレクタ）。

    v0.6: import v3.4 で属性の正が SQL層（bradb_bra_nodes）へ移ったため、
    AGEではなくこちらを読む。AGE層は node_id / project_id / node_role のみを持ち、
    構造探索（SUBNODE等）に用いる。
    """
    cur.execute("""
        SELECT n.node_id, p.project_id, n.node_role, n.capability, n.requirements,
               n.output_semantics, n.interface, n.implementation, n.region_category,
               n.circuit_id, n.comments, n.current_version, n.contributor,
               n.source_row_no
        FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
        WHERE p.project_id = %s
        ORDER BY n.source_row_no NULLS LAST, n.node_id
    """, (project_id,))
    return [dict(r) for r in cur.fetchall()]


def export_nodes_by_subtree(cur, project_id: str, root_node_id: str) -> list:
    """FRGのSUBNODE階層で root 配下（root含む）のBRANodeを取得（FRG部分木セレクタ）。

    v0.6: 階層の絞り込みはAGE（構造）で行い、属性はSQL層から引く。
    """
    plit = _cypher_value(project_id)
    rlit = _cypher_value(root_node_id)
    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (root:BRANode {{project_id: {plit}, node_id: {rlit}}})
            OPTIONAL MATCH (root)-[:SUBNODE*0..]->(n:BRANode)
            RETURN n.node_id
        $$) AS (node_id agtype)
    """)
    ids = [agt(r["node_id"]) for r in cur.fetchall()]
    ids = [i for i in ids if i]
    if not ids:
        return []
    cur.execute("""
        SELECT n.node_id, p.project_id, n.node_role, n.capability, n.requirements,
               n.output_semantics, n.interface, n.implementation, n.region_category,
               n.circuit_id, n.comments, n.current_version, n.contributor,
               n.source_row_no
        FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
        WHERE p.project_id = %s AND n.node_id = ANY(%s)
        ORDER BY n.source_row_no NULLS LAST, n.node_id
    """, (project_id, ids))
    return [dict(r) for r in cur.fetchall()]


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
    # ※ v4.1ではBIF正本のCircuitがBIFCircuitラベルを持つため、ラベル無しで受ける
    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (a:BRANode {{project_id: {lit}}})-[r:MAPS_TO_LOCAL]->(b)
            RETURN a.node_id, b.circuit_id
        $$) AS (from_id agtype, to_circuit agtype)
    """)
    for r in cur.fetchall():
        edges.append({"edge_type": "MAPS_TO_LOCAL", "from": agt(r["from_id"]),
                      "to": agt(r["to_circuit"]), "prop": None})

    return edges


def export_projects_edges(cur, project_id: str) -> list:
    """Connection（Circuit間の投射）を SQL層 bradb_connections から取得する。

    v0.5: import v3.2 で属性の正がSQL層へ移った（AGEのPROJECTSエッジは
    project_id / connection_key / derived_flow / approval_status のみ）。
    したがって属性はSQLから読む。AGEは構造探索の用途に限る。
    """
    cols = ", ".join(CONNECTION_COLS)
    cur.execute(f"""
        SELECT {cols}
        FROM bradb_connections c
        JOIN bradb_projects p USING (project_key)
        WHERE p.project_id = %s
        ORDER BY c.source_row_no NULLS LAST, c.connection_key
    """, (project_id,))
    out = []
    for r in cur.fetchall():
        rec = {"edge_type": "PROJECTS",
               "from": r["sender_circuit_id"], "to": r["receiver_circuit_id"]}
        rec.update({c: r[c] for c in CONNECTION_COLS})
        out.append(rec)
    logger.info("Connection（bradb_connections）: %d件", len(out))
    return out


def export_subcircuit_edges(cur, project_id: str) -> list:
    """HAS_SUBCIRCUIT（Circuit → Sub-Circuit の包含関係）を取得する。

    包含は木ではなくDAG（同一Circuitが複数の親に属しうる）。
    当該プロジェクトが定義したCircuitを親とするエッジに限定する。
    """
    lit = _cypher_value(project_id)
    cur.execute(f"""
        SELECT * FROM cypher('{GRAPH_NAME}', $$
            MATCH (p)-[e:HAS_SUBCIRCUIT]->(c)
            WHERE p.origin_project_id = {lit}
            RETURN p.circuit_id, c.circuit_id, e['order']
        $$) AS (parent agtype, child agtype, ord agtype)
    """)
    out = [{"edge_type": "HAS_SUBCIRCUIT",
            "from": agt(r["parent"]), "to": agt(r["child"]), "prop": agt(r["ord"])}
           for r in cur.fetchall()]
    logger.info("HAS_SUBCIRCUIT（Circuit包含）: %d件", len(out))
    return out


def export_bra_sheets_data(cur, project_id: str, edges=None, *, render_input=True) -> dict:
    """本体テーブルからBRAシートを再構成するためのデータを集める。

    v0.6: 取り込み時点の原本（旧 bradb_source_rows）ではなく、
    現在の本体テーブルから組み立てる。編集が反映されるようにするため。

    render_input=False の場合、行数の集計だけに使い入力値の再構成は行わない。
    戻り値: {sheet: {"columns": [列名...], "mapped": {列番号: 対応名},
                    "rows": [[値...], ...]}}
    """
    cur.execute("""
        SELECT project_key, sheet_headers, sheet_meta
        FROM bradb_projects WHERE project_id = %s
    """, (project_id,))
    prow = cur.fetchone()
    if prow is None:
        return {}
    project_key = prow["project_key"]
    headers = prow["sheet_headers"] or {}
    if isinstance(headers, str):
        headers = json.loads(headers)
    if not headers:
        logger.warning("sheet_headers がありません。--format bra_sheets での復元はできません "
                       "（import v3.4 より前に取り込まれた可能性）")
        return {}

    # シートごとの取得元と、行を並べる基準
    queries = {
        "references": ("""SELECT l.* FROM bradb_literature l
                          JOIN bradb_project_literature pl USING (literature_key)
                          WHERE pl.project_key = %s AND l.source_row_no IS NOT NULL
                          ORDER BY l.source_row_no""", (project_key,)),
        "circuits":   ("""SELECT * FROM bradb_local_circuits
                          WHERE origin_project_key = %s
                          ORDER BY source_row_no NULLS LAST, circuit_id""", (project_key,)),
        "connections":("""SELECT * FROM bradb_connections
                          WHERE project_key = %s
                          ORDER BY source_row_no NULLS LAST, connection_key""", (project_key,)),
        "frg":        ("""SELECT * FROM bradb_bra_nodes
                          WHERE project_key = %s
                          ORDER BY source_row_no NULLS LAST, node_id""", (project_key,)),
    }

    if render_input and "frg" in headers:
        if edges is None:
            edges = export_edges(cur, project_id)
        frg_edges = _frg_sheet_edge_values(edges)
    else:
        frg_edges = {}

    out = {}
    for sheet, spec in headers.items():
        if sheet not in queries:
            continue
        columns = spec.get("columns") or []
        mapped = {int(k): v for k, v in (spec.get("mapped") or {}).items()}
        sql, params = queries[sheet]
        cur.execute(sql, params)
        rows = []
        for rec in cur.fetchall():
            extra = rec.get("extra") or {}
            if isinstance(extra, str):
                extra = json.loads(extra)
            line = []
            for i, cname in enumerate(columns):
                field = mapped.get(i)
                db_col = BRA_SHEET_DB_COLUMNS.get(sheet, {}).get(field, field)
                if render_input and sheet == "frg" and field in ("subnodes", "projected"):
                    line.append(_frg_enumerated_value(
                        rec.get(db_col), frg_edges.get((field, rec["node_id"]), [])))
                elif render_input and sheet == "frg" and field == "capability" and db_col in rec:
                    line.append(_frg_capability_value(rec))
                elif db_col and not db_col.startswith("__") and db_col in rec:
                    if render_input and sheet == "circuits" and db_col == "sub_circuit_ids":
                        line.append(_sheet_enumerated(rec[db_col]))
                    elif render_input and sheet == "circuits" and db_col == "is_uniform" \
                            and isinstance(rec[db_col], bool):
                        line.append("TRUE" if rec[db_col] else "FALSE")
                    else:
                        line.append(_sheet_value(rec[db_col]))
                else:
                    # 解釈しない列は extra から。列名が空の場合は位置で識別する。
                    key = (cname or "").strip() or f"__col{i + 1}"
                    line.append(_sheet_value(extra.get(key, "")))
            rows.append(line)
        out[sheet] = {"columns": columns, "mapped": mapped, "rows": rows}

    meta = prow["sheet_meta"]
    if meta:
        if isinstance(meta, str):
            meta = json.loads(meta)
        # Projectシートは縦持ちのため、1行目をヘッダーとみなさずそのまま出す
        out["project"] = {"columns": None, "rows": meta}
    if out:
        logger.info("BRAシート再構成: %s",
                    ", ".join(f"{k}={len(v['rows'])}行" for k, v in sorted(out.items())))
    return out


def _sheet_value(v):
    """DB値をシートのセル文字列に戻す。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _sheet_enumerated(values):
    """列挙値をBRAシートのセミコロン区切りに戻す。"""
    if values is None:
        return ""
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError(f"BRAシートの列挙値は文字列のリストである必要があります: {values!r}")
    return ";\n".join(values) + ";" if values else ""


def _frg_sheet_edge_values(edges):
    grouped = {}
    for edge in edges:
        field = {"SUBNODE": "subnodes", "PROJECTS_TO": "projected"}.get(edge["edge_type"])
        if field is None:
            continue
        source, target = edge.get("from"), edge.get("to")
        if not source or not target:
            logger.warning("FRGの%sエッジにIDがなく、シートに復元できません: %s",
                           edge["edge_type"], edge)
            continue
        order = edge.get("prop") if field == "subnodes" else None
        if order is not None and (not isinstance(order, int) or isinstance(order, bool)):
            logger.warning("SUBNODEエッジの順序が不正です: %s", edge)
            order = None
        grouped.setdefault((field, source), []).append((order, str(target)))

    result = {}
    for key, items in grouped.items():
        items.sort(key=lambda item: (item[0] is None, item[0] or 0, item[1]))
        result[key] = [target for _, target in items]
    return result


def _frg_enumerated_value(saved, edge_targets):
    """Subnodes / Projected Circuits のセル値を返す。

    構造の正はAGEエッジ。列に保存した並びが同じ要素なら、シート上の順序で出力する。
    エッジが編集されて食い違う場合や、列が未保存の場合はエッジから組み立てる。
    """
    if isinstance(saved, str):
        saved = json.loads(saved)
    if (isinstance(saved, list) and all(isinstance(v, str) for v in saved)
            and set(saved) == set(edge_targets)):
        return _sheet_enumerated(saved)
    return _sheet_enumerated(edge_targets)


def _frg_capability_value(rec):
    """Capability&Mechanism のセル値を返す。

    属性の正は capability / mechanism。保存済みの原文を分割した結果が一致すれば
    原文（符号化スキーム部を含む）を出力し、編集で食い違う場合は分割値から組み立てる。
    """
    capability = rec.get("capability") or None
    mechanism = rec.get("mechanism") or None
    raw = rec.get("capability_mechanism")
    if raw and _split_capability_mechanism(raw) == (capability, mechanism):
        return raw
    capability, mechanism = _sheet_value(capability), _sheet_value(mechanism)
    return (f"{capability}\n{CAPABILITY_MECHANISM_DELIMITER}\n{mechanism}"
            if mechanism else capability)


def _sheet_input_indices(sheet, entry):
    header = entry.get("header") or entry["columns"] or []
    normalized = [(name or "").strip().casefold() for name in header]
    mapped = {int(index): name for index, name in (entry.get("mapped") or {}).items()}
    aliases = BRA_SHEET_INPUT_ALIASES.get(sheet, {})
    indices = []
    missing = []
    for field in BRA_SHEET_INPUT_FIELDS[sheet]:
        names = {name.casefold() for name in (field, *aliases.get(field, ()))}
        candidates = [i for i, name in enumerate(normalized) if name in names]
        if not candidates:
            missing.append(field)
            indices.append(None)
            continue
        if sheet == "frg" and field in ("Node ID", "Circuit ID"):
            logical_name = {"Node ID": "node_id", "Circuit ID": "circuit_id"}[field]
            mapped_positions = {i for i, name in mapped.items() if name == logical_name}
            if mapped_positions:
                candidates = [i for i in candidates if i in mapped_positions]
                if not candidates:
                    missing.append(field)
                    indices.append(None)
                    continue
        if len(candidates) > 1:
            if sheet == "frg" and field in ("Node ID", "Circuit ID"):
                subnodes = [i for i, name in enumerate(normalized) if name == "subnodes"]
                if len(subnodes) == 1:
                    anchor = subnodes[0]
                    body = [i for i in candidates
                            if (i < anchor if field == "Node ID" else i > anchor)]
                    if body:
                        candidates = [max(body) if field == "Node ID" else min(body)]
            if len(candidates) != 1:
                raise ValueError(f"{sheet}シートの入力列 '{field}' が重複し、位置を特定できません")
        indices.append(candidates[0])
    if missing:
        logger.warning("%sシートの入力列がヘッダーにありません: %s。該当列は空欄で出力します",
                       sheet, ", ".join(missing))
    return indices


def export_source_rows(cur, project_id: str) -> dict:
    """取り込み元シートの原本行を bradb_source_rows から取得する。

    戻り値: {sheet: {"columns": [列名...], "rows": [[値...], ...]}}
    row_no=0 のレコードが列順を保持しているため、それを基準に復元する。
    """
    cur.execute("""
        SELECT s.sheet, s.row_no, s.data
        FROM bradb_source_rows s
        JOIN bradb_projects p USING (project_key)
        WHERE p.project_id = %s
        ORDER BY s.sheet, s.row_no
    """, (project_id,))
    sheets = {}
    for r in cur.fetchall():
        sheet, row_no, data = r["sheet"], r["row_no"], r["data"]
        if isinstance(data, str):
            data = json.loads(data)
        entry = sheets.setdefault(sheet, {"columns": [], "header": [], "rows": []})
        if row_no == 0:
            entry["columns"] = data.get("__columns__", [])
            # 空欄・重複ヘッダーはデータキーとして補正されているため、
            # 書き出しには原文（__header__）を使う。無い場合はキーで代用する。
            entry["header"] = data.get("__header__") or entry["columns"]
        else:
            cols = entry["columns"]
            entry["rows"].append([data.get(c, "") for c in cols] if cols
                                 else list(data.values()))
    if sheets:
        logger.info("原本行: %s",
                    ", ".join(f"{k}={len(v['rows'])}行" for k, v in sorted(sheets.items())))
    return sheets


def write_bra_sheets(outdir, project_id, sheets: dict) -> None:
    """Projectはそのまま、データシートは入力列だけをCSV出力する。"""
    os.makedirs(outdir, exist_ok=True)
    if not sheets:
        logger.warning("BRAシートの保存済み列情報がありません。"
                       "--format bra_sheets での出力はできません")
        return
    output_names = {
        "project": "Project",
        "references": "References",
        "circuits": "Circuits",
        "connections": "Connections",
        "frg": "FRG",
    }
    for sheet in ("project", "references", "circuits", "connections", "frg"):
        entry = sheets.get(sheet)
        if not entry:
            logger.warning("シート '%s' の列情報またはメタ情報がありません（スキップ）", sheet)
            continue
        indices = _sheet_input_indices(sheet, entry) if sheet != "project" else []
        if entry["rows"] and sheet == "references":
            logger.warning(
                "ReferencesのContributorはDBに保存された値です。"
                "元のContributorやProject IDが保存されていない場合、原文は復元できません"
            )
        elif entry["rows"] and sheet == "circuits":
            logger.warning(
                "CircuitsのSuper ClassとProject IDは、DBに保存されていない場合は空欄です"
            )
        elif entry["rows"] and sheet == "frg":
            logger.warning(
                "FRGの関係は保存済みAGEエッジから復元します。エッジと保存済みの列が"
                "食い違う行と、DDL v4.7より前に取り込んだ行では、未作成のエッジ、"
                "Projected Circuitsの元の順序、符号化スキームは復元できません"
            )
        path = os.path.join(outdir, f"{_safe_name(project_id)}_{output_names[sheet]}.csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if sheet == "project":
                header = entry.get("header") or entry["columns"]
                if header:
                    w.writerow(header)
                w.writerows(entry["rows"])
            else:
                w.writerow(BRA_SHEET_INPUT_FIELDS[sheet])
                for row in entry["rows"]:
                    w.writerow([row[i] if i is not None and i < len(row) else ""
                                for i in indices])
        logger.info("出力: %s (%d行)", path, len(entry["rows"]))


def export_local_circuits(cur, circuit_ids=None) -> list:
    """SQL bradb_local_circuits から LocalCircuit を取得する。

    circuit_ids を渡すとその集合に絞る（v0.3: プロジェクトのMAPS_TO_LOCAL参照先で絞り込み）。
    None の場合は全件（グローバル）。
    """
    cols = ", ".join(CIRCUIT_COLS)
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
        # v4.1: circuit_kind により BIFCircuit / LocalCircuit を区別する
        kind = "BIFCircuit" if r.get("circuit_kind") == "bif" else "LocalCircuit"
        d = {"kind": kind}
        d.update({c: r[c] for c in CIRCUIT_COLS})
        out.append(d)
    return out


def export_circuits_by_project(cur, project_id: str) -> list:
    """当該プロジェクトが正本として登録したCircuitを取得する（BIFのみプロジェクト用）。

    approval_source に project_id が記録されているため、それで絞り込む。
    """
    cols = ", ".join(CIRCUIT_COLS)
    cur.execute(
        f"SELECT {cols} FROM bradb_local_circuits "
        f"WHERE approval_source = %s ORDER BY circuit_id",
        (project_id,),
    )
    out = []
    for r in cur.fetchall():
        kind = "BIFCircuit" if r.get("circuit_kind") == "bif" else "LocalCircuit"
        d = {"kind": kind}
        d.update({c: r[c] for c in CIRCUIT_COLS})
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
        SELECT p.project_id, p.project_kind, p.roi_label, p.tlf_description,
               COUNT(DISTINCT h.node_id) AS node_count
        FROM bradb_projects p
        LEFT JOIN bradb_bra_node_history h ON h.project_key = p.project_key
        GROUP BY p.project_id, p.project_kind, p.roi_label, p.tlf_description
        ORDER BY p.project_id
    """)
    return [dict(r) for r in cur.fetchall()]


def list_nodes(cur, project_id=None, role=None) -> list:
    """BRANodeの一覧を返す（ノードセレクタ）。

    v0.7: 既定を全ロールに変更した。従来は Requirement のみを返しており、
    出力が R.XXXX だけになっていた。絞り込みは role で明示指定する。
    取得元も SQL層（bradb_bra_nodes）へ移した。import v3.4 で属性の正がSQLへ移り、
    AGE の BRANode は node_id / project_id / node_role のみになったため。
    """
    conds, params = [], []
    if project_id:
        conds.append("p.project_id = %s")
        params.append(project_id)
    if role:
        conds.append("n.node_role = %s")
        params.append(role)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    cur.execute(f"""
        SELECT n.node_id, p.project_id, n.node_role, n.capability,
               n.requirements, n.circuit_id
        FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
        {where}
        ORDER BY p.project_id, n.source_row_no NULLS LAST, n.node_id
    """, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    if rows:
        import collections as _c
        dist = _c.Counter(r["node_role"] for r in rows)
        logger.info("ノード一覧: %d件（%s）", len(rows),
                    ", ".join(f"{k}={v}" for k, v in sorted(dist.items())))
    return rows


# =============================================================================
# 完備性レポート
# =============================================================================

def build_completeness_report(cur, project_id, nodes, edges, bif, local,
                              scope="project", subtree_root=None,
                              project_kind="bra", projects_edges=None,
                              source_sheets=None) -> dict:
    projects_edges = projects_edges or []
    source_sheets = source_sheets or {}
    edge_counts = {}
    for e in edges:
        edge_counts[e["edge_type"]] = edge_counts.get(e["edge_type"], 0) + 1
    if projects_edges:
        edge_counts["PROJECTS"] = len(projects_edges)

    key_attrs = ["capability", "requirements", "output_semantics", "node_role"]
    null_counts = {a: sum(1 for n in nodes if not n.get(a)) for a in key_attrs}

    report = {
        "project_id": project_id,
        "project_kind": project_kind,
        "scope": scope,
        "subtree_root": subtree_root,
        "generated_at": datetime.now().isoformat(),
        "node_count_exported": len(nodes),
        "edge_counts": edge_counts,
        "bif_circuit_count": len(bif),          # WholeBIFに実在＝BIF（参照）
        "local_circuit_count": len(local),      # WholeBIF未登録＝Local（待機状態）
        "attr_null_counts": null_counts,
        "projects_edge_count": len(projects_edges),
        "source_row_counts": {k: len(v["rows"]) for k, v in sorted(source_sheets.items())},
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
        # v0.4: BIFのみプロジェクトはFRGを持たないため、BRANode 0件が正常。
        if project_kind == "bif":
            if len(nodes) == 0:
                report["node_count_match"] = True
                report["warnings"] = [w for w in report["warnings"]
                                      if not w.startswith("ノード件数が不一致")]
                report["warnings"].append(
                    "project_kind='bif' のためBRANodeは0件（正常）。"
                    "出力の本体はCircuitとPROJECTSエッジ。")
            if not projects_edges:
                report["warnings"].append(
                    "Connectionが0件です。Connectionsシートが取り込まれていない可能性があります。")
        if not source_sheets:
            report["warnings"].append(
                "原本行（bradb_source_rows）がありません。--format bra_sheets での復元はできません"
                "（import v3.2 より前に取り込まれた可能性）。--replace での再取り込みで解消します。")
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
    logger.info("===== 完備性レポート: %s (kind=%s, scope=%s%s) =====",
                report["project_id"], report.get("project_kind", "bra"),
                report["scope"], tail)
    if report.get("projects_edge_count"):
        logger.info("Connection: %d件", report["projects_edge_count"])
    if report.get("source_row_counts"):
        logger.info("原本行: %s", ", ".join(
            f"{k}={v}行" for k, v in report["source_row_counts"].items()))
    if report["scope"] in ("project", "all"):
        logger.info("BRANode 件数  AGE=%s / 出力=%s / SQL履歴=%s → 一致: %s",
                    report["node_count_age"], report["node_count_exported"],
                    report["node_count_sql_history"], report["node_count_match"])
    else:
        logger.info("BRANode 件数（subtree出力）=%s", report["node_count_exported"])
    logger.info("エッジ件数: %s", report["edge_counts"])
    logger.info("BIFCircuit(承認済みBIF正本・参照)=%s / Circuit(当該P・属性つき)=%s",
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


def write_outputs(outdir, tag, nodes, edges, circuits, report, fmt, projects_edges=None):
    os.makedirs(outdir, exist_ok=True)
    prefix = os.path.join(outdir, _safe_name(tag))
    projects_edges = projects_edges or []

    if fmt == "json":
        with open(f"{prefix}_export.json", "w", encoding="utf-8") as f:
            json.dump({"nodes": nodes, "edges": edges,
                       "connections": projects_edges,
                       "circuits": circuits,
                       "report": report}, f, ensure_ascii=False, indent=2)
        logger.info("出力: %s_export.json", prefix)
    else:
        _write_csv(f"{prefix}_nodes.csv", nodes,
                   ["node_id", "project_id"] + [c for c in BRANODE_PROPS if c != "node_id"])
        _write_csv(f"{prefix}_edges.csv", edges, ["edge_type", "from", "to", "prop"])
        _write_csv(f"{prefix}_circuits.csv", circuits,
                   ["kind", "circuit_id"] + [c for c in CIRCUIT_COLS if c != "circuit_id"])
        logger.info("出力: %s_nodes.csv / _edges.csv / _circuits.csv", prefix)
        # v0.4: Connection（Circuit間の投射）は列構成が異なるため別ファイルに出す
        if projects_edges:
            _write_csv(f"{prefix}_connections.csv", projects_edges,
                       ["from", "to"] + PROJECTS_EDGE_PROPS)
            logger.info("出力: %s_connections.csv (%d件)", prefix, len(projects_edges))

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

    # v0.4: BIFのみを登録するプロジェクト（project_kind='bif'）はFRGを持たない。
    # BRANodeが0件であることが正常であり、出力の本体はCircuitとPROJECTSエッジ。
    project_kind = meta.get("project_kind") or "bra"
    if project_kind == "bif" and subtree_root:
        logger.error("project_kind='bif' のプロジェクトにFRG部分木はありません: %s", project_id)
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
    all_edges = export_edges(cur, project_id)
    edges = all_edges
    if subtree_root:
        edges = [e for e in edges if e["from"] in scope_ids]

    # v0.4: Circuit間の投射（Connectionsシート由来）。BRANode起点の辺とは独立。
    # 部分木スコープではFRGの一部しか見ていないため、Circuit全体の投射は出力しない。
    projects_edges = [] if subtree_root else export_projects_edges(cur, project_id)

    # v0.8: Circuit の包含関係。BRANode起点の辺とは独立。
    if not subtree_root:
        edges = edges + export_subcircuit_edges(cur, project_id)

    bif_ids = sorted({e["to"] for e in edges
                      if e["edge_type"] == "MAPS_TO_BIF" and e["to"]})
    bif = [{"kind": "BIFCircuit", "circuit_id": cid} for cid in bif_ids]

    # v0.3: LocalCircuitは、当該プロジェクトのノードが MAPS_TO_LOCAL で参照する回路に絞る
    #       （import v3.0で辺が張られるようになったため、グラフ経由でプロジェクトに紐づけ可能）。
    local_ref_ids = sorted({e["to"] for e in edges
                            if e["edge_type"] == "MAPS_TO_LOCAL" and e["to"]})
    local = export_local_circuits(cur, circuit_ids=local_ref_ids)

    if project_kind == "bif":
        # 正本として登録したCircuitを approval_source で取得する。
        # MAPS_TO_LOCAL 経由の絞り込みでは、FRGが無いため1件も拾えない。
        owned = export_circuits_by_project(cur, project_id)
        seen = {c["circuit_id"] for c in local}
        local = local + [c for c in owned if c["circuit_id"] not in seen]
        bif = []   # BIF正本自身のCircuitは owned 側に属性つきで含まれる
        circuits = local
    else:
        circuits = bif + local

    source_sheets = export_bra_sheets_data(
        cur, project_id, edges=all_edges,
        render_input=fmt == "bra_sheets" and not verify_only,
    )

    report = build_completeness_report(cur, project_id, nodes, edges, bif, local,
                                       scope=scope, subtree_root=subtree_root,
                                       project_kind=project_kind,
                                       projects_edges=projects_edges,
                                       source_sheets=source_sheets)
    print_report(report)

    if not verify_only:
        tag = project_id if not subtree_root else f"{project_id}__{subtree_root}"
        if fmt == "bra_sheets":
            # Projectと各データシートの入力列を出力する
            write_bra_sheets(os.path.join(outdir, _safe_name(tag)), project_id, source_sheets)
        else:
            write_outputs(outdir, tag, nodes, edges, circuits, report, fmt,
                          projects_edges=projects_edges)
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

    parser.add_argument("--role", choices=["Requirement", "Capability", "Uniform", "Assembly"],
                        help="[--list nodes] 指定したnode_roleのみ出力（既定は全ロール）")
    parser.add_argument("--all_roles", action="store_true",
                        help="[非推奨] 全ロール出力は既定になりました（互換のため受理）")

    parser.add_argument("--out", default="./export", help="出力ディレクトリ（デフォルト: ./export）")
    parser.add_argument("--format", choices=["csv", "json", "bra_sheets"], default="csv",
                        help="出力形式（bra_sheetsのデータシートは入力列のみ）")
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
                                   ["project_id", "project_kind", "roi_label",
                                    "tlf_description", "node_count"],
                                   args.format)
                    return
                if args.list == "nodes":
                    if args.all_roles:
                        logger.info("--all_roles は既定になったため指定は不要です")
                    rows = list_nodes(cur, project_id=args.project_id, role=args.role)
                    if not args.verify_only:
                        write_list(args.out, "nodes", rows,
                                   ["node_id", "project_id", "node_role", "capability",
                                    "requirements", "circuit_id"],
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
