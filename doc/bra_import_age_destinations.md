# BRAシートのApache AGEインポート先一覧

対象: `import_bra_project.py` v3.19 / BRA-DB DDL v4.8

SQL層のテーブル・カラムへの対応は
[BRAシートのSQLインポート先一覧](./bra_import_destinations.md)を参照。

## 1. 全体像

| BRAシート | Vertex | Edge |
|---|---|---|
| Project | なし | なし |
| References | なし | なし |
| Circuits | `LocalCircuit` または `BIFCircuit` | `HAS_SUBCIRCUIT` |
| Connections | Circuit頂点（`BIFCircuit` / `LocalCircuit`） | `PROJECTS`（Circuit間投射） |
| FRG | `BRANode`、参照先の `BIFCircuit` / `LocalCircuit` | `SUBNODE`, `PROJECTS_TO`, `MAPS_TO_BIF`, `MAPS_TO_LOCAL` |

SQLとグラフ層への書き込み、履歴・ログ登録および整合性チェックは1トランザクションで行われる。
Circuits、Connectionsから参照するCircuitは取り込み中のシートだけでなく、グラフDB上の全Circuitから
解決する。参照先が見つからない場合は該当エッジを作成せず、参照欠落として警告に集約する。
参照先があるのにエッジ作成に失敗した場合は整合性エラーとなり、トランザクションをロールバックする。

## 2. Circuitsシート

### `LocalCircuit` / `BIFCircuit`

`circuit_kind` に応じたラベルで `circuit_id` をキーに `MERGE` し、次のプロパティを設定する。

| プロパティ名 | 入力元 |
|---|---|
| `circuit_id` | `Circuit ID` |
| `names` | `Names` |
| `region` | `Circuit ID` から導出 |
| `layer` | `Circuit ID` から導出 |
| `circuit_kind` | 分類結果 |
| `source_of_id` | `Source of ID`（`DHBA`、`MBA`、`UBERON`、`BNA`、`HOMBA` は大文字。それ以外の既知の区分値や角括弧付き文献引用は表記を保持） |
| `is_uniform` | `Uniform` |
| `transmitter` | `Transmitter` |
| `approval_status` | 分類結果 |
| `approval_source` | 分類結果 |
| `origin_project_id` | Circuitを定義したプロジェクトID |

`graph_order`, `modulation_type`, `sub_circuit_ids`, `contributor`, `verified_at`, `size`,
`output_semantics_0`, `physiological_data`, `comments`, `extra`, `source_row_no` はSQL層に保存されるが、
グラフプロパティには保存されない。

承認済みBIFを参照するBRAプロジェクトでは、既存の `BIFCircuit` を `circuit_id` で照合する。
参照先頂点がまだ無い場合に作る参照専用頂点には `circuit_id` のみを設定し、既存頂点のプロパティは更新しない。
Circuitsシート由来のLocalCircuit、およびBIFプロジェクト自身が定義するCircuitには、上表のプロパティを設定する。

`Sub-Circuits` の各Circuit IDは、親Circuitから子Circuitへの `HAS_SUBCIRCUIT` エッジにもなる。
エッジの `order` はシート上の列挙順（1始まり）。参照先頂点が見つからない場合、エッジは作成されず警告される。
Circuitの定義元が別プロジェクトの場合、そのCircuit自体は更新せず、そのCircuitからの
`HAS_SUBCIRCUIT` もこのプロジェクトからは作成しない。

BRAプロジェクトでは `circuit_id` をBRA-DB内の承認済みBIF（`circuit_kind='bif'` かつ
`approval_status='approved'`）と照合する。一致Circuitは既存のBIF正本を参照し、
Circuitsシートの属性を再投入しない。不一致CircuitはLocalCircuitとして登録する。
`project_kind=bif` ではCircuitをBIF正本として登録する。`Source of ID` は分類条件ではなく、
SQL属性用のメタデータである。

## 3. Connectionsシート

### `PROJECTS`

始点は Sender Circuit、終点は Receiver Circuit である。両端は `circuit_id` で検索し、ラベルを限定しないため
`BIFCircuit` / `LocalCircuit` のどちらでもよい。

| エッジプロパティ名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_id` | `--project_id` | 整合性照合と削除範囲の基準。 |
| `connection_key` | `bradb_connections.connection_key` | SQLレコードとの結合キー。 |
| `derived_flow` | `Comments` から導出 | `Feedforward` または `Feedback`。 |
| `approval_status` | 分類結果 | BIF正本では `approved`、通常BRAでは `unverified`。 |

`PROJECTS` エッジには `project_id`, `connection_key`, `derived_flow`, `approval_status` のみを持たせる。
Sender/Receiver Circuit頂点が存在しないとエッジを作成できず、SQL/グラフ層の件数照合で不整合として検出する。

`Pointers on literature`, `Pointers on figure`, `Contributor` はSQLテーブルに保存されるが、
グラフエッジには保存されない。

## 4. FRGシート

### `BRANode`

| プロパティ名 | シート列名・入力元 |
|---|---|
| `node_id` | `Node ID` |
| `project_id` | `--project_id` |
| `node_role` | `Node ID` の接頭辞から判定 |

BRANodeは構造探索用の頂点であり、属性の正はSQLの `bradb_bra_nodes`。
そのためFRGの属性はグラフ層へ複製しない。

### FRG由来エッジ

| エッジラベル | 始点 → 終点 | シート列 | プロパティ・備考 |
|---|---|---|---|
| `SUBNODE` | `BRANode` → `BRANode` | `Subnodes` | `order` はセミコロン区切りの並び順（1始まり）。 |
| `PROJECTS_TO` | `BRANode` → Circuit頂点 | `Projected Circuits` | まずCircuit IDで照合。見つからない場合は同一プロジェクトのBRANode IDを試す。 |
| `MAPS_TO_BIF` | Uniform `BRANode` → `BIFCircuit` | `Circuit ID` | 承認済みBIFに一致した場合。 |
| `MAPS_TO_LOCAL` | Uniform `BRANode` → `LocalCircuit` | `Circuit ID` | 承認済みBIFに一致しない場合。 |

`Circuit ID` は `U.`（Uniform）ノードでのみ受理される。その他のロールに指定された場合は警告を出し、エッジを作成しない。
FRGの `Projected Circuits` は列挙値ごとに `PROJECTS_TO` を作成し、終端はCircuit IDで照合する。
`project_kind=bif` ではFRGシートを読み込まない。

## 5. `--replace` 時のグラフ更新

`--replace` では、このプロジェクトが作成した `PROJECTS` エッジ、Circuitの定義元から判定した
`HAS_SUBCIRCUIT` エッジ、およびプロジェクトの `BRANode` を削除してから作り直す。
Circuit頂点そのものは共有語彙として残し、現在のプロジェクトが定義元のCircuitのみを更新する。
他プロジェクトが定義元のCircuitは頂点・プロパティとも変更しない。

シートから外れたCircuitは、他プロジェクトからの参照が無ければ頂点を削除する。参照が残る場合は
頂点を残したまま定義元・承認を解除し、`approval_status=unverified` として警告する。
Circuitの種別が `bif` / `local` 間で変わる場合は、グラフのラベルを変更できないため頂点を作り直す。
この場合、参照側のエッジも外れるため、対象があれば警告する。
