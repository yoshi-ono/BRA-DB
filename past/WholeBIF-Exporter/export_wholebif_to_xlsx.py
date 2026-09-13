"""
WholeBIF-RDB → xlsx エクスポート
PostgreSQL の references_tbl / connections を、テンプレート xlsx の wbReferences /
wbConnections と同じ列構成に整形して出力する。

その他のシート（License, Ontologies, Taxa, Source of ID, Journals,
Lit.Types, Methods, Transmitter, Modulation Type, wbReferences (バックアップ)）は、
テンプレートから値ベースでコピーする。

DB に存在しないカラム（WBIF pull request, Auto Error Codes 等）は空欄で出力する。
PDER/CSI などの構成スコアは DB に保持されていないため空欄。credibility_rating /
summarized_cr のみ DB から出力する。

依存: psycopg2-binary, openpyxl, python-calamine

使い方:
    # 設定（環境変数 or コード内で指定）
    export PG_HOST=localhost PG_PORT=5432 PG_DB=wholebif_rdb PG_USER=wholebif PG_PASSWORD=...

    python export_wholebif_to_xlsx.py \
        --template /path/to/WholeBIF_RDBv2.xlsx \
        --output   /path/to/WholeBIF_RDBv2_exported.xlsx
"""

from __future__ import annotations

import argparse
import os
from typing import Iterable, Sequence

import psycopg2
import psycopg2.extras
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from python_calamine import CalamineWorkbook


# ────────────────────────────────────────────────────────────────────────────
# シート列定義
# ────────────────────────────────────────────────────────────────────────────

# wbReferences: 23列。Excel上のヘッダ表記を保持する（空ヘッダもそのまま）。
WB_REFERENCES_HEADERS = [
    "",                  # A: Reference ID
    "DOC",               # B: doc_link (HYPERLINK)
    "BIB",               # C: bibtex_link (HYPERLINK)
    "DOI",               # D: doi
    "BibTex ",           # E: bibtex
    "Litterature type",  # F: litterature_type
    "",                  # G: type
    "",                  # H: authors
    "",                  # I: title
    "-",                 # J: journal_names
    "Alternative URL",   # K: alternative_url
    "Contributor",       # L: contributor
    "Project ID",        # M: project_id
    "WBIF pull request", # N: ─ DB未登録
    "WBIF copied",       # O: ─ DB未登録
    "Review results",    # P: review_results
    "Auto Error Codes",  # Q: ─ DB未登録
    "Error Code-1",      # R: ─ DB未登録
    "Error Code-2",      # S: ─ DB未登録
    "Other Error Codes", # T: ─ DB未登録
    "Review comments",   # U: ─ DB未登録
    "Reviewer",          # V: reviewer
    "Reviewed date",     # W: ─ DB未登録
]

# wbConnections: 42列。
WB_CONNECTIONS_HEADERS = [
    "Sender Circuit ID (sCID)",          # A: sender_circuit_id
    "sCID relation",                      # B: ─ DB未登録
    "Notation of sCID in Literature",     # C: ─ DB未登録
    "Receiver Circuit ID (rCID)",         # D: receiver_circuit_id
    "rCID relation",                      # E: ─ DB未登録
    "Notation of rCID in Literature",     # F: ─ DB未登録
    "Size",                               # G: ─ DB未登録
    "Comments",                           # H: ─ DB未登録
    "Reference ID",                       # I: reference_id
    "Taxon",                              # J: taxon
    "Measurement method",                 # K: measurement_method
    "Pointers on literature",             # L: pointers_on_literature
    "Pointers on figure",                 # M: pointers_on_figure
    "In-depth literature",                # N: ─ DB未登録
    "Doc. Link",                          # O: refs.doc_link (JOIN)
    "Journal names\t",                    # P: refs.journal_names (JOIN, ヘッダにタブを保持)
    "Litterature type",                   # Q: refs.litterature_type (JOIN)
    "Display string per join",            # R: 数式
    "Combined string for search",         # S: 数式
    "[Reference ID]",                     # T: 数式
    "Souce region score",                 # U: ─ DB未登録
    "Receiver region score",              # V: ─ DB未登録
    "Citation sentiment index",           # W: ─ DB未登録
    "Literature type score",              # X: ─ DB未登録
    "Taxon score",                        # Y: ─ DB未登録
    "Method score (PDER)",                # Z: ─ DB未登録
    "Credibility rating (CR)",            # AA: credibility_rating
    "Summarized CR",                      # AB: summarized_cr
    "Reviewed CR",                        # AC: ─ DB未登録
    "Summarized Reviewed CR",             # AD: ─ DB未登録
    "Contributor",                        # AE: refs.contributor (JOIN)
    "Project ID",                         # AF: refs.project_id (JOIN)
    "Contributor Response to Reviewers",  # AG: ─ DB未登録
    "Status",                             # AH: ─ DB未登録
    "Review results",                     # AI: ─ DB未登録
    "Auto Error Codes",                   # AJ: ─ DB未登録
    "Error Code-1",                       # AK: ─ DB未登録
    "Error Code-2",                       # AL: ─ DB未登録
    "Other Error Codes",                  # AM: ─ DB未登録
    "Review comments",                    # AN: ─ DB未登録
    "Reviewer",                           # AO: connections.reviewer
    "Reviewed date",                      # AP: ─ DB未登録
]

# wbCircuits: 29列（A〜AC）。
WB_CIRCUITS_HEADERS = [
    "Circuit ID",             # A
    "Source of ID",           # B
    "Names",                  # C
    "DHBA: graph_order",      # D
    "DHBA: name",             # E
    "DHBA: Lv.2",             # F
    "DHBA: Lv.3",             # G
    "DHBA: Lv.4",             # H
    "DHBA: Lv.5",             # I
    "DHBA: Lv.6",             # J
    "DHBA: Lv.7",             # K
    "DHBA: Lv.8",             # L
    "DHBA: Lv.9",             # M
    "DHBA: Lv.10",            # N
    "DHBA: Lv.11",            # O
    "DHBA: Lv.12",            # P
    "DHBA: Lv.13",            # Q
    "DHBA: Lv.14",            # R
    "Sub-Circuits",           # S
    "Super Class ",           # T (指定通り末尾スペースを保持)
    "Uniform",                # U
    "Transmitter",            # V
    "Modulation Type",        # W
    "Size",                   # X
    "Output Semantics (0)",   # Y
    "Physiological Data",     # Z
    "Comments",               # AA
    "Contributor",            # AB
    "Project ID",             # AC
]


# ────────────────────────────────────────────────────────────────────────────
# DB アクセス
# ────────────────────────────────────────────────────────────────────────────

def connect_db():
    """環境変数または引数から接続情報を取得して psycopg2 接続を返す。"""
    return psycopg2.connect(
        host=os.environ.get("PG_HOST", "localhost"),
        port=int(os.environ.get("PG_PORT", "5432")),
        dbname=os.environ.get("PG_DB", "wholebif_rdb"),
        user=os.environ.get("PG_USER", "wholebif"),
        password=os.environ.get("PG_PASSWORD", ""),
    )


def fetch_references(conn) -> list[dict]:
    sql = """
        SELECT reference_id, doc_link, bibtex_link, doi, bibtex,
               litterature_type, type, authors, title, journal_names,
               alternative_url, contributor, project_id,
               review_results, reviewer
        FROM public.references_tbl
        ORDER BY reference_id
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql)
        return [dict(row) for row in cur.fetchall()]


def fetch_connections(conn) -> list[dict]:
    """connections を references_tbl と LEFT JOIN し、Doc.Link/Journal/Litterature/
    Contributor/Project ID を一緒に取得する。"""
    sql = """
        SELECT c.sender_circuit_id, c.receiver_circuit_id, c.reference_id,
               c.taxon, c.measurement_method,
               c.pointers_on_literature, c.pointers_on_figure,
               c.credibility_rating, c.summarized_cr, c.reviewer,
               r.doc_link        AS ref_doc_link,
               r.journal_names   AS ref_journal_names,
               r.litterature_type AS ref_litterature_type,
               r.contributor     AS ref_contributor,
               r.project_id      AS ref_project_id
        FROM public.connections c
        LEFT JOIN public.references_tbl r
               ON c.reference_id = r.reference_id
        ORDER BY c.sender_circuit_id, c.receiver_circuit_id, c.reference_id
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql)
        return [dict(row) for row in cur.fetchall()]


def fetch_circuits(conn) -> list[dict]:
    """circuits テーブルを取得する。列追加に追従しやすいよう SELECT * を使う。"""
    sql = """
        SELECT *
        FROM public.circuits
        ORDER BY circuit_id
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql)
        return [dict(row) for row in cur.fetchall()]


# ────────────────────────────────────────────────────────────────────────────
# シート書き込み
# ────────────────────────────────────────────────────────────────────────────

HEADER_FILL = PatternFill("solid", start_color="EFEFEF")
HEADER_FONT = Font(bold=True)


def _write_headers(ws, headers: Sequence[str]) -> None:
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="top", wrap_text=False)
    ws.freeze_panes = "A2"


def _hyperlink(url: str | None, label: str) -> str | None:
    """有効URLがあれば HYPERLINK 数式、無ければ空。"""
    if not url:
        return None
    safe = url.replace('"', '""')
    return f'=HYPERLINK("{safe}","{label}")'


def write_wb_references(ws, refs: Iterable[dict]) -> None:
    _write_headers(ws, WB_REFERENCES_HEADERS)
    for i, r in enumerate(refs, start=2):
        ws.cell(row=i, column=1,  value=r.get("reference_id"))
        ws.cell(row=i, column=2,  value=_hyperlink(r.get("doc_link"), "DOC"))
        ws.cell(row=i, column=3,  value=_hyperlink(r.get("bibtex_link"), "BIB"))
        ws.cell(row=i, column=4,  value=r.get("doi"))
        ws.cell(row=i, column=5,  value=r.get("bibtex"))
        ws.cell(row=i, column=6,  value=r.get("litterature_type"))
        ws.cell(row=i, column=7,  value=r.get("type"))
        ws.cell(row=i, column=8,  value=r.get("authors"))
        ws.cell(row=i, column=9,  value=r.get("title"))
        ws.cell(row=i, column=10, value=r.get("journal_names"))
        ws.cell(row=i, column=11, value=r.get("alternative_url"))
        ws.cell(row=i, column=12, value=r.get("contributor"))
        ws.cell(row=i, column=13, value=r.get("project_id"))
        # 列 14, 15 (WBIF pull request, WBIF copied): 空欄
        ws.cell(row=i, column=16, value=r.get("review_results"))
        # 列 17–21 (Auto Error Codes 〜 Review comments): 空欄
        ws.cell(row=i, column=22, value=r.get("reviewer"))
        # 列 23 (Reviewed date): 空欄


def write_wb_connections(ws, cons: Iterable[dict]) -> None:
    _write_headers(ws, WB_CONNECTIONS_HEADERS)
    for i, c in enumerate(cons, start=2):
        # コア
        ws.cell(row=i, column=1,  value=c.get("sender_circuit_id"))
        # 列 2–3 (sCID relation/Notation): 空欄
        ws.cell(row=i, column=4,  value=c.get("receiver_circuit_id"))
        # 列 5–8 (rCID relation/Notation/Size/Comments): 空欄
        ws.cell(row=i, column=9,  value=c.get("reference_id"))
        ws.cell(row=i, column=10, value=c.get("taxon"))
        ws.cell(row=i, column=11, value=c.get("measurement_method"))
        ws.cell(row=i, column=12, value=c.get("pointers_on_literature"))
        ws.cell(row=i, column=13, value=c.get("pointers_on_figure"))
        # 列 14 (In-depth literature): 空欄

        # JOIN由来 (Doc.Link は HYPERLINK 化、その他は値直接)
        ws.cell(row=i, column=15, value=_hyperlink(c.get("ref_doc_link"), "DOC"))
        ws.cell(row=i, column=16, value=c.get("ref_journal_names"))
        ws.cell(row=i, column=17, value=c.get("ref_litterature_type"))

        # 数式 (各行)
        # Display string per join: 元の式は CR を含む長い CONCATENATE。
        # 今回は CR (AA列) のみ参照する簡易版を採用。
        # = IF(LEN(A2)+LEN(D2)=0, "", D2 & " (" & TEXT(AA2*100,"00") & "/00) [" & I2 & "];")
        ws.cell(row=i, column=18,
                value=f'=IF(LEN(A{i})+LEN(D{i})=0,"",D{i}&" ("&TEXT(AA{i}*100,"00")&"/00) ["&I{i}&"];")')
        # Combined string for search: A & D
        ws.cell(row=i, column=19, value=f"=A{i}&D{i}")
        # [Reference ID]
        ws.cell(row=i, column=20, value=f'="["&I{i}&"]"')

        # 列 21–26 (PDER/CSI 構成スコア): 空欄
        # 列 27 (Credibility rating)
        cr = c.get("credibility_rating")
        if cr is not None:
            ws.cell(row=i, column=27, value=float(cr))
        # 列 28 (Summarized CR)
        scr = c.get("summarized_cr")
        if scr is not None:
            ws.cell(row=i, column=28, value=float(scr))
        # 列 29–30 (Reviewed CR / Summarized Reviewed CR): 空欄

        # 列 31 (Contributor) / 列 32 (Project ID): JOIN由来
        ws.cell(row=i, column=31, value=c.get("ref_contributor"))
        ws.cell(row=i, column=32, value=c.get("ref_project_id"))

        # 列 33–40, 42 (Status / Review results / 各種 Error / Review comments / Reviewed date): 空欄
        # 列 41 (Reviewer)
        ws.cell(row=i, column=41, value=c.get("reviewer"))


def _first_non_null(row: dict, keys: Sequence[str]) -> object | None:
    for k in keys:
        if k in row and row.get(k) is not None:
            return row.get(k)
    return None


def write_wb_circuits(ws, circuits: Iterable[dict]) -> None:
    _write_headers(ws, WB_CIRCUITS_HEADERS)
    for i, c in enumerate(circuits, start=2):
        ws.cell(row=i, column=1, value=c.get("circuit_id"))
        ws.cell(row=i, column=2, value=c.get("source_of_id"))
        ws.cell(row=i, column=3, value=c.get("names"))
        ws.cell(row=i, column=4, value=c.get("dhba_graph_order"))
        ws.cell(row=i, column=5, value=c.get("dhba_name"))

        # DHBA Lv.2〜Lv.14 はスキーマ差異に備えて複数候補を順に参照する。
        for level in range(2, 15):
            value = _first_non_null(
                c,
                [
                    f"dhba_lv_{level}",
                    f"dhba_lv{level}",
                    f"dhba_level_{level}",
                    f"dhba_level{level}",
                ],
            )
            ws.cell(row=i, column=4 + level, value=value)

        ws.cell(row=i, column=19, value=c.get("sub_circuits"))
        ws.cell(row=i, column=20, value=c.get("super_class"))
        ws.cell(row=i, column=21, value=c.get("uniform"))
        ws.cell(row=i, column=22, value=c.get("transmitter"))
        ws.cell(row=i, column=23, value=c.get("modulation_type"))
        ws.cell(row=i, column=24, value=c.get("size"))
        ws.cell(
            row=i,
            column=25,
            value=_first_non_null(c, ["output_semantics_0", "output_semantics0", "output_semantics"]),
        )
        ws.cell(row=i, column=26, value=c.get("physiological_data"))
        ws.cell(row=i, column=27, value=c.get("comments"))
        ws.cell(row=i, column=28, value=c.get("contributor"))
        ws.cell(row=i, column=29, value=c.get("project_id"))


# ────────────────────────────────────────────────────────────────────────────
# 補助シートのコピー（テンプレート → 出力）
# ────────────────────────────────────────────────────────────────────────────

# 値ベースでコピーするシート。wbReferences / wbCircuits / wbConnections は再生成するため除外。
SHEETS_TO_COPY = [
    "License",
    "Ontologies",
    "Taxa",
    "Source of ID",
    "Journals",
    "Lit.Types",
    "Methods",
    "Transmitter",
    "Modulation Type",
    "wbReferences (バックアップ)",
]


def copy_sheets_from_template(wb_out: Workbook, template_path: str) -> None:
    """テンプレートから補助シートを値ベースでコピーする。
    数式は計算済みの値に解決される（python-calamine の挙動）。"""
    wb_in = CalamineWorkbook.from_path(template_path)
    for name in SHEETS_TO_COPY:
        if name not in wb_in.sheet_names:
            print(f"  ! テンプレートに '{name}' が見つからずスキップ")
            continue
        ws_out = wb_out.create_sheet(title=name)
        sheet = wb_in.get_sheet_by_name(name)
        rows = sheet.to_python(skip_empty_area=False)
        for r_idx, row in enumerate(rows, start=1):
            for c_idx, val in enumerate(row, start=1):
                if val == "" or val is None:
                    continue
                ws_out.cell(row=r_idx, column=c_idx, value=val)
        print(f"  ✓ '{name}': {len(rows)} rows")


# ────────────────────────────────────────────────────────────────────────────
# メイン
# ────────────────────────────────────────────────────────────────────────────

def build_workbook(refs: list[dict], cirs: list[dict], cons: list[dict],
                   template_path: str, output_path: str) -> None:
    wb = Workbook()
    # デフォルトの空シートを削除
    wb.remove(wb.active)

    # シート順をテンプレートに合わせる
    ws_lic   = wb.create_sheet(title="License")
    ws_ref   = wb.create_sheet(title="wbReferences")
    ws_cir   = wb.create_sheet(title="wbCircuits")  # 後でコピー上書き
    ws_con   = wb.create_sheet(title="wbConnections")

    # wbReferences / wbCircuits / wbConnections を書き込む
    print(f"wbReferences: {len(refs)} rows を書き込み中...")
    write_wb_references(ws_ref, refs)
    print(f"wbCircuits: {len(cirs)} rows を書き込み中...")
    write_wb_circuits(ws_cir, cirs)
    print(f"wbConnections: {len(cons)} rows を書き込み中...")
    write_wb_connections(ws_con, cons)

    # その他のシートをコピー（既に作成した License は内容を埋める）
    # いったんプレースホルダを削除して copy_sheets_from_template に任せる
    wb.remove(ws_lic)
    print("補助シートをテンプレートからコピー中...")
    copy_sheets_from_template(wb, template_path)

    # 望ましい表示順に並び替え
    desired_order = [
        "License", "wbReferences", "wbCircuits", "wbConnections",
        "Ontologies", "Taxa", "Source of ID", "Journals",
        "Lit.Types", "Methods", "Transmitter", "Modulation Type",
        "wbReferences (バックアップ)",
    ]
    # openpyxl は wb._sheets を直接並び替え可能
    name_to_ws = {ws.title: ws for ws in wb.worksheets}
    new_order = [name_to_ws[n] for n in desired_order if n in name_to_ws]
    # それ以外（想定外）も末尾に残す
    new_order += [ws for ws in wb.worksheets if ws not in new_order]
    wb._sheets = new_order

    wb.save(output_path)
    print(f"✓ 保存: {output_path}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--template", required=True, help="元テンプレート xlsx")
    p.add_argument("--output", required=True, help="出力先 xlsx")
    args = p.parse_args()

    print("PostgreSQL に接続...")
    conn = connect_db()
    try:
        print("references_tbl を取得...")
        refs = fetch_references(conn)
        print(f"  {len(refs)} 行")
        print("circuits を取得...")
        cirs = fetch_circuits(conn)
        print(f"  {len(cirs)} 行")
        print("connections を取得（references_tbl と JOIN）...")
        cons = fetch_connections(conn)
        print(f"  {len(cons)} 行")
    finally:
        conn.close()

    build_workbook(refs, cirs, cons, args.template, args.output)


if __name__ == "__main__":
    main()
