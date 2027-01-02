# BRAシートのSQLインポート先一覧

対象: `import_bra_project.py` v3.19 / BRA-DB DDL v4.7

## 1. 全体像

| BRAシート | PostgreSQL（SQL層） |
|---|---|
| Project | `bradb_projects`（メタ情報、列対応、Projectシート原本） |
| References | `bradb_literature`, `bradb_project_literature` |
| Circuits | `bradb_local_circuits`（local / bif 共通Circuitマスタ） |
| Connections | `bradb_connections` |
| FRG | `bradb_bra_nodes`, `bradb_bra_node_history` |

シート外のCLI引数などから、次のSQLテーブルにも書き込む。

- `bradb_import_log`: インポート実行ログ

登録処理は履歴・ログ登録および整合性チェックを含め、1トランザクションで行われる。
Projectシートが存在しない場合は警告を出して読み取り範囲を全行にし、各シートの列は
ヘッダー名から特定する（ヘッダーがない場合のみ固定列位置へフォールバック）。
データシートの解釈対象外列は本体テーブルの `extra` JSONB に保持する。ただし、列解決済みでも
書き込み先がない列は `extra` に入らず、保存されない場合がある（各節参照）。

### BRAシート形式での出力

[`export_bra_nodes.py`](../export_bra_nodes.py) の `--format bra_sheets` は、Projectシートを
保存済みの行のまま出力し、References・Circuits・Connections・FRGは手動入力項目のみを
それぞれ6・15・16・10列で出力する。ヘッダーに存在しない入力項目は警告のうえ空欄にする。
数式列を含まないため、CSVをそのまま再インポートせず、数式のある元シートへ列名ごとに転記し、
数式の計算後にシート全体をCSVに出力してから再インポートする。

DBに保存されていない値は復元できない。ReferencesのContributor / Project IDと
CircuitsのSuper Class / Project IDはDDL v4.7から専用列に保存し、シート上の値をそのまま出力する
（v4.7より前に取り込んだデータは再取り込みするまで空欄）。CircuitsとConnectionsのContributorは
空欄を `--contributor` で補って保存するため、空欄だったセルは補った値で出力される。FRGのSubnodesとProjected Circuitsは保存済みのAGEエッジを
正とし、`bradb_bra_nodes` に保存したシート上の並びがエッジと同じ要素の場合はその順序で出力する。
Capability&Mechanismは保存済みの原文（`capability_mechanism`）を分割した結果が `capability` /
`mechanism` と一致する場合は原文（符号化スキーム部分を含む）を出力し、一致しない場合は両者を結合する。
DDL v4.7より前に取り込んだデータは原文と並びを持たないため、再取り込みするまでは
未作成のエッジ、Projected Circuitsの元の順序、符号化スキーム部分は復元できない。

`--replace` を指定すると既存プロジェクトのデータを入れ直す。プロジェクト行は削除せず、
`project_key` を維持して更新し、`version` を加算する。Connection、FRG、プロジェクトと文献の対応、
履歴などプロジェクトに属するデータは入れ直すが、共有Circuitや共有文献は削除しない。
インポートログ（`bradb_import_log`）は削除せず、取り込みごとに追記する。
既存のレビューコメントがある場合は中止する。また、CircuitまたはConnectionの件数が既存より
少ない場合は部分データの誤投入を防ぐため中止し、意図した縮小の場合に限り
`--allow_shrink` で続行できる。

### 入力項目の判定記号

- `✓` 意味を解釈し、SQLカラムに反映する。
- `△` 意味は解釈しないが、非空値を `extra` JSONB に生値で保持する。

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
| `Contributor` | ✓ | シート記載のまま`sheet_contributor`に保存する。文献マスタの`contributor`には従来どおりCLIの`--contributor`を設定する。 |
| `Project ID` | ✓ | 意味解釈には使わず、シート記載のまま`sheet_project_id`に保存する。 |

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
| `contributor` | CLIの `--contributor` | 取り込み実行者。シートの値は `sheet_contributor`。 |
| `extra` | 解釈対象外列 | JSONB。 |
| `source_row_no` | Referencesシート行番号 | 1始まり。 |
| `sheet_contributor` | `Contributor` | シート記載のまま。空欄は `NULL`。 |
| `sheet_project_id` | `Project ID` | シート記載のまま。 |

#### `bradb_project_literature`（プロジェクトと文献の関連）

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_key` | 登録したプロジェクトの内部キー |  |
| `literature_key` | `Reference ID` から解決 |  |
| `contributor` | Project第1表の `Contributor`、なければCLIの `--contributor` |  |

文献マスタは `literature_id` の競合時にシート値で更新する。`Doc. Link`, `BibTex link`, `Type`
は列として認識されるが、現行コードに保存先がなく `extra` にも入らない。
## 4. Circuitsシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Circuit ID` | ✓ | Circuitのキー。承認済みBIFと一致したBRA行は既存正本を参照する。 |
| `Source of ID` | ✓ | 正規化してSQLに保存する。Local/BIF分類条件には使わない。 |
| `Names` | ✓ | SQLに保存する。 |
| `DHBA: graph_order` | ✓ | 数値化してSQLに保存する。 |
| `Sub-Circuits` | ✓ | SQLのJSON配列に反映する。 |
| `Super Class` | ✓ | 分割せず原文のまま`super_class`に保存する。 |
| `Uniform` | ✓ | 真偽値化してSQLに保存する。 |
| `Transmitter` | ✓ | SQLに保存する。 |
| `Modulation Type` | ✓ | SQLに保存する。 |
| `Size` | ✓ | SQLに保存する。 |
| `Output Semantics (0)` | ✓ | SQLに保存する。 |
| `Physiological Data` | ✓ | SQLに保存する。 |
| `Comments` | ✓ | SQLに保存する。 |
| `Contributor` | ✓ | SQLに保存する。空ならCLIの`--contributor`を使う。 |
| `Project ID` | ✓ | 意味解釈には使わず、シート記載のまま`sheet_project_id`に保存する。 |

Circuitsシートは読み取り範囲内の Circuit ID がある行を読み込む。必須列 `Source of ID` がない場合や、読み込む行の値が空欄または未対応の場合は取り込みを中止する。有効な `Source of ID` の値によって読み込み対象を絞ることはない。読み込み後の分類は次のとおり。

- `project_kind=bif`: 全Circuitを `circuit_kind=bif`, `approval_status=approved` とし、BIF正本として登録する。Connectionも承認済みとして登録する。
- `project_kind=bra`: BRA-DB内の承認済みBIF正本とCircuit IDを照合する。一致すれば既存正本を参照し、不一致ならlocal Circuitとして登録する。照合は `Source of ID` ではなくCircuit IDで行う。
- `Source of ID` は分類条件ではなく、SQLへ保存する出所メタ情報である。

BRAの分類ログでは、Circuitsシートのうち承認済みBIFに一致したCircuit IDの件数と、
FRGから参照された承認済みBIFの件数（`BIF（FRG参照）`）を別々に表示する。

CircuitはDB全体で共有される語彙である。既に他プロジェクトが定義元となっているCircuit IDは
SQL側で更新せず警告してスキップし、グラフ側でも同様に書き換えない。現在のプロジェクトが
定義元であるCircuit（または定義元が未設定のCircuit）は取り込み値で更新する。
シートから削除されたCircuitは、他プロジェクトから参照されていなければ削除し、参照が残る場合は
定義元と承認を解除して `unverified` として保持する。

### SQL層: `bradb_local_circuits`

テーブル名は従来のままだが、DDL v4.6以降では local / bif の両方を収容するCircuitマスタである。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `circuit_id` | `Circuit ID` | 一意キー。競合時は定義元が同じか不明の場合に更新。 |
| `circuit_kind` | 分類結果 | `local` または `bif`。 |
| `source_of_id` | `Source of ID` | 入力必須。`DHBA`、`MBA`、`UBERON`、`BNA`、`HOMBA` は大文字で保存。`collection`、`makeshift`、文献引用 `[...]` は表記を保持。空欄や `reference` を含む未対応値は取り込みエラー。既存行の `reference` は残す。 |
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
| `super_class` | `Super Class` | 原文のまま。`NCx` のような単独値と `NCx; Junction` のような列挙が混在するため分割しない。 |
| `sheet_project_id` | `Project ID` | シート記載のまま。定義元プロジェクトは `origin_project_key`。 |

`super_class` と `sheet_project_id` はDDL v4.7で追加した。それ以前の取り込みでは保存されていない。
`--id_format layer_first` を指定した場合はCircuit IDを最初の `.` で分割して
`layer` と `region` を導出する。既定の `none` ではCircuit ID全体を `region` とし、`layer` はNULL。

## 5. Connectionsシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Sender Circuit ID (sCID)` | ✓ | SQLに保存する。 |
| `sCID relation` | ✓ | 正規化してSQLに保存する。 |
| `Notation of sCID in Literature` | ✓ | SQLに保存する。 |
| `Receiver Circuit ID (rCID)` | ✓ | SQLに保存する。 |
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
| `Project ID` | ✓ | 意味解釈やプロジェクト照合には使わず、シート記載のまま`sheet_project_id`に保存する。 |

Connectionsシートは属性をSQL層の `bradb_connections` に保存する。
Sender/Receiver両方がある行だけを取り込む。列位置は原則としてヘッダー名から解決し、
解決できない列だけ既定位置を使う。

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
| `taxon` | `Taxon` | `(No description)` はそのまま保存。空欄やその他のプレースホルダは `NULL`。 |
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
| `sheet_project_id` | `Project ID` | シート記載のまま。所属プロジェクトは `project_key`。 |
| `extra` | 解釈対象外列 | JSONB。 |

`connection_key` はDBで採番される。
通常のBRAプロジェクトでは `approval_status=unverified`、BIFプロジェクトでは `approved` とし、
BIFの場合は `approval_source` にプロジェクトID、`verified_at` にインポート時刻を設定する。

## 6. FRGシート

| 入力項目 | 判定 | 実際の扱い |
|---|---|---|
| `Node ID` | ✓ | SQLに保存し、接頭辞からノード種別を決める。取り込み対象行の接頭辞が `R.`、`C.`、`U.`、`A.` のいずれでもなければ、行番号と Node ID を表示して取り込みを中止する。 |
| `Subnodes` | ✓ | シート上の順序で`subnodes`に保存し、`SUBNODE`エッジも作成する。 |
| `Circuit ID` | ✓ | `bradb_bra_nodes.circuit_id`に保存する。 |
| `Projected Circuits` | ✓ | シート上の順序で`projected_circuits`に保存し、`PROJECTS_TO`エッジも作成する。 |
| `Capability&Mechanism` | ✓ | 原文を`capability_mechanism`に保存し、分割して`capability`と`mechanism`にも保存する。履歴テーブルには`mechanism`を保存しない。 |
| `Implementation of Uniform Circuit` | ✓ | `implementation_of_uniform_circuit`に保存する。`implementation`カラムは別列`Implementation`から取得する。 |
| `Requirements Realization by Interface` | ✓ | `requirements_realization_by_interface`に保存する。 |
| `Requirements` | ✓ | SQLの現行値・履歴テーブルに保存する。 |
| `Output Semantics` | ✓ | SQLの現行値・履歴テーブルに保存する。 |
| `Comments` | ✓ | SQLの現行値テーブルに保存する。 |

### SQL層: `bradb_bra_nodes`

ノード属性の現行値を保持するテーブル。

| DBカラム名 | シート列名・入力元 | 備考 |
|---|---|---|
| `project_key`, `node_id`, `source_row_no` | プロジェクト内部キー、`Node ID`、FRG行番号 | `(project_key, node_id)` がキー。 |
| `node_role` | `Node ID` の接頭辞 | `R.` = Requirement, `C.` = Capability, `U.` = Uniform, `A.` = Assembly。 |
| `capability`, `mechanism` | `Capability&Mechanism` | 区切りで分割。後半はMechanism。 |
| `capability_mechanism` | `Capability&Mechanism` | 原文。符号化スキーム部分を含む。 |
| `subnodes` | `Subnodes` | JSONB配列。シート上の順序。構造の正は`SUBNODE`エッジ。 |
| `projected_circuits` | `Projected Circuits` | JSONB配列。シート上の順序。構造の正は`PROJECTS_TO`エッジ。 |
| `implementation_of_uniform_circuit` | `Implementation of Uniform Circuit` |  |
| `requirements_realization_by_interface` | `Requirements Realization by Interface` |  |
| `requirements` | `Requirements` |  |
| `output_semantics` | `Output Semantics` |  |
| `interface` | `Interface` | `Projected Circuits`とは別列。 |
| `implementation` | `Implementation` |  |
| `region_category` | `Region Category` | DDL v4.6以降の制約値に正規化。 |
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

履歴テーブルには `Comments`, `Circuit ID`, `mechanism`, `extra` と、DDL v4.7で追加した
`subnodes`, `projected_circuits`, `capability_mechanism`, `implementation_of_uniform_circuit`,
`requirements_realization_by_interface` は保存されない。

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
| `notes` | スクリプト版、`project_kind`、`--replace` の有無、シートごとの読み込み件数・読み飛ばし件数 |

`records_inserted` は全レコードの合計ではなく、FRGノード件数。
したがって `project_kind=bif` ではCircuitやConnectionを投入していても `0` になる。

`notes` の例:

```
Imported via import_bra_project.py v3.18 (project_kind=bif, replace=yes); sheets: References loaded=12 skipped=0, Circuits loaded=3517 skipped=1, Connections loaded=742 skipped=4
```

読み飛ばし件数は、読み取り範囲（Review End Line まで。指定がなければ全行）のうち、
キー列（Literature ID / Circuit ID / Sender・Receiver Circuit ID / Node ID）が空のため
取り込まなかった行数。読み込まなかったシート（`project_kind=bif` の FRG など）は記録しない。

インポートログは `--replace` でも削除せず、取り込みごとに追記する。