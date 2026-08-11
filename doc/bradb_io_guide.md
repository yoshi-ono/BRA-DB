# BRA-DB 取り込み・出力 運用ガイド v1.1

作成: 2026-08-05 / 山川
対象バージョン: `bradb_ddl_v4.sql` + `bradb_migration_v4_to_v41.sql` + `bradb_migration_v41_to_v42.sql` / `import_bra_project.py` v3.2 / `export_bra_nodes.py` v0.5

**v1.1 での変更**: WholeBIF-RDB を利用しないことが確定したため、取り込んだ全データを BRA-DB 内に保持する方式へ変更しました（§2.7・§3.7・§4.5）。

---

## 0. この文書について

取り込み（import）と出力（export）を1つの文書にまとめています。両者は同じスキーマを共有しており、**これまで発生した不具合の大半が、その共有部分の理解のズレから生じている**ためです。語彙とスキーマを §2 に一本化し、以降がそれを参照する構成にしています。

本書は以下を置き換えます。

- `HANDOFF_v3_1.md`（v1.1）— 引き継ぎ時点の差分メモ。役割を終えたら破棄可
- `import_bra_project_guide.md`（v2.6）— 内容が古く、v3.1 とは整合しません

---

## 1. 全体像

```
BRAシート（5枚のCSV）
  project / references / circuits / connections / frg
        │
        │  import_bra_project.py v3.1
        ▼
   ┌──────────────────────────────────────────┐
   │  BRA-DB (PostgreSQL 17 + Apache AGE)     │
   │                                          │
   │  SQL層   bradb_projects                  │
   │          bradb_local_circuits ← Circuitマスタ
   │          bradb_literature                │
   │          bradb_bra_node_history          │
   │                                          │
   │  AGE層   BRANode / BIFCircuit / LocalCircuit
   │          SUBNODE / PROJECTS_TO           │
   │          MAPS_TO_BIF / MAPS_TO_LOCAL     │
   │          PROJECTS ← Circuit間の投射      │
   └──────────────────────────────────────────┘
        │
        │  export_bra_nodes.py v0.4
        ▼
  nodes.csv / edges.csv / connections.csv / circuits.csv
  completeness.json（完備性レポート）
```

出力は取り込みの逆処理であると同時に、**取り込みで情報が失われていないかを検査する手段**です。ラウンドトリップ検証の手順は §5 に記載します。

---

## 2. 共通の語彙とスキーマ（最重要）

ここが取り込み・出力の共通基盤です。**過去の不具合はほぼすべてこの節の理解のズレに起因**しています。

### 2.1 プロジェクト種別 `project_kind`

| 値 | 意味 | TLF | FRG |
|---|---|---|---|
| `bra` | HCD/FRG を含む通常のプロジェクト | **必須** | あり |
| `bif` | **BIFのみを登録するプロジェクト** | 省略可 | なし（0件が正常） |

BRA駆動開発は BIF のみのプロジェクトを認めています。新皮質BIF（田和辻さん正本）はこの形式で取り込みます。

`bif` では BRANode が0件になるため、**ノード件数だけを見る検査は意味をなしません**。出力の本体は Circuit と PROJECTS エッジです。

### 2.2 Circuit の階層（オントロジー 5.1.1 / 4.1.2）

| プレフィックス | クラス | 対応するCircuit | `is_uniform` | `sub_circuit_ids` |
|---|---|---|---|---|
| `U.` | **Uniform** | 層別Circuit（例 `L3.A8m_L`） | TRUE | なし（末端） |
| `A.` | **Assembly** | 領野Circuit（例 `A8m_L`） | FALSE | 下位層のID配列 |
| `R.` | Requirement | — | — | — |
| `C.` | Capability | — | — | — |

**Collection Circuit（非Uniform）は投射の起点になれません**（4.1.2）。取り込み時に Sender が Uniform であることを検証します（エラー205相当）。

FRGの `U.` ノードのみが Circuit を参照できます（7.3、`refersToCircuit` の cardinality 1）。非U.ノードでのCircuit ID指定はエラー421相当として警告します。

**注意**: DDL v4 原文の CHECK 制約は `('Requirement','Capability','Action','Unit')` でしたが、オントロジーと食い違っており、v4.1 マイグレーションで `('Requirement','Capability','Uniform','Assembly')` に是正しています。

### 2.3 `circuit_kind` と認可フラグ

`bradb_local_circuits` は v4.1 で **Circuitマスタ**に一般化されました（local / bif 双方を収容）。テーブル名は互換のため据え置き、`bradb_circuits` ビューで参照できます。

| 列 | 値 | 意味 |
|---|---|---|
| `circuit_kind` | `local` / `bif` | ローカル定義か、BIF正本由来か |
| `approval_status` | `approved` / `provisional` / `unverified` | 認可の状態 |
| `approval_source` | 例 `YT26NeocortexBIF` | **認可の根拠となったBIFプロジェクトID（版数込み）** |
| `verified_at` | ISO8601 | 判定時刻 |

**`approval_source` に版数を含めるのが要点です。** 暫定版→正式版の差し替えや、層プレフィックス変更（`L5` → `L5IT`）でIDが張り替わる際、更新対象を一手で特定できます。

### 2.4 `relation` は投射の向きではありません（4.2.3）

**最も誤解されやすい項目です。**

`relation` は **Circuit ID と論文に記載された回路名との粒度関係**です。

| 記号 | 関係 | 意味 |
|---|---|---|
| `=` | exactMatch | Circuit ID = 文献記載 |
| `<` | isPartOf | Circuit ID ⊂ 文献記載（文献が粗い） |
| `>` | hasPart | Circuit ID ⊃ 文献記載（文献が細かい） |

`Sender Relation` と `Receiver Relation` の**2つがあり、いずれも必須項目**です。Reference ID と対になります。

投射の向き（Feedforward / Feedback）は**別の情報**で、BIF の **Comments 列に自由記述**されます。取り込み時に `derived_flow` として導出値を別プロパティに保持し、原文は `comments` にそのまま残します。

**参考**: WholeBIF-RDB の `connections` テーブルには `relation` が単一列しかなく、Sender/Receiver の2つを表現できません。記述漏れ以前に列設計が不足しています（BRA-DB側では2列に分けて保持）。

### 2.5 AGE層とSQL層の役割分担

DDL v4 が定めている通りです。

| 対象 | 正（Single Source of Truth） | 備考 |
|---|---|---|
| **BRANode** | **AGE層** | SQL側 `bradb_bra_node_history` は履歴 |
| **Circuit** | **SQL層**（`bradb_local_circuits`） | AGE層には描画・探索に要る最小限 |

v3.1 で AGE層のCircuitに `names` / `region` / `layer` / `circuit_kind` / 認可フラグを追加しました。これにより**可視化がグラフ層だけで完結**します（従来は領野名が引けませんでした）。

### 2.7 データ保持の方針（v4.2）

WholeBIF-RDB を利用しないことが確定したため、**取り込んだデータは BRA-DB 内に保持**します。

v1.0 の「WholeBIF-RDB由来CircuitはIDのみ参照し二重管理しない」は、データが WholeBIF-RDB に権威的に存在することが前提でした。**その前提が消滅したため、BRA-DB 自身が持つ必要があります。**

| テーブル | 役割 |
|---|---|
| `bradb_connections` | Connection の属性。**SQL層が属性の正** |
| `bradb_source_rows` | 取り込み元シートの**原本行アーカイブ**。解釈しなかった列も保持 |

`bradb_source_rows` は生きているデータの複製ではなく不変のアーカイブで、`bradb_import_log` と同じトレーサビリティのカテゴリです。常時同期の対象がないため、v3.0 決定③（AGE/SQL間の二重化回避）には抵触しません。

**原本行を持つ利点は2つ**あります。5シート形式への忠実な復元ができること、そして**後から正規化列を追加する際に再取り込みが不要**になることです（`UPDATE ... FROM bradb_source_rows` で埋められます）。

### 2.6 エッジ種別

| エッジ | 始点 → 終点 | 由来 |
|---|---|---|
| `SUBNODE` | BRANode → BRANode | FRGの親子関係。`order` プロパティ |
| `PROJECTS_TO` | BRANode → BRANode / Circuit | FRG上の投射関係 |
| `MAPS_TO_BIF` | BRANode → BIFCircuit | 承認済みBIFへの対応 |
| `MAPS_TO_LOCAL` | BRANode → LocalCircuit | 未承認Circuitへの対応（import v3.0で追加） |
| **`PROJECTS`** | **Circuit → Circuit** | **Connectionsシート由来の神経投射（import v3.1で追加）** |

`PROJECTS` エッジは v3.2 で最小限に削減されました。属性は `bradb_connections` が正で、AGE 層は `project_id` / `connection_key` / `derived_flow` / `approval_status` のみを持ちます（SQLとAGEに同じ属性を持たせないため）。

`PROJECTS` は他と性質が異なり、**BRANodeを経由しません**。BIFのみプロジェクトではこれが出力の本体になります。全 `PROJECTS` エッジに `project_id` が刻まれており、整合性照合と `--replace` の削除範囲決定に使われます。

---

## 3. 取り込み（`import_bra_project.py` v3.1）

### 3.1 事前準備：マイグレーション

**v3.1 を動かす前に、必ずスキーマを v4.1 に更新してください。** `project_kind` や `circuit_kind` の列が無いと動きません。

初回は必ずトランザクション内で確認します。

```bash
psql -d bradb -v ON_ERROR_STOP=1 <<'EOF'
BEGIN;
\i bradb_migration_v4_to_v41.sql
ROLLBACK;   -- まず通るか確認。通ったら COMMIT に変えて本適用
EOF
```

冪等に書いてあるため、再実行は安全です。

### 3.2 入力ファイル

`{dir}/{project_id}_*.csv` の5枚を読みます。

| ファイル | 内容 |
|---|---|
| `_project.csv` | メタ情報。各シートの Review End Line を定義 |
| `_references.csv` | 文献 |
| `_circuits.csv` | Circuit定義 |
| `_connections.csv` | Circuit間の投射 |
| `_frg.csv` | FRGノード（`bif` では空でよい） |

各シートの読み取り範囲は Projectシートの **Review End Line** で制御されます。

### 3.3 実行

**BIFのみのプロジェクト（新皮質BIF）**

```bash
python import_bra_project.py \
  --dir ./csv \
  --project_kind bif \
  --project_id YT26NeocortexBIF \
  --roi_circuit_id Neocortex \
  --id_format layer_first \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost --dbname bradb --user onodera --password xxxxxxxx
```

**通常のBRAプロジェクト**

```bash
python import_bra_project.py \
  --dir ./csv \
  --project_id YT25ITcAssociativeMemory \
  --roi_circuit_id ITC \
  --tlf "連合記憶を実現する" \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost --dbname bradb --user onodera --password xxxxxxxx
```

### 3.4 主なオプション

| オプション | 説明 |
|---|---|
| `--project_kind {bra,bif}` | プロジェクト種別。既定 `bra` |
| `--tlf` | `bra` では必須、`bif` では省略可 |
| `--id_format {none,layer_first}` | `layer_first` は `<層>.<領野>`（例 `L3.A8m_L`）。`region`/`layer` を導出 |
| `--replace` | 同じ project_id の既存データを削除してから入れ直す |
| `--allow_shrink` | `--replace` 時、投入データが既存より少なくても続行 |

**`--id_format` を明示指定にしている理由**: オントロジー 4.1.5 の例は `Cx.L2IT`（`<名前空間>.<層>`）で、田和辻さんの `L3.A8m_L`（`<層>.<領野>`）と**ドットの意味が逆**です。自動判定すると壊れるため、明示指定にしています。

### 3.5 認可照合の仕組み

v3.1 では**外部DB（WholeBIF-RDB）への接続を廃止**しました（`--wb_*` は廃止）。

- `--project_kind bif` → 照合せず、自身が正本として全Circuitを `approved` で登録
- `--project_kind bra` → BRA-DB自身の `circuit_kind='bif'` かつ `approval_status='approved'` な行と照合。実在すれば BIFCircuit、しなければ LocalCircuit

したがって、**BIF正本のプロジェクトを先に取り込んでおく**必要があります。未取り込みの場合は「承認済みBIF Circuitが1件も見つかりませんでした」と警告が出て、全回路が LocalCircuit になります。

### 3.6 入れ直し（`--replace`）

`bradb_projects.project_id` は UNIQUE です。同じIDで入れ直そうとすると「既に取り込まれています。`--replace` を付けてください」というエラーで止まります。

`--replace` は**総入れ替え**です。部分更新にしていない理由は、Circuit ID が変わりうるため（`L5.A8m_L` → `L5IT.A8m_L`）。部分更新では旧IDの行が孤児として残り、領野Circuitの `sub_circuit_ids` も旧IDを指したままになります。

**削除範囲**は `approval_source`（= project_id）と `project_key` で決まります。通常のBRAプロジェクトの LocalCircuit は `approval_source` が NULL なので、**共有マスタとして残ります（削除対象外）**。

**安全装置が2つあります。**

- 投入データが既存より少なければ中止（BIFは加算的に育つ前提のため、縮小は誤投入を疑う）。意図した縮小なら `--allow_shrink`
- レビューコメントが残っていれば中止（人が書いたレビューが黙って消えるのを防ぐ）

**注意**: 通常のBRAプロジェクトが `MAPS_TO_BIF` でこのBIF Circuitを参照している場合、入れ替えると参照先が一度消えます。**正本を入れ替えたら、参照している側の再照合が必要です。**

---

## 4. 出力（`export_bra_nodes.py` v0.4）

### 4.1 実行

```bash
# プロジェクト全体
python export_bra_nodes.py --project_id YT26NeocortexBIF \
    --out ./export --host localhost --dbname bradb --user onodera --password xxxxxxxx

# FRG部分木（bra のみ）
python export_bra_nodes.py --project_id YT25ITcAssociativeMemory \
    --subtree_root R.Associative-memory --out ./export ...

# 全プロジェクト
python export_bra_nodes.py --all --out ./export ...

# 完備性レポートのみ（ファイル出力なし）
python export_bra_nodes.py --project_id YT26NeocortexBIF --verify_only ...

# 選択元カタログ
python export_bra_nodes.py --list projects --out ./export ...
python export_bra_nodes.py --list nodes --project_id ... --all_roles ...
```

### 4.2 出力ファイル

| ファイル | 内容 |
|---|---|
| `{tag}_nodes.csv` | BRANode（`bif` では0件） |
| `{tag}_edges.csv` | SUBNODE / PROJECTS_TO / MAPS_TO_BIF / MAPS_TO_LOCAL |
| **`{tag}_connections.csv`** | **PROJECTS（Circuit間の投射）。列構成が異なるため別ファイル** |
| `{tag}_circuits.csv` | Circuit（`circuit_kind` により BIFCircuit / LocalCircuit を判別） |
| `{tag}_completeness.json` | 完備性レポート |

`--format json` では1ファイルにまとまります（`connections` キーを含む）。

### 4.3 完備性レポートの読み方

| 項目 | 意味 |
|---|---|
| `project_kind` | `bif` なら BRANode 0件が正常 |
| `node_count_match` | AGE / 出力 / SQL履歴 の3者一致 |
| `projects_edge_count` | **Connection の件数。0件なら警告** |
| `attr_null_counts` | 主要属性の欠損数 |
| `warnings` | 検出された問題 |

**`bif` プロジェクトで注意すべき警告**

- 「PROJECTSエッジが0件です」→ Connectionsシートが取り込まれていない可能性
- 「MAPS_TO_LOCAL の参照先が bradb_local_circuits に見つかりません」→ Circuitの実体が入っていない

### 4.4 v0.4 での変更

1. **`PROJECTS` エッジのエクスポートを追加** ← 最重要。従来は BRANode 起点の辺しか出力しておらず、**Connection が丸ごと欠落**していました
2. Circuit の出力列に `circuit_kind` / `region` / `layer` / 認可3列を追加
3. BIFCircuit を circuit_id のみの参照から、属性つき実体の出力に変更
4. `project_kind='bif'` に対応（`approval_source` で正本Circuitを取得。`MAPS_TO_LOCAL` 経由では1件も拾えないため）
5. `--list projects` に `project_kind` を追加

---

## 5. ラウンドトリップ検証の手順

取り込みが情報を失っていないかは、出力と突き合わせて確認します。

```bash
# 1. 取り込み
python import_bra_project.py --project_kind bif --project_id YT26NeocortexBIF ... 

# 2. レポートのみ出力して件数を確認
python export_bra_nodes.py --project_id YT26NeocortexBIF --verify_only ...

# 3. 実ファイルを出して中身を確認
python export_bra_nodes.py --project_id YT26NeocortexBIF --out ./export ...
```

**確認すべき点**

| 項目 | 期待値（新皮質BIFの場合） |
|---|---|
| Circuit 件数 | 1,302（層別1,092 + 領野210） |
| `projects_edge_count` | 18,398 |
| `connections.csv` の `derived_flow` | Feedforward 8,884 / Feedback 9,514 |
| `sender_relation` / `receiver_relation` | `=` `<` `>` のいずれか。空でないこと |
| `circuits.csv` の `is_uniform` | 層別は TRUE、領野は FALSE |
| `sub_circuit_ids` | 領野Circuitのみ。実データに出現した層のみ（1領野4〜6層でばらつきあり） |

---

## 6. トラブルシューティング（既知の事例）

### 6.1 「Sender Relationが不正: Amit, 1994」

**原因**: Connectionsシートの列位置が、付録Eの記載と実テンプレートで食い違っていました（relation列が7つずれ）。

**対応済み**: v3.1 は列番号の決め打ちをやめ、**ヘッダーの列名から位置を解決**します。実行ログに「Connections列マップ: sender=0, s_relation=1, ...」が出るので、想定と合っているか確認してください。

### 6.2 「整合性チェック失敗（Connection）: 期待=3, AGE=0」

**原因**: 照合クエリが `approval_source` で数えていましたが、`bra` プロジェクトのエッジは `approval_source` が null のため一致しませんでした。エッジ自体は正しく書き込まれていました。

**対応済み**: 全 `PROJECTS` エッジに `project_id` を刻み、それで数えるよう統一。

**見分け方**: ログに「PROJECTS（Connection） N件 INSERT完了」と出ているのに照合が0件なら、書き込みではなく照合側の問題です。

### 6.3 「syntax error at end of input」（export側）

**原因**: `order` は Cypher の予約語です。`r.order` と書くとパーサが `ORDER BY` の開始と解釈し、`BY` を待ったまま入力の終わりに達します。エラー位置が `$$)`（Cypher本体の終端）を指すのが特徴です。

**対応済み**: v0.3a でブラケット参照 `r['order']` に変更。v0.4 の新規プロパティ取得も同じ方式に統一しています。

**予防**: AGE でプロパティを参照する際、予約語と衝突しうる名前は**常にブラケット参照**を使ってください。

---

## 7. 既知の制約・未検証事項

### 7.1 未検証

- **DB書き込みの大規模実行**。新皮質BIF（Circuit 1,302 / Connection 18,398）での実行は未実施
- `--replace` の `DETACH DELETE` が、この環境のAGEで動作するか。以前 `MERGE ... ON CREATE SET` が弾かれた経緯があり、同様の可能性があります
- export v0.4 の実DB実行（モックDBでの経路確認のみ）

### 7.2 性能上の懸念

**`PROJECTS` エッジを1件ずつ `cypher()` 呼び出しで書き込みます。** 18,398件では所要時間が問題になる可能性があり、しかも全体が1トランザクションです。

**まず小さなサブセット（数百件）で計測してください。** 実用にならなければバッチ化（`UNWIND` 相当）に書き換えます。

また `MATCH (s {circuit_id: ...})` を**ラベル無し**にしています。Sender が `BIFCircuit`、Receiver が `LocalCircuit` のように混在しうるためですが、インデックスが効かず遅くなる恐れがあります。export 側の `MATCH (a)-[r:PROJECTS]->(b)` も同様です。

### 7.3 機能上の制約

- **未参照のLocal定義は出力されません**。`bradb_local_circuits` にプロジェクト連結列が無いため、`MAPS_TO_LOCAL` 経由で辿れるものに限られます（`bif` プロジェクトは `approval_source` で取得するためこの制約を受けません）
- **BRAテンプレート5シートへの完全なラウンドトリップ復元は未実装**です
- **BIF器官セレクタ（SABRA ID起点）は未実装**。ROSETTA による SABRA ID 正規化が前提

### 7.4 スキーマ上の留意点

- `layer` に CHECK 制約を付けていません。層プレフィックスは将来変更されうる（`L5` → `L5IT`）ため、固定集合として扱いません
- AGE のエッジテーブルには FK 制約を張れません。**層をまたぐ結合は論理キーのみ**で、整合性は手動監視が必要です
- `bna` が**オントロジーの SourceOfID 列挙に含まれていません**。DB とコードは対応済みですが、オントロジー側の追加が必要です

---

## 8. 確認待ち事項

| 相手 | 内容 |
|---|---|
| 小野寺さん | Connectionsシート取り込みの自作コードとの突き合わせ（本番投入前） |
| 小野寺さん | 小規模サブセットでのAGE書き込み所要時間 |
| 小野寺さん | `--replace` で `DETACH DELETE` が動作するか |
| 小野寺さん | `node_role` を `Unit` で投入済みのレコードの有無 |
| 小野寺さん | `bradb_namespaces` を v4 で廃止した意図 |
| 田和辻さん | 領野間データに `relation`（Sender / Receiver）を含めるか |
| 田和辻さん | 層プレフィックス更新（`L5` → `L5IT`）の時期と体系、階層が3段になるか |
| 田和辻さん | `graph_order` を Circuitsシートに入れるか（層の表示順に使用） |
| 田和辻さん | 投射データに現れないが解剖学的には存在する層の有無 |
