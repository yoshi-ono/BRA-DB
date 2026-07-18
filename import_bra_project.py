"""
import_bra_project.py
BRA-DB インポートスクリプト v3.0.1

概要:
    BRAシートデータ（5枚のCSV/TSV）を読み込み、
    PostgreSQL（SQL層）とApache AGE（グラフ層）に
    1トランザクションで書き込む。

BRAシート構成（5シート）:
    {project_id}_project.csv     ← Projectシート（メタ情報・読み取り範囲）
    {project_id}_references.csv  ← Referencesシート
    {project_id}_circuits.csv    ← Circuitsシート
    {project_id}_connections.csv ← Connectionsシート（現バージョンでは参照のみ）
    {project_id}_frg.csv         ← FRGシート

Projectシートの想定フォーマット（実テンプレート準拠・縦持ち）:
    1枚のProjectシートに複数の表（Contributor情報、ReviewEndLine表、注記など）が縦に並ぶ。
    本スクリプトは "Sheet Name" と "Review End Line" を含むヘッダー行を走査して探し、
    その下の行から各シートの読み取り範囲を取得する。

    例:
        Contributor,Project ID,List of contributors,Description,BRA version
        Yoshimasa Tawatsuji,YT25ITcAssociativeMemory,...,Template-v2-2.bra
        ,,,,
        Sheet Name,Review End Line,,,
        References,3,,,
        Circuits,5,,,
        Connections,4,,,
        FRG,5,,,
        ,"Note: fill in ""1"" if you do not register any data",,,

    Review End Line の値はシート上の絶対行番号（1-indexed・ヘッダー行を含む）。
    例えば References の Review End Line=3 は、シート上の1〜3行目までを取り込み対象とし、
    1行目はヘッダー、2〜3行目（2行）がデータ行であることを意味する。
    値が 1 の場合は「データ無し」（ヘッダーのみ）を意味する。

使用方法:
    python import_bra_project.py \\
        --dir path/to/csvdir \\
        --project_id HY24CA1MemoryEncoding \\
        --roi_circuit_id CA1 \\
        --tlf "Pattern Separationを実現する" \\
        --contributor "Hiroshi Yamakawa" \\
        --host localhost --port 5432 \\
        --dbname bradb --user onodera --password xxxxxxxx

変更履歴:
    v3.0.1 (2026-07-18): AGE非互換の MERGE ... ON CREATE SET を修正（バグ修正）
        - write_to_age() の LocalCircuit 書き込みが AGE 未サポートの
          `ON CREATE SET` を使用しており、syntax error at or near "ON" で
          ROLLBACK していた（v3.0でLocalCircuitが実データ生成され初めて発現）。
        - MERGE（ノード作成・重複排除）と SET（プロパティ代入）を、
          それぞれ独立した cypher() 呼び出しに分割して回避。
    v3.0 (2026-07-04): 回路のLocal/BIF分類軸をWholeBIF-RDB実在ベースへ変更（破壊的）
        - Source of IDによる分類（makeshift/collection/reference弾き）を撤廃
        - verify_bif_circuits() を classify_circuits() に置き換え、分類判定器として必須化
          （--wb_* 未指定・接続失敗はエラーで停止。任意スキップを廃止）
        - WholeBIFに実在する回路→BIFCircuit、実在しない回路→LocalCircuitへ振り分け
        - FRG U.ノード参照回路の無条件BIF化を廃止。実在照合の結果で
          MAPS_TO_BIF / MAPS_TO_LOCAL に解決（MAPS_TO_LOCALエッジを追加）
        - 外部オントロジー群にBNAを追加（DHBA/MBA/UBERON/BNA。整合性警告に使用）
        - LocalのSource of ID（文献引用[...]等）をenum(reference等)へ正規化してSQL格納
    v2.6 (2026-06-07): WholeBIF-RDB BIFCircuit ID照合を追加
        - verify_bif_circuits() を新設（2.5節）
        - FRGシートの MAPS_TO_BIF が参照するBIFCircuit IDをWholeBIF-RDBの
          circuitsテーブルに照合し、不在IDをWARNINGで報告する
        - WholeBIF-RDB接続情報（--wb_host/--wb_dbname/--wb_user/--wb_password）は
          すべてオプション。未指定時は照合スキップ（既存動作に影響なし）
        - 接続失敗・クエリエラー・不在IDはいずれもWARNING扱いで、インポートは中断しない
        - BRA-DBのトランザクションとは独立した別接続で実行
    v2.5 (2026-05-23): 整合性チェックを2引数 cypher() に対応
        - check_integrity() が3引数版 cypher()（jsonbパラメータ渡し）を
          使っていたが、この環境のAGEには存在せず関数解決に失敗していたため修正
        - 相関サブクエリ内で cypher() に外側SQLの列を渡す構造をやめ、
          AGE側のBRANode件数とSQL側(bradb_bra_node_history)のノード件数を
          それぞれ取得して Python 側で突き合わせる方式に変更
        - project_id は _cypher_value で Cypher リテラルとして埋め込む
    v2.4 (2026-05-19): AGE Cypher構文に準拠した書き込みへ修正
        - dollar-quoted文字列 $$...$$ 内では psycopg2 の %s バインディングが
          機能しないため、Python側で値を Cypher リテラルに変換するヘルパー
          (_cypher_value / _cypher_props / _cypher_string_literal) を追加
        - write_to_age・_write_edge を Cypher マップリテラル {key: value, ...}
          を用いる形式に書き換え（JSON文字列を CREATE 句に埋め込む方式は廃止）
        - LocalCircuit の MERGE は ON CREATE SET でプロパティを個別に代入
    v2.3 (2026-05-15): Projectシートを実テンプレート仕様（縦持ち）に対応
        - "Sheet Name" / "Review End Line" ヘッダー行をシート内から走査
        - キー名を ReviewEndline → Review End Line に変更
        - 値=1 を「データ無し」として明示的にサポート
    v2.2 (2026-05-10): Projectシートによる読み取り範囲の制御に変更
        - --max_rows CLIオプションを廃止
        - {project_id}_project.csv を新たに必須入力として追加（5シート構成へ拡張）
        - ProjectMeta データクラスを追加し、シートごとの Review End Line を保持
        - 各 _load_*_csv() は review_endline 引数を受け取り、シート別に行範囲を制御
    v2.0 (2026-03-27): BRAシートの実際の列構造（付録E）に対応
        - 単一CSVから4シートCSVに変更
        - FRGシートの列番号（AC/AD/AE/AF/BA/BI/BK/BM）に対応
        - Circuitsシートの列番号（A/B/S/T/U/V/AB/AC）に対応
        - Referencesシートの列番号に対応
        - Capability&Mechanismの分割パース実装
    v1.0 (2026-03-27): 初版（骨格）

Phase 1: CSV/TSVファイル入力（5シート）
Phase 2: Google Sheets API入力（load_from_sheets()に切り替え）
"""

import argparse
import csv
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import psycopg2
from psycopg2.extras import RealDictCursor

# =============================================================================
# ログ設定
# =============================================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

# =============================================================================
# 定数定義（列番号はすべて0-indexed）
# =============================================================================

# FRGシートの列番号（付録E: FRGシート手動入力列）
COL_FRG_NODE_ID          = 28   # AC(29): Node ID
COL_FRG_SUBNODES         = 29   # AD(30): Subnodes
COL_FRG_CIRCUIT_ID       = 30   # AE(31): Circuit ID（U.ノードのMAPS_TO_BIF先）
COL_FRG_PROJECTED        = 31   # AF(32): Projected Circuits（PROJECTS_TOエッジ）
COL_FRG_CAPABILITY       = 52   # BA(53): Capability&Mechanism
COL_FRG_REQUIREMENTS     = 60   # BI(61): Requirements
COL_FRG_OUTPUT_SEMANTICS = 62   # BK(63): Output Semantics
COL_FRG_COMMENTS         = 64   # BM(65): Comments

# Circuitsシートの列番号（付録E: Circuitsシート手動入力列）
COL_CIR_CIRCUIT_ID       = 0    # A(1):  Circuit ID
COL_CIR_SOURCE_OF_ID     = 1    # B(2):  Source of ID
COL_CIR_NAMES            = 2    # C(3):  Names
COL_CIR_GRAPH_ORDER      = 3    # D(4):  DHBA graph_order
COL_CIR_SUB_CIRCUITS     = 18   # S(19): Sub-Circuits
COL_CIR_TRANSMITTER      = 19   # T(20): Transmitter
COL_CIR_UNIFORM          = 20   # U(21): Uniform
COL_CIR_MODULATION_TYPE  = 21   # V(22): Functional form Type
COL_CIR_CONTRIBUTOR      = 27   # AB(28): Contributor
COL_CIR_PROJECT_ID       = 28   # AC(29): Project ID

# Referencesシートの列番号
COL_REF_ID               = 0    # Reference ID
COL_REF_DOI              = 1    # DOI
COL_REF_ALT_URL          = 2    # Alternative URL
COL_REF_LIT_TYPE         = 3    # Literature Type
COL_REF_BIBTEX           = 4    # BibTeX

# Capability&Mechanismの区切り文字（オントロジー文書 5.6節）
CAPABILITY_MECHANISM_DELIMITER = "<<mechanism to realize the capability>>"

# Node IDプレフィックスからnode_roleへのマッピング（オントロジー文書 5.1節）
NODE_ROLE_MAP = {
    "R.": "Requirement",
    "C.": "Capability",
    "U.": "Unit",
    "A.": "Assembly",
}

# Projectシートの「Sheet Name × Review End Line」表を特定するための識別子。
# 実際のテンプレートでは、1枚のProjectシートに複数の表（Contributor情報、ReviewEndLine表、注記など）
# が縦に並んでいる。そのうちReviewEndLine表を見つけるためにヘッダー行のキーワードで照合する。
PROJECT_META_SHEET_NAME_HEADER  = "Sheet Name"
PROJECT_META_REVIEW_LINE_HEADER = "Review End Line"
PROJECT_META_SHEET_NAMES        = ("References", "Circuits", "Connections", "FRG")

# =============================================================================
# データクラス定義
# =============================================================================

@dataclass
class ProjectData:
    """プロジェクトメタデータ"""
    project_id: str
    roi_circuit_id: str
    tlf_description: str
    contributor: str
    roi_label: Optional[str] = None
    tlf_label: Optional[str] = None
    contributors: Optional[str] = None
    description: Optional[str] = None
    root_node_id: Optional[str] = None
    source_file: Optional[str] = None
    cobrac_generated: bool = False
    cultivate_source: Optional[str] = None  # HARVEST / GRAFT / None


@dataclass
class BRANode:
    """BRAノード（HCD/FRG統合ノード）"""
    node_id: str
    project_id: str
    node_role: str                           # Requirement / Capability / Unit / Assembly
    capability: Optional[str] = None        # BA列のCapability部分
    requirements: Optional[str] = None      # BI(61)列
    output_semantics: Optional[str] = None  # BK(63)列
    interface: Optional[str] = None         # AF(32) Projected Circuits（生テキスト保持）
    implementation: Optional[str] = None    # BA列のMechanism部分
    region_category: Optional[str] = None   # inROI / outROI / input / output / input/output
    comments: Optional[str] = None          # BM(65)列


@dataclass
class BRAEdge:
    """BRAエッジ"""
    edge_type: str                          # SUBNODE / PROJECTS_TO / MAPS_TO_BIF
    from_node_id: str
    to_node_id: str
    order: Optional[int] = None            # SUBNODEの兄弟間順序
    projection_type: Optional[str] = None  # PROJECTS_TOのプロパティ


@dataclass
class LocalCircuitData:
    """Circuit定義（Circuitsシート由来・全件）。Local/BIFの分類は実在照合で後段決定する。"""
    circuit_id: str
    source_of_id: str                       # 生値（citation [...] 等）。SQL格納時にenumへ正規化
    names: Optional[str] = None
    graph_order: Optional[float] = None
    is_uniform: bool = False
    transmitter: Optional[str] = None
    modulation_type: Optional[str] = None
    sub_circuit_ids: Optional[list] = None
    contributor: Optional[str] = None


@dataclass
class LiteratureData:
    """文献データ（Referencesシート由来）"""
    literature_id: str
    contributor: str
    doi: Optional[str] = None
    alt_url: Optional[str] = None
    literature_type: Optional[str] = None
    bibtex: Optional[str] = None


@dataclass
class ProjectBundle:
    """1プロジェクト分のデータ一式"""
    project: ProjectData
    nodes: list = field(default_factory=list)            # BRANode[]
    edges: list = field(default_factory=list)            # BRAEdge[]
    bif_circuit_ids: list = field(default_factory=list)  # MAPS_TO_BIF先のCircuitID群
    local_circuits: list = field(default_factory=list)   # LocalCircuitData[]
    literatures: list = field(default_factory=list)      # LiteratureData[]


@dataclass
class ProjectMeta:
    """
    Projectシート由来のメタ情報。

    各 *_review_endline はシート上の絶対行番号（1-indexed・ヘッダー行を含む）。
    例えば references_review_endline=50 は、Referencesシートの1〜50行目を取り込み対象とし、
    1行目はヘッダー、2〜50行目（49行）がデータ行であることを意味する。
    None の場合は「指定なし＝全行を読み込む」を表す。
    """
    references_review_endline: Optional[int] = None
    circuits_review_endline: Optional[int] = None
    connections_review_endline: Optional[int] = None
    frg_review_endline: Optional[int] = None


# =============================================================================
# 1. 入力層（Phase 1: CSV / Phase 2: Google Sheets API）
# =============================================================================

def load_project_data(source: str, project_id: str, roi_circuit_id: str,
                      tlf_description: str, contributor: str, **kwargs) -> ProjectBundle:
    """入力ソースに応じてProjectBundleを返す"""
    if source.startswith("https://docs.google.com") or source.startswith("sheets:"):
        return load_from_sheets(source, project_id)
    return load_from_csv_dir(
        source, project_id, roi_circuit_id, tlf_description, contributor, **kwargs
    )


def load_from_csv_dir(dirpath: str, project_id: str, roi_circuit_id: str,
                      tlf_description: str, contributor: str,
                      roi_label: str = None, tlf_label: str = None,
                      cobrac_generated: bool = False,
                      cultivate_source: str = None) -> ProjectBundle:
    """
    5枚のCSVファイルからProjectBundleを読み込む。

    期待するファイル構成:
        {dirpath}/{project_id}_project.csv      ← Projectシート（メタ情報）
        {dirpath}/{project_id}_references.csv
        {dirpath}/{project_id}_circuits.csv
        {dirpath}/{project_id}_connections.csv  （現バージョンでは使用しない）
        {dirpath}/{project_id}_frg.csv

    Projectシートに記載された Review End Line（シート別の絶対行番号、ヘッダー込み）に従って
    各シートの読み取り範囲を制御する。
    Projectシートが存在しない、または Review End Line が読み取れない場合は警告を出して全行を読み込む。
    """
    logger.info(f"CSVディレクトリを読み込みます: {dirpath}/{project_id}_*.csv")

    project = ProjectData(
        project_id=project_id,
        roi_circuit_id=roi_circuit_id,
        tlf_description=tlf_description,
        contributor=contributor,
        roi_label=roi_label,
        tlf_label=tlf_label,
        source_file=dirpath,
        cobrac_generated=cobrac_generated,
        cultivate_source=cultivate_source,
    )

    meta_path = os.path.join(dirpath, f"{project_id}_project.csv")
    ref_path  = os.path.join(dirpath, f"{project_id}_references.csv")
    cir_path  = os.path.join(dirpath, f"{project_id}_circuits.csv")
    frg_path  = os.path.join(dirpath, f"{project_id}_frg.csv")

    meta = _load_project_meta_csv(meta_path) if os.path.exists(meta_path) else ProjectMeta()
    if not os.path.exists(meta_path):
        logger.warning(f"Projectシートが見つかりません: {meta_path}。全行を読み込みます")

    literatures    = _load_references_csv(ref_path, contributor,
                                          meta.references_review_endline) if os.path.exists(ref_path) else []
    local_circuits = _load_circuits_csv(cir_path, project_id,
                                        meta.circuits_review_endline)    if os.path.exists(cir_path) else []
    nodes, edges, bif_circuit_ids = _load_frg_csv(frg_path, project_id,
                                                  meta.frg_review_endline)

    if nodes:
        project.root_node_id = nodes[0].node_id

    logger.info(
        f"読み込み完了: project_id={project_id}, "
        f"nodes={len(nodes)}, edges={len(edges)}, "
        f"local_circuits={len(local_circuits)}, literatures={len(literatures)}"
    )
    return ProjectBundle(
        project=project, nodes=nodes, edges=edges,
        bif_circuit_ids=bif_circuit_ids,
        local_circuits=local_circuits, literatures=literatures,
    )


def _load_project_meta_csv(filepath: str) -> ProjectMeta:
    """
    Projectシートを読み込み ProjectMeta を返す。

    実テンプレートでは1枚のProjectシートに複数の表（Contributor情報、ReviewEndLine表、
    注記など）が縦に並んでいる。このため、"Sheet Name" と "Review End Line" を
    含むヘッダー行を走査して探し、その下の行から「シート名 → 値」のマップを構築する。

    想定フォーマット（実テンプレート準拠・縦持ち）:
        Contributor,Project ID,List of contributors,Description,BRA version
        <値1>,<値2>,...
        ,,,,
        Sheet Name,Review End Line,,,
        References,3,,,
        Circuits,5,,,
        Connections,4,,,
        FRG,5,,,
        ,"Note: fill in ""1"" if you do not register any data",,,

    シート名・ヘッダー名の大文字小文字は区別しない。
    Sheet Name 表が見つからない場合や値が読み取れない場合は警告を出して None として扱う。
    値が 1 の場合は「データ無し」を意味する仕様としてそのまま 1 を保持する（後段で0件読み込みとなる）。
    """
    logger.info(f"Projectシートを読み込みます: {filepath}")
    meta = ProjectMeta()

    try:
        with open(filepath, encoding="utf-8") as f:
            reader = csv.reader(f)
            rows = list(reader)
    except OSError as e:
        logger.warning(f"Projectシートの読み込みに失敗: {e}。全行を読み込みます")
        return meta

    if not rows:
        logger.warning(f"Projectシートが空です: {filepath}。全行を読み込みます")
        return meta

    # ReviewEndLine 表のヘッダー行（"Sheet Name" と "Review End Line" を含む行）を探す。
    # 見つかった行の列インデックスを記憶し、その下の行から「シート名 → 値」のマップを構築する。
    header_row_idx: Optional[int] = None
    sheet_name_col: Optional[int] = None
    review_value_col: Optional[int] = None

    for row_idx, row in enumerate(rows):
        sheet_col_candidate: Optional[int] = None
        review_col_candidate: Optional[int] = None
        for col_idx, cell in enumerate(row):
            if not isinstance(cell, str):
                continue
            normalized = cell.strip().lower()
            if normalized == PROJECT_META_SHEET_NAME_HEADER.lower():
                sheet_col_candidate = col_idx
            elif normalized == PROJECT_META_REVIEW_LINE_HEADER.lower():
                review_col_candidate = col_idx
        if sheet_col_candidate is not None and review_col_candidate is not None:
            header_row_idx   = row_idx
            sheet_name_col   = sheet_col_candidate
            review_value_col = review_col_candidate
            break

    if header_row_idx is None:
        logger.warning(
            f"Projectシートに '{PROJECT_META_SHEET_NAME_HEADER}' / "
            f"'{PROJECT_META_REVIEW_LINE_HEADER}' のヘッダー行が見つかりません。"
            f"全行を読み込みます"
        )
        return meta

    # ヘッダー行の下から、シート名→値のマップを構築する。
    # 空行や、シート名列が空・対象シート名以外の場合はスキップ。
    # ただし、シート名列に値があるが対象シート名ではない別表が始まった場合は打ち切る。
    sheet_to_raw: dict = {}
    target_names_lower = {name.lower() for name in PROJECT_META_SHEET_NAMES}

    for row in rows[header_row_idx + 1:]:
        if not row:
            continue
        sheet_cell = _safe_get(row, sheet_name_col) if sheet_name_col < len(row) else ""
        if not sheet_cell:
            # 空行は表の終わりまたは間の空白行として扱い、次行を見続ける。
            # （実テンプレートでは "Note: ..." 行や空欄行が表の直後に来る場合がある）
            continue
        sheet_cell_lower = sheet_cell.lower()
        if sheet_cell_lower not in target_names_lower:
            # 別セクションに入った可能性が高いのでここで打ち切る
            break
        value_cell = _safe_get(row, review_value_col) if review_value_col < len(row) else ""
        sheet_to_raw[sheet_cell_lower] = value_cell

    if not sheet_to_raw:
        logger.warning(
            f"Projectシートの '{PROJECT_META_SHEET_NAME_HEADER}' 表に対象シート名の行が"
            f"見つかりません。全行を読み込みます"
        )
        return meta

    # 各シートの値を解釈する
    def _parse_int(sheet_label: str) -> Optional[int]:
        raw = sheet_to_raw.get(sheet_label.lower())
        if raw is None:
            return None
        raw = raw.strip()
        if not raw:
            return None
        try:
            value = int(raw)
        except ValueError:
            logger.warning(
                f"{PROJECT_META_REVIEW_LINE_HEADER}[{sheet_label}] を整数変換できません（'{raw}'）。"
                f"このシートは全行読み込みにフォールバックします"
            )
            return None
        if value <= 1:
            # テンプレート注記: "fill in 1 if you do not register any data"
            # 値が1の場合は「ヘッダーのみ＝データ無し」を意味する。
            # その場合は0件として扱いたいので max_data_rows=0 となるよう review_endline=1 を返す。
            if value == 1:
                logger.info(
                    f"{PROJECT_META_REVIEW_LINE_HEADER}[{sheet_label}]=1（データ無し）として扱います"
                )
                return 1
            logger.warning(
                f"{PROJECT_META_REVIEW_LINE_HEADER}[{sheet_label}]={value} は不正な値です。"
                f"このシートは全行読み込みにフォールバックします"
            )
            return None
        return value

    meta.references_review_endline  = _parse_int("References")
    meta.circuits_review_endline    = _parse_int("Circuits")
    meta.connections_review_endline = _parse_int("Connections")
    meta.frg_review_endline         = _parse_int("FRG")

    logger.info(
        f"Projectシート読み込み完了: {PROJECT_META_REVIEW_LINE_HEADER} = "
        f"References:{meta.references_review_endline}, "
        f"Circuits:{meta.circuits_review_endline}, "
        f"Connections:{meta.connections_review_endline}, "
        f"FRG:{meta.frg_review_endline}"
    )
    return meta


def _load_references_csv(filepath: str, contributor: str, review_endline: Optional[int] = None) -> list:
    """
    Referencesシートを読み込みLiteratureDataのリストを返す。

    review_endline: シート上の絶対行番号（1-indexed・ヘッダー込み）。
                    指定された場合、シート上の review_endline 行までを取り込み対象とし、
                    1行目のヘッダーを除いたデータ行（review_endline - 1 行）を読み込む。
                    None の場合は全行を読み込む。
    """
    max_data_rows = (review_endline - 1) if review_endline else None
    literatures = []
    with open(filepath, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)  # ヘッダー行をスキップ
        for i, row in enumerate(reader):
            if max_data_rows is not None and i >= max_data_rows:
                break
            lit_id = _safe_get(row, COL_REF_ID)
            if not lit_id:
                continue
            literatures.append(LiteratureData(
                literature_id=lit_id,
                doi=_safe_get(row, COL_REF_DOI) or None,
                alt_url=_safe_get(row, COL_REF_ALT_URL) or None,
                literature_type=_safe_get(row, COL_REF_LIT_TYPE) or None,
                bibtex=_safe_get(row, COL_REF_BIBTEX) or None,
                contributor=contributor,
            ))
    if review_endline:
        logger.info(f"Referencesシート: {len(literatures)}件 (Review End Line={review_endline})")
    else:
        logger.info(f"Referencesシート: {len(literatures)}件")
    return literatures


def _load_circuits_csv(filepath: str, project_id: str, review_endline: Optional[int] = None) -> list:
    """
    Circuitsシートを読み込みLocalCircuitDataのリストを返す。
    v3.0: 全回路を候補として読み込む（Local/BIFの振り分けは実在照合 classify_circuits で後段決定）。

    review_endline: シート上の絶対行番号（1-indexed・ヘッダー込み）。
                    指定された場合、シート上の review_endline 行までを取り込み対象とする。
                    None の場合は全行を読み込む。
    """
    max_data_rows = (review_endline - 1) if review_endline else None
    local_circuits = []
    with open(filepath, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for i, row in enumerate(reader):
            if max_data_rows is not None and i >= max_data_rows:
                break
            circuit_id = _safe_get(row, COL_CIR_CIRCUIT_ID)
            if not circuit_id:
                continue
            # v3.0: Source of IDによる弾きを撤廃（原因①）。全回路を候補として読み込み、
            #       Local/BIF は後段の実在照合（classify_circuits）で決める。生値のまま保持。
            source_of_id = _safe_get(row, COL_CIR_SOURCE_OF_ID, "").strip()

            uniform_val = _safe_get(row, COL_CIR_UNIFORM, "").lower()
            is_uniform = uniform_val in ("1", "1.0", "true", "yes")

            sub_str = _safe_get(row, COL_CIR_SUB_CIRCUITS, "")
            sub_circuit_ids = [s.strip() for s in sub_str.split(",") if s.strip()] or None

            graph_order_str = _safe_get(row, COL_CIR_GRAPH_ORDER, "")
            try:
                graph_order = float(graph_order_str) if graph_order_str.strip() else None
            except ValueError:
                logger.warning(f"graph_orderを数値変換できません（'{graph_order_str}'）: {circuit_id}。Noneとして扱います")
                graph_order = None

            local_circuits.append(LocalCircuitData(
                circuit_id=circuit_id,
                source_of_id=source_of_id,
                names=_safe_get(row, COL_CIR_NAMES) or None,
                graph_order=graph_order,
                is_uniform=is_uniform,
                transmitter=_safe_get(row, COL_CIR_TRANSMITTER) or None,
                modulation_type=_safe_get(row, COL_CIR_MODULATION_TYPE) or None,
                sub_circuit_ids=sub_circuit_ids,
                contributor=_safe_get(row, COL_CIR_CONTRIBUTOR) or None,
            ))
    if review_endline:
        logger.info(f"Circuitsシート（ローカル定義）: {len(local_circuits)}件 (Review End Line={review_endline})")
    else:
        logger.info(f"Circuitsシート（ローカル定義）: {len(local_circuits)}件")
    return local_circuits


def _load_frg_csv(filepath: str, project_id: str, review_endline: Optional[int] = None) -> tuple:
    """
    FRGシートを読み込み（nodes, edges, bif_circuit_ids）を返す。

    列マッピング（付録E）:
      AC(29): Node ID          → node_id・node_role（プレフィックスで判定）
      AD(30): Subnodes         → SUBNODEエッジ
      AE(31): Circuit ID       → MAPS_TO_BIFエッジ（U.ノードのみ）
      AF(32): Projected Circuits → PROJECTS_TOエッジ
      BA(53): Capability&Mechanism → capability / implementation（区切り文字で分割）
      BI(61): Requirements     → requirements
      BK(63): Output Semantics → output_semantics
      BM(65): Comments         → comments

    review_endline: シート上の絶対行番号（1-indexed・ヘッダー込み）。
                    指定された場合、シート上の review_endline 行までを取り込み対象とする。
                    None の場合は全行を読み込む。
    """
    max_data_rows = (review_endline - 1) if review_endline else None
    nodes = []
    edges = []
    bif_circuit_ids_set = set()

    with open(filepath, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for i, row in enumerate(reader):
            if max_data_rows is not None and i >= max_data_rows:
                break
            node_id = _safe_get(row, COL_FRG_NODE_ID)
            if not node_id:
                continue

            node_role = _detect_node_role(node_id)
            capability, implementation = _split_capability_mechanism(
                _safe_get(row, COL_FRG_CAPABILITY, "")
            )

            nodes.append(BRANode(
                node_id=node_id,
                project_id=project_id,
                node_role=node_role,
                capability=capability or None,
                requirements=_safe_get(row, COL_FRG_REQUIREMENTS) or None,
                output_semantics=_safe_get(row, COL_FRG_OUTPUT_SEMANTICS) or None,
                interface=_safe_get(row, COL_FRG_PROJECTED) or None,
                implementation=implementation or None,
                comments=_safe_get(row, COL_FRG_COMMENTS) or None,
            ))

            # SUBNODEエッジ（AD列: Subnodes）
            subnodes_str = _safe_get(row, COL_FRG_SUBNODES, "")
            for order_idx, sub_id in enumerate(
                [s.strip() for s in subnodes_str.split(",") if s.strip()]
            ):
                edges.append(BRAEdge(
                    edge_type="SUBNODE",
                    from_node_id=node_id,
                    to_node_id=sub_id,
                    order=order_idx + 1,
                ))

            # MAPS_TO_BIFエッジ（AE列: Circuit ID・U.ノードのみ）
            circuit_id = _safe_get(row, COL_FRG_CIRCUIT_ID, "")
            if circuit_id and node_role == "Unit":
                bif_circuit_ids_set.add(circuit_id)
                edges.append(BRAEdge(
                    edge_type="MAPS_TO_BIF",
                    from_node_id=node_id,
                    to_node_id=circuit_id,
                ))

            # PROJECTS_TOエッジ（AF列: Projected Circuits）
            projected_str = _safe_get(row, COL_FRG_PROJECTED, "")
            for target_id in [s.strip() for s in projected_str.split(",") if s.strip()]:
                edges.append(BRAEdge(
                    edge_type="PROJECTS_TO",
                    from_node_id=node_id,
                    to_node_id=target_id,
                ))

    if review_endline:
        logger.info(
            f"FRGシート: nodes={len(nodes)}, edges={len(edges)}, "
            f"bif_circuits={len(bif_circuit_ids_set)} (Review End Line={review_endline})"
        )
    else:
        logger.info(
            f"FRGシート: nodes={len(nodes)}, edges={len(edges)}, "
            f"bif_circuits={len(bif_circuit_ids_set)}"
        )
    return nodes, edges, list(bif_circuit_ids_set)


def _detect_node_role(node_id: str) -> str:
    """Node IDのプレフィックスからnode_roleを判定する（オントロジー文書 5.1節）"""
    for prefix, role in NODE_ROLE_MAP.items():
        if node_id.startswith(prefix):
            return role
    logger.warning(f"未知のNode IDプレフィックス: {node_id}。'Capability'として扱います")
    return "Capability"


def _split_capability_mechanism(raw: str) -> tuple:
    """
    Capability&Mechanismフィールドを区切り文字で分割し
    (capability, implementation)のタプルを返す。
    区切り文字: <<mechanism to realize the capability>>（オントロジー文書 5.6節）
    """
    if not raw or not raw.strip():
        return None, None
    if CAPABILITY_MECHANISM_DELIMITER in raw:
        parts = raw.split(CAPABILITY_MECHANISM_DELIMITER, 1)
        return parts[0].strip() or None, parts[1].strip() or None
    return raw.strip() or None, None


def _safe_get(row: list, index: int, default: str = "") -> str:
    """リストのインデックス範囲外アクセスを安全に処理する"""
    try:
        return row[index].strip()
    except IndexError:
        return default


def load_from_sheets(source: str, project_id: str) -> ProjectBundle:
    """Google Sheets APIからProjectBundleを読み込む（Phase 2実装予定・スタブ）"""
    raise NotImplementedError(
        "Google Sheets API入力はPhase 2で実装予定です。"
        "現在はCSV/TSVファイルを使用してください。"
    )


# =============================================================================
# 2. バリデーション
# =============================================================================

VALID_NODE_ROLES   = {"Requirement", "Capability", "Unit", "Assembly"}
VALID_EDGE_TYPES   = {"SUBNODE", "PROJECTS_TO", "MAPS_TO_BIF", "MAPS_TO_LOCAL"}
VALID_SOURCE_OF_ID = {"makeshift", "collection", "reference"}
VALID_CULTIVATE    = {"HARVEST", "GRAFT", None}
# v3.0: 外部オントロジー（この由来はWholeBIFに載る前提＝BIF側）。分類には使わず整合性警告に使用。
ONTOLOGY_SOURCES   = {"dhba", "mba", "uberon", "bna"}


def validate(bundle: ProjectBundle) -> None:
    """ProjectBundleの整合性を検証する。問題があればValueErrorを送出する。"""
    errors = []
    p = bundle.project

    if not p.project_id:
        errors.append("project_idが空です")
    if not p.roi_circuit_id:
        errors.append("roi_circuit_idが空です")
    if not p.tlf_description:
        errors.append("tlf_descriptionが空です")
    if not p.contributor:
        errors.append("contributorが空です")
    if p.cultivate_source not in VALID_CULTIVATE:
        errors.append(f"cultivate_sourceが不正: {p.cultivate_source}")

    node_ids = set()
    for i, node in enumerate(bundle.nodes):
        if not node.node_id:
            errors.append(f"nodes[{i}]: node_idが空です")
            continue
        if node.node_id in node_ids:
            errors.append(f"nodes[{i}]: node_id重複: {node.node_id}")
        node_ids.add(node.node_id)
        if node.node_role not in VALID_NODE_ROLES:
            errors.append(f"nodes[{i}] {node.node_id}: node_roleが不正: {node.node_role}")

    for i, edge in enumerate(bundle.edges):
        if edge.edge_type not in VALID_EDGE_TYPES:
            errors.append(f"edges[{i}]: edge_typeが不正: {edge.edge_type}")
        if edge.edge_type in ("SUBNODE", "PROJECTS_TO"):
            if edge.from_node_id not in node_ids:
                errors.append(f"edges[{i}]: from_node_id未定義: {edge.from_node_id}")

    for i, lc in enumerate(bundle.local_circuits):
        if lc.source_of_id not in VALID_SOURCE_OF_ID:
            errors.append(f"local_circuits[{i}]: source_of_idが不正: {lc.source_of_id}")

    if errors:
        raise ValueError("バリデーションエラー:\n" + "\n".join(f"  - {e}" for e in errors))

    logger.info(
        f"バリデーション通過: "
        f"{len(bundle.nodes)}ノード, {len(bundle.edges)}エッジ, "
        f"{len(bundle.local_circuits)}LocalCircuit, {len(bundle.literatures)}文献"
    )


# =============================================================================
# 2.5 WholeBIF-RDB 照合（BIFCircuit ID の実在確認）
# =============================================================================

def _normalize_local_source(raw: str) -> str:
    """LocalCircuitの source_of_id を bradb_local_circuits の enum(makeshift/collection/reference)へ正規化する。

    実データの「Source of ID」列は文献引用（例: [Amit, 1994]）を持つことがあり、
    これは §4.1.3 の [Reference ID]（文献ベース定義）カテゴリに対応するため 'reference' とする。
    """
    s = (raw or "").strip()
    if re.match(r"^\[.*\]$", s):            # 文献引用 [...] → reference
        return "reference"
    low = s.lower()
    if low in ("makeshift", "collection", "reference"):
        return low
    # 由来不明・空・オントロジー由来（Local化は本来異常）→ 暫定的定義として makeshift
    return "makeshift"


def classify_circuits(bundle: ProjectBundle, wb_config: dict) -> None:
    """v3.0: WholeBIF-RDBへの実在照合により、回路をBIF/Localに分類する（分類判定器・必須）。

    判定軸（田和辻さんの確認により確定）:
      - Circuit ID が WholeBIF-RDB の circuits に実在する → BIFCircuit（ID参照）
      - 実在しない（作りかけ・審査前など）             → LocalCircuit（本体に実体格納）
    Source of ID は分類には使わない（メタ情報。整合性警告にのみ ONTOLOGY_SOURCES を使用）。

    必須化（v2.6からの破壊的変更）:
      - wb_config が不完全、または接続・クエリに失敗した場合はエラーで停止する
        （任意スキップ・WARNING継続は廃止）。
      - BRA-DBのトランザクションとは独立した別接続・読み取り専用。

    本関数は bundle を破壊的に更新する:
      - bundle.bif_circuit_ids : BIFCircuit頂点を作る対象（実在かつFRG参照された回路）
      - bundle.local_circuits  : LocalCircuit頂点/行を作る対象（実在しない回路。source正規化済み）
      - bundle.edges           : MAPS_TO_BIF のうち Local に該当するものを MAPS_TO_LOCAL へ付け替え
    """
    required_keys = ("host", "dbname", "user", "password")
    if not all(wb_config.get(k) for k in required_keys):
        raise ValueError(
            "WholeBIF-RDB接続情報が不足しています。v3.0では実在照合が必須です。"
            "--wb_host / --wb_dbname / --wb_user / --wb_password を指定してください。"
        )

    # FRGのU.ノードが参照する回路（暫定的にMAPS_TO_BIFとして読み込まれている）
    referenced_ids = set(bundle.bif_circuit_ids)
    # Circuitsシートに定義された回路（全件・生source）
    defs = {lc.circuit_id: lc for lc in bundle.local_circuits}
    all_ids = referenced_ids | set(defs.keys())

    if not all_ids:
        logger.info("照合対象のCircuitがありません")
        bundle.bif_circuit_ids = []
        bundle.local_circuits = []
        return

    logger.info(
        f"WholeBIF-RDBに実在照合します: {len(all_ids)}件 "
        f"→ {wb_config['host']}/{wb_config['dbname']}"
    )
    try:
        wb_conn = psycopg2.connect(**wb_config)
    except Exception as e:
        raise RuntimeError(f"WholeBIF-RDB接続に失敗しました（v3.0では必須）: {e}") from e
    try:
        with wb_conn.cursor() as cur:
            cur.execute(
                "SELECT circuit_id FROM circuits WHERE circuit_id = ANY(%s)",
                (list(all_ids),)
            )
            present = {row[0] for row in cur.fetchall()}
    except Exception as e:
        raise RuntimeError(f"WholeBIF-RDB照合クエリでエラー（v3.0では必須）: {e}") from e
    finally:
        wb_conn.close()

    bif_ids   = all_ids & present          # 実在 → BIF
    local_ids = all_ids - present          # 不在 → Local

    # BIFCircuit頂点は「FRGから参照され、かつ実在する」回路のみ作る（参照専用ノード）
    bundle.bif_circuit_ids = sorted(referenced_ids & bif_ids)

    # LocalCircuit（頂点/行）: 実在しない回路。Circuits定義があれば属性つき、無ければ最小。
    local_list = []
    for cid in sorted(local_ids):
        if cid in defs:
            lc = defs[cid]
            raw_src = lc.source_of_id
            if (raw_src or "").strip().lower() in ONTOLOGY_SOURCES:
                logger.warning(
                    f"回路 {cid} はオントロジー由来({raw_src})だがWholeBIFに不在。"
                    "本来BIFのはずで要確認（暫定Localとして格納）。"
                )
            lc.source_of_id = _normalize_local_source(raw_src)
            if lc.contributor is None:
                lc.contributor = bundle.project.contributor
            local_list.append(lc)
        else:
            # FRGから参照されるがCircuitsシート未定義 → 最小情報でLocal登録
            local_list.append(LocalCircuitData(
                circuit_id=cid,
                source_of_id="makeshift",
                contributor=bundle.project.contributor,
            ))
    bundle.local_circuits = local_list

    # エッジ再分類: MAPS_TO_BIF のうち参照先がLocalなら MAPS_TO_LOCAL に付け替える
    reclassified = 0
    for edge in bundle.edges:
        if edge.edge_type == "MAPS_TO_BIF" and edge.to_node_id in local_ids:
            edge.edge_type = "MAPS_TO_LOCAL"
            reclassified += 1

    logger.info(
        f"分類完了: BIF={len(bundle.bif_circuit_ids)}件, Local={len(bundle.local_circuits)}件"
        f"（MAPS_TO_LOCALへ付け替え {reclassified}件）"
    )



def write_to_sql(cur, bundle: ProjectBundle) -> int:
    """bradb_projectsにINSERT し project_keyを返す。LocalCircuit・文献も書き込む。"""
    p = bundle.project
    logger.info(f"SQL層に書き込みます: project_id={p.project_id}")

    cur.execute("""
        INSERT INTO bradb_projects (
            project_id, roi_circuit_id, roi_label,
            tlf_description, tlf_label,
            contributor, contributors, description,
            root_node_id, source_file,
            cobrac_generated, cultivate_source,
            import_status, version
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'imported', 1)
        RETURNING project_key
    """, (
        p.project_id, p.roi_circuit_id, p.roi_label,
        p.tlf_description, p.tlf_label,
        p.contributor, p.contributors, p.description,
        p.root_node_id, p.source_file,
        p.cobrac_generated, p.cultivate_source,
    ))
    project_key = cur.fetchone()["project_key"]
    logger.info(f"bradb_projects INSERT完了: project_key={project_key}")

    for lc in bundle.local_circuits:
        sub_json = json.dumps(lc.sub_circuit_ids, ensure_ascii=False) if lc.sub_circuit_ids else None
        cur.execute("""
            INSERT INTO bradb_local_circuits (
                circuit_id, source_of_id, names, graph_order,
                is_uniform, transmitter, modulation_type, sub_circuit_ids, contributor
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (circuit_id) DO NOTHING
        """, (
            lc.circuit_id, lc.source_of_id, lc.names, lc.graph_order,
            lc.is_uniform, lc.transmitter, lc.modulation_type,
            sub_json, lc.contributor or p.contributor,
        ))
    logger.info(f"bradb_local_circuits INSERT完了: {len(bundle.local_circuits)}件")

    for lit in bundle.literatures:
        cur.execute("""
            INSERT INTO bradb_literature (
                literature_id, doi, url, literature_type, bibtex, contributor
            ) VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (literature_id) DO NOTHING
        """, (
            lit.literature_id, lit.doi, lit.alt_url,
            lit.literature_type, lit.bibtex, lit.contributor,
        ))
        cur.execute("""
            INSERT INTO bradb_project_literature (project_key, literature_key, contributor)
            SELECT %s, literature_key, %s
            FROM bradb_literature WHERE literature_id = %s
            ON CONFLICT DO NOTHING
        """, (project_key, p.contributor, lit.literature_id))
    logger.info(f"bradb_literature INSERT完了: {len(bundle.literatures)}件")

    return project_key


# =============================================================================
# 4. AGEグラフ層への書き込み
# =============================================================================

# AGE の cypher('graph', $$ ... $$) の dollar-quoted 文字列の中では、
# psycopg2 の %s パラメータバインディングが機能しない。
# また AGE の Cypher 構文ではノード/リレーションのプロパティをマップリテラル
#   {key: value, ...}
# として記述する必要がある（キーは識別子、値だけが型ごとに適切なリテラル）。
# このため、Python の値を Cypher リテラルへ変換するヘルパーを用意し、
# 呼び出し側で f-string により Cypher クエリを組み立てる。

def _cypher_string_literal(s: str) -> str:
    """Pythonの文字列を、Cypherのシングルクォート文字列リテラルに変換する。

    Cypherインジェクション対策として、バックスラッシュ・シングルクォート・
    制御文字（改行・キャリッジリターン・タブ）をエスケープする。
    バックスラッシュは他のエスケープを行う前に処理する必要があるため最初に置換する。
    """
    out = s.replace("\\", "\\\\")
    out = out.replace("'", "\\'")
    out = out.replace("\n", "\\n")
    out = out.replace("\r", "\\r")
    out = out.replace("\t", "\\t")
    return "'" + out + "'"


def _cypher_value(v) -> str:
    """Pythonの値を Cypher リテラル表記へ変換する。

    対応する型:
      - None        → null
      - bool        → true / false
      - int / float → 数値リテラル
      - list        → [v1, v2, ...]
      - その他      → 文字列としてシングルクォートで囲み、必要なエスケープを行う
    """
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_cypher_value(x) for x in v) + "]"
    return _cypher_string_literal(str(v))


def _cypher_props(d: dict) -> str:
    """dict を Cypher マップリテラル {key: value, ...} に変換する。

    キーは Cypher の識別子として扱われるためクォートしない。
    値は型ごとに _cypher_value で適切なリテラル表記に変換される。
    """
    items = [f"{k}: {_cypher_value(v)}" for k, v in d.items()]
    return "{" + ", ".join(items) + "}"


def write_to_age(cur, bundle: ProjectBundle) -> None:
    """BRANode・BIFCircuit・LocalCircuitノードとエッジをAGEに書き込む。

    AGE の cypher('graph', $$ ... $$) の dollar-quoted 文字列内では psycopg2 の
    %s バインディングが効かないため、各値は _cypher_value/_cypher_props で
    Cypher リテラルへ変換し、f-string で SQL を組み立てる。
    文字列値のエスケープは _cypher_string_literal が担当する。
    """
    logger.info("AGEグラフ層に書き込みます")
    now = datetime.now().isoformat()

    for node in bundle.nodes:
        props = _cypher_props({
            "node_id":          node.node_id,
            "project_id":       node.project_id,
            "node_role":        node.node_role,
            "capability":       node.capability,
            "requirements":     node.requirements,
            "output_semantics": node.output_semantics,
            "interface":        node.interface,
            "implementation":   node.implementation,
            "region_category":  node.region_category,
            "current_version":  1,
            "contributor":      bundle.project.contributor,
            "created_at":       now,
            "updated_at":       now,
        })
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                CREATE (n:BRANode {props}) RETURN n
            $$) AS (n agtype)
        """)
    logger.info(f"BRANode {len(bundle.nodes)}件 INSERT完了")

    for lc in bundle.local_circuits:
        # AGE は MERGE の ON CREATE SET / ON MATCH SET 副句を未サポート
        # （`ON` の位置で syntax error になる）。このため
        #   1) MERGE でノードを作成 or 一致（プロパティは付けない）
        #   2) MATCH + SET でプロパティを代入
        # の 2 つの cypher() 呼び出しに分割する。どちらも AGE が確実に解釈できる句のみ。
        # SET は作成時・一致時の双方で実行されるため、同一 circuit_id の再取り込み時は
        # 最新値で更新される挙動になる（インポート文脈では許容）。
        key   = _cypher_value(lc.circuit_id)
        sets  = ", ".join([
            f"lc.source_of_id = {_cypher_value(lc.source_of_id)}",
            f"lc.is_uniform = {_cypher_value(lc.is_uniform)}",
            f"lc.transmitter = {_cypher_value(lc.transmitter)}",
        ])
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MERGE (lc:LocalCircuit {{circuit_id: {key}}})
                RETURN lc
            $$) AS (lc agtype)
        """)
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MATCH (lc:LocalCircuit {{circuit_id: {key}}})
                SET {sets}
                RETURN lc
            $$) AS (lc agtype)
        """)
    logger.info(f"LocalCircuit {len(bundle.local_circuits)}件 MERGE完了")

    for circuit_id in bundle.bif_circuit_ids:
        key = _cypher_value(circuit_id)
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MERGE (b:BIFCircuit {{circuit_id: {key}}}) RETURN b
            $$) AS (b agtype)
        """)
    logger.info(f"BIFCircuit {len(bundle.bif_circuit_ids)}件 MERGE完了")

    for edge in bundle.edges:
        _write_edge(cur, edge)
    logger.info(f"エッジ {len(bundle.edges)}件 INSERT完了")


def _write_edge(cur, edge: BRAEdge) -> None:
    """エッジ種別に応じてAGEにエッジを書き込む。

    マッチキー（node_id・circuit_id）とエッジプロパティはすべて Cypher リテラルとして
    Python 側で組み立てる（write_to_age と同じ理由）。
    """
    from_id = _cypher_value(edge.from_node_id)
    to_id   = _cypher_value(edge.to_node_id)

    if edge.edge_type == "SUBNODE":
        props = _cypher_props({"order": edge.order})
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MATCH (a:BRANode {{node_id: {from_id}}})
                MATCH (b:BRANode {{node_id: {to_id}}})
                CREATE (a)-[:SUBNODE {props}]->(b)
            $$) AS (result agtype)
        """)

    elif edge.edge_type == "PROJECTS_TO":
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MATCH (a:BRANode {{node_id: {from_id}}})
                MATCH (b {{node_id: {to_id}}})
                CREATE (a)-[:PROJECTS_TO]->(b)
            $$) AS (result agtype)
        """)

    elif edge.edge_type == "MAPS_TO_BIF":
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MATCH (a:BRANode {{node_id: {from_id}}})
                MATCH (b:BIFCircuit {{circuit_id: {to_id}}})
                CREATE (a)-[:MAPS_TO_BIF]->(b)
            $$) AS (result agtype)
        """)

    elif edge.edge_type == "MAPS_TO_LOCAL":
        # v3.0: U.ノードが参照する回路がWholeBIF未登録（Local）の場合の対応関係
        cur.execute(f"""
            SELECT * FROM cypher('bradb_graph', $$
                MATCH (a:BRANode {{node_id: {from_id}}})
                MATCH (b:LocalCircuit {{circuit_id: {to_id}}})
                CREATE (a)-[:MAPS_TO_LOCAL]->(b)
            $$) AS (result agtype)
        """)


# =============================================================================
# 5. 履歴記録
# =============================================================================

def write_history(cur, bundle: ProjectBundle, project_key: int) -> None:
    """bradb_bra_node_historyに全ノードの初期バージョンを記録する"""
    logger.info("bradb_bra_node_historyに履歴を記録します")
    for node in bundle.nodes:
        cur.execute("""
            INSERT INTO bradb_bra_node_history (
                node_id, project_key, version,
                node_role, capability, requirements,
                output_semantics, interface, implementation,
                region_category, change_type, changed_by, change_note
            ) VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s, 'import', %s, 'Initial import')
        """, (
            node.node_id, project_key,
            node.node_role, node.capability, node.requirements,
            node.output_semantics, node.interface, node.implementation,
            node.region_category, bundle.project.contributor,
        ))
    logger.info(f"履歴記録完了: {len(bundle.nodes)}件")


# =============================================================================
# 6. インポートログ記録
# =============================================================================

def write_import_log(cur, bundle: ProjectBundle, project_key: int,
                     source_path: str, records_inserted: int) -> None:
    cur.execute("""
        INSERT INTO bradb_import_log (
            project_key, import_type, agent,
            source_path, records_inserted, records_skipped, notes
        ) VALUES (%s, 'manual', %s, %s, %s, 0, %s)
    """, (
        project_key, bundle.project.contributor, source_path, records_inserted,
        f"Imported via import_bra_project.py v2.6 at {datetime.now().isoformat()}"
    ))
    logger.info("import_log記録完了")


# =============================================================================
# 7. 整合性チェック
# =============================================================================

def check_integrity(cur, project_id: str) -> bool:
    """SQL層とAGE層の整合性チェック。不整合があればFalseを返す。

    この環境のAGEには3引数版 cypher()（パラメータ渡し）が存在しないため、
    2引数版 cypher() を使い、project_id は Python 側で Cypher リテラルとして埋め込む。
    また cypher() を外側SQLの相関サブクエリに置くと外側の列を参照できないため、
    AGE側のノード件数とSQL側の履歴件数をそれぞれ取得して Python で突き合わせる。
    """
    pid_literal = _cypher_value(project_id)

    # AGE層: この project_id を持つ BRANode の件数
    # agtype の数値は ::text::int を経由して確実に int 化する
    cur.execute(f"""
        SELECT cnt::text::int AS cnt
        FROM cypher('bradb_graph', $$
            MATCH (n:BRANode {{project_id: {pid_literal}}})
            RETURN count(n)
        $$) AS (cnt agtype)
    """)
    age_count = cur.fetchone()["cnt"]

    # SQL層: 同じ project_id の最新バージョンノード件数（履歴テーブルから）
    cur.execute("""
        SELECT COUNT(DISTINCT h.node_id) AS cnt
        FROM bradb_bra_node_history h
        JOIN bradb_projects p ON p.project_key = h.project_key
        WHERE p.project_id = %s
    """, (project_id,))
    sql_count = cur.fetchone()["cnt"]

    ok = (age_count == sql_count)
    if ok:
        logger.info(
            f"整合性チェック通過: project_id={project_id} "
            f"(AGE BRANode={age_count}, SQL history nodes={sql_count})"
        )
    else:
        logger.error(
            f"整合性チェック失敗: project_id={project_id} "
            f"(AGE BRANode={age_count}, SQL history nodes={sql_count})"
        )
    return ok


# =============================================================================
# メイン処理
# =============================================================================

def import_project(args, db_config: dict) -> None:
    """1プロジェクト分のインポートをトランザクションで実行する"""
    bundle = load_project_data(
        source=args.dir,
        project_id=args.project_id,
        roi_circuit_id=args.roi_circuit_id,
        tlf_description=args.tlf,
        contributor=args.contributor,
        roi_label=getattr(args, "roi_label", None),
        tlf_label=getattr(args, "tlf_label", None),
        cobrac_generated=getattr(args, "cobrac_generated", False),
        cultivate_source=getattr(args, "cultivate_source", None),
    )
    # v3.0: WholeBIF-RDB実在照合を必須の分類判定器として実行（接続前・トランザクション外）
    wb_config = {
        "host":     getattr(args, "wb_host",     None),
        "port":     getattr(args, "wb_port",     5432),
        "dbname":   getattr(args, "wb_dbname",   None),
        "user":     getattr(args, "wb_user",     None),
        "password": getattr(args, "wb_password", None),
    }
    classify_circuits(bundle, wb_config)   # BIF/Localの分類とMAPS_TO_*の解決を確定
    validate(bundle)                        # 分類確定後に検証

    conn = psycopg2.connect(**db_config)
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                ## cur.execute("LOAD 'age'")
                cur.execute("SET search_path = ag_catalog, \"$user\", public")
                project_key = write_to_sql(cur, bundle)
                write_to_age(cur, bundle)
                write_history(cur, bundle, project_key)
                write_import_log(cur, bundle, project_key,
                                 source_path=args.dir,
                                 records_inserted=len(bundle.nodes))
                if not check_integrity(cur, bundle.project.project_id):
                    raise RuntimeError("整合性チェック失敗のためROLLBACKします")
        logger.info(f"インポート完了: project_id={bundle.project.project_id}")
    except Exception as e:
        logger.error(f"インポート失敗（ROLLBACK）: {e}")
        raise
    finally:
        conn.close()


# =============================================================================
# CLIエントリーポイント
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="BRA-DB インポートスクリプト v3.0",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用例（WholeBIF-RDB照合あり）:
  python import_bra_project.py \\
    --dir ./csv \\
    --project_id YT25ITcAssociativeMemory \\
    --roi_circuit_id ITC \\
    --tlf "連合記憶を実現する" \\
    --contributor "Yoshimasa Tawatsuji" \\
    --host localhost --port 5432 \\
    --dbname bradb --user onodera --password xxxxxxxx \\
    --wb_host <WholeBIF-RDBホスト> --wb_dbname wholebif \\
    --wb_user <ユーザー名> --wb_password <パスワード>

【v3.0】--wb_*（WholeBIF-RDB接続）は必須です。実在照合で回路をLocal/BIFに分類します。
各シートの読み取り範囲は {project_id}_project.csv の Review End Line で制御します。
        """
    )
    # BRA-DB接続（必須）
    parser.add_argument("--dir",             required=True,  help="CSVファイルが格納されたディレクトリ")
    parser.add_argument("--project_id",      required=True,  help="プロジェクトID")
    parser.add_argument("--roi_circuit_id",  required=True,  help="対象脳領域のCircuit ID")
    parser.add_argument("--tlf",             required=True,  help="TLFの説明")
    parser.add_argument("--contributor",     required=True,  help="作成者名")
    parser.add_argument("--roi_label",       default=None,   help="ROIの人間可読ラベル（省略可）")
    parser.add_argument("--tlf_label",       default=None,   help="TLFの短縮ラベル（省略可）")
    parser.add_argument("--cobrac_generated", action="store_true", help="CoBRAC自動生成の場合に指定")
    parser.add_argument("--cultivate_source", default=None, choices=["HARVEST", "GRAFT"])
    parser.add_argument("--host",     default="localhost", help="BRA-DB ホスト（デフォルト: localhost）")
    parser.add_argument("--port",     default=5432, type=int, help="BRA-DB ポート（デフォルト: 5432）")
    parser.add_argument("--dbname",   default="bradb",      help="BRA-DB DB名（デフォルト: bradb）")
    parser.add_argument("--user",     required=True,        help="BRA-DB ユーザー名")
    parser.add_argument("--password", required=True,        help="BRA-DB パスワード")
    # WholeBIF-RDB接続（v3.0で必須・回路のLocal/BIF分類に使用）
    parser.add_argument("--wb_host",     default=None, help="WholeBIF-RDB ホスト（必須）")
    parser.add_argument("--wb_port",     default=5432, type=int, help="WholeBIF-RDB ポート（デフォルト: 5432）")
    parser.add_argument("--wb_dbname",   default=None, help="WholeBIF-RDB DB名（必須）")
    parser.add_argument("--wb_user",     default=None, help="WholeBIF-RDB ユーザー名（必須）")
    parser.add_argument("--wb_password", default=None, help="WholeBIF-RDB パスワード（必須）")
    args = parser.parse_args()

    # v3.0: WholeBIF-RDB接続は必須（実在照合で回路を分類するため）
    if not (args.wb_host and args.wb_dbname and args.wb_user and args.wb_password):
        parser.error(
            "v3.0では WholeBIF-RDB接続が必須です: "
            "--wb_host / --wb_dbname / --wb_user / --wb_password を指定してください"
        )

    import_project(args, {
        "host": args.host, "port": args.port,
        "dbname": args.dbname, "user": args.user, "password": args.password,
    })


if __name__ == "__main__":
    main()
