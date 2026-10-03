# BRAシートのインポート先一覧

対象: `import_bra_project.py` v3.13 / BRA-DB DDL v4.6
更新日: 2026-10-03

## 1. 全体像

| BRAシート | PostgreSQL（SQL層） | Apache AGE（グラフ層）: Vertex | Apache AGE（グラフ層）: Edge |
|---|---|---|---|
| Project | `bradb_projects`（メタ情報、列対応、Projectシート原本） | なし | なし |
| References | `bradb_literature`, `bradb_project_literature` | なし | なし |
| Circuits | `bradb_local_circuits`（local / bif 共通Circuitマスタ） | `LocalCircuit` または `BIFCircuit` | `HAS_SUBCIRCUIT` |
| Connections | `bradb_connections` | Circuit頂点（`BIFCircuit` / `LocalCircuit`） | `PROJECTS`（Circuit間投射） |
| FRG | `bradb_bra_nodes`, `bradb_bra_node_history` | `BRANode`、参照先の `BIFCircuit` / `LocalCircuit` | `SUBNODE`, `PROJECTS_TO`, `MAPS_TO_BIF`, `MAPS_TO_LOCAL` |

シート外のCLI引数などから、次のSQLテーブルにも書き込む。

- `bradb_import_log`: インポート実行ログ

SQLとAGEへの書き込み、履歴・ログ登録および整合性チェックは1トランザクションで行われる。
Projectシートが存在しない場合は警告を出して読み取り範囲を全行にし、各シートの列は
ヘッダー名から特定する（ヘッダーがない場合のみ固定列位置へフォールバック）。
データシートの解釈対象外列は本体テーブルの `extra` JSONB に保持する。ただし、列解決済みでも
書き込み先がない列は `extra` に入らず、保存されない場合がある（各節参照）。

### 入力項目の判定記号

- `✓` 意味を解釈し、SQLカラムまたはAGE頂点・エッジに反映する。
- `△` 意味は解釈しないが、非空値を `extra` JSONB に生値で保持する。
- `×` このシート列の値は処理に使わず、`extra` にも保存しない。

## 2. Projectシート

Projectシート第1表からプロジェクトメタ情報を読み、第2表の `Review End Line` で各データシートの
読み取り範囲を制御する。シート全体は `bradb_projects.sheet_meta` にCSV行列として保存し、
データシートの列名・列対応は `sheet_headers` に保存する。

| シート列名 | 使用目的 | 備考 |
|---|---|---|
| `Sheet Name` | 対象シートの識別 | `References`, `Circuits`, `Connections`, `FRG` を認識する。 |
| `Review End Line` | 読み取り終了行 | 1-indexed、ヘッダー行を含む。値 `1` はデータ行なしを表す。 |

第1表では `Contributor`, `List of contributors`, `Description`, `BRA version`, `Public Comment` を解析する。
`Contributor` はCLIの `--contributor` より優先される。未知の列も `sheet_meta` に原本保持される。

`bradb_projects` の値は主にCLI引数と実行時情報から作られる。

| DBカラム名 | 入力元 | 備考 |
|---|---|---|
| `project_id` | `--project_id` |  |
| `project_kind` | `--project_kind` | `bra` または `bif`。既定値は `bra`。 |
| `roi_circuit_id` | `--roi_circuit_id` |  |
| `roi_label` | `--roi_label` | 省略可。 |
| `tlf_description` | `--tlf` | `bra` では必須、`bif` では省略可。 |
| `tlf_label` | `--tlf_label` | 省略可。 |
| `contributor` | Project第1表 `Contributor`、なければ `--contributor` |  |
| `contributors` | Project第1表 `List of contributors` | 空なら `NULL`。 |
| `description` | Project第1表 `Description` | 空なら `NULL`。 |
| `root_node_id` | FRGの先頭ノード | FRGが空なら `NULL`。 |
| `source_file` | `--dir` | CSVディレクトリ。 |
| `sheet_headers` | 各データシートの列名と解決した列対応 | FRGはBIFプロジェクトでは対象外。 |
| `sheet_meta` | Projectシート全行 | CSV行列形式で原本保持。 |
| `bra_version` | Project第1表 `BRA version` | 空なら `NULL`。 |
| `public_comment` | Project第1表 `Public Comment` | 空なら `NULL`。 |
| `cobrac_generated` | `--cobrac_generated` | 未指定時は `false`。 |
| `cultivate_source` | `--cultivate_source` | `HARVEST`, `GRAFT` または `NULL`。 |
| `import_status` | 固定値 | `imported`。 |
| `version` | 固定値 | `1`。 |

## 3. Referencesシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `DOI` | ✓ | `bradb_literature.doi`。 |
| `BibTex` | ✓ | `bradb_literature.bibtex`。 |
| `Litterature type` | ✓ | `bradb_literature.literature_type`。綴り違いを含むヘッダー名を認識する。 |
| `Alternative URL` | ✓ | `bradb_literature.url`。 |
| `Contributor` | × | シート値は使わない。文献マスタの`contributor`にはCLIの`--contributor`を設定する。 |
| `Project ID` | × | 列として認識するが値は使わず、`extra`にも保存しない。 |

### SQL層

#### `bradb_literature`（共有文献マスタ）

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `literature_id` | `Reference ID` | 競合時は既存文献を更新。 |
| `doi` | `DOI` |  |
| `url` | `Alternative URL` |  |
| `literature_type` | `Literature Type` |  |
| `bibtex` | `BibTeX` |  |
| `title` | `Title` |  |
| `authors` | `Authors` |  |
| `journal_name` | `Journal names` |  |
| `contributor` | CLIの `--contributor` | Referencesシートの `Contributor` 列は使わない。 |
| `extra` | 解釈対象外列 | JSONB。 |
| `source_row_no` | Referencesシート行番号 | 1始まり。 |

#### `bradb_project_literature`（プロジェクトと文献の関連）

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_key` | 登録したプロジェクトの内部キー |  |
| `literature_key` | `Reference ID` から解決 |  |
| `contributor` | Project第1表の `Contributor`、なければCLIの `--contributor` |  |

文献マスタは `literature_id` の競合時にシート値で更新する。`Doc. Link`, `BibTex link`, `Type`,
`Project ID` は列として認識されるが、現行コードに保存先がなく `extra` にも入らない。
グラフ層への書き込みはない。

## 4. Circuitsシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Circuit ID` | ✓ | Circuitのキー。SQLに保存し、AGE頂点の照合にも使う。承認済みBIFと一致したBRA行は既存正本を参照する。 |
| `Source of ID` | ✓ | 正規化してSQL/AGEに保存する。Local/BIF分類条件には使わない。 |
| `Names` | ✓ | SQL/AGEに保存する。 |
| `DHBA: graph_order` | ✓ | 数値化してSQLに保存する。 |
| `Sub-Circuits` | ✓ | SQLのJSON配列とAGEの`HAS_SUBCIRCUIT`エッジに反映する。 |
| `Super Class` | × | 読み込み対象だがDB/AGEへ保存せず、`extra`にも残らない。 |
| `Uniform` | ✓ | 真偽値化してSQL/AGEに保存する。 |
| `Transmitter` | ✓ | SQL/AGEに保存する。 |
| `Modulation Type` | ✓ | SQLに保存する。 |
| `Size` | ✓ | SQLに保存する。 |
| `Output Semantics (0)` | ✓ | SQLに保存する。 |
| `Physiological Data` | ✓ | SQLに保存する。 |
| `Comments` | ✓ | SQLに保存する。 |
| `Contributor` | ✓ | SQLに保存する。空ならCLIの`--contributor`を使う。 |
| `Project ID` | × | 列として認識するが値は使わず、`extra`にも保存しない。 |

Circuitsシートは `Source of ID` で投入対象を絞らず、Circuit IDがある全行を読み込む。読み込み後の分類は次のとおり。

- `project_kind=bif`: 全Circuitを `circuit_kind=bif`, `approval_status=approved` とし、BIF正本として登録する。
- `project_kind=bra`: BRA-DB内の承認済みBIF正本とCircuit IDを照合する。一致すれば参照先 `BIFCircuit`、不一致なら `LocalCircuit` とする。
- `Source of ID` は分類条件ではなく、SQLへ保存する出所メタ情報である。

### SQL層: `bradb_local_circuits`

テーブル名は従来のままだが、DDL v4.6では local / bif の両方を収容するCircuitマスタである。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `circuit_id` | `Circuit ID` | 一意キー。競合時は定義元が同じか不明の場合に更新。 |
| `circuit_kind` | 分類結果 | `local` または `bif`。 |
| `source_of_id` | `Source of ID` | 小文字の列挙値へ正規化。`[...]` は `reference`、不明・空は `makeshift`。 |
| `names` | `Names` |  |
| `graph_order` | `DHBA graph_order` | 数値変換できない場合は `NULL`。 |
| `is_uniform` | `Uniform` | `1`, `1.0`, `true`, `yes` を真として扱う。 |
| `transmitter` | `Transmitter` |  |
| `modulation_type` | `Functional form Type` |  |
| `sub_circuit_ids` | `Sub-Circuits` | セミコロン区切りをJSON配列化。 |
| `contributor` | `Contributor` | 空なら `--contributor`。 |
| `region` | `Circuit ID` から導出 | 既定ではCircuit ID全体。`layer_first`時は層を除いた領野。 |
| `layer` | `Circuit ID` から導出 | `--id_format layer_first` のとき `<層>.<領野>` の層部分。それ以外は `NULL`。 |
| `approval_status` | 分類結果 | BIF正本は `approved`、未照合Localは `unverified`。 |
| `approval_source` | 分類結果 | BIF正本では自身の `project_id`。Localは `NULL`。 |
| `verified_at` | インポート時刻 | BIF正本で設定。Localは `NULL`。 |
| `origin_project_key` | 登録したプロジェクトの内部キー | 定義元。 |
| `extra` | 解釈対象外列 | JSONB。 |
| `source_row_no` | Circuitsシート行番号 | 1始まり。 |
| `size` | `Size` |  |
| `output_semantics_0` | `Output Semantics (0)` |  |
| `physiological_data` | `Physiological Data` |  |
| `comments` | `Comments` |  |

`Super Class` は列を解決してデータクラスへ読み込むが、SQL/AGEの書き込み対象に含まれず、
`extra` からも除外されるため現行実装では保存されない。シート上の `Project ID` も同様に保存されない。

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

`graph_order`, `modulation_type`, `sub_circuit_ids`, `contributor`, `verified_at`, `size`,
`output_semantics_0`, `physiological_data`, `comments`, `extra`, `source_row_no` はSQL層に保存されるが、
現行実装ではグラフプロパティに保存されない。

`Sub-Circuits` の各Circuit IDは、親Circuitから子Circuitへの `HAS_SUBCIRCUIT` エッジにもなる。
エッジの `order` はシート上の列挙順（1始まり）。参照先頂点が見つからない場合、エッジは作成されず警告される。

BRAプロジェクトでは `circuit_id` をBRA-DB内の承認済みBIF（`circuit_kind='bif'` かつ
`approval_status='approved'`）と照合する。一致Circuitは既存のBIF正本を参照し、
Circuitsシートの属性を再投入しない。不一致CircuitはLocalCircuitとして登録する。
`project_kind=bif` ではCircuitをBIF正本として登録する。`Source of ID` は分類条件ではなく、
SQL属性用のメタデータである。

## 5. Connectionsシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Sender Circuit ID (sCID)` | ✓ | SQLに保存し、AGE `PROJECTS` の始点に使う。 |
| `sCID relation` | ✓ | 正規化してSQLに保存する。 |
| `Notation of sCID in Literature` | ✓ | SQLに保存する。 |
| `Receiver Circuit ID (rCID)` | ✓ | SQLに保存し、AGE `PROJECTS` の終点に使う。 |
| `rCID relation` | ✓ | 正規化してSQLに保存する。 |
| `Notation of rCID in Literature` | ✓ | SQLに保存する。 |
| `Size` | ✓ | SQLに保存する。 |
| `Comments` | ✓ | 原文をSQLに保存し、`Feedforward` / `Feedback`を導出する。 |
| `Reference ID` | ✓ | SQLに保存する。 |
| `Taxon` | ✓ | SQLに保存する。 |
| `Measurement method` | ✓ | SQLに保存する。 |
| `Pointers on literature` | ✓ | SQLに保存する。 |
| `Pointers on figure` | ✓ | SQLに保存する。 |
| `In-depth literature` | ✓ | SQLに保存する。 |
| `Contributor` | ✓ | SQLに保存する。空ならCLIの`--contributor`を使う。 |
| `Project ID` | △ | 意味解釈やプロジェクト照合には使わず、非空値を`bradb_connections.extra`に生値で保持する。 |

Connectionsシートは属性をSQL層の `bradb_connections` に保存し、AGE層にはCircuit間の
`PROJECTS` エッジを作成する。Sender/Receiver両方がある行だけを取り込む。
列位置は原則としてヘッダー名から解決し、解決できない列だけ既定位置を使う。

### SQL層: `bradb_connections`

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_key` | 登録したプロジェクトの内部キー |  |
| `source_row_no` | Connectionsシート行番号 | 1始まり。 |
| `sender_circuit_id` | `Sender Circuit ID (sCID)` |  |
| `receiver_circuit_id` | `Receiver Circuit ID (rCID)` |  |
| `sender_relation` | `sCID relation` / `Sender Relation` | 先頭のアポストロフィを除去。 |
| `receiver_relation` | `rCID relation` / `Receiver Relation` | 先頭のアポストロフィを除去。 |
| `sender_notation` | `Notation of sCID in Literature` |  |
| `receiver_notation` | `Notation of rCID in Literature` |  |
| `reference_id` | `Reference ID` | プレースホルダは `NULL`。 |
| `taxon` | `Taxon` | プレースホルダは `NULL`。 |
| `measurement_method` | `Measurement method` |  |
| `pointers_on_literature` | `Pointers on literature` |  |
| `pointers_on_figure` | `Pointers on figure` |  |
| `in_depth_literature` | `In-depth literature` |  |
| `size` | `Size` |  |
| `comments` | `Comments` | 原文を保持。 |
| `derived_flow` | `Comments` から導出 | `Feedforward` または `Feedback`。 |
| `approval_status` | 分類結果 | BIF正本では `approved`、通常BRAでは `unverified`。 |
| `approval_source` | 分類結果 | BIF正本では自身の `project_id`。 |
| `verified_at` | インポート時刻 | BIF正本で設定。 |
| `contributor` | `Contributor`、空なら `--contributor` |  |
| `extra` | 解釈対象外列 | JSONB。 |

`connection_key` はDBで採番され、AGEエッジとの結合に使う。

### グラフ層: `PROJECTS`

始点は Sender Circuit、終点は Receiver Circuit である。両端は `circuit_id` で検索し、ラベルを限定しないため `BIFCircuit` / `LocalCircuit` のどちらでもよい。

| エッジプロパティ名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_id` | `--project_id` | 整合性照合と削除範囲の基準。 |
| `connection_key` | `bradb_connections.connection_key` | SQLレコードとの結合キー。 |
| `derived_flow` | `Comments` から導出 | `Feedforward` または `Feedback`。 |
| `approval_status` | 分類結果 | BIF正本では `approved`、通常BRAでは `unverified`。 |

AGEの `PROJECTS` エッジには `project_id`, `connection_key`, `derived_flow`, `approval_status` のみを持たせる。
Sender/Receiver Circuit頂点が存在しないとエッジを作成できず、SQL/AGEの件数照合で不整合として検出する。

`Pointers on literature`, `Pointers on figure`, `Contributor` はSQLテーブルに保存されるが、
AGEエッジには保存されない。`extra` にはスコア・レビュー情報など、その他の未解釈列が入る。

## 6. FRGシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Node ID` | ✓ | SQL/AGEに保存し、接頭辞からノード種別を決める。 |
| `Subnodes` | ✓ | `SUBNODE`エッジに変換する。元の列値自体はSQL/`extra`には保存しない。 |
| `Circuit ID` | ✓ | `bradb_bra_nodes.circuit_id`に保存する。Uniformノードでは`MAPS_TO_BIF`または`MAPS_TO_LOCAL`エッジにも使う。 |
| `Projected Circuits` | ✓ | `PROJECTS_TO`エッジに変換する。元の列値自体はSQL/`extra`には保存しない。 |
| `Capability&Mechanism` | ✓ | 分割して`capability`と`mechanism`に保存する。履歴テーブルには`mechanism`を保存しない。 |
| `Implementation of Uniform Circuit` | △ | この列は意味解釈せず、`extra`に生値で保持する。`implementation`カラムは別列`Implementation`から取得する。 |
| `Requirements Realization by Interface` | △ | 意味解釈せず、`extra`に生値で保持する。 |
| `Requirements` | ✓ | SQLの現行値・履歴テーブルに保存する。 |
| `Output Semantics` | ✓ | SQLの現行値・履歴テーブルに保存する。 |
| `Comments` | ✓ | SQLの現行値テーブルに保存する。履歴テーブル/AGEには保存しない。 |

### SQL層: `bradb_bra_nodes`

ノード属性の現行値を保持するテーブル。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_key`, `node_id`, `source_row_no` | プロジェクト内部キー、`Node ID`、FRG行番号 | `(project_key, node_id)` がキー。 |
| `node_role` | `Node ID` の接頭辞 | `R.` = Requirement, `C.` = Capability, `U.` = Uniform, `A.` = Assembly。 |
| `capability`, `mechanism` | `Capability&Mechanism` | 区切りで分割。後半はMechanism。 |
| `requirements` | `Requirements` |  |
| `output_semantics` | `Output Semantics` |  |
| `interface` | `Interface` | `Projected Circuits`とは別列。 |
| `implementation` | `Implementation` |  |
| `region_category` | `Region Category` | DDL v4.6の制約値に正規化。 |
| `circuit_id` | `Circuit ID` |  |
| `comments` | `Comments` | 現行値テーブルに保存。 |
| `extra` | 解釈対象外列 | JSONB。 |
| `contributor` | Projectシート優先のContributor / `--contributor` |  |
| `current_version` | DB初期値・更新処理 | 新規時は1、再取込更新時は加算。 |
| `created_at`, `updated_at` | DB |  |

### SQL層: `bradb_bra_node_history`

各ノードを初期バージョンの履歴として保存する。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `node_id` | `Node ID` |  |
| `project_key` | 登録したプロジェクトの内部キー |  |
| `version` | 固定値 | `1`。 |
| `node_role` | `Node ID` の接頭辞 | `R.` = Requirement, `C.` = Capability, `U.` = Uniform, `A.` = Assembly。 |
| `capability` | `Capability&Mechanism` | 区切り前。 |
| `implementation` | `Implementation` |  |
| `requirements` | `Requirements` |  |
| `output_semantics` | `Output Semantics` |  |
| `interface` | `Interface` |  |
| `region_category` | `Region Category` | 正規化後の値。 |
| `change_type` | 固定値 | `import`。 |
| `changed_by` | Project第1表 `Contributor`、なければ `--contributor` |  |
| `change_note` | 固定値 | `Initial import`。 |

履歴テーブルには `Comments`, `Circuit ID`, `mechanism`, `extra` は保存されない。

### グラフ層: `BRANode`

| プロパティ名 | シート列名・入力元 |
|---|---|
| `node_id` | `Node ID` |
| `project_id` | `--project_id` |
| `node_role` | `Node ID` の接頭辞から判定 |

AGEのBRANodeは構造探索用の頂点であり、属性の正はSQLの `bradb_bra_nodes`。
そのためFRGの属性はAGEへ複製しない。

### グラフ層: FRG由来エッジ

| エッジラベル | 始点 → 終点 | シート列 | プロパティ・備考 |
|---|---|---|---|
| `SUBNODE` | `BRANode` → `BRANode` | `Subnodes` | `order` はセミコロン区切りの並び順（1始まり）。 |
| `PROJECTS_TO` | `BRANode` → Circuit頂点 | `Projected Circuits` | まずCircuit IDで照合。見つからない場合は同一プロジェクトのBRANode IDを試す。 |
| `MAPS_TO_BIF` | Uniform `BRANode` → `BIFCircuit` | `Circuit ID` | 承認済みBIFに一致した場合。 |
| `MAPS_TO_LOCAL` | Uniform `BRANode` → `LocalCircuit` | `Circuit ID` | 承認済みBIFに一致しない場合。 |

`Circuit ID` は `U.`（Uniform）ノードでのみ受理される。その他のロールに指定された場合は警告を出し、エッジを作成しない。
FRGの `Projected Circuits` は列挙値ごとに `PROJECTS_TO` を作成し、終端はCircuit IDで照合する。
`project_kind=bif` ではFRGシートを読み込まない。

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

`records_inserted` は全テーブル・全グラフ要素の合計ではなく、FRGノード件数。
したがって `project_kind=bif` ではCircuitやConnectionを投入していても `0` になる。
なお、現行コードは `notes` にインポーター版を `v3.3` と記録しているが、実ファイルの版は `v3.13`。
ログの版数文字列は現行コード上の不整合である。