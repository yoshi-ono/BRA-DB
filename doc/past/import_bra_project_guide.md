# import_bra_project.py 開発者向けドキュメント v2.6

作成日: 2026年3月27日（v2.6: 2026年6月7日改訂）  
対象: 小野寺さん（実装担当）  
ステータス: Phase 1 PoC用・BRAシート実際の列構造に対応済み・PoC環境でend-to-end動作確認済み

---

## 1. 概要

BRAシートデータ（5枚のCSV）を読み込み、PostgreSQL（SQL層）とApache AGE（グラフ層）に
1トランザクションで書き込むインポートスクリプトです。

```
入力: BRAシートをエクスポートした5枚のCSVファイル（1プロジェクト1セット）
        ↓
Projectシートから読み取り範囲（Review End Line）を取得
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

実テンプレート準拠の縦持ちレイアウト。1枚のProjectシートに複数の表（Contributor情報、
Review End Line表、注記など）が縦に並んでおり、本スクリプトはそのうち
**`Sheet Name`** と **`Review End Line`** を含むヘッダー行をシート内から走査して特定します。

```csv
Contributor,Project ID,List of contributors,Description,BRA version
Yoshimasa Tawatsuji,YT25ITcAssociativeMemory,Yoshimasa Tawatsuji,"This data for ...",Template-v2-2.bra
,,,,
Sheet Name,Review End Line,,,
References,3,,,
Circuits,5,,,
Connections,4,,,
FRG,5,,,
,"Note: fill in ""1"" if you do not register any data",,,
```

- ヘッダー行のキーワード：`Sheet Name` と `Review End Line`（大文字小文字は区別しない）
- ヘッダー行直下から、シート名列に `References` / `Circuits` / `Connections` / `FRG` のいずれかを含む行を読み取り
- 対象シート名以外の値（例: 空欄、`Note: ...`）が出てきた時点で表の読み取りを終了
- `Review End Line` の値はシート上の絶対行番号（1-indexed・ヘッダー行を含む）
  - 例: `References` の `Review End Line=3` → シート上の1〜3行目を取り込み対象。1行目はヘッダー、2〜3行目（2行）がデータ行
  - **値が `1` の場合は「データ無し」**（ヘッダーのみ＝0件読み込み）として扱う（テンプレート注記準拠）
  - 値が空欄／`Sheet Name`表自体が見つからない／Projectシート自体が無い場合は、警告ログを出して**全行読み込みにフォールバック**
  - 値が整数として解釈できない場合は該当シートのみフォールバック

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

縦持ちレイアウト。スクリプトは `Sheet Name` × `Review End Line` ヘッダーを起点に
表を特定し、各シート行から値を取得します。

| セル位置 | 格納先 |
|----------|--------|
| ヘッダー行（`Sheet Name` 列・`Review End Line` 列を含む行） | 表の位置特定用 |
| `References` 行 × `Review End Line` 列 | `ProjectMeta.references_review_endline` |
| `Circuits` 行   × `Review End Line` 列 | `ProjectMeta.circuits_review_endline` |
| `Connections` 行 × `Review End Line` 列 | `ProjectMeta.connections_review_endline` |
| `FRG` 行         × `Review End Line` 列 | `ProjectMeta.frg_review_endline` |

`Review End Line` の値はシート上の絶対行番号（1-indexed・ヘッダー行を含む）。
スクリプトは内部で `max_data_rows = Review End Line - 1` を計算し、その行数だけデータ行を読み込みます。
値が `1` の場合は「データ無し」を意味し、0件読み込みとして処理します。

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

**WholeBIF-RDB照合なし（照合スキップ）:**
```bash
python import_bra_project.py \
  --dir ./csv \
  --project_id YT25ITcAssociativeMemory \
  --roi_circuit_id ITC \
  --tlf "連合記憶を実現する" \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost \
  --port 5432 \
  --dbname bradb \
  --user onodera \
  --password xxxxxxxx
```

**WholeBIF-RDB照合あり（`--wb_*` を追加）:**
```bash
python import_bra_project.py \
  --dir ./csv \
  --project_id YT25ITcAssociativeMemory \
  --roi_circuit_id ITC \
  --tlf "連合記憶を実現する" \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost --port 5432 \
  --dbname bradb --user onodera --password xxxxxxxx \
  --wb_host <WholeBIF-RDBホスト> \
  --wb_dbname wholebif \
  --wb_user <ユーザー名> \
  --wb_password <パスワード>
```

各シートの読み取り範囲は `{project_id}_project.csv` の `Review End Line` で制御されるため、
コマンドラインで読み取り行数を指定するオプションはありません。

### 引数一覧

**BRA-DB接続（必須）**

| 引数 | 必須 | 説明 |
|------|------|------|
| `--dir` | ✅ | CSVファイルが格納されたディレクトリパス |
| `--project_id` | ✅ | プロジェクトID（例: YT25ITcAssociativeMemory） |
| `--roi_circuit_id` | ✅ | 対象脳領域のCircuit ID（例: ITC） |
| `--tlf` | ✅ | TLFの説明 |
| `--contributor` | ✅ | 作成者名 |
| `--roi_label` | | ROIの人間可読ラベル（省略可） |
| `--tlf_label` | | TLFの短縮ラベル（省略可） |
| `--cobrac_generated` | | CoBRAC自動生成の場合はフラグとして指定 |
| `--cultivate_source` | | `HARVEST` または `GRAFT`（省略可） |
| `--host` | | BRA-DB ホスト（デフォルト: localhost） |
| `--port` | | BRA-DB ポート（デフォルト: 5432） |
| `--dbname` | | BRA-DB DB名（デフォルト: bradb） |
| `--user` | ✅ | BRA-DB ユーザー名 |
| `--password` | ✅ | BRA-DB パスワード |

**WholeBIF-RDB接続（任意・BIFCircuit ID照合用）**

| 引数 | 必須 | 説明 |
|------|------|------|
| `--wb_host` | | WholeBIF-RDB ホスト。**省略時は照合をスキップ** |
| `--wb_port` | | WholeBIF-RDB ポート（デフォルト: 5432） |
| `--wb_dbname` | | WholeBIF-RDB DB名 |
| `--wb_user` | | WholeBIF-RDB ユーザー名 |
| `--wb_password` | | WholeBIF-RDB パスワード |

### 成功時のログ出力例

**WholeBIF-RDB照合なし（`--wb_*` 省略）:**

```
2026-06-07 10:00:00 [INFO] CSVディレクトリを読み込みます: ./csv/YT25ITcAssociativeMemory_*.csv
2026-06-07 10:00:00 [INFO] Projectシートを読み込みます: ./csv/YT25ITcAssociativeMemory_project.csv
2026-06-07 10:00:00 [INFO] Projectシート読み込み完了: Review End Line = References:3, Circuits:5, Connections:4, FRG:5
2026-06-07 10:00:00 [INFO] Referencesシート: 2件 (Review End Line=3)
2026-06-07 10:00:00 [INFO] Circuitsシート（ローカル定義）: 0件 (Review End Line=5)
2026-06-07 10:00:00 [INFO] FRGシート: nodes=4, edges=7, bif_circuits=3 (Review End Line=5)
2026-06-07 10:00:00 [INFO] 読み込み完了: project_id=YT25ITcAssociativeMemory, nodes=4, edges=7, ...
2026-06-07 10:00:00 [INFO] バリデーション通過: 4ノード, 7エッジ, 0LocalCircuit, 2文献
2026-06-07 10:00:00 [INFO] WholeBIF-RDB接続情報が指定されていません。BIFCircuit ID照合をスキップします
2026-06-07 10:00:00 [INFO] SQL層に書き込みます: project_id=YT25ITcAssociativeMemory
2026-06-07 10:00:00 [INFO] bradb_projects INSERT完了: project_key=1
2026-06-07 10:00:00 [INFO] bradb_local_circuits INSERT完了: 0件
2026-06-07 10:00:00 [INFO] bradb_literature INSERT完了: 2件
2026-06-07 10:00:00 [INFO] AGEグラフ層に書き込みます
2026-06-07 10:00:00 [INFO] BRANode 4件 INSERT完了
2026-06-07 10:00:00 [INFO] LocalCircuit 0件 MERGE完了
2026-06-07 10:00:00 [INFO] BIFCircuit 3件 MERGE完了
2026-06-07 10:00:00 [INFO] エッジ 7件 INSERT完了
2026-06-07 10:00:00 [INFO] 整合性チェック通過: project_id=YT25ITcAssociativeMemory (AGE BRANode=4, SQL history nodes=4)
2026-06-07 10:00:00 [INFO] インポート完了: project_id=YT25ITcAssociativeMemory
```

**WholeBIF-RDB照合あり（全件存在の場合）:**

```
（読み込み・バリデーションログ省略）
2026-06-07 10:00:00 [INFO] WholeBIF-RDBにBIFCircuit IDの実在を照合します: 3件 → <wb_host>/wholebif
2026-06-07 10:00:00 [INFO] WholeBIF-RDB照合完了: 全3件のBIFCircuit IDがcircuitsテーブルで確認されました
2026-06-07 10:00:00 [INFO] SQL層に書き込みます: ...
```

**WholeBIF-RDB照合あり（不在IDがある場合）:**

```
2026-06-07 10:00:00 [INFO] WholeBIF-RDBにBIFCircuit IDの実在を照合します: 3件 → <wb_host>/wholebif
2026-06-07 10:00:00 [WARNING] WholeBIF-RDBのcircuitsテーブルに存在しないCircuit IDが1件あります: ['C_Unknown_001']
2026-06-07 10:00:00 [WARNING] 対象IDはBIF未登録の可能性があります。WholeBIF-RDB側のデータ整備または Circuit ID の確認を検討してください。
2026-06-07 10:00:00 [INFO] SQL層に書き込みます: ...（インポートは継続）
```

Projectシートが見つからない場合や `Sheet Name` × `Review End Line` 表が読み取れない場合は、
警告ログとともに全行読み込みにフォールバックして処理を継続します。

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
│   └── ProjectMeta        ← Projectシート由来のシート別 Review End Line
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
├── 2.5 WholeBIF-RDB照合（任意・非致命的）
│   └── verify_bif_circuits()    ← MAPS_TO_BIF先CircuitIDをWholeBIF-RDB circuitsテーブルに照合
│                                   接続情報未指定・接続失敗・不在IDはすべてWARNINGで継続
│
├── 3. SQL層への書き込み
│   └── write_to_sql()           ← projects・local_circuits・literature INSERT
│
├── 4. AGEグラフ層への書き込み
│   ├── _cypher_string_literal() ← 文字列をCypherリテラルへ変換（エスケープ）
│   ├── _cypher_value()          ← Python値をCypherリテラルへ変換（null/真偽/数値/配列/文字列）
│   ├── _cypher_props()          ← dictをCypherマップリテラル {k: v, ...} へ変換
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
│   └── check_integrity()        ← AGE側ノード件数とSQL側件数を突き合わせ
│
└── メイン処理
    └── import_project()         ← 全処理を1トランザクションで実行
```

---

## 8.5 AGEへの書き込み方式（設計メモ）

AGE（Apache AGE）への書き込みでは、Cypherクエリの組み立てに注意が必要です。
以下は実装上のハマりどころと、本スクリプトが採用している方式です。

### psycopg2の`%s`バインディングは`$$...$$`内で効かない

AGEのCypherは `cypher('graph', $$ ... $$)` という dollar-quoted string で囲みます。
この `$$...$$` の中に psycopg2 の `%s` を書いても、値は安全にバインドされず、
文字列がシングルクォートで囲まれて素朴に埋め込まれてしまいます。

### ノードプロパティはCypherマップリテラルで書く

AGEではノード/リレーションのプロパティを `{key: value, ...}` の形（キーは識別子で
引用符なし、値だけが型ごとのリテラル）で記述します。JSON文字列を渡すことはできません。

```
-- NG: JSON文字列を埋め込む
CREATE (n:BRANode '{"node_id": "R.foo", ...}')

-- OK: Cypherマップリテラル
CREATE (n:BRANode {node_id: 'R.foo', node_role: 'Requirement', current_version: 1})
```

そのため本スクリプトは `_cypher_value()` / `_cypher_props()` でPython値をCypherリテラルへ
変換し、f-stringでクエリを組み立てています。文字列値のエスケープ（`'`・`\`・改行など）は
`_cypher_string_literal()` が担当します。

### `cypher()`の3引数版（パラメータ渡し）は環境依存

`cypher('graph', $$ ... $$, jsonb_build_object(...))` という3引数版でCypherパラメータを
渡す書き方は、AGEのビルドによっては関数が存在せず
`function cypher(unknown, unknown, jsonb) does not exist` エラーになります。
本スクリプトは3引数版を使わず、値はすべて `_cypher_value()` でリテラル化して2引数版で渡します。

### SQLとAGEを混在させた相関サブクエリは避ける

`cypher()` を通常SQLの相関サブクエリに置いて外側SQLの列を参照することはできません。
整合性チェック（`check_integrity()`）では、AGE側のノード件数とSQL側の件数を
それぞれ独立に取得し、Python側で突き合わせる方式にしています。

## 8.6 WholeBIF-RDB照合方式（設計メモ）

FRGシートで `MAPS_TO_BIF` エッジが参照する BIFCircuit ID が、WholeBIF-RDB に実際に登録されているかを確認する機能です（A案：バリデーション目的）。

### 照合対象

`_load_frg_csv()` が収集した `bif_circuit_ids`（U.ノードの AE 列から取得したCircuit ID群）をWholeBIF-RDB の `circuits` テーブルに照合します。

```sql
SELECT circuit_id FROM circuits WHERE circuit_id = ANY(%s)
```

WholeBIF-RDB のテーブル構成（`asuparayuta/WholeBIFRDB-build-v3` より確認）:
- `circuits`: `circuit_id (PK)`, `names`, `uniform`, `subcircuit[]`, `status`
- `connections`: `(circuit_id, receiver_id)`, `connection_flag`, `status`
- `evidence`, `references_tbl`, `scores`, `changelog`

### 動作のポリシー

BRA-DB の設計方針「WholeBIF-RDB由来CircuitはIDのみ参照・データはコピーしない」に従い、照合はあくまでバリデーション（存在確認）のみです。WholeBIF-RDB のデータを BRA-DB にコピーすることはしません。

照合は **インポートの成否に影響しません**。接続失敗・不在IDはいずれも WARNING を出してインポートを継続します。これは、BIF未登録のまま先行してFRGを作成するケースが発生しうるためです。

### 接続情報の取得

WholeBIF-RDB（XServer VPS上で稼働）の接続情報は芦原さんが保有しています。`--wb_*` 引数を渡すには芦原さんへの確認が必要です。接続情報なしで実行すると照合はスキップされ、既存動作に変化はありません。

---

## 9. TODO・確認依頼

### 確認①：Subnodes・Projected Circuitsの区切り文字（未確認）

AD(30)列・AF(32)列で複数のIDが入る場合の区切り文字を確認してください。
現在はカンマ（`,`）区切りを仮定しています。

### 確認②：WholeBIF-RDB接続情報（芦原さんへ確認）

`--wb_*` 引数でWholeBIF-RDB照合を有効にするには、接続情報（ホスト・DB名・ユーザー名・パスワード）が必要です。WholeBIF-RDB の接続情報は芦原さんが保有しているため、確認をお願いします。接続情報が得られるまでは `--wb_*` を省略して実行可能（照合スキップ）です。

### 解決済みの項目（参考・経緯）

以下はPoC環境でのend-to-end動作確認（2026-05-23）までに解決済みです。

- **AGEライブラリのロード**: `LOAD 'age'` は非superuserでは実行できないため、
  PostgreSQL側で `shared_preload_libraries = 'age'` を設定して起動時ロードする。
  （2026-05-10にこのエラーが発生し、サーバー設定で解決）
- **AGEへの書き込み構文**: JSON文字列の埋め込みをやめ、Cypherマップリテラル方式に修正。
  詳細は「8.5 AGEへの書き込み方式」を参照。（v2.4で対応）
- **整合性チェックの`cypher()`呼び出し**: 3引数版が環境に存在せずエラーになったため、
  2引数版＋SQL/AGE件数突き合わせ方式に修正。（v2.5で対応）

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
