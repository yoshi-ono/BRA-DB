# BRAシートのインポート先一覧

対象: `import_bra_project.py` v3.1 / BRA-DB DDL v4.1
更新日: 2026-08-10

## 1. 全体像

| BRAシート | PostgreSQL（SQL層） | Apache AGE（グラフ層）: Vertex | Apache AGE（グラフ層）: Edge |
|---|---|---|---|
| Project | 直接投入なし | なし | なし |
| References | `bradb_literature`, `bradb_project_literature` | なし | なし |
| Circuits | `bradb_local_circuits`（local / bif 共通のCircuitマスタ） | `LocalCircuit` または `BIFCircuit` | なし |
| Connections | なし | なし | `PROJECTS`（Circuit間投射） |
| FRG | `bradb_bra_node_history` | `BRANode`、参照先の `BIFCircuit` / `LocalCircuit` | `SUBNODE`, `PROJECTS_TO`, `MAPS_TO_BIF`, `MAPS_TO_LOCAL` |

シート外のCLI引数などから、次のSQLテーブルにも書き込む。

- `bradb_projects`: プロジェクト本体
- `bradb_import_log`: インポート実行ログ

すべての書き込みは1トランザクションで行われる。

## 2. Projectシート

ProjectシートはDBへ直接投入せず、各データシートの読み取り範囲を決めるために使用する。

| シート列名 | 使用目的 | 備考 |
|---|---|---|
| `Sheet Name` | 対象シートの識別 | `References`, `Circuits`, `Connections`, `FRG` を認識する。 |
| `Review End Line` | 読み取り終了行 | 1-indexed、ヘッダー行を含む。値 `1` はデータ行なしを表す。 |

`bradb_projects` の値は主にCLI引数と実行時情報から作られる。

| DBカラム名 | 入力元 | 備考 |
|---|---|---|
| `project_id` | `--project_id` |  |
| `project_kind` | `--project_kind` | `bra` または `bif`。既定値は `bra`。 |
| `roi_circuit_id` | `--roi_circuit_id` |  |
| `roi_label` | `--roi_label` | 省略可。 |
| `tlf_description` | `--tlf` | `bra` では必須、`bif` では省略可。 |
| `tlf_label` | `--tlf_label` | 省略可。 |
| `contributor` | `--contributor` |  |
| `contributors` | なし | 現行CSV入力では `NULL`。 |
| `description` | なし | 現行CSV入力では `NULL`。 |
| `root_node_id` | FRGの先頭ノード | FRGが空なら `NULL`。 |
| `source_file` | `--dir` | CSVディレクトリ。 |
| `cobrac_generated` | `--cobrac_generated` | 未指定時は `false`。 |
| `cultivate_source` | `--cultivate_source` | `HARVEST`, `GRAFT` または `NULL`。 |
| `import_status` | 固定値 | `imported`。 |
| `version` | 固定値 | `1`。 |

## 3. Referencesシート

### SQL層

| DBテーブル名 | DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|---|
| `bradb_literature` | `literature_id` | `Reference ID` | `ON CONFLICT DO NOTHING`。 |
| `bradb_literature` | `doi` | `DOI` |  |
| `bradb_literature` | `url` | `Alternative URL` |  |
| `bradb_literature` | `literature_type` | `Literature Type` |  |
| `bradb_literature` | `bibtex` | `BibTeX` |  |
| `bradb_literature` | `contributor` | `--contributor` |  |
| `bradb_project_literature` | `project_key` | 登録したプロジェクトの内部キー |  |
| `bradb_project_literature` | `literature_key` | `Reference ID` から解決 |  |
| `bradb_project_literature` | `contributor` | `--contributor` |  |

グラフ層への書き込みはない。

## 4. Circuitsシート

Circuitsシートは `Source of ID` で投入対象を絞らず、Circuit IDがある全行を読み込む。読み込み後の分類は次のとおり。

- `project_kind=bif`: 全Circuitを `circuit_kind=bif`, `approval_status=approved` とし、BIF正本として登録する。
- `project_kind=bra`: BRA-DB内の承認済みBIF正本とCircuit IDを照合する。一致すれば参照先 `BIFCircuit`、不一致なら `LocalCircuit` とする。
- `Source of ID` は分類条件ではなく、SQLへ保存する出所メタ情報である。

### SQL層: `bradb_local_circuits`

テーブル名は従来のままだが、DDL v4.1では local / bif の両方を収容するCircuitマスタである。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `circuit_id` | `Circuit ID` | 一意キー。`ON CONFLICT DO NOTHING`。 |
| `circuit_kind` | 分類結果 | `local` または `bif`。 |
| `source_of_id` | `Source of ID` | 小文字の列挙値へ正規化。`[...]` は `reference`、不明・空は `makeshift`。 |
| `names` | `Names` |  |
| `graph_order` | `DHBA graph_order` | 数値変換できない場合は `NULL`。 |
| `is_uniform` | `Uniform` | `1`, `1.0`, `true`, `yes` を真として扱う。 |
| `transmitter` | `Transmitter` |  |
| `modulation_type` | `Functional form Type` |  |
| `sub_circuit_ids` | `Sub-Circuits` | カンマ区切りをJSON配列化。 |
| `contributor` | `Contributor` | 空なら `--contributor`。 |
| `region` | `Circuit ID` から導出 | `--id_format layer_first` の場合に導出。 |
| `layer` | `Circuit ID` から導出 | `--id_format layer_first` の場合に導出。 |
| `approval_status` | 分類結果 | BIF正本は `approved`、未照合Localは `unverified`。 |
| `approval_source` | 分類結果 | BIF正本では自身の `project_id`。Localは `NULL`。 |
| `verified_at` | インポート時刻 | BIF正本で設定。Localは `NULL`。 |

### グラフ層: `LocalCircuit` / `BIFCircuit`

`circuit_kind` に応じたラベルで `circuit_id` をキーに `MERGE` し、次のプロパティを設定する。

| プロパティ名 | 入力元 |
|---|---|
| `circuit_id` | `Circuit ID` |
| `names` | `Names` |
| `region` | `Circuit ID` から導出 |
| `layer` | `Circuit ID` から導出 |
| `circuit_kind` | 分類結果 |
| `source_of_id` | 正規化した `Source of ID` |
| `is_uniform` | `Uniform` |
| `transmitter` | `Transmitter` |
| `approval_status` | 分類結果 |
| `approval_source` | 分類結果 |

`graph_order`, `modulation_type`, `sub_circuit_ids`, `contributor`, `verified_at` はSQL層には保存されるが、現行実装ではグラフプロパティに保存されない。

通常のBRAプロジェクトで承認済みBIFに一致したCircuitは、Circuitsシートの属性を `bradb_local_circuits` へ再投入しない。既存のBIF正本を参照する `BIFCircuit` として扱う。

## 5. Connectionsシート

ConnectionsシートはSQL層には保存せず、AGE層へ Circuit間の `PROJECTS` エッジとして保存する。列位置は原則としてヘッダー名から解決し、解決できない列だけ既定位置を使う。

### グラフ層: `PROJECTS`

始点は Sender Circuit、終点は Receiver Circuit である。両端は `circuit_id` で検索し、ラベルを限定しないため `BIFCircuit` / `LocalCircuit` のどちらでもよい。

| エッジプロパティ名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_id` | `--project_id` | 整合性照合と削除範囲の基準。 |
| `sender_relation` | `sCID relation` / `Sender Relation` | 先頭のアポストロフィを除去。`=`, `<`, `>`。 |
| `receiver_relation` | `rCID relation` / `Receiver Relation` | 先頭のアポストロフィを除去。`=`, `<`, `>`。 |
| `reference_id` | `Reference ID` | プレースホルダは `NULL`。 |
| `taxon` | `Taxon` | プレースホルダは `NULL`。 |
| `measurement_method` | `Measurement method` |  |
| `comments` | `Comments` | 原文を保持。 |
| `derived_flow` | `Comments` から導出 | `Feedforward` または `Feedback`。 |
| `approval_status` | 分類結果 | BIF正本では `approved`、通常BRAでは `unverified`。 |
| `approval_source` | 分類結果 | BIF正本では自身の `project_id`。 |
| `created_at` | インポート時刻 |  |

次の列は読み込まれるが、現行実装ではSQL・AGEのどちらにも書き込まれない。

- `Pointers on literature`
- `Pointers on figure`
- Connectionsシートの `Contributor`

## 6. FRGシート

### SQL層: `bradb_bra_node_history`

各ノードを初期バージョンの履歴として保存する。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `node_id` | `Node ID` |  |
| `project_key` | 登録したプロジェクトの内部キー |  |
| `version` | 固定値 | `1`。 |
| `node_role` | `Node ID` の接頭辞 | `R.` = Requirement, `C.` = Capability, `U.` = Uniform, `A.` = Assembly。 |
| `capability` | `Capability and Mechanism` | 区切り文字より前。 |
| `implementation` | `Capability and Mechanism` | 区切り文字より後。 |
| `requirements` | `Requirements` |  |
| `output_semantics` | `Output Semantics` |  |
| `interface` | `Projected Circuits` | 生テキスト。 |
| `region_category` | 入力なし | 現行CSV入力では `NULL`。 |
| `change_type` | 固定値 | `import`。 |
| `changed_by` | `--contributor` |  |
| `change_note` | 固定値 | `Initial import`。 |

`Comments` はデータクラスへ読み込まれるが、SQL履歴には保存されない。

### グラフ層: `BRANode`

| プロパティ名 | シート列名・入力元 |
|---|---|
| `node_id` | `Node ID` |
| `project_id` | `--project_id` |
| `node_role` | `Node ID` の接頭辞から判定 |
| `capability` | `Capability and Mechanism` の前半 |
| `implementation` | `Capability and Mechanism` の後半 |
| `requirements` | `Requirements` |
| `output_semantics` | `Output Semantics` |
| `interface` | `Projected Circuits` の生テキスト |
| `region_category` | 入力なし。`NULL`。 |
| `comments` | **保存されない** |
| `current_version` | 固定値 `1` |
| `contributor` | `--contributor` |
| `created_at` | インポート時刻 |
| `updated_at` | インポート時刻 |

注意: `BRANode.comments` はデータクラスへ読み込まれるが、現行 `write_to_age()` のプロパティ一覧に含まれない。このため、FRGの `Comments` は現在SQL・AGEのどちらにも永続化されない。

### グラフ層: FRG由来エッジ

| エッジラベル | 始点 → 終点 | シート列 | プロパティ・備考 |
|---|---|---|---|
| `SUBNODE` | `BRANode` → `BRANode` | `Subnodes` | `order` はカンマ区切りの並び順（1始まり）。 |
| `PROJECTS_TO` | `BRANode` → node_idを持つノード | `Projected Circuits` | エッジプロパティなし。 |
| `MAPS_TO_BIF` | Uniform `BRANode` → `BIFCircuit` | `Circuit ID` | 承認済みBIFに一致した場合。 |
| `MAPS_TO_LOCAL` | Uniform `BRANode` → `LocalCircuit` | `Circuit ID` | 承認済みBIFに一致しない場合。 |

`Circuit ID` は `U.`（Uniform）ノードでのみ受理される。その他のロールに指定された場合は警告を出し、エッジを作成しない。

## 7. インポートログ

`bradb_import_log` には次を保存する。

| DBカラム名 | 値 |
|---|---|
| `project_key` | 登録したプロジェクトの内部キー |
| `import_type` | `manual` |
| `agent` | `--contributor` |
| `source_path` | `--dir` |
| `records_inserted` | FRGノード件数 |
| `records_skipped` | `0` |
| `notes` | スクリプト版、`project_kind`、実行時刻 |

`records_inserted` は全テーブル・全グラフ要素の合計ではなく、現行実装ではFRGノード件数である。したがって `project_kind=bif` ではCircuitやConnectionを投入していても `0` になりうる。