# WholeBIF-Exporter ガイド

WholeBIF-Exporter フォルダには、PostgreSQL の WholeBIF-RDB からデータを抽出し、テンプレート Excel ファイルにエクスポートするための 2 つのスクリプトが含まれています。

## 概要

| ファイル | 目的 |
|---------|------|
| `export_wholebif_to_xlsx.py` | PostgreSQL から直接データを取得して Excel にエクスポート（本体スクリプト） |
| `export_from_sql_dump.py` | SQL ダンプファイルから直接データを抽出して Excel にエクスポート（補助スクリプト） |

---

## 1. export_wholebif_to_xlsx.py

PostgreSQL データベースに接続し、`references_tbl` と `connections` テーブルから WholeBIF Excel ファイル形式でデータをエクスポートします。

### 用途

本番環境や開発環境の PostgreSQL データベースから直接 Excel ファイルを生成する場合に使用します。

### 機能

#### 1.1 データベース接続
```python
def connect_db()
```
- 環境変数から接続情報を取得
  - `PG_HOST`: ホスト（デフォルト: localhost）
  - `PG_PORT`: ポート（デフォルト: 5432）
  - `PG_DB`: データベース名（デフォルト: wholebif_rdb）
  - `PG_USER`: ユーザー名（デフォルト: wholebif）
  - `PG_PASSWORD`: パスワード

#### 1.2 データ取得

**references_tbl から取得（23 カラム）:**
```python
def fetch_references(conn) -> list[dict]
```
- `reference_id`, `doc_link`, `bibtex_link`, `doi`, `bibtex`
- `litterature_type`, `type`, `authors`, `title`, `journal_names`
- `alternative_url`, `contributor`, `project_id`
- `review_results`, `reviewer`

**connections を LEFT JOIN で取得（複合カラム）:**
```python
def fetch_connections(conn) -> list[dict]
```
- `connections` テーブルのメインカラム（sender/receiver/reference ID など）
- `references_tbl` との LEFT JOIN で追加情報
  - `ref_doc_link`, `ref_journal_names`, `ref_litterature_type`
  - `ref_contributor`, `ref_project_id`
- 取得後、sender_circuit_id → receiver_circuit_id → reference_id の順でソート

#### 1.3 Excel シート書き込み

**wbReferences シート (23 列):**
```python
def write_wb_references(ws, refs: Iterable[dict])
```
- ヘッダー行（黒背景、太字）+ データ行
- DB に存在しないカラム（WBIF pull request, Auto Error Codes など）は空欄で出力
- `doc_link`, `bibtex_link` は HYPERLINK 数式に変換

**wbConnections シート (42 列):**
```python
def write_wb_connections(ws, cons: Iterable[dict])
```
- コアカラム（Sender/Receiver Circuit ID, Reference ID など）
- JOIN 由来カラム（Journal names, Litterature type, Contributor など）
- 複合数式カラム（3 列）
  - **Display string per join (R列):** 複数情報を結合した表示用文字列
    ```
    =IF(LEN(A{i})+LEN(D{i})=0, "", D{i}&" ("&TEXT(AA{i}*100,"00")&"/00) ["&I{i}&"];")
    ```
  - **Combined string for search (S列):** Sender + Receiver 連結
    ```
    =A{i}&D{i}
    ```
  - **[Reference ID] (T列):** 参照 ID を括弧で囲む
    ```
    ="["&I{i}&"]"
    ```
- 構成スコア（PDER/CSI など）は DB 非保持のため空欄
- `credibility_rating`, `summarized_cr` はデータベース値をそのまま出力

#### 1.4 補助シートのコピー

```python
def copy_sheets_from_template(wb_out: Workbook, template_path: str)
```
- テンプレート Excel から以下のシートを値ベースでコピー
  - License, wbCircuits, Ontologies, Taxa, Source of ID
  - Journals, Lit.Types, Methods, Transmitter, Modulation Type
  - wbReferences (バックアップ)
- 数式は計算済みの値に解決される（python-calamine の挙動）

#### 1.5 ワークブック構成

```python
def build_workbook(refs, cons, template_path, output_path)
```
- 新規 Workbook を作成
- 最終的なシート順（テンプレートに合わせ）
  1. License
  2. wbReferences（DB から再生成）
  3. wbCircuits（テンプレートからコピー）
  4. wbConnections（DB から再生成）
  5. Ontologies ～ wbReferences (バックアップ)（テンプレートからコピー）

### 使用方法

#### 前提条件
- PostgreSQL が実行中
- WholeBIF-RDB がセットアップ済み

#### 環境変数設定
```bash
export PG_HOST=localhost
export PG_PORT=5432
export PG_DB=wholebif_rdb
export PG_USER=wholebif
export PG_PASSWORD=<password>
```

#### 実行
```bash
python export_wholebif_to_xlsx.py \
    --template /path/to/WholeBIF_RDBv2.xlsx \
    --output /path/to/WholeBIF_RDBv2_exported.xlsx
```

### 依存パッケージ
- `psycopg2-binary`: PostgreSQL 接続
- `openpyxl`: Excel ファイル生成
- `python-calamine`: テンプレート読み込み（数式評価）

---

## 2. export_from_sql_dump.py

`pg_dump --plain` で生成された SQL ダンプファイルから直接データを抽出し、Excel にエクスポートします。

### 用途

- PostgreSQL に接続できない環境での動作確認
- SQL ダンプファイルだけからデータを復元する場合
- オフライン処理が必要な場合

### 機能

#### 2.1 pg_dump フォーマットのパース

**COPY データのアンエスケープ:**
```python
def _unescape(s: str) -> str
```
- `\N`: NULL 値に変換
- `\n`, `\t`, `\r`: 改行、タブ、改行復帰
- `\\`: バックスラッシュ
- `\b`, `\f`: バックスペース、フォームフィード
- その他: エスケープシーケンス未処理のため原文のまま保持

**COPY ブロックの抽出:**
```python
def parse_copy(sql_path: str, table_full: str) -> tuple[list[str], list[tuple]]
```
- SQL ファイル内の `COPY {table_name} (...) FROM stdin;` ～ `\.` ブロックを正規表現で検索
- カラム名リストと行データ（タプルのリスト）を返す

#### 2.2 データ抽出

**references_tbl をフェッチ:**
```python
def fetch_references_from_sql(sql_path: str) -> list[dict]
```
- `parse_copy()` と `to_dicts()` を組み合わせて辞書リストに変換

**connections をフェッチ＋JOIN:**
```python
def fetch_connections_from_sql(sql_path: str) -> list[dict]
```
- `references_tbl` 全データを `reference_id` 辞書にマッピング
- `connections` テーブルの各行に対して以下を追加（LEFT JOIN 相当）
  - `ref_doc_link`, `ref_journal_names`, `ref_litterature_type`
  - `ref_contributor`, `ref_project_id`
- 結果を sender, receiver, reference_id でソート

#### 2.3 辞書変換ユーティリティ

```python
def to_dicts(cols: list[str], rows: Iterable[tuple]) -> list[dict]
```
- カラム名リストと行データから辞書リストを生成
- `dict(zip(cols, row))` で実装

### 使用方法

#### 実行
```bash
python export_from_sql_dump.py \
    --sql /path/to/dump.sql \
    --template /path/to/WholeBIF_RDBv2.xlsx \
    --output /path/to/WholeBIF_RDBv2_exported.xlsx
```

#### 引数
| 引数 | 説明 |
|------|------|
| `--sql` | pg_dump で生成された .sql ファイル（必須） |
| `--template` | テンプレート Excel ファイル（必須） |
| `--output` | 出力先 Excel ファイル（必須） |

### 処理フロー
1. SQL ダンプファイルから `references_tbl` COPY ブロックをパース
2. SQL ダンプファイルから `connections` COPY ブロックをパース + LEFT JOIN
3. `export_wholebif_to_xlsx.build_workbook()` を呼び出し、Excel を生成
4. テンプレートシートをコピー

---

## 3. Excel 出力フォーマット

### 共通事項
- **ヘッダー行：** 灰色背景 (#EFEFEF)、太字フォント
- **ヘッダーフリーズ：** A2 以降がスクロール対象

### wbReferences シート

| 列 | ヘッダー | 説明 |
|----|---------|------|
| A | (空) | Reference ID |
| B | DOC | doc_link を HYPERLINK に変換 |
| C | BIB | bibtex_link を HYPERLINK に変換 |
| D | DOI | DOI |
| E | BibTex | BibTex エントリ |
| F | Litterature type | 文献種別 |
| G–I | (空) | type, authors, title（DB 非保持） |
| J | - | journal_names |
| K | Alternative URL | alternative_url |
| L | Contributor | 貢献者 |
| M | Project ID | プロジェクト ID |
| N–E | (空) | WBIF pull request, Auto Error Codes など（DB 非保持） |
| P | Review results | review_results |
| Q–U | (空) | その他エラー・レビューフィールド（DB 非保持） |
| V | Reviewer | レビュアー |
| W | (空) | Reviewed date（DB 非保持） |

**合計 23 列**

### wbConnections シート

| 列 | ヘッダー | 説明 |
|----|---------|------|
| A | Sender Circuit ID (sCID) | sender_circuit_id |
| B–C | (空) | sCID relation, Notation（DB 非保持） |
| D | Receiver Circuit ID (rCID) | receiver_circuit_id |
| E–H | (空) | rCID relation, Notation, Size, Comments（DB 非保持） |
| I | Reference ID | reference_id |
| J | Taxon | taxon |
| K | Measurement method | measurement_method |
| L–M | Pointers | pointers_on_literature, pointers_on_figure |
| N | (空) | In-depth literature（DB 非保持） |
| O | Doc. Link | references_tbl.doc_link（JOIN、HYPERLINK） |
| P | Journal names | references_tbl.journal_names（JOIN） |
| Q | Litterature type | references_tbl.litterature_type（JOIN） |
| R | Display string per join | 複合数式 |
| S | Combined string for search | 複合数式 |
| T | [Reference ID] | 複合数式 |
| U–Z | (空) | 構成スコア（PDER/CSI など、DB 非保持） |
| AA | Credibility rating (CR) | credibility_rating |
| AB | Summarized CR | summarized_cr |
| AC–AD | (空) | Reviewed CR など（DB 非保持） |
| AE | Contributor | references_tbl.contributor（JOIN） |
| AF | Project ID | references_tbl.project_id（JOIN） |
| AG–AO | 混合 | ステータス・レビュー・レビュアーフィールド |
| AP | (空) | Reviewed date（DB 非保持） |

**合計 42 列**

### 補助シート
テンプレートから値ベースでコピー（数式は計算済み値）
- License, wbCircuits, Ontologies, Taxa, Source of ID
- Journals, Lit.Types, Methods, Transmitter, Modulation Type
- wbReferences (バックアップ)

---

## 4. 技術仕様

### エスケープ処理の詳細（export_from_sql_dump.py）

PostgreSQL の COPY フォーマットではタブ区切り・改行エスケープが使用される：

```python
# 例：フィールド値が含む改行
Input:  "line1\nline2"  （エスケープ済み）
Output: "line1\nline2"  （改行文字に変換）

# NULL 値
Input:  \N
Output: None（Python None オブジェクト）
```

### LEFT JOIN の実装

```python
# SQL 版（本体）
SELECT c.*, r.doc_link AS ref_doc_link, ...
FROM public.connections c
LEFT JOIN public.references_tbl r
  ON c.reference_id = r.reference_id

# Python 版（補助スクリプト）
by_id = {r['reference_id']: r for r in refs_dicts}
for c in connections:
    ref = by_id.get(c['reference_id'])
    c['ref_doc_link'] = ref.get('doc_link') if ref else None
```

### 複合数式（wbConnections）

**Display string per join (R 列):**
```
IF(Sender.empty AND Receiver.empty)
  → ""
ELSE
  → Receiver & " (" & CR*100 & "/00) [Reference ID];"
```
例: `AB-123-cd (75/00) [ref-001];`

---

## 5. トラブルシューティング

| 問題 | 原因 | 解決策 |
|------|------|-------|
| PostgreSQL 接続エラー | 環境変数未設定またはDB未起動 | PG_* 環境変数を確認、PostgreSQL を起動 |
| テンプレート Not found | テンプレート xlsx パスが誤っている | `--template` の絶対パスを確認 |
| SQL ダンプパースエラー | COPY ブロック形式が異なる | pg_dump の出力形式を確認（--plain を使用） |
| 数式が表示される | Excel で自動計算が無効 | Excel の「再計算」を実行 |
| メモリ不足 | 大規模データセット | DB 接続版で大量データはデータベース側でフィルタリング検討 |

---

## 6. 参考情報

### 依存パッケージ
```bash
pip install psycopg2-binary openpyxl python-calamine
```

### PostgreSQL テーブル構造
このスクリプトは以下のテーブルを前提：
- `public.references_tbl`: 文献情報（reference_id がキー）
- `public.connections`: ニューロン接続情報（reference_id で JOIN）

### 出力形式
- **形式:** XLSX（Office Open XML）
- **互換性:** Excel 2010 以降、LibreOffice Calc など

---

**最終更新:** 2026-05-20
