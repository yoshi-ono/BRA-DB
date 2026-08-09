# BRA-DB v3.1 引き継ぎメモ

**v1.1（2026-07-24 更新）** / 山川
対象: 新皮質BIF（田和辻さん正本）のBRA-DB取り込み

---

## 0. 前回お渡しした版からの変更

**先にここだけ確認してください。** 既に着手されている場合、影響するのは §0.2 と §0.3 です。

### 0.1 `import_bra_project_v3_1.py` を差し替えました

**`--replace` を追加しています。** 前版のファイルは破棄して、今回のものをお使いください。
マイグレーションSQL・可視化HTMLは前回から変更ありません。

### 0.2 【訂正】前版 §6.5 の記述が不正確でした

前版に「既存Circuitの更新はできません。スキップ件数は警告に出します」と書きましたが、
**実際には取り込み自体が失敗します。**

`bradb_projects.project_id` は UNIQUE で重複回避の指定がないため、
同じ project_id で入れ直すと一意制約違反で全体がROLLBACKします。
つまり「古いデータが残る」のではなく「入れ直す手段がなかった」というのが実態でした。

→ `--replace` で解決しました（§6.5）。

### 0.3 【スコープ変更】「新皮質→皮質下」は対象外になりました

8月末のスコープは **新皮質領野間のみ**です（210領野／1,092層別Circuit／18,398投射）。
以前お知らせした「先行：新皮質領野間＋新皮質→皮質下」から変更しています。

### 0.4 背景の更新

BDBRA CSV は先日、芦原さんから提供がありました。ただし
**カバー範囲が2018年以降**、**"Pointer to Literature" が未採取**という問題が残っています。
本質的に難しい作業ではないものの、現状の稼働状況では修正対応が見込みにくいため、
プランB（新皮質先行）を実施します。皮質下は9月頃の分析開始とします。

---

## 1. 最初にお願いしたいこと（前版から変更なし）

**Connectionsシートの取り込みは、こちらで実装済みです。**

小野寺さんが手作業で追加されたと伺っていますが、**同じ機能が二重になると危険**なので、
着手前に突き合わせをさせてください。小野寺さん版のコードをいただければ、
どちらを採るか（または統合するか）を決めてから進めます。

**それまで本番投入は始めないでください。** 二重実装のまま走らせると、
どちらの経路でエッジが作られたか分からなくなります。
（スキーマ適用や小規模な性能計測は先に進めていただいて構いません）

---

## 2. 成果物

| ファイル | 内容 | 検証状況 |
|---|---|---|
| `bradb_migration_v4_to_v41.sql` | DDL v4 → v4.1 マイグレーション | PostgreSQL 17 の実パーサで構文検証済。**実行は未検証** |
| `import_bra_project_v3_1.py` | インポータ v3.1 | 実データ18,398件で読み込み〜検証まで通過。**DB書き込みは未検証** |
| `cortical_projection_browser.html` | 可視化ツール（層汎用化済） | `L5IT` 合成データで動作確認。ブラウザ描画は未確認 |

---

## 3. 実行順序

### ステップ1: マイグレーション適用

初回は必ずトランザクション内で確認してください。

```bash
psql -d bradb -v ON_ERROR_STOP=1 <<'EOF'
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

**入れ直すときは `--replace` を付けてください**（§6.5）。付け忘れた場合は
「既に取り込まれています。`--replace` を付けてください」というエラーで止まります。

`--wb_*`（WholeBIF-RDB接続）は**廃止しました**。BRA-DBだけに接続します。

---

## 4. マイグレーションの内容

| # | 変更 | 理由 |
|---|---|---|
| 1 | `bradb_projects.project_kind`（bra / bif）追加 | BRA駆動開発が認める「BIFのみプロジェクト」に対応 |
| 2 | `tlf_description` を NULL 許容＋種別による条件付き必須へ | BIFのみプロジェクトはTLFを持たない |
| 3 | `bradb_local_circuits` に `circuit_kind` / `region` / `layer` / 認可3列を追加 | v4は「BIF由来CircuitはIDのみ参照・格納しない」前提で、新皮質BIFの属性を置く場所がなかった |
| 4 | `source_of_id` の値域に dhba / mba / uberon / bna を追加、NULL 許容 | BIF由来Circuitはオントロジー由来のIDを持つ |
| 5 | `node_role` の CHECK を `('Requirement','Capability','Uniform','Assembly')` へ | **不具合修正**（§6.1） |
| 6 | `bradb_circuits` ビュー追加 | 一般化後の意味を表す参照名 |

既存行はすべて従来の意味のまま残ります（後方互換）。

---

## 5. インポータ v3.1 の変更点

1. **Connectionsシート取り込み**（付録Eの列定義に準拠）→ AGEの `PROJECTS` エッジ
2. **`project_kind`（bra / bif）**。bif ではTLF省略可
3. **認可照合の参照先を WholeBIF-RDB から BRA-DB 自身へ**。`--wb_*` 廃止
4. **認可フラグ**（`approval_status` / `approval_source` / `verified_at`）を Circuit・Connection 双方に付与
5. **`node_role` を Uniform / Assembly へ修正**
6. **AGE層に `names` / `region` / `layer` / `circuit_kind` / 認可フラグを投入**（従来3プロパティのみで、グラフから領野名が引けなかった）
7. **Sender が Uniform Circuit であることを検証**（エラー205相当）
8. **整合性チェックに Circuit / Connection の件数照合を追加**（§6.2）
9. `write_import_log` の版数ハードコード（v2.6）を修正
10. **`--replace` を追加**（v1.1で追加。§6.5）

---

## 6. 見つかった不具合と対応

### 6.1 `node_role` の値域がオントロジーと食い違っていた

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

### 6.2 整合性チェックがBIFのみプロジェクトで素通りしていた

`check_integrity()` は BRANode と SQL履歴の件数を比べるだけだったため、
FRGが空のプロジェクトでは `0 == 0` で通過していました。
**1,302 Circuit と 18,398 Connection が1件も入っていなくても「通過」します。**

Circuit と Connection の件数照合を追加しました。

### 6.5 BIF正本の差し替え（`--replace`）← v1.1で対応

**前版の記述を訂正します**（§0.2）。実際には、同じ project_id での再取り込みは
一意制約違反で失敗し、更新する手段がありませんでした。

`--replace` を付けると、**そのプロジェクト由来のデータを全て削除してから入れ直します。**

部分更新ではなく総入れ替えにした理由は、Circuit ID が変わりうるためです
（`L5.A8m_L` → `L5IT.A8m_L`）。部分更新では旧IDの行が孤児として残り、
領野Circuitの `sub_circuit_ids` も旧IDを指したままになります。

**削除範囲**は `approval_source`（= project_id）と `project_key` で決まります。
通常のBRAプロジェクトの LocalCircuit は `approval_source` が NULL なので、
**共有マスタとして残ります（削除対象外）**。他プロジェクトのデータには触れません。

**安全装置を2つ入れています。**

- **投入データが既存より少なければ中止します。** BIFは加算的に育つ前提なので、
  縮小は部分的なエクスポートの誤投入を疑うべき状況です。意図した縮小なら `--allow_shrink`
- **レビューコメントが残っていれば中止します。** 人が書いたレビューが黙って消えるのを防ぐため

**注意**: 通常のBRAプロジェクトがこのBIF Circuitを `MAPS_TO_BIF` で参照している場合、
入れ替えると参照先が一度消えます。**正本を入れ替えたら、参照している側の再照合が必要です。**

---

## 7. 未検証・要注意（重要）

### 7.1 DB書き込みは一度も実行していません

検証できたのは、CSVを読んでバリデーションを通すところまでです。
`INSERT` するコードは一度も動かしていません。

### 7.2 AGE書き込みの性能（最大の懸念）

**`PROJECTS` エッジ 18,398件を、1件ずつ `cypher()` 呼び出しで書き込みます。**
1回あたり数ミリ秒でも数十秒〜数分かかる可能性があり、しかも全体が1トランザクションです。

まず**小さなサブセット（数百件）で所要時間を計測してください。**
実用にならなければ、バッチ化（`UNWIND` 相当）に書き換えます。

また `MATCH (s {circuit_id: ...})` を**ラベル無し**にしています。
Sender が `BIFCircuit`、Receiver が `LocalCircuit` のように混在しうるためですが、
インデックスが効かず遅くなる恐れがあります。遅ければラベル指定に変えます。

### 7.3 `DETACH DELETE` の互換性 ← v1.1で追加

`--replace` のグラフ側削除に `DETACH DELETE` を使っています。
以前 `MERGE ... ON CREATE SET` がこの環境のAGEで動かなかった経緯があるため、
**同様に弾かれる可能性があります。** `--replace` を最初に試す際に確認をお願いします。
動かない場合は、`MATCH ... DELETE` を段階的に分ける形へ書き換えます。

### 7.4 実DBがDDL v4通りとは限りません

PoCで `project_key=22` まで試行が重ねられているので、差分が入っている可能性があります。
マイグレーションが通らなければ、その時点のスキーマを教えてください。

### 7.5 Connectionsシートの Comments 列位置が未確定

付録EのConnectionsシート列一覧に Comments 列の記載がありません。
実行時に**ヘッダー行から `comment` を含む列を探して解決**し、
見つからなければ警告を出して暫定値（O列 / index=14）に落ちます。

Feedforward / Feedback はこの列に自由記述される運用のため、
列を取り違えると投射の向きが失われます。**ログの警告を確認してください。**

---

## 8. 設計上の判断（背景）

- **Circuitの階層はオントロジー 5.1.1節に準拠**
  - `U.`（Uniform）→ 層別Circuit（`L3.A8m_L`）、`is_uniform = TRUE`、末端
  - `A.`（Assembly）→ 領野Circuit（`A8m_L`）、`is_uniform = FALSE`、`sub_circuit_ids` を持つ
  - Collection Circuit は投射の起点になれない（4.1.2）ため、Sender を検証しています

- **`relation` は投射の向きではありません**（4.2.3）
  Circuit ID と論文記載の回路名との**粒度関係**（exactMatch / isPartOf / hasPart）で、
  `Sender Relation` と `Receiver Relation` の2つがあり、いずれも必須項目です。
  Feedforward / Feedback は BIF の Comments 列に記述される別の情報です。
  なお WholeBIF-RDB の `connections` テーブルには `relation` が単一列しかなく、
  この2つを表現できません（記述漏れ以前に列設計が不足）。

- **`layer` にCHECK制約を付けていません**
  層プレフィックスは将来変更されうる（`L5` → `L5IT`）ため、固定集合として扱いません。
  `node_role` で起きたのと同じ失敗を作らないための判断です。

- **`region` / `layer` の導出は `--id_format layer_first` 指定時のみ**
  オントロジー 4.1.5 の例は `Cx.L2IT`（`<名前空間>.<層>`）で、
  田和辻さんの `L3.A8m_L`（`<層>.<領野>`）と**ドットの意味が逆**です。
  自動判定すると壊れるため、明示指定にしています。

---

## 9. 確認をお願いしたいこと

1. **Connectionsシート取り込みの小野寺さん版コード**（§1）← 本番投入前に必須
2. **小さなサブセットでのAGE書き込み所要時間**（§7.2）← 実質の関門
3. **`--replace` で `DETACH DELETE` が動くか**（§7.3）
4. **`node_role` を `Unit` で投入済みのレコードがあるか**（§6.1）
5. **`bradb_namespaces` を v4 で廃止した意図** — DHBA→BNA の切り替えや
   層プレフィックス変更が控えているので、復活させるべきか判断したい
