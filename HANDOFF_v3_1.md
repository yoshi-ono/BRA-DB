# BRA-DB v3.1 引き継ぎメモ（小野寺さん向け）

作成: 2026-07-20 / 山川
対象: 新皮質BIF（田和辻さん正本）のBRA-DB取り込み

---

## 0. 最初にお願いしたいこと

**Connectionsシートの取り込みは、こちらで実装済みです。**

小野寺さんが手作業で追加されたと伺っていますが、**同じ機能が二重になると危険**なので、
着手前に突き合わせをさせてください。小野寺さん版のコードをいただければ、
どちらを採るか（または統合するか）を決めてから進めます。

**それまでは実行を始めないでください。** 二重実装のまま走らせると、
どちらの経路でエッジが作られたか分からなくなります。

---

## 1. 成果物

| ファイル | 内容 | 検証状況 |
|---|---|---|
| `bradb_migration_v4_to_v41.sql` | DDL v4 → v4.1 マイグレーション | PostgreSQL 17 の実パーサで構文検証済み。**実行は未検証** |
| `import_bra_project_v3_1.py` | インポータ v3.1 | 実データ18,398件で読み込み〜検証まで通過。**DB書き込みは未検証** |
| `cortical_projection_browser.html` | 可視化ツール（層汎用化済み） | ブラウザでの描画は未確認 |

---

## 2. 実行順序

### ステップ1: マイグレーション適用

```bash
psql -d bradb -f bradb_migration_v4_to_v41.sql
```

**初回は必ずトランザクション内で確認してください。**

```bash
psql -d bradb -1 -v ON_ERROR_STOP=1 <<'EOF'
BEGIN;
\i bradb_migration_v4_to_v41.sql
ROLLBACK;   -- ← まず通るか確認。通ったら COMMIT に変えて本適用
EOF
```

冪等に書いてあるので再実行は安全です。

### ステップ2: インポート

```bash
python import_bra_project_v3_1.py \
  --dir ./csv \
  --project_kind bif \
  --project_id YT26NeocortexBIF \
  --roi_circuit_id Neocortex \
  --id_format layer_first \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost --dbname bradb --user onodera --password xxxxxxxx
```

`--wb_*`（WholeBIF-RDB接続）は**廃止しました**。BRA-DBだけに接続します。

---

## 3. マイグレーションの内容

| # | 変更 | 理由 |
|---|---|---|
| 1 | `bradb_projects.project_kind`（bra / bif）追加 | BRA駆動開発が認める「BIFのみプロジェクト」に対応 |
| 2 | `tlf_description` を NULL 許容＋種別による条件付き必須へ | BIFのみプロジェクトはTLFを持たない |
| 3 | `bradb_local_circuits` に `circuit_kind` / `region` / `layer` / 認可3列を追加 | v4は「BIF由来CircuitはIDのみ参照・格納しない」前提で、新皮質BIFの属性を置く場所がなかった |
| 4 | `source_of_id` の値域に dhba / mba / uberon / bna を追加、NULL 許容 | BIF由来Circuitはオントロジー由来のIDを持つ |
| 5 | `node_role` の CHECK を `('Requirement','Capability','Uniform','Assembly')` へ | **不具合修正**（下記§5） |
| 6 | `bradb_circuits` ビュー追加 | 一般化後の意味を表す参照名 |

既存行はすべて従来の意味のまま残ります（後方互換）。

---

## 4. インポータ v3.1 の変更点

1. **Connectionsシート取り込み**（付録Eの列定義に準拠）→ AGEの `PROJECTS` エッジ
2. **`project_kind`（bra / bif）**。bif ではTLF省略可
3. **認可照合の参照先を WholeBIF-RDB から BRA-DB 自身へ**。`--wb_*` 廃止
4. **認可フラグ**（`approval_status` / `approval_source` / `verified_at`）を Circuit・Connection 双方に付与
5. **`node_role` を Uniform / Assembly へ修正**
6. **AGE層に `names` / `region` / `layer` / `circuit_kind` / 認可フラグを投入**（従来3プロパティのみで、グラフから領野名が引けなかった）
7. **Sender が Uniform Circuit であることを検証**（エラー205相当）
8. **整合性チェックに Circuit / Connection の件数照合を追加**
9. `write_import_log` の版数ハードコード（v2.6）を修正

---

## 5. 見つかった不具合（2件）

### 5.1 `node_role` の値域がオントロジーと食い違っていた

BRA駆動開発オントロジー 5.1.1節では `U.` = **Uniform**、`A.` = **Assembly** です。

| | U. | A. |
|---|---|---|
| オントロジー（正） | Uniform | Assembly |
| DDL v4 の CHECK 制約 | Unit | **Action** |
| import_bra_project.py v3.0.1 | Unit | Assembly |

**`A.` プレフィックスのノードを含むBRAデータを取り込むと、CHECK制約違反でROLLBACKします。**
AGE側はスキーマレスで通るため、「グラフには書けたがSQL履歴で落ちる」という
原因の分かりにくい失敗の仕方になります。PoCではまだ踏んでいないだけかと思います。

マイグレーションで `UPDATE`（`Unit`→`Uniform`、`Action`→`Assembly`）を先に走らせてから
新しいCHECKを付けるようにしてあります。**既存データに `Unit` があるか教えてください。**
作り直しの方が早ければそうします。

### 5.2 整合性チェックがBIFのみプロジェクトで素通りしていた

`check_integrity()` は BRANode と SQL履歴の件数を比べるだけだったため、
FRGが空のプロジェクトでは `0 == 0` で通過していました。
**1,302 Circuit と 18,398 Connection が1件も入っていなくても「通過」します。**

Circuit と Connection の件数照合を追加しました。

---

## 6. 未検証・要注意（重要）

### 6.1 DB書き込みは一度も実行していません

検証できたのは、CSVを読んでバリデーションを通すところまでです。
`INSERT` するコードは一度も動かしていません。

### 6.2 AGE書き込みの性能（最大の懸念）

**`PROJECTS` エッジ 18,398件を、1件ずつ `cypher()` 呼び出しで書き込みます。**
1回あたり数ミリ秒でも数十秒〜数分かかる可能性があり、しかも全体が1トランザクションです。

まず**小さなサブセット（数百件）で所要時間を計測してください。**
実用にならなければ、バッチ化（`UNWIND` 相当）に書き換えます。

また `MATCH (s {circuit_id: ...})` を**ラベル無し**にしています。
Sender が `BIFCircuit`、Receiver が `LocalCircuit` のように混在しうるためですが、
インデックスが効かず遅くなる恐れがあります。遅ければラベル指定に変えます。

### 6.3 実DBがDDL v4通りとは限りません

PoCで `project_key=22` まで試行が重ねられているので、差分が入っている可能性があります。
マイグレーションが通らなければ、その時点のスキーマを教えてください。

### 6.4 Connectionsシートの Comments 列位置が未確定

付録EのConnectionsシート列一覧に Comments 列の記載がありません。
実行時に**ヘッダー行から `comment` を含む列を探して解決**し、
見つからなければ警告を出して暫定値（O列 / index=14）に落ちます。

Feedforward / Feedback はこの列に自由記述される運用のため、
列を取り違えると投射の向きが失われます。**ログの警告を確認してください。**

### 6.5 BIF正本の差し替えは未対応

`bradb_local_circuits` への INSERT は `ON CONFLICT (circuit_id) DO NOTHING` です。
スキップ件数は警告に出しますが、**既存Circuitの更新はできません。**

層プレフィックスの変更（`L5` → `L5IT` 等）が入ると全件の張り替えが必要になります。
そのときは `approval_source` の版数で対象を特定し、別途UPDATE経路を作ります。

---

## 7. 設計上の判断（背景）

- **Circuitの階層はオントロジー 5.1.1節に準拠**
  - `U.`（Uniform）→ 層別Circuit（`L3.A8m_L`）、`is_uniform = TRUE`、末端
  - `A.`（Assembly）→ 領野Circuit（`A8m_L`）、`is_uniform = FALSE`、`sub_circuit_ids` を持つ
  - Collection Circuit は投射の起点になれない（4.1.2）ため、Sender を検証しています

- **`relation` は投射の向きではありません**（4.2.3）
  Circuit ID と論文記載の回路名との**粒度関係**（exactMatch / isPartOf / hasPart）で、
  `Sender Relation` と `Receiver Relation` の2つがあり、いずれも必須項目です。
  Feedforward / Feedback は BIF の Comments 列に記述される別の情報です。

- **`layer` にCHECK制約を付けていません**
  層プレフィックスは将来変更されうる（`L5` → `L5IT`）ため、固定集合として扱いません。
  `node_role` で起きたのと同じ失敗を作らないための判断です。

- **`region` / `layer` の導出は `--id_format layer_first` 指定時のみ**
  オントロジー 4.1.5 の例は `Cx.L2IT`（`<名前空間>.<層>`）で、
  田和辻さんの `L3.A8m_L`（`<層>.<領野>`）と**ドットの意味が逆**です。
  自動判定すると壊れるため、明示指定にしています。

---

## 8. 確認をお願いしたいこと

1. **Connectionsシート取り込みの小野寺さん版コード**（§0）
2. **`node_role` を `Unit` で投入済みのレコードがあるか**（§5.1）
3. **`bradb_namespaces` を v4 で廃止した意図** — DHBA→BNA の切り替えや
   層プレフィックス変更が控えているので、復活させるべきか判断したい
4. **小さなサブセットでのAGE書き込み所要時間**（§6.2）
