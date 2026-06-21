# BRAシートのインポート先一覧

## 1. Projectシート
- テーブル: 直接の投入先なし（読み取り範囲制御用メタ情報として使用）
- グラフラベル: なし

取り込まれる情報:
- Review End Line（References/Circuits/Connections/FRG）を読み取り、各シートの読み込み行数を制御する。

## 2. Referencesシート
- テーブル:
  - bradb_literature: Literature ID、DOI、Alternative URL、Literature Type、BibTeX、contributor。
  - bradb_project_literature: project_key と literature_key の紐付け（どの文献がどのプロジェクト由来か）。
- グラフラベル: なし

## 3. Circuitsシート
- テーブル:
  - bradb_local_circuits: makeshift/collection/reference のローカル回路定義（circuit_id、source_of_id、names、graph_order、uniform、transmitter、modulation_type、sub_circuit_ids、contributor）。
- グラフラベル:
  - LocalCircuit: ローカル回路ノード（circuit_id をキーにMERGE、source_of_id/is_uniform/transmitter を設定）。

## 4. Connectionsシート
- テーブル: なし（現バージョンでは未使用）
- グラフラベル: なし

取り込まれる情報:
- なし（ファイル名は想定されるが、現行コードでは読み込み・書き込み処理がない）。

## 5. FRGシート
- テーブル:
  - bradb_bra_node_history: ノード履歴の初期版（node_id、node_role、capability、requirements、output_semantics、interface、implementation、changed_by など）。
- グラフラベル:
  - BRANode: FRGの各ノード（Node ID、project_id、node_role、Capability/Mechanism、Requirements、Output Semantics、Projected Circuits、Comments）。
  - BIFCircuit: MAPS_TO_BIF先の Circuit ID をノード化（circuit_id）。
- エッジラベル:
  - SUBNODE: Node ID -> Subnode の親子関係（order付き）。
  - PROJECTS_TO: Node ID -> Projected Circuit/Node ID の投射関係。
  - MAPS_TO_BIF: Unitノード -> BIFCircuit の対応関係。

## 補足（シート個別ではない共通書き込み）
- テーブル:
  - bradb_projects（プロジェクト本体）: project_id、roi_circuit_id、tlf_description、contributor、root_node_id、source_file など。
  - bradb_import_log（インポートログ）: import_type、agent、source_path、records_inserted、notes。

## 列レベル対応表（DBカラム名 <- シート列名）

### Projectシート

| DBテーブル.DBカラム名 | シート列名 | 備考 |
|---|---|---|
| 直接保存なし | Sheet Name | Review End Line表の識別に使用。 |
| 直接保存なし | Review End Line | 各シートの読み込み行数制御に使用。 |

注記:
- Projectシートの値はDBへ直接INSERTしない。
- bradb_projects の主要値（project_id, roi_circuit_id, tlf_description, contributor など）はCLI引数から投入される。

### Referencesシート

| DBテーブル.DBカラム名 | シート列名 | 備考 |
|---|---|---|
| bradb_literature.literature_id | Reference ID | 主キー相当。 |
| bradb_literature.doi | DOI |  |
| bradb_literature.url | Alternative URL | シート名は Alternative URL、DBは url。 |
| bradb_literature.literature_type | Literature Type |  |
| bradb_literature.bibtex | BibTeX |  |
| bradb_literature.contributor | (固定値) contributor | 引数 contributor を保存。 |
| bradb_project_literature.literature_key | Reference ID（経由） | literature_id から内部キーを解決して保存。 |
| bradb_project_literature.project_key | (プロジェクト内部キー) | 当該インポートの project_key を保存。 |
| bradb_project_literature.contributor | (固定値) contributor | 引数 contributor を保存。 |

### Circuitsシート

| DBテーブル.DBカラム名 | シート列名 | 備考 |
|---|---|---|
| bradb_local_circuits.circuit_id | Circuit ID | source_of_id が makeshift/collection/reference の行のみ対象。 |
| bradb_local_circuits.source_of_id | Source of ID | 小文字化して保存。 |
| bradb_local_circuits.names | Names |  |
| bradb_local_circuits.graph_order | DHBA graph_order | 数値変換できない場合は NULL。 |
| bradb_local_circuits.is_uniform | Uniform | 1/true/yes 系を true として保存。 |
| bradb_local_circuits.transmitter | Transmitter |  |
| bradb_local_circuits.modulation_type | Functional form Type |  |
| bradb_local_circuits.sub_circuit_ids | Sub-Circuits | カンマ区切りを配列化してJSON保存。 |
| bradb_local_circuits.contributor | Contributor | 空の場合は引数 contributor を使用。 |

### Connectionsシート

| DBテーブル.DBカラム名 | シート列名 | 備考 |
|---|---|---|
| 対応なし | 全列 | 現行コードで読み込み・書き込み処理なし。 |

### FRGシート

| DBテーブル.DBカラム名 | シート列名 | 備考 |
|---|---|---|
| bradb_bra_node_history.node_id | Node ID | 履歴テーブルへ初期版として保存。 |
| bradb_bra_node_history.node_role | Node ID（接頭辞判定） | R./C./U./A. から role を決定。 |
| bradb_bra_node_history.capability | Capability and Mechanism | 区切り文字の前半。 |
| bradb_bra_node_history.implementation | Capability and Mechanism | 区切り文字の後半。 |
| bradb_bra_node_history.requirements | Requirements |  |
| bradb_bra_node_history.output_semantics | Output Semantics |  |
| bradb_bra_node_history.interface | Projected Circuits | 生テキストを保存。 |
| bradb_bra_node_history.project_key | (固定値) project_key | 当該インポートの project_key。 |
| bradb_bra_node_history.version | (固定値) version=1 | 初期版。 |
| bradb_bra_node_history.change_type | (固定値) change_type=import | 固定値。 |
| bradb_bra_node_history.changed_by | (固定値) changed_by | 引数 contributor。 |
| bradb_bra_node_history.change_note | (固定値) change_note=Initial import | 固定値。 |

注記:
- FRGの Comments は現行実装では bradb_bra_node_history に保存していない（グラフ側BRANodeには保持）。

## 列レベル対応表（シート列名 -> グラフプロパティ名）

### BRANode

| グラフラベル.プロパティ | シート | シート列名 | 備考 |
|---|---|---|---|
| BRANode.node_id | FRG | Node ID |  |
| BRANode.project_id | FRG | (固定値) project_id | CLI引数の project_id を保存。 |
| BRANode.node_role | FRG | Node ID（接頭辞判定） | R./C./U./A. から判定。 |
| BRANode.capability | FRG | Capability and Mechanism | 区切り文字の前半。 |
| BRANode.implementation | FRG | Capability and Mechanism | 区切り文字の後半。 |
| BRANode.requirements | FRG | Requirements |  |
| BRANode.output_semantics | FRG | Output Semantics |  |
| BRANode.interface | FRG | Projected Circuits | 生テキストを保持。 |
| BRANode.comments | FRG | Comments |  |
| BRANode.current_version | FRG | (固定値) current_version=1 | 固定値。 |
| BRANode.contributor | FRG | (固定値) contributor | CLI引数 contributor。 |
| BRANode.created_at | FRG | (固定値) created_at | インポート時刻。 |
| BRANode.updated_at | FRG | (固定値) updated_at | インポート時刻。 |

注記:
- BRANode.region_category は現行実装では入力元シート列がなく、NULLのまま。

### LocalCircuit

| グラフラベル.プロパティ | シート | シート列名 | 備考 |
|---|---|---|---|
| LocalCircuit.circuit_id | Circuits | Circuit ID | この値でMERGE（キー）。 |
| LocalCircuit.source_of_id | Circuits | Source of ID | ON CREATE SET で設定。 |
| LocalCircuit.is_uniform | Circuits | Uniform | ON CREATE SET で設定。 |
| LocalCircuit.transmitter | Circuits | Transmitter | ON CREATE SET で設定。 |

注記:
- Circuitsシートの Names / graph_order / modulation_type / sub_circuit_ids はSQLには保存されるが、グラフのLocalCircuitプロパティには現行実装で保存していない。

### BIFCircuit

| グラフラベル.プロパティ | シート | シート列名 | 備考 |
|---|---|---|---|
| BIFCircuit.circuit_id | FRG | Circuit ID | U.ノード行の Circuit ID から生成しMERGE。 |

### エッジ

| エッジラベル.プロパティ | シート | シート列名 | 備考 |
|---|---|---|---|---|
| SUBNODE.order | FRG | Subnodes | Node ID -> 各Subnode。orderは並び順（1始まり）。 |
| PROJECTS_TO | FRG | Projected Circuits | Node ID -> 各Projected先ID。 |
| MAPS_TO_BIF | FRG | Circuit ID（U.ノードのみ） | Unitノード Node ID -> BIFCircuit.circuit_id。 |

### 参考（グラフに投入されないシート）

| シート | 状態 |
|---|---|
| Project | グラフ投入なし（読み込み範囲制御のみ）。 |
| References | グラフ投入なし（SQLのみ）。 |
| Connections | グラフ投入なし（現行未使用）。 |
