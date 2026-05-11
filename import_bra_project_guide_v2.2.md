# import_bra_project.py 開発者向けドキュメント v2.2

作成日: 2026年3月27日（v2.2: 2026年5月10日改訂）  
対象: 小野寺さん（実装担当）  
ステータス: Phase 1 PoC用・BRAシート実際の列構造に対応済み

---

## 1. 概要

BRAシートデータ（5枚のCSV）を読み込み、PostgreSQL（SQL層）とApache AGE（グラフ層）に
1トランザクションで書き込むインポートスクリプトです。

```
入力: BRAシートをエクスポートした5枚のCSVファイル（1プロジェクト1セット）
        ↓
Projectシートから読み取り範囲（ReviewEndline）を取得
        ↓
References / Circuits / FRG シートを範囲内で読み込み
        ↓
バリデーション
        ↓
SQL層（bradb_projects・bradb_local_circuits・bradb_literature・
       bradb_project_literature・bradb_bra_node_history・bradb_import_log）
        ↓  同一トランザクション
AGEグラフ層（BRANode・BIFCircuit・LocalCircuit・エッジ）
        ↓
整合性チェック
```

---

## 2. 前提環境

### 必須

| 項目 | バージョン |
|------|-----------|
| Python | 3.10以上 |
| psycopg2 | 2.9以上 |
| PostgreSQL | AGEが有効化済みのこと |

### インストール

```bash
pip install psycopg2-binary
```

### AGE有効化確認

```sql
SELECT * FROM pg_extension WHERE extname = 'age';
-- 1行返れば有効化済み
```

---

## 3. CSVファイルの準備

### ファイル構成

BRAスプレッドシートの各シートを個別にCSV形式でエクスポートしてください。
**Projectシートを含む5ファイル構成**です。

```
csvdir/
├── HY24CA1MemoryEncoding_project.csv      ← Projectシート（読み取り範囲メタ情報）
├── HY24CA1MemoryEncoding_references.csv   ← Referencesシート
├── HY24CA1MemoryEncoding_circuits.csv     ← Circuitsシート
├── HY24CA1MemoryEncoding_connections.csv  ← Connectionsシート（現版では使用しない）
└── HY24CA1MemoryEncoding_frg.csv          ← FRGシート
```

### Googleスプレッドシートからのエクスポート方法

1. 対象シートのタブをクリック
2. メニュー「ファイル」→「ダウンロード」→「カンマ区切り形式（.csv）」
3. ファイル名を `{project_id}_{シート名小文字}.csv` に変更して保存

### Projectシートの想定フォーマット

横持ち（列ごとに各シートのメタを保持）。1行目はヘッダー、2行目以降に各フィールドの値。

```csv
Field,References,Circuits,Connections,FRG
ReviewEndline,50,120,80,200
```

- 1列目（A列）: フィールド名ラベル（ヘッダー文字列は何でも可）
- 2列目以降: シート名（`References` / `Circuits` / `Connections` / `FRG`、大文字小文字は区別しない）
- `ReviewEndline` の値: シート上の絶対行番号（1-indexed・ヘッダー行を含む）
  - 例：`References` の `ReviewEndline=50` → シート上の1〜50行目まで取り込み対象。1行目はヘッダー、2〜50行目（49行）がデータ行
  - 値が空欄／`ReviewEndline` 行が無い／Projectシート自体が無い場合は警告ログを出して**全行読み込みにフォールバック**
  - 値が `1` 以下、または整数として解釈できない場合は該当シートのみフォールバック

---

## 4. 列番号マッピング（付録Eより）

スクリプトは以下の列番号でデータを読み取ります。
**列番号は0-indexed（Aが0、Bが1...）です。**

### FRGシート

| 列名（Template） | 列番号（0-indexed） | 格納先 |
|----------------|---------------------|--------|
| AC(29): Node ID | 28 | `node_id`・`node_role` |
| AD(30): Subnodes | 29 | SUBNODEエッジ |
| AE(31): Circuit ID | 30 | MAPS_TO_BIFエッジ（U.ノードのみ） |
| AF(32): Projected Circuits | 31 | PROJECTS_TOエッジ・`interface` |
| BA(53): Capability&Mechanism | 52 | `capability` / `implementation`（区切り文字で分割） |
| BI(61): Requirements | 60 | `requirements` |
| BK(63): Output Semantics | 62 | `output_semantics` |
| BM(65): Comments | 64 | `comments` |

### Circuitsシート

| 列名（Template） | 列番号（0-indexed） | 格納先 |
|----------------|---------------------|--------|
| A(1): Circuit ID | 0 | `circuit_id` |
| B(2): Source of ID | 1 | `source_of_id` |
| C(3): Names | 2 | `names` |
| S(19): Sub-Circuits | 18 | `sub_circuit_ids` |
| T(20): Transmitter | 19 | `transmitter` |
| U(21): Uniform | 20 | `is_uniform` |
| V(22): Functional form Type | 21 | `modulation_type` |
| AB(28): Contributor | 27 | `contributor` |

⚠️ **DHBA/MBA/UBERON由来のCircuitはWholeBIF-RDB参照のためBRA-DBには格納しません。**
`makeshift` / `collection` / `reference` のみLocalCircuitとして登録されます。

### Referencesシート

| 列 | 列番号（0-indexed） | 格納先 |
|----|---------------------|--------|
| Reference ID | 0 | `literature_id` |
| DOI | 1 | `doi` |
| Alternative URL | 2 | `url` |
| Literature Type | 3 | `literature_type` |
| BibTeX | 4 | `bibtex` |

### Projectシート

横持ちレイアウト。本スクリプトが参照するのは `ReviewEndline` 行のみです。

| セル位置 | 格納先 |
|----------|--------|
| ヘッダー行（1行目）の各シート名列 | 列インデックス特定用 |
| `ReviewEndline` 行 × `References` 列 | `ProjectMeta.references_review_endline` |
| `ReviewEndline` 行 × `Circuits` 列   | `ProjectMeta.circuits_review_endline` |
| `ReviewEndline` 行 × `Connections` 列 | `ProjectMeta.connections_review_endline` |
| `ReviewEndline` 行 × `FRG` 列         | `ProjectMeta.frg_review_endline` |

`ReviewEndline` の値はシート上の絶対行番号（1-indexed・ヘッダー行を含む）。
スクリプトは内部で `max_data_rows = ReviewEndline - 1` を計算し、その行数だけデータ行を読み込みます。

---

## 5. Node IDプレフィックスとnode_roleの対応

FRGシートのNode IDプレフィックスから`node_role`を自動判定します。

| プレフィックス | node_role |
|--------------|-----------|
| `R.` | Requirement |
| `C.` | Capability |
| `U.` | Unit |
| `A.` | Assembly |

---

## 6. Capability&Mechanismの分割ルール

BA(53)列の内容は区切り文字で分割されます：

```
区切り文字: <<mechanism to realize the capability>>

分割前:
  To modulate input signal appropriately...
  <<mechanism to realize the capability>>
  Input signal is modulated by gating motif...

分割後:
  capability       = "To modulate input signal appropriately..."
  implementation   = "Input signal is modulated by gating motif..."
```

区切り文字がない場合は全体を`capability`として格納します。

---

## 7. 実行方法

```bash
python import_bra_project.py \
  --dir ./csv \
  --project_id HY24CA1MemoryEncoding \
  --roi_circuit_id CA1 \
  --tlf "Pattern Separationを実現する" \
  --contributor "Hiroshi Yamakawa" \
  --host localhost \
  --port 5432 \
  --dbname bradb \
  --user onodera \
  --password xxxxxxxx
```

各シートの読み取り範囲は `{project_id}_project.csv` の `ReviewEndline` で制御されるため、
コマンドラインで読み取り行数を指定するオプションはありません。

### 引数一覧

| 引数 | 必須 | 説明 |
|------|------|------|
| `--dir` | ✅ | CSVファイルが格納されたディレクトリパス |
| `--project_id` | ✅ | プロジェクトID（例: HY24CA1MemoryEncoding） |
| `--roi_circuit_id` | ✅ | 対象脳領域のCircuit ID（例: CA1） |
| `--tlf` | ✅ | TLFの説明 |
| `--contributor` | ✅ | 作成者名 |
| `--roi_label` | | ROIの人間可読ラベル（省略可） |
| `--tlf_label` | | TLFの短縮ラベル（省略可） |
| `--cobrac_generated` | | CoBRAC自動生成の場合はフラグとして指定 |
| `--cultivate_source` | | `HARVEST` または `GRAFT`（省略可） |
| `--host` | | PostgreSQLホスト（デフォルト: localhost） |
| `--port` | | ポート（デフォルト: 5432） |
| `--dbname` | | DB名（デフォルト: bradb） |
| `--user` | ✅ | DBユーザー名 |
| `--password` | ✅ | DBパスワード |

### 成功時のログ出力例

```
2026-05-10 10:00:00 [INFO] CSVディレクトリを読み込みます: ./csv/HY24CA1MemoryEncoding_*.csv
2026-05-10 10:00:00 [INFO] Projectシートを読み込みます: ./csv/HY24CA1MemoryEncoding_project.csv
2026-05-10 10:00:00 [INFO] Projectシート読み込み完了: ReviewEndline = References:50, Circuits:120, Connections:80, FRG:200
2026-05-10 10:00:00 [INFO] Referencesシート: 8件 (ReviewEndline=50)
2026-05-10 10:00:00 [INFO] Circuitsシート（ローカル定義）: 3件 (ReviewEndline=120)
2026-05-10 10:00:00 [INFO] FRGシート: nodes=24, edges=31, bif_circuits=6 (ReviewEndline=200)
2026-05-10 10:00:00 [INFO] 読み込み完了: project_id=HY24CA1MemoryEncoding, nodes=24, edges=31, ...
2026-05-10 10:00:00 [INFO] バリデーション通過: 24ノード, 31エッジ, 3LocalCircuit, 8文献
2026-05-10 10:00:00 [INFO] SQL層に書き込みます: project_id=HY24CA1MemoryEncoding
2026-05-10 10:00:00 [INFO] bradb_projects INSERT完了: project_key=1
2026-05-10 10:00:00 [INFO] bradb_local_circuits INSERT完了: 3件
2026-05-10 10:00:00 [INFO] bradb_literature INSERT完了: 8件
2026-05-10 10:00:00 [INFO] AGEグラフ層に書き込みます
2026-05-10 10:00:00 [INFO] BRANode 24件 INSERT完了
2026-05-10 10:00:00 [INFO] LocalCircuit 3件 MERGE完了
2026-05-10 10:00:00 [INFO] BIFCircuit 6件 MERGE完了
2026-05-10 10:00:00 [INFO] エッジ 31件 INSERT完了
2026-05-10 10:00:00 [INFO] 整合性チェック通過: project_id=HY24CA1MemoryEncoding
2026-05-10 10:00:00 [INFO] インポート完了: project_id=HY24CA1MemoryEncoding
```

Projectシートが見つからない場合や `ReviewEndline` が読み取れない場合は、警告ログとともに
全行読み込みにフォールバックして処理を継続します。例：

```
2026-05-10 10:00:00 [WARNING] Projectシートが見つかりません: ./csv/HY24CA1MemoryEncoding_project.csv。全行を読み込みます
2026-05-10 10:00:00 [INFO] Referencesシート: 8件
```

---

## 8. スクリプト構成

```
import_bra_project.py
├── 定数定義（列番号・区切り文字・NODE_ROLE_MAP・PROJECT_META_*）
├── データクラス定義
│   ├── ProjectData        ← プロジェクトメタデータ（CLIから渡す）
│   ├── BRANode            ← HCD/FRG統合ノード
│   ├── BRAEdge            ← エッジ
│   ├── LocalCircuitData   ← makeshift/collection/reference Circuit
│   ├── LiteratureData     ← 文献
│   ├── ProjectBundle      ← 1プロジェクト分のデータ一式
│   └── ProjectMeta        ← Projectシート由来のシート別 ReviewEndline
│
├── 1. 入力層
│   ├── load_project_data()      ← CSV/Sheets APIの振り分け
│   ├── load_from_csv_dir()      ← 5シートCSV読み込み（Phase 1）
│   ├── _load_project_meta_csv() ← Projectシートのパース（読み取り範囲取得）
│   ├── _load_references_csv()   ← Referencesシートのパース（review_endline対応）
│   ├── _load_circuits_csv()     ← Circuitsシートのパース（review_endline対応）
│   ├── _load_frg_csv()          ← FRGシートのパース・エッジ生成（review_endline対応）
│   ├── _detect_node_role()      ← Node IDプレフィックスからrole判定
│   ├── _split_capability_mechanism() ← Capability&Mechanism分割
│   └── load_from_sheets()       ← Phase 2（スタブのみ）
│
├── 2. バリデーション
│   └── validate()               ← node_role・edge_type・source_of_id検証
│
├── 3. SQL層への書き込み
│   └── write_to_sql()           ← projects・local_circuits・literature INSERT
│
├── 4. AGEグラフ層への書き込み
│   ├── write_to_age()           ← BRANode・LocalCircuit・BIFCircuit・エッジ
│   └── _write_edge()            ← エッジ種別ごとの書き込み
│
├── 5. 履歴記録
│   └── write_history()          ← bradb_bra_node_history
│
├── 6. インポートログ記録
│   └── write_import_log()       ← bradb_import_log
│
├── 7. 整合性チェック
│   └── check_integrity()        ← SQL-AGE整合性確認
│
└── メイン処理
    └── import_project()         ← 全処理を1トランザクションで実行
```

---

## 9. TODO・確認依頼

⚠️ **以下の確認が取れると、スクリプトの精度がさらに上がります。**

### 確認①：Projectシートの実フォーマット

本ガイドでは Projectシートを横持ち（A列＝フィールド名、B列以降＝シート名）と仮定し、
シート名は `References` / `Circuits` / `Connections` / `FRG` の4種類で照合しています。
実際のテンプレートでヘッダー文字列やレイアウトが異なる場合は、サンプルCSVを共有してください
（`_load_project_meta_csv()` で柔軟に対応できます）。

### 確認②：Subnodes・Projected Circuitsの区切り文字

AD(30)列・AF(32)列で複数のIDが入る場合の区切り文字を確認してください。
現在はカンマ（`,`）区切りを仮定しています。

### 確認③：AGEパラメータバインディングの動作確認

`write_to_age()`内のCypherクエリでパラメータバインディング（`%s`）を使っています。
実際のAGE環境で動作するか確認し、エラーが出た場合はClaudeに結果を共有してください。

---

## 10. エラー時の対応

エラーが発生した場合は以下の形式でSlackにClaudeへ共有してください：

```
エラーメッセージ:
（ここにエラーログを貼る）

実行コマンド:
（ここに実行したコマンドを貼る）

FRGシートの先頭5行のNode ID列（AC列）:
（ここに値を貼る）
```

全処理が1トランザクションで囲まれているため、エラー時は自動的にROLLBACKされます。
DBに中途半端なデータが残ることはありません。

---

## 11. Phase 2への移行（将来）

Google Sheets API入力への切り替えは`load_from_sheets()`を実装するだけです。
`import_project()`以降のコアロジックは変更不要です。

```python
# Phase 2で実装するのはここだけ
def load_from_sheets(source: str, project_id: str) -> ProjectBundle:
    # Google Sheets APIでデータを取得してProjectBundleを返す
    ...
```
